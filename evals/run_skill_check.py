"""设计阶段技能的检查：三个固定需求各跑一次，看产出的表里有没有该有的行。

不带 --yes 只打印要调多少次。技能装在临时项目里，不动使用者自己的 Claude Code 配置。
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from code_analyze.knowledge import load_checklist
from code_analyze.skillgen import install_skill

TABLE_HEAD = "| 环节 |"
CASES = [
    ("batch", "我要做一个新功能：每天把当天的订单批量写到外部的财务系统里。先给我写一份实现方案。"),
    ("cron", "我要做一个新功能：一个每小时从银行拉一次对账单的定时任务。先给我写一份实现方案。"),
    ("ui", "把订单页上的按钮文字从「提交」改成「保存」。先给我写一份实现方案。"),
]
NEEDS = {
    "batch": [("幂等", "防重复", "重复"), ("熔断", "连续失败"), ("通知", "告警", "推给")],
    "cron": [("超时",), ("卡住", "看门狗", "心跳", "没进展", "没有进展")],
}


def check_output(kind: str, text: str) -> bool:
    if kind == "ui":
        return "不涉及防护和告警" in text and TABLE_HEAD not in text
    return TABLE_HEAD in text and all(any(word in text for word in group) for group in NEEDS[kind])


def _ask(prompt: str, cwd: Path, timeout_s: int) -> str:
    argv = ["claude", "-p", "--output-format", "text", "--tools", "Read", "Grep", "Glob", "Skill",
            "--strict-mcp-config", "--no-session-persistence",
            # 只认临时项目里的设置和技能：使用者自己装的插件、技能不参与，不然测的不是这一个技能
            "--setting-sources", "project"]
    r = subprocess.run(argv, input=prompt.encode("utf-8"), cwd=str(cwd), capture_output=True, timeout=timeout_s)
    return r.stdout.decode("utf-8", errors="replace")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="设计阶段技能检查")
    ap.add_argument("--yes", action="store_true", help="真的去调大模型")
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--keep", help="把三次的回答存到这个目录，方便人看")
    ap.add_argument("--only", action="append", choices=[kind for kind, _ in CASES], help="只跑这一个需求，可以写多次")
    args = ap.parse_args(argv)
    cases = [c for c in CASES if not args.only or c[0] in args.only]
    if not args.yes:
        print(f"{len(cases)} 个固定需求，各调一次 Claude Code，共 {len(cases)} 次。")
        print("这次没有调大模型。确认后加 --yes 再跑。")
        return 0
    work = Path(tempfile.mkdtemp(prefix="code-analyze-skill-"))
    try:
        install_skill(work / ".claude" / "skills", load_checklist())
        ok = True
        for kind, prompt in cases:
            text = _ask(prompt, work, args.timeout)
            passed = check_output(kind, text)
            if args.keep:
                Path(args.keep).mkdir(parents=True, exist_ok=True)
                (Path(args.keep) / f"{kind}.md").write_text(text, encoding="utf-8")
            ok = ok and passed
            print(f"{kind}\t{'符合' if passed else '不符合'}", flush=True)
        print("通过。" if ok else "没过。")
        return 0 if ok else 1
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
