"""样例集评测：坏例应该报出对应的清单编号，好例不该报。

不带 --yes 只打印要调多少次，不调大模型。交给模型时文件统一改名成 service.<后缀>，
放在一个空目录里，模型看不到「bad / good」和清单编号。
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path

from code_analyze.backend.select import pick
from code_analyze.config import Config
from code_analyze.deep import DeepStore, run_deep
from code_analyze.files import resolve_target
from code_analyze.knowledge import load_checklist

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
MIN_DETECT, MAX_FALSE = 0.85, 0.15


def sample_pairs(root: Path) -> list[tuple[str, str, Path, Path]]:
    pairs = []
    for d in sorted(p for p in Path(root).iterdir() if p.is_dir()):
        for lang in ("py", "ts"):
            bad, good = d / f"bad.{lang}", d / f"good.{lang}"
            if bad.is_file() and good.is_file():
                pairs.append((d.name, lang, bad, good))
    return pairs


def sample_passes(runs: list[bool]) -> bool:
    """多数说了算：跑三次要两次，只跑一次就看这一次。"""
    return sum(runs) * 2 > len(runs)


def rates(results: dict) -> tuple[float, float]:
    """results：{"bad": [每个坏例是否符合], "good": [每个好例是否符合]}。返回（坏例检出率，好例误报率）。"""
    bad, good = results["bad"], results["good"]
    return (sum(bad) / len(bad) if bad else 0.0, 1 - sum(good) / len(good) if good else 0.0)


def make_backend():
    return pick(os.environ.get("CODE_ANALYZE_BACKEND", "claude-code"), dict(os.environ))


def _reported(sample: Path, lang: str, item: str, work: Path, backend, items, cfg) -> bool:
    proj = Path(tempfile.mkdtemp(prefix="case-", dir=work))
    name = f"service.{lang}"
    shutil.copyfile(sample, proj / name)
    fds = run_deep(proj, resolve_target(proj, name, cfg), backend=backend, items=items, cfg=cfg,
                   store=DeepStore(Path(tempfile.mkdtemp(prefix="state-", dir=work))), force=True)
    return any(f.item == item for fd in fds for f in fd.findings)


def _decide(check, runs: int) -> bool:
    """最多跑 runs 次，两次结果一样就定。"""
    seen: list[bool] = []
    while len(seen) < runs and sum(seen) < 2 and seen.count(False) < 2:
        seen.append(check())
    return sample_passes(seen)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="样例集评测")
    ap.add_argument("--only", action="append", default=[], help="只跑这个清单编号，可以给多次")
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--yes", action="store_true", help="真的去调大模型")
    ap.add_argument("--bad-only", action="store_true", help="只跑坏例（另两种后端的跑通检查用）")
    ap.add_argument("--work-dir", help="临时项目放哪，缺省是系统临时目录，跑完删掉")
    args = ap.parse_args(argv)

    pairs = [p for p in sample_pairs(SAMPLES) if not args.only or p[0] in args.only]
    if not pairs:
        print("没有要跑的样例")
        return 2
    per_pair = 1 if args.bad_only else 2
    if not args.yes:
        print(f"{len(pairs)} 对样例，每个文件最多跑 {args.runs} 次，最多 {len(pairs) * per_pair * args.runs} 次小调用（每次几十行代码）。")
        print("这次没有调大模型。确认后加 --yes 再跑。")
        return 0

    backend, items, cfg = make_backend(), load_checklist(), Config()
    work = Path(args.work_dir) if args.work_dir else Path(tempfile.mkdtemp(prefix="code-analyze-samples-"))
    work.mkdir(parents=True, exist_ok=True)
    results: dict = {"bad": [], "good": []}
    try:
        print("编号\t语言\t坏例\t好例")
        for item, lang, bad, good in pairs:
            caught = _decide(lambda: _reported(bad, lang, item, work, backend, items, cfg), args.runs)
            results["bad"].append(caught)
            clean = None
            if not args.bad_only:
                clean = _decide(lambda: not _reported(good, lang, item, work, backend, items, cfg), args.runs)
                results["good"].append(clean)
            print(f"{item}\t{lang}\t{'报出' if caught else '漏报'}\t{'—' if clean is None else ('没报' if clean else '误报')}", flush=True)
    finally:
        if not args.work_dir:
            shutil.rmtree(work, ignore_errors=True)

    detect, false_alarm = rates(results)
    print(f"用的后端：{backend.id}")
    print(f"坏例检出率 {detect:.0%}（通过线不低于 {MIN_DETECT:.0%}），好例误报率 {false_alarm:.0%}（通过线不超过 {MAX_FALSE:.0%}）。")
    if args.bad_only:
        return 0
    ok = detect >= MIN_DETECT and false_alarm <= MAX_FALSE
    print("通过。" if ok else "没过通过线。")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
