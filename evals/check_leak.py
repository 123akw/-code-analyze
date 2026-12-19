"""查本仓库里有没有出现不该出现的词（样本项目名、客户名、文件名等）。

词表放在本仓库之外。只报位置，不把词本身打印出来。
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

SKIP_DIRS = {"node_modules", "dist", "build", "__pycache__"}
MAX_BYTES = 2_000_000


def _pattern(word: str) -> re.Pattern:
    """英文数字的词要单独成词才算（不命中哈希值或别的单词中间的一段）；中文词照字面找。"""
    if re.fullmatch(r"[a-z0-9]+", word):
        return re.compile(r"(?<![a-z0-9])" + re.escape(word) + r"(?![a-z0-9])")
    return re.compile(re.escape(word))


def _files(root: Path) -> list[Path]:
    """要查的文件：是 git 仓库就只查会进仓库的（已跟踪的，加上没被忽略的新文件），否则整个目录。"""
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                           capture_output=True, timeout=60)
        if r.returncode == 0:
            return [root / name for name in sorted(r.stdout.decode("utf-8", errors="replace").split("\0")) if name]
    except (OSError, subprocess.TimeoutExpired):
        pass
    out = []
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS)
        out += [Path(base, name) for name in sorted(names)]
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="泄漏检查")
    ap.add_argument("--terms", required=True, help="词表文件，一行一个词，# 开头的是注释")
    ap.add_argument("--root", default=str(Path(__file__).resolve().parents[1]))
    args = ap.parse_args(argv)

    terms = []
    for n, line in enumerate(Path(args.terms).read_text(encoding="utf-8").splitlines(), 1):
        word = line.strip().lower()
        if word and not word.startswith("#"):
            terms.append((n, word))

    root, hits = Path(args.root), []
    terms_file = Path(args.terms).resolve()
    patterns = [(n, _pattern(word)) for n, word in terms]
    for p in _files(root):
        try:
            if p.resolve() == terms_file:      # 词表自己不算
                continue
            if p.is_symlink() or p.stat().st_size > MAX_BYTES:
                continue
            data = p.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue
        for lineno, line in enumerate(data.decode("utf-8", errors="replace").lower().splitlines(), 1):
            for term_line, pattern in patterns:
                if pattern.search(line):
                    hits.append(f"{p.relative_to(root).as_posix()}:{lineno}（词表第 {term_line} 行）")
    for h in hits:
        print(h)
    print(f"共 {len(hits)} 处。" if hits else f"没有发现，查了 {len(terms)} 个词。")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
