"""分支和提交体检：量出乱在哪，配一句点评。只读本机已有的 git 记录，不联网；只说分支和提交，不提是谁。"""
from __future__ import annotations

import json
import re
import time
import zlib
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from code_analyze.gitio import git_output

DAY = 86400
LOG_SIZE = 500           # 只看最近这么多次提交
SHOWN = 4                # 一次最多点评几条
NAMES = 30               # 每条最多列出几个分支
BEHIND_LOOK = 30         # 最多给几个分支数落后多少，一个一次 git 调用
TOTAL_S = 10             # 整个加起来最多等多久

_ROASTS = Path(__file__).with_name("knowledge") / "git_roasts.json"
# 长期留着的分支：并进主线了也不能删
_LONG_LIVED = re.compile(r"(main|master|trunk|dev|develop|development|staging|stage|test|testing|prod|production|pre|gh-pages)$|(release|hotfix|support)s?/", re.I)
_VAGUE = re.compile(r"(fix(es|ed)?|bug|fix bugs?|bugfix|update[sd]?|wip|te?mp|test|change[sd]?|modify|save|commit|修改|更新|优化|修复|修复bug|修bug|提交|调整|改|再改|临时|保存|\d+|\.+)[\s.。!！~]*$", re.I)
_VERDICTS = ((0, "清爽"), (2, "有点乱"), (4, "挺乱"))


@dataclass(frozen=True)
class Branch:
    name: str
    touched: int                  # 最后一次提交的时间
    refs: tuple[str, ...]         # 本地和远程同名的算一个
    merged: bool                  # 每一份都已经在主线里了
    kept: bool                    # 正在用的、长期留着的、刚从主线开出来的：不劝人删


def is_robot_name(name: str) -> bool:
    """工具自动起的名：带一串有字母又有数字的编号。纯数字多半是日期或单号，不算。"""
    tail = re.split(r"[-_/]", name)[-1]
    mixed = bool(re.search(r"\d", tail) and re.search(r"[A-Za-z]", tail))
    if mixed and re.fullmatch(r"[0-9a-f]{6,}", tail):
        return True
    return mixed and bool(re.match(r"(claude|codex|copilot|cursor)/", name)) and bool(re.fullmatch(r"\w{5}", tail)) and bool(re.search(r"[A-Z]", tail))


class _Git:
    def __init__(self, root: Path):
        self.root, self.deadline = root, time.monotonic() + TOTAL_S

    def __call__(self, *args: str) -> str:
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("量分支花的时间太长")
        out = git_output(self.root, *args, timeout=left)
        if out is None and time.monotonic() >= self.deadline:       # 超时不能当成「没有分支」
            raise TimeoutError("量分支花的时间太长")
        return "" if out is None else out.decode("utf-8", errors="replace")


def _short(ref: str) -> str:
    return ref.split("/", 3)[3] if ref.startswith("refs/remotes/") else ref.split("/", 2)[2]


def _main_ref(git: _Git, refs: list[str]) -> str | None:
    head = git("symbolic-ref", "-q", "refs/remotes/origin/HEAD").strip()
    if head in refs:
        return head
    return next((r for name in ("main", "master") for r in (f"refs/remotes/origin/{name}", f"refs/heads/{name}") if r in refs), None)


def _branches(git: _Git) -> tuple[str | None, list[Branch]]:
    fields = "%(refname)%1f%(committerdate:unix)%1f%(objectname)%1f%(HEAD)%1f%(worktreepath)"
    rows = [line.split("\x1f") for line in git("for-each-ref", f"--format={fields}", "refs/heads", "refs/remotes").splitlines()]
    rows = [r for r in rows if len(r) == 5 and r[0].count("/") >= (3 if r[0].startswith("refs/remotes/") else 2) and not r[0].endswith("/HEAD")]
    main = _main_ref(git, [r[0] for r in rows])
    merged = set(git("for-each-ref", f"--merged={main}", "--format=%(refname)", "refs/heads", "refs/remotes").splitlines()) if main else set()
    tip = next((r[2] for r in rows if r[0] == main), None)
    groups: dict[str, list[list[str]]] = {}
    for r in rows:
        groups.setdefault(_short(r[0]), []).append(r)
    if main:
        groups.pop(_short(main), None)
    return main, [Branch(name=name, touched=max(int(r[1] or 0) for r in rs), refs=tuple(r[0] for r in rs), merged=all(r[0] in merged for r in rs),
                         kept=bool(_LONG_LIVED.match(name)) or any(r[3] == "*" or r[4] or r[2] == tip for r in rs))
                  for name, rs in sorted(groups.items())]


def _note(id: str, fact: str, branches: list[Branch] = (), count: int = 0) -> dict:
    return {"id": id, "fact": fact, "count": count or len(branches), "names": [b.name for b in branches[:NAMES]]}


def _branch_notes(git: _Git, main: str | None, branches: list[Branch], now: int, shallow: bool) -> list[dict]:
    notes = []
    if len(branches) >= 30:
        notes.append(_note("many", f"{len(branches)} 个分支。", count=len(branches)))
    if main and not shallow:            # 浅克隆历史不全，说不准并没并、落后多少
        merged = [b for b in branches if b.merged and not b.kept]
        if len(merged) >= 5:
            notes.append(_note("merged", f"至少 {len(merged)} 个分支已经并进主线，还留着。", merged))
        open_ones = sorted((b for b in branches if not b.merged and not _LONG_LIVED.match(b.name)), key=lambda b: b.touched)
        cold = [b for b in open_ones if now - b.touched > 90 * DAY and not b.kept]
        if len(cold) >= 3:
            notes.append(_note("cold", f"{len(cold)} 个分支超过 90 天没动，也没并进主线。", cold))
        active = [b for b in reversed(open_ones) if now - b.touched <= 30 * DAY]
        if len(active) >= 15:
            notes.append(_note("parallel", f"{len(active)} 个分支 30 天内动过，还没并进主线。", active))
        behind = [(int(git("rev-list", "--count", f"{b.refs[0]}..{main}").strip() or 0), b.name) for b in active[:BEHIND_LOOK]]
        far = max(behind, default=(0, ""))
        if far[0] >= 200:
            notes.append(_note("behind", f"{far[1]} 落后主线 {far[0]} 次提交。", count=far[0]))
    robots = [b for b in branches if is_robot_name(b.name)]
    if len(robots) >= 10:
        notes.append(_note("robot", f"{len(robots)} 个分支是工具自动起的名，带着一串编号。", robots))
    return notes


def _commit_notes(log: list[list[str]], main: str | None) -> list[dict]:
    notes, total = [], len(log)
    if main:
        back = re.compile(rf"Merge (remote-tracking )?branch '([^']*/)?{re.escape(_short(main))}'")
        knots = sum(bool(back.match(subject)) for _, subject in log)
        if knots >= 10 and knots * 10 >= total:
            notes.append(_note("knot", f"近 {total} 次提交里，有 {knots} 次是把主线合进分支。", count=knots))
    plain = [subject.strip() for parents, subject in log if " " not in parents]
    vague = sum(bool(_VAGUE.match(s)) for s in plain)
    if vague >= 5 and vague * 10 >= total:
        notes.append(_note("vague", f"近 {total} 次提交里，有 {vague} 次只写了「修改」「fix」这类词。", count=vague))
    same = Counter(s for s in plain if s and not _VAGUE.match(s)).most_common(1)
    if same and same[0][1] >= 5:
        text, times = same[0]
        notes.append(_note("repeat", f"「{text if len(text) <= 40 else text[:40] + '…'}」出现了 {times} 次。", count=times))
    return notes


def _measure(root: Path, today: date, now: int) -> dict:
    git = _Git(root)
    roasts = json.loads(_ROASTS.read_text(encoding="utf-8"))
    # 同一个仓库同一种情况，一天里固定一句；第二天换下一句
    say = lambda id: roasts[id]["say"][(zlib.crc32(f"{root}:{id}".encode("utf-8", "surrogateescape")) + today.toordinal()) % len(roasts[id]["say"])]
    main, branches = _branches(git)
    shallow = git("rev-parse", "--is-shallow-repository").strip() == "true"
    log = [] if shallow else [line.split("\x1f", 1) for line in git("log", "-n", str(LOG_SIZE), "--format=%P%x1f%s", main or "HEAD", "--").splitlines() if "\x1f" in line]
    out = {"verdict": "", "say": "", "main": _short(main) if main else None, "branches": len(branches), "commits": len(log), "shallow": shallow, "notes": []}
    if not shallow and len(branches) < 5 and len(log) < 20:
        return {**out, "verdict": "先不点评"}
    notes = _branch_notes(git, main, branches, now, shallow) + _commit_notes(log, main)
    verdict = next((word for most, word in _VERDICTS if len(notes) <= most), "拧成麻花")
    if not notes and shallow:
        return {**out, "verdict": "历史不全"}
    return {**out, "verdict": verdict, "say": "" if notes else say("clean"),
            "notes": [{**n, "say": say(n["id"]), "tip": roasts[n["id"]]["tip"]} for n in notes[:SHOWN]]}


def check(root: Path, today: date | None = None, now: int | None = None) -> dict | None:
    """不是 git 仓库时是 None。量不出来不算体检失败，只在这一栏说一声。"""
    root = Path(root)
    if git_output(root, "rev-parse", "--git-dir") is None:
        return None
    try:
        return _measure(root, today or date.today(), int(time.time()) if now is None else now)
    except Exception:
        return {"verdict": "没量出来", "say": "", "main": None, "branches": 0, "commits": 0, "shallow": False, "notes": []}
