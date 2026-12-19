from __future__ import annotations

import hashlib
import json
import subprocess
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import lizard

from code_analyze.config import Config
from code_analyze.files import SourceFile, read_text

_CACHE_VERSION = 1


@dataclass(frozen=True)
class Func:
    name: str
    start: int
    end: int
    ccn: int
    nloc: int
    nesting: int


@dataclass(frozen=True)
class FileMetrics:
    path: str
    lines: int
    funcs: tuple[Func, ...]
    max_ccn: int
    max_func_lines: int
    max_nesting: int
    dup_ratio: float
    churn: int | None


def measure_file(sf: SourceFile) -> tuple[Func, ...]:
    try:
        analyzer = lizard.FileAnalyzer(lizard.get_extensions(["ns"]))
        info = analyzer.analyze_source_code(sf.path, read_text(sf))
    except Exception:  # 源码写坏了、lizard 不认，都不该让体检崩掉
        return ()
    return tuple(
        Func(name=f.name, start=f.start_line, end=f.end_line, ccn=f.cyclomatic_complexity, nloc=f.nloc,
             nesting=int(getattr(f, "max_nested_structures", 0)))
        for f in info.function_list
    )


def _effective_lines(text: str) -> list[str]:
    out = []
    for line in text.split("\n"):
        norm = " ".join(line.split())
        if len(norm.replace(" ", "")) >= 3:
            out.append(norm)
    return out


def duplicate_ratios(files: list[SourceFile], window: int = 6) -> dict[str, float]:
    per_file: dict[str, list[bytes]] = {}
    sizes: dict[str, int] = {}
    seen: Counter = Counter()
    for sf in files:
        lines = _effective_lines(read_text(sf))
        sizes[sf.path] = len(lines)
        hashes = [hashlib.blake2b("\n".join(lines[i:i + window]).encode("utf-8"), digest_size=8).digest()
                  for i in range(len(lines) - window + 1)]
        per_file[sf.path] = hashes
        seen.update(hashes)
    ratios: dict[str, float] = {}
    for path, hashes in per_file.items():
        dup: set[int] = set()
        for i, h in enumerate(hashes):
            if seen[h] >= 2:
                dup.update(range(i, i + window))
        ratios[path] = len(dup) / sizes[path] if sizes[path] else 0.0
    return ratios


def is_shallow(root: Path) -> bool:
    """浅克隆：提交历史不全，数出来的修改次数不可信。"""
    try:
        r = subprocess.run(["git", "-C", str(root), "rev-parse", "--is-shallow-repository"], capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and r.stdout.strip() == b"true"


def _head_time(root: Path) -> int | None:
    """最后一次提交的时间（秒）。"""
    try:
        r = subprocess.run(["git", "-C", str(root), "log", "-1", "--format=%ct"], capture_output=True, timeout=30)
        return int(r.stdout.strip()) if r.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def churn_counts(root: Path, days: int) -> dict[str, int] | None:
    """每个文件在最后一次提交之前 days 天里改了几次。从最后一次提交往前数，不从今天数：同一份代码哪天数都是一个结果。"""
    if is_shallow(root):
        return None
    head = _head_time(root)
    if head is None:
        return None
    since = datetime.fromtimestamp(head - days * 86400, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cmd = ["git", "-C", str(root), "-c", "core.quotepath=false", "log", "--relative", f"--since={since}", "--name-only", "--format="]
    try:
        r = subprocess.run(cmd, capture_output=True, timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    return dict(Counter(line for line in r.stdout.decode("utf-8", errors="replace").split("\n") if line))


def _read_cache(cache_file: Path | None) -> dict[str, list]:
    if cache_file is None or not cache_file.is_file():
        return {}
    try:
        raw = json.loads(cache_file.read_text(encoding="utf-8"))
        return raw["funcs"] if raw.get("version") == _CACHE_VERSION and isinstance(raw["funcs"], dict) else {}
    except (ValueError, KeyError, AttributeError, OSError):
        return {}


def measure_repo(root: Path, files: list[SourceFile], cfg: Config, cache_file: Path | None = None) -> list[FileMetrics]:
    cached = _read_cache(cache_file)
    fresh: dict[str, list] = {}
    funcs_of: dict[str, tuple[Func, ...]] = {}
    for sf in files:
        key = f"{sf.language}:{sf.digest}"
        hit = cached.get(key)
        try:
            funcs = tuple(Func(*row) for row in hit) if hit is not None else None
        except TypeError:
            funcs = None
        if funcs is None:
            funcs = measure_file(sf)
        funcs_of[sf.path] = funcs
        fresh[key] = [[f.name, f.start, f.end, f.ccn, f.nloc, f.nesting] for f in funcs]
    if cache_file is not None:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        cache_file.write_text(json.dumps({"version": _CACHE_VERSION, "funcs": fresh}, ensure_ascii=False), encoding="utf-8")
    dups = duplicate_ratios(files)
    churn = churn_counts(root, cfg.churn_days)
    out = []
    for sf in files:
        funcs = funcs_of[sf.path]
        out.append(FileMetrics(
            path=sf.path, lines=sf.lines, funcs=funcs,
            max_ccn=max((f.ccn for f in funcs), default=0),
            max_func_lines=max((f.end - f.start + 1 for f in funcs), default=0),
            max_nesting=max((f.nesting for f in funcs), default=0),
            dup_ratio=dups[sf.path],
            churn=None if churn is None else churn.get(sf.path, 0),
        ))
    return out
