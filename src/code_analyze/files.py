from __future__ import annotations

import hashlib
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

import lizard_languages

from code_analyze.config import Config


class TargetError(Exception):
    pass


@dataclass(frozen=True)
class SourceFile:
    path: str
    abs: Path
    language: str
    lines: int
    digest: str


def language_of(name: str) -> str | None:
    reader = lizard_languages.get_reader_for(name)
    if reader is None:
        return None
    names = getattr(reader, "language_names", None)
    return names[0] if names else reader.__name__.replace("Reader", "").lower()


def _glob_re(pattern: str) -> re.Pattern:
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def _git_paths(root: Path) -> list[str] | None:
    try:
        r = subprocess.run(["git", "-C", str(root), "ls-files", "-co", "--exclude-standard", "-z"], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return [p for p in r.stdout.decode("utf-8", errors="surrogateescape").split("\0") if p]


# 没有 .gitignore 可以参考时，这些目录按惯例不是项目自己写的代码
NOT_OURS = frozenset({"node_modules", "site-packages", "__pycache__", "venv", "vendor", "target", "dist", "build"})


def _walk_paths(root: Path) -> list[str]:
    found = []
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in NOT_OURS
                         and not os.path.exists(os.path.join(base, d, "pyvenv.cfg")))
        for name in names:
            found.append(Path(base, name).relative_to(root).as_posix())
    return found


def _candidates(root: Path, cfg: Config) -> list[str]:
    """能分析的源文件的相对路径：认得语言、没被排除。还没读内容。"""
    paths = _git_paths(root)
    if paths is None:
        paths = _walk_paths(root)
    excludes = [_glob_re(p) for p in cfg.exclude]
    keep = [p for p in paths if language_of(p) and not any(rx.match(p) for rx in excludes)]
    return sorted(set(keep))


def _load(root: Path, rel: str, cfg: Config) -> SourceFile | None:
    p = root / rel
    try:
        if p.is_symlink() or not p.is_file() or p.stat().st_size > cfg.max_file_bytes:
            return None
        data = p.read_bytes()
    except OSError:
        return None
    if b"\0" in data[:8192]:
        return None
    text = data.decode("utf-8", errors="replace")
    lines = text.split("\n")
    if any(len(line) > cfg.max_line_chars for line in lines):
        return None
    count = len(lines) - 1 if text.endswith("\n") or not text else len(lines)
    return SourceFile(path=rel, abs=p, language=language_of(rel) or "", lines=count, digest=hashlib.sha256(data).hexdigest())


def read_text(sf: SourceFile) -> str:
    return sf.abs.read_bytes().decode("utf-8", errors="replace")


def list_source_files(root: Path, cfg: Config) -> list[SourceFile]:
    root = Path(root)
    loaded = (_load(root, rel, cfg) for rel in _candidates(root, cfg))
    return [sf for sf in loaded if sf is not None]


def resolve_target(root: Path, target: str, cfg: Config) -> list[SourceFile]:
    root = Path(root)
    real_root = root.resolve()
    raw = Path(target)
    p = raw if raw.is_absolute() else root / raw
    if p.is_symlink():
        raise TargetError(f"{target} 是符号链接，不查它指向的东西")
    try:
        rel = p.resolve().relative_to(real_root).as_posix()
    except ValueError:
        raise TargetError(f"{target} 不在这个项目里") from None
    if not p.exists():
        raise TargetError(f"没找到 {target}")
    if p.is_dir():
        prefix = "" if rel == "." else rel + "/"
        picked = [c for c in _candidates(root, cfg) if c.startswith(prefix)]
    else:
        picked = [c for c in _candidates(root, cfg) if c == rel]
    files = [sf for sf in (_load(root, c, cfg) for c in picked) if sf is not None]
    if not files:
        raise TargetError(f"{target} 里没有能分析的源文件")
    return files


def split_lines(text: str) -> list[str]:
    """按行拆开，行数和 SourceFile.lines 的算法一致。"""
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def file_lines(sf: SourceFile) -> list[str]:
    return split_lines(read_text(sf))
