from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path

import lizard_languages

from code_analyze.config import Config
from code_analyze.gitio import tracked_paths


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


# 没有 .gitignore 可以参考时，这些目录按惯例不是项目自己写的代码
NOT_OURS = frozenset({"node_modules", "site-packages", "__pycache__", "venv", "vendor", "target", "dist", "build"})


def _walk_paths(root: Path) -> tuple[list[str], list[str]]:
    """没有 git 时自己走一遍目录。返回（文件，整个跳过的目录）；点开头的目录不算在后者里。"""
    found, left_out = [], []
    for base, dirs, names in os.walk(root):
        keep = []
        for d in sorted(dirs):
            if d.startswith("."):
                continue
            if d in NOT_OURS or os.path.exists(os.path.join(base, d, "pyvenv.cfg")):
                left_out.append(Path(base, d).relative_to(root).as_posix())
            else:
                keep.append(d)
        dirs[:] = keep
        for name in names:
            found.append(Path(base, name).relative_to(root).as_posix())
    return found, sorted(left_out)


def _all_paths(root: Path) -> tuple[list[str], list[str]]:
    # 空的也自己走一遍：打开的这个目录可能整个被上级仓库忽略了，git 会说一个文件都没有
    paths = tracked_paths(root)
    return (paths, []) if paths else _walk_paths(root)


def _candidates(root: Path, cfg: Config) -> list[str]:
    """能分析的源文件的相对路径：认得语言、没被排除。还没读内容。"""
    paths, _ = _all_paths(root)
    excludes = [_glob_re(p) for p in cfg.exclude]
    keep = [p for p in paths if language_of(p) and not any(rx.match(p) for rx in excludes)]
    return sorted(set(keep))


def _load(root: Path, rel: str, cfg: Config) -> SourceFile | str:
    """读一个源文件。读不成就返回原因：link / unreadable / large / binary / minified。"""
    p = root / rel
    try:
        if p.is_symlink():
            return "link"
        if not p.is_file():
            return "unreadable"
        if p.stat().st_size > cfg.max_file_bytes:
            return "large"
        data = p.read_bytes()
    except OSError:
        return "unreadable"
    if b"\0" in data[:8192]:
        return "binary"
    text = data.decode("utf-8", errors="replace")
    lines = text.split("\n")
    if any(len(line) > cfg.max_line_chars for line in lines):
        return "minified"
    count = len(lines) - 1 if text.endswith("\n") or not text else len(lines)
    return SourceFile(path=rel, abs=p, language=language_of(rel) or "", lines=count, digest=hashlib.sha256(data).hexdigest())


def read_text(sf: SourceFile) -> str:
    return sf.abs.read_bytes().decode("utf-8", errors="replace")


# 引擎认不出语言、但确实是人写的代码或脚本。体检不支持它们，要明说没扫，不能悄悄略过
CODE_LIKE_EXT = frozenset({
    ".html", ".htm", ".css", ".scss", ".sass", ".less", ".sh", ".bash", ".zsh", ".fish", ".ps1", ".bat", ".cmd",
    ".svelte", ".astro", ".ejs", ".hbs", ".jinja", ".jinja2", ".j2", ".twig", ".erb", ".tf", ".proto", ".graphql", ".gql",
})
CODE_LIKE_NAME = frozenset({"Makefile", "Dockerfile", "Jenkinsfile"})
SKIP_REASONS = ("unsupported", "excluded", "large", "minified", "binary", "link", "unreadable")
PATHS_KEPT = 50          # 每种原因最多列这么多个文件名，个数照实算
STATE_PREFIX = ".code-analyze/"


def _kind(rel: str) -> str:
    name = rel.rsplit("/", 1)[-1]
    if name in CODE_LIKE_NAME:
        return name
    return os.path.splitext(name)[1].lower() or name


def _code_like(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return name in CODE_LIKE_NAME or os.path.splitext(name)[1].lower() in CODE_LIKE_EXT


def survey(root: Path, cfg: Config) -> tuple[list[SourceFile], dict]:
    """项目里的每个文件过一遍：能分析的读出来，没扫的记下为什么。

    返回（能分析的源文件，范围说明）。范围说明里：
    seen 一共看到几个文件；scanned 扫了几个；other 几个不是代码（图片、文档、数据、配置）；
    skipped 是没扫的代码文件，按原因分组；
    dirs 是整个没看的目录：没有 git 时是依赖和产物目录，有 git 时是套在里面的别的仓库（子模块）。
    """
    root = Path(root)
    paths, dirs = _all_paths(root)
    excludes = [(p, _glob_re(p)) for p in cfg.exclude]
    files: list[SourceFile] = []
    groups: dict[str, dict] = {}
    seen = other = 0

    def skip(reason: str, kind: str, rel: str) -> None:
        g = groups.setdefault(reason, {"count": 0, "kinds": {}, "paths": []})
        g["count"] += 1
        g["kinds"][kind] = g["kinds"].get(kind, 0) + 1
        if len(g["paths"]) < PATHS_KEPT:
            g["paths"].append(rel)

    for rel in sorted(set(paths)):
        if rel.startswith(STATE_PREFIX):
            continue
        try:
            mode = os.lstat(root / rel).st_mode
        except OSError:
            continue            # git 还记着、磁盘上已经删掉的文件
        if stat.S_ISDIR(mode):
            dirs.append(rel.rstrip("/"))
            continue
        seen += 1
        lang = language_of(rel)
        if lang is None and not _code_like(rel):
            other += 1
            continue
        rule = next((p for p, rx in excludes if rx.match(rel)), None)
        if rule is not None:
            skip("excluded", rule, rel)
        elif lang is None:
            skip("unsupported", _kind(rel), rel)
        else:
            got = _load(root, rel, cfg)
            if isinstance(got, SourceFile):
                files.append(got)
            else:
                skip(got, _kind(rel), rel)

    skipped = [{"reason": r, "count": groups[r]["count"],
                "kinds": [{"kind": k, "count": n} for k, n in sorted(groups[r]["kinds"].items(), key=lambda kv: (-kv[1], kv[0]))],
                "paths": groups[r]["paths"]}
               for r in SKIP_REASONS if r in groups]
    return files, {"seen": seen, "scanned": len(files), "other": other, "skipped": skipped, "dirs": dirs[:PATHS_KEPT]}


def list_source_files(root: Path, cfg: Config) -> list[SourceFile]:
    return survey(root, cfg)[0]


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
    files = [sf for sf in (_load(root, c, cfg) for c in picked) if isinstance(sf, SourceFile)]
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


def write_json(path: Path, data: object, indent: int | None = 2) -> None:
    """先写临时文件再改名，读的人不会看到写了一半的文件。"""
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=indent, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(tmp, path)
