from __future__ import annotations

import hashlib
import math
from dataclasses import dataclass

from code_analyze.files import SourceFile, file_lines
from code_analyze.metrics import Func

LINES_PER_MINUTE = 600


@dataclass(frozen=True)
class Chunk:
    file: str
    start: int
    end: int
    digest: str


def _ranges(total: int, funcs: tuple[Func, ...], max_lines: int) -> list[tuple[int, int]]:
    # inside[n] 为真：第 n 行和第 n+1 行在同一个函数里，不能从这里切
    inside = [False] * (total + 2)
    for f in funcs:
        for n in range(max(1, f.start), min(total, f.end)):
            inside[n] = True
    out, start = [], 1
    while start <= total:
        limit = start + max_lines - 1
        if limit >= total:
            out.append((start, total))
            break
        cut = next((n for n in range(limit, start - 1, -1) if not inside[n]), limit)
        out.append((start, cut))
        start = cut + 1
    return out


def make_chunks(sf: SourceFile, funcs: tuple[Func, ...], max_lines: int) -> list[Chunk]:
    lines = file_lines(sf)
    return [Chunk(file=sf.path, start=a, end=b, digest=hashlib.sha256("\n".join(lines[a - 1:b]).encode("utf-8")).hexdigest())
            for a, b in _ranges(len(lines), funcs, max(1, max_lines))]


def estimate(chunks: list[Chunk], cached: set[str]) -> dict:
    todo = sum(c.end - c.start + 1 for c in chunks if c.digest not in cached)
    return {
        "lines": sum(c.end - c.start + 1 for c in chunks),
        "chunks": len(chunks),
        "cached_chunks": sum(c.digest in cached for c in chunks),
        "minutes": math.ceil(todo / LINES_PER_MINUTE),
    }
