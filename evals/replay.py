"""历史回放：把样本项目退回修复之前，看深查能不能点到那个缺口。

事故文件放在本仓库之外。不带 --yes 只打印要跑多少次，不调大模型。
输出只有「点到 / 没点到」，不打印样本项目的代码、文件名和路径。
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from code_analyze.backend.select import pick
from code_analyze.chunks import estimate, make_chunks
from code_analyze.config import Config
from code_analyze.deep import DeepStore, run_deep
from code_analyze.files import resolve_target
from code_analyze.knowledge import load_checklist
from code_analyze.metrics import measure_file
from code_analyze.validate import Finding


def is_hit(findings: list[Finding], item: str, changed_files: list[str]) -> bool:
    return any(f.item == item and f.file in changed_files for f in findings)


def hit_fingerprints(findings: list[Finding], item: str, changed_files: list[str]) -> set[str]:
    return {f.fingerprint for f in findings if f.item == item and f.file in changed_files}


def still_reported(findings: list[Finding], item: str, changed_files: list[str], before: set[str]) -> bool:
    """修复后「还在报同一条」：编号相同、在改过的文件里，而且就是修复前报过的那一条（指纹相同）。
    同一个文件里另一处的同类问题不算。"""
    return bool(hit_fingerprints(findings, item, changed_files) & before)


def passes(results: list[bool]) -> bool:
    return sum(results) >= 2


def planned_calls(incidents: list[dict], runs: int) -> int:
    return len(incidents) * 2 * runs


def export_commit(repo: Path, commit: str, dest: Path) -> None:
    """把某次提交导出到 dest。不切分支，不动样本项目的工作区。"""
    dest.mkdir(parents=True, exist_ok=True)
    archive = subprocess.Popen(["git", "-C", str(repo), "archive", "--format=tar", commit], stdout=subprocess.PIPE)
    untar = subprocess.run(["tar", "-x", "-C", str(dest)], stdin=archive.stdout)
    archive.stdout.close()
    if archive.wait() != 0 or untar.returncode != 0:
        raise RuntimeError("导出提交失败")


def make_backend():
    return pick(os.environ.get("CODE_ANALYZE_BACKEND", "claude-code"), dict(os.environ))


def _decide(run_once, runs: int) -> tuple[bool, int]:
    """最多跑 runs 次，两次结果一样就定。返回（结论，没查完的次数）。"""
    results, partial = [], 0
    while len(results) < runs and sum(results) < 2 and results.count(False) < 2:
        hit, incomplete = run_once(len(results))
        results.append(hit)
        partial += incomplete
    return passes(results), partial


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="历史回放")
    ap.add_argument("--incidents", required=True, help="事故文件（JSON，放在本仓库之外）")
    ap.add_argument("--only", action="append", default=[], help="只跑这个编号，可以给多次")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--yes", action="store_true", help="真的去调大模型")
    ap.add_argument("--work-dir", help="导出代码和状态放哪，缺省是系统临时目录，跑完删掉")
    args = ap.parse_args(argv)

    incidents = json.loads(Path(args.incidents).read_text(encoding="utf-8"))["incidents"]
    if args.only:
        incidents = [i for i in incidents if i["id"] in args.only]
    if not incidents:
        print("没有要跑的事故")
        return 2

    work = Path(args.work_dir) if args.work_dir else Path(tempfile.mkdtemp(prefix="code-analyze-replay-"))
    cfg, items = Config(), load_checklist()
    try:
        trees = {}
        for inc in incidents:
            for phase in ("pre", "post"):
                dest = work / inc["id"] / phase / "tree"
                export_commit(Path(inc["repo"]), inc[phase], dest)
                trees[inc["id"], phase] = dest

        if not args.yes:
            print(f"{len(incidents)} 起事故，修复前后各最多跑 {args.runs} 次，最多 {planned_calls(incidents, args.runs)} 次深查。")
            print("每次深查的规模（修复前的代码）：")
            for inc in incidents:
                chunks = [c for sf in resolve_target(trees[inc["id"], "pre"], inc["target"], cfg)
                          for c in make_chunks(sf, measure_file(sf), cfg.chunk_max_lines)]
                est = estimate(chunks, set())
                print(f"  {inc['id']}：{est['lines']} 行，{est['chunks']} 块（每块调一次大模型），约 {est['minutes']} 分钟")
            print("这次没有调大模型。确认后加 --yes 再跑。")
            return 0

        backend = make_backend()
        rows, partial_total = [], 0
        for inc in incidents:
            verdict, before, other = {}, set(), [False]
            for phase in ("pre", "post"):
                tree = trees[inc["id"], phase]

                def run_once(n: int, tree=tree, phase=phase):
                    store = DeepStore(work / inc["id"] / phase / f"state-{n}")
                    fds = run_deep(tree, resolve_target(tree, inc["target"], cfg), backend=backend, items=items,
                                   cfg=cfg, store=store, force=True)
                    found = [f for fd in fds for f in fd.findings]
                    incomplete = int(any(fd.status != "checked" for fd in fds))
                    if phase == "pre":
                        before.update(hit_fingerprints(found, inc["item"], inc["changed_files"]))
                        return is_hit(found, inc["item"], inc["changed_files"]), incomplete
                    same = still_reported(found, inc["item"], inc["changed_files"], before)
                    other[0] = other[0] or (not same and is_hit(found, inc["item"], inc["changed_files"]))
                    return same, incomplete

                verdict[phase], partial = _decide(run_once, args.runs)
                partial_total += partial
            rows.append((inc["id"], verdict["pre"], verdict["post"], other[0] and not verdict["post"]))

        print("事故\t修复前\t修复后")
        for ident, pre, post, elsewhere in rows:
            after = "还在报同一条" if post else ("不再报这一条（同文件另一处还有同类问题）" if elsewhere else "不再报")
            print(f"{ident}\t{'点到' if pre else '没点到'}\t{after}")
        print(f"修复前点到 {sum(r[1] for r in rows)}/{len(rows)}，修复后还在报同一条 {sum(r[2] for r in rows)}/{len(rows)}。")
        if partial_total:
            print(f"注意：有 {partial_total} 次深查没查完，结论可能偏低。")
        return 0
    finally:
        if not args.work_dir:
            shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
