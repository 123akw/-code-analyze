from __future__ import annotations

import hashlib
from dataclasses import dataclass

from code_analyze.chunks import Chunk
from code_analyze.knowledge import Item
from code_analyze.metrics import Func

SEVERITIES = ("high", "medium", "low")
FIRST_SEEN = ("system", "internal", "customer")
NEAR = 5
_TEXT_FIELDS = ("item", "severity", "file", "quote", "title", "how", "first_seen_by", "fix")

FINDINGS_SCHEMA: dict = {
    "type": "object", "additionalProperties": False, "required": ["findings"],
    "properties": {"findings": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["item", "severity", "file", "line", "quote", "title", "how", "first_seen_by", "fix"],
        "properties": {
            "item": {"type": "string", "description": "清单编号，如 G3"},
            "severity": {"type": "string", "enum": list(SEVERITIES)},
            "file": {"type": "string", "description": "相对项目根的路径"},
            "line": {"type": "integer", "description": "问题所在的行号"},
            "quote": {"type": "string", "description": "那一行代码，原样照抄"},
            "title": {"type": "string", "description": "一句话说清问题"},
            "how": {"type": "string", "description": "会怎么出事"},
            "first_seen_by": {"type": "string", "enum": list(FIRST_SEEN)},
            "fix": {"type": "string", "description": "建议怎么改"},
        }}}},
}


@dataclass
class Finding:
    fingerprint: str
    item: str
    layer: str
    severity: str
    file: str
    line: int
    function: str
    quote: str
    title: str
    how: str
    first_seen_by: str
    fix: str
    case: str
    status: str = "active"     # active | stale | recheck


def _norm(s: str) -> str:
    return " ".join(s.split())


def needle_of(quote: str) -> str:
    """引用的第一行非空文字，空白归一；太短（认不出位置）时返回空串。"""
    for line in quote.split("\n"):
        norm = _norm(line)
        if norm:
            return norm if len(norm.replace(" ", "")) >= 3 else ""
    return ""


def locate_quote(lines: list[str], quote: str, near: int, lo: int, hi: int) -> int | None:
    needle = needle_of(quote)
    if not needle:
        return None
    lo, hi = max(1, lo), min(len(lines), hi)
    close = [n for n in range(max(1, near - NEAR), min(len(lines), near + NEAR) + 1) if needle in _norm(lines[n - 1])]
    if close:
        return min(close, key=lambda n: (abs(n - near), n))
    hits = [n for n in range(lo, hi + 1) if needle in _norm(lines[n - 1])]
    return hits[0] if len(hits) == 1 else None


def fingerprint(item: str, file: str, function: str) -> str:
    return hashlib.sha1(f"{item}|{file}|{function}".encode("utf-8")).hexdigest()[:12]


def _holding(funcs: tuple[Func, ...], line: int) -> Func | None:
    holding = [f for f in funcs if f.start <= line <= f.end]
    return min(holding, key=lambda f: (f.end - f.start, f.start)) if holding else None


def function_at(funcs: tuple[Func, ...], line: int) -> str:
    f = _holding(funcs, line)
    return f.name if f else "<module>"


def function_key_at(funcs: tuple[Func, ...], line: int) -> str:
    """算指纹用的函数名。文件里有几个同名函数（两个类各有一个 run、几个匿名回调）时，
    从第二个起带上序号，免得它们的发现并成一条；名字独一份的不变。"""
    f = _holding(funcs, line)
    if f is None:
        return "<module>"
    nth = sorted({g.start for g in funcs if g.name == f.name}).index(f.start)
    return f.name if nth == 0 else f"{f.name}#{nth + 1}"


def _one(raw: object, chunk: Chunk, lines: list[str], funcs: tuple[Func, ...], items: dict[str, Item]) -> Finding | None:
    if not isinstance(raw, dict):
        return None
    if any(not isinstance(raw.get(k), str) or not raw[k].strip() for k in _TEXT_FIELDS):
        return None
    item = items.get(raw["item"].strip())
    path = raw["file"].strip().replace("\\", "/")
    path = path[2:] if path.startswith("./") else path
    if item is None or raw["severity"] not in SEVERITIES or raw["first_seen_by"] not in FIRST_SEEN or path != chunk.file:
        return None
    near = raw.get("line")
    if isinstance(near, bool) or not isinstance(near, int):
        near = -10 * NEAR       # 行号不是数字：只认全范围内唯一的那一处
    line = locate_quote(lines, raw["quote"], near, chunk.start, chunk.end)
    if line is None or not chunk.start <= line <= chunk.end:
        return None
    function = function_at(funcs, line)
    return Finding(
        fingerprint=fingerprint(item.id, path, function_key_at(funcs, line)), item=item.id, layer=item.layer, severity=raw["severity"],
        file=path, line=line, function=function, quote=lines[line - 1].strip(), title=raw["title"].strip(),
        how=raw["how"].strip(), first_seen_by=raw["first_seen_by"], fix=raw["fix"].strip(), case=item.case)


def validate(raw: list[dict], chunk: Chunk, lines: list[str], funcs: tuple[Func, ...], items: dict[str, Item]) -> tuple[list[Finding], int]:
    kept = [f for f in (_one(r, chunk, lines, funcs, items) for r in raw) if f is not None]
    return kept, len(raw) - len(kept)


def dedupe(findings: list[Finding]) -> list[Finding]:
    best: dict[str, Finding] = {}
    for f in findings:
        cur = best.get(f.fingerprint)
        if cur is None or (SEVERITIES.index(f.severity), f.line) < (SEVERITIES.index(cur.severity), cur.line):
            best[f.fingerprint] = f
    return list(best.values())
