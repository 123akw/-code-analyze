from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import signal
import sys
from pathlib import Path

from code_analyze import __version__, gitcheck
from code_analyze.backend import BackendError, stop_running
from code_analyze.backend.select import NAMES, NoBackend, detect, pick
from code_analyze.chunks import estimate, make_chunks
from code_analyze.config import ConfigError, load_config
from code_analyze.deep import DeepStore, declarations_of, run_deep
from code_analyze.files import TargetError, resolve_target, survey
from code_analyze.ignore import add_ignore, load_ignores, remove_ignore
from code_analyze.knowledge import checklist_version, load_checklist
from code_analyze.metrics import measure_file, measure_repo
from code_analyze.report import build_report, write_report
from code_analyze.skillgen import install_skill

OK, BAD_INPUT, NO_BACKEND, PARTIAL = 0, 2, 3, 4


class Fail(Exception):
    def __init__(self, code: int, message: str):
        super().__init__(message)
        self.code = code


def _say(text: str) -> None:
    print(text, flush=True)


def _rescan(root: Path, state_dir: Path, cfg) -> dict:
    files, scope = survey(root, cfg)
    metrics = measure_repo(root, files, cfg, state_dir / "cache" / "metrics.json")
    report = build_report(root, cfg, files, metrics, DeepStore(state_dir).load_state(), load_ignores(state_dir), scope, gitcheck.check(root))
    write_report(state_dir, report)
    return report


def _backend():
    return pick(os.environ.get("CODE_ANALYZE_BACKEND") or "auto", dict(os.environ))


def cmd_scan(args, root: Path, state_dir: Path, cfg) -> int:
    report = _rescan(root, state_dir, cfg)
    s, t = report["scores"], report["totals"]
    line = f"健康分 {s['health']}（{s['health_grade']}），{t['files']} 个文件、{t['lines']} 行。"
    if report["hotspots"]:
        line += "最该先看：" + "、".join(report["hotspots"][:3]) + "。"
    if not report["has_git"]:
        line += "这里没有 git 历史，所以没算「近期修改次数」。"
    _say(line)
    left = next((g for g in report["scope"]["skipped"] if g["reason"] == "unsupported"), None)
    if left:
        kinds = "、".join(f"{k['kind']} {k['count']} 个" for k in left["kinds"][:4]) + ("等" if len(left["kinds"]) > 4 else "")
        _say(f"没扫 {left['count']} 个代码文件（{kinds}），这些类型还不支持。")
    g = report["git"]
    if g:
        _say(f"分支和提交：{g['verdict']}。" + " ".join([g["say"]] + [n["say"] + n["fact"] for n in g["notes"][:1]]).strip())
    _say(f"结果写在 {state_dir / 'report.json'}")
    return OK


def cmd_deep(args, root: Path, state_dir: Path, cfg) -> int:
    targets: dict = {}
    for target in args.targets:
        try:
            for sf in resolve_target(root, target, cfg):
                targets[sf.path] = sf
        except TargetError as e:
            raise Fail(BAD_INPUT, str(e)) from None
    files = [targets[p] for p in sorted(targets)]
    items, store = load_checklist(), DeepStore(state_dir)

    try:
        backend = _backend()
    except NoBackend as e:
        if not args.estimate:
            raise Fail(NO_BACKEND, str(e)) from None
        backend = None

    if args.estimate:
        chunks = [c for sf in files for c in make_chunks(sf, measure_file(sf), cfg.chunk_max_lines)]
        cached = set()
        if backend is not None and not args.force:
            cached = store.cached_chunks(chunks, checklist_version(items), backend.id, declarations_of(cfg))
        _say(json.dumps({**estimate(chunks, cached), "backend": backend.id if backend else None}, ensure_ascii=False))
        return OK

    stop = {"asked": False}

    def on_signal(signum, frame):
        stop["asked"] = True
        stop_running()          # 不等手上这一块跑完

    def on_event(event: dict) -> None:
        if args.json_events:
            _say(json.dumps(event, ensure_ascii=False))
        elif event["event"] == "start":
            _say(f"要查 {event['chunks']} 块，其中 {event['cached']} 块上次查过。")
        elif event["event"] == "chunk":
            _say(f"[{event['done']}/{event['total']}] {event['file']}：{event['findings']} 条发现" + ("（用上次的结果）" if event["cached"] else ""))
        elif event["event"] == "error":
            _say(f"这一块没查成：{event['message']}")

    previous = {}
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            previous[sig] = signal.signal(sig, on_signal)
        except (ValueError, OSError):      # 不在主线程里时装不了，不影响深查
            pass
    try:
        results = run_deep(root, files, backend=backend, items=items, cfg=cfg, store=store, force=args.force,
                           on_event=on_event, should_stop=lambda: stop["asked"])
    except BackendError as e:
        _rescan(root, state_dir, cfg)       # 前面已经查完的文件要算进结果
        raise Fail(NO_BACKEND, str(e)) from None
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)

    _rescan(root, state_dir, cfg)
    done = all(fd.status == "checked" for fd in results)
    count = sum(len(fd.findings) for fd in results)
    if args.json_events:
        _say(json.dumps({"event": "done", "status": "checked" if done else "partial", "findings": count}, ensure_ascii=False))
    else:
        _say(f"查完了，共 {count} 条发现。" if done else f"没查完，已经查到的 {count} 条发现保留着。再跑一次会从没查的地方接着查。")
    return OK if done else PARTIAL


def cmd_ignore(args, root: Path, state_dir: Path, cfg) -> int:
    known = {f.fingerprint: f for fd in DeepStore(state_dir).load_state().values() for f in fd.findings}
    found = known.get(args.fingerprint)
    if found is None:
        raise Fail(BAD_INPUT, f"没有这条发现：{args.fingerprint}")
    try:
        add_ignore(state_dir, args.fingerprint, args.reason, found.item, found.file)
    except ValueError as e:
        raise Fail(BAD_INPUT, str(e)) from None
    _rescan(root, state_dir, cfg)
    _say("已忽略。之后不再显示，也不再扣分。")
    return OK


def cmd_unignore(args, root: Path, state_dir: Path, cfg) -> int:
    if not remove_ignore(state_dir, args.fingerprint):
        raise Fail(BAD_INPUT, f"这条发现没有被忽略：{args.fingerprint}")
    _rescan(root, state_dir, cfg)
    _say("已恢复。")
    return OK


def cmd_doctor(args, root: Path, state_dir: Path, cfg) -> int:
    env = dict(os.environ)
    backends = detect(env)
    try:
        selected = _backend().id
    except NoBackend:
        selected = None
    info = {"engine": __version__, "python": platform.python_version(), "git": shutil.which("git") is not None,
            "backends": [{"id": b.id, "found": b.found, "version": b.version} for b in backends], "selected": selected}
    if args.json:
        _say(json.dumps(info, ensure_ascii=False))
        return OK
    _say(f"引擎 {info['engine']}，Python {info['python']}，git：{'有' if info['git'] else '没找到（体检照常，只是没有修改次数）'}")
    for b in backends:
        state = (f"可用 {b.version}".strip() if b.found else ("还没配置" if b.id == "api" else "没找到"))
        _say(f"{NAMES[b.id]}：{state}")
    _say(f"深查会用：{selected}" if selected else "深查用不了：没有可用的 AI。")
    return OK


def cmd_install_skill(args, root: Path, state_dir: Path, cfg) -> int:
    dest = (root if args.project else Path.home()) / ".claude" / "skills"
    try:
        target = install_skill(dest, load_checklist(), force=args.force)
    except FileExistsError as e:
        raise Fail(BAD_INPUT, str(e)) from None
    _say(f"已生成设计阶段技能 design-gap-check：{target}")
    _say("之后用 Claude Code 写新功能的方案时，它会按这份清单列出防护和告警。清单更新后重新运行这条命令即可。")
    return OK


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default=".", help="要检查的项目目录，缺省是当前目录")
    common.add_argument("--state-dir", help="结果和缓存放哪，缺省是 <root>/.code-analyze")
    ap = argparse.ArgumentParser(prog="code-analyze", description="代码体检：健康分、热点，以及实现、防护、告警三层缺口")
    sub = ap.add_subparsers(dest="command", required=True)
    sub.add_parser("scan", parents=[common], help="整仓体检（不调大模型）").set_defaults(run=cmd_scan)
    deep = sub.add_parser("deep", parents=[common], help="深查选中的文件或目录（调 AI，只读）")
    deep.add_argument("targets", nargs="+", metavar="TARGET")
    deep.add_argument("--force", action="store_true", help="不用上次的结果，全部重查")
    deep.add_argument("--estimate", action="store_true", help="只估算要读多少行、多久，不调 AI")
    deep.add_argument("--json-events", action="store_true", help="进度按一行一个 JSON 输出")
    deep.set_defaults(run=cmd_deep)
    ign = sub.add_parser("ignore", parents=[common], help="把一条发现标成忽略")
    ign.add_argument("fingerprint")
    ign.add_argument("--reason", required=True)
    ign.set_defaults(run=cmd_ignore)
    unign = sub.add_parser("unignore", parents=[common], help="撤销忽略")
    unign.add_argument("fingerprint")
    unign.set_defaults(run=cmd_unignore)
    doc = sub.add_parser("doctor", parents=[common], help="自检：引擎、Python、git、可用的 AI")
    doc.add_argument("--json", action="store_true")
    doc.set_defaults(run=cmd_doctor)
    skill = sub.add_parser("install-skill", parents=[common], help="把缺口清单生成一份 Claude Code 技能，写方案时用")
    skill.add_argument("--project", action="store_true", help="装进这个项目（<root>/.claude/skills），缺省装给自己（~/.claude/skills）")
    skill.add_argument("--force", action="store_true", help="目标文件不是本工具生成的也覆盖")
    skill.set_defaults(run=cmd_install_skill)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    root = Path(args.root)
    state_dir = Path(args.state_dir) if args.state_dir else root / ".code-analyze"
    try:
        if not root.is_dir():
            raise Fail(BAD_INPUT, f"没找到目录 {root}")
        try:
            cfg = load_config(state_dir)
        except ConfigError as e:
            raise Fail(BAD_INPUT, str(e)) from None
        return args.run(args, root, state_dir, cfg)
    except Fail as e:
        print(str(e), file=sys.stderr, flush=True)
        return e.code
    except OSError as e:
        print(f"读写文件出错：{e.strerror or e}" + (f"（{e.filename}）" if e.filename else ""), file=sys.stderr, flush=True)
        return BAD_INPUT


if __name__ == "__main__":
    sys.exit(main())
