from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

from code_analyze.files import SourceFile, file_lines
from code_analyze.metrics import Func

LINES_PER_MINUTE = 600
SLACK = 1.25                       # 改过的那块长了一点，不值得为几行多切一刀


@dataclass(frozen=True)
class Chunk:
    file: str
    start: int
    end: int
    digest: str


def _digest(lines: list[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode("utf-8")).hexdigest()


def marks(chunks: list[Chunk], lines: list[str]) -> list[dict]:
    """记下这次切在哪里。只记指纹，不记代码。下次文件改了，靠它把没变的块认出来。"""
    return [{"size": c.end - c.start + 1, "digest": c.digest, "first": _digest([lines[c.start - 1]]), "last": _digest([lines[c.end - 1]])} for c in chunks]


def _kept(lines: list[str], before: list[dict], max_lines: int) -> list[tuple[int, int, str]]:
    """上次的块里，哪些原样还在、现在在第几行。按原来的先后找，不重叠。"""
    if not before:
        return []
    at: dict[str, list[int]] = {}
    wanted = {m["first"] for m in before} | {m["last"] for m in before}
    for n, line in enumerate(lines, 1):
        h = _digest([line])
        if h in wanted:
            at.setdefault(h, []).append(n)
    out, start = [], 1
    for m in before:
        size = m["size"]
        if not 0 < size <= max_lines * SLACK:
            continue
        ends = set(at.get(m["last"], ()))
        hit = next((n for n in at.get(m["first"], ()) if n >= start and n + size - 1 in ends and _digest(lines[n - 1:n + size - 1]) == m["digest"]), None)
        if hit is not None:
            out.append((hit, hit + size - 1, m["digest"]))
            start = hit + size
    return out


def _ranges(total: int, funcs: tuple[Func, ...], max_lines: int, kept: list[tuple[int, int, str]] = ()) -> list[tuple[int, int]]:
    # inside[n] 为真：第 n 行和第 n+1 行在同一个函数里，不能从这里切
    inside = [False] * (total + 2)
    for f in funcs:
        for n in range(max(1, f.start), min(total, f.end)):
            inside[n] = True
    out, start = [], 1
    for a, b, _ in [*kept, (total + 1, total, "")]:         # 先切没变的块之间空出来的，再放没变的那块
        gap_end = a - 1
        whole = kept and gap_end - start + 1 <= max_lines * SLACK
        while start <= gap_end:
            limit = gap_end if whole else start + max_lines - 1
            cut = gap_end if limit >= gap_end else next((n for n in range(limit, start - 1, -1) if not inside[n]), limit)
            out.append((start, cut))
            start = cut + 1
        if b >= a:
            out.append((a, b))
            start = b + 1
    return out


def make_chunks(sf: SourceFile, funcs: tuple[Func, ...], max_lines: int, before: list[dict] = ()) -> list[Chunk]:
    """before：上次切的记录（marks）。给了的话，没变的块原样保留，只切中间改过的。"""
    lines, max_lines = file_lines(sf), max(1, max_lines)
    return [Chunk(file=sf.path, start=a, end=b, digest=_digest(lines[a - 1:b]))
            for a, b in _ranges(len(lines), funcs, max_lines, _kept(lines, before, max_lines))]


def estimate(chunks: list[Chunk], cached: set[Chunk]) -> dict:
    todo = sum(c.end - c.start + 1 for c in chunks if c not in cached)
    return {
        "lines": sum(c.end - c.start + 1 for c in chunks),
        "chunks": len(chunks),
        "cached_chunks": sum(c in cached for c in chunks),
        "todo_lines": todo,
        "minutes": math.ceil(todo / LINES_PER_MINUTE),
    }
