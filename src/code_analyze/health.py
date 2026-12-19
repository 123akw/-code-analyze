from __future__ import annotations

import math
from dataclasses import dataclass

from code_analyze.metrics import FileMetrics


@dataclass(frozen=True)
class Deduction:
    metric: str        # lines | func_lines | ccn | nesting | dup | churn
    value: float
    threshold: float
    points: int
    where: str         # 函数名；和具体函数无关时为空


def _tier(tiers: list, value: float) -> tuple[float, int] | None:
    hit = [(t, p) for t, p in tiers if value > t]
    return max(hit) if hit else None


def file_health(m: FileMetrics, th: dict) -> tuple[int, list[Deduction]]:
    longest = max(m.funcs, key=lambda f: f.end - f.start, default=None)
    tangled = max(m.funcs, key=lambda f: f.ccn, default=None)
    deepest = max(m.funcs, key=lambda f: f.nesting, default=None)
    checks = [
        ("lines", m.lines, th["lines"], ""),
        ("func_lines", m.max_func_lines, th["func_lines"], longest.name if longest else ""),
        ("ccn", m.max_ccn, th["ccn"], tangled.name if tangled else ""),
        ("nesting", m.max_nesting, th["nesting"], deepest.name if deepest else ""),
        ("dup", m.dup_ratio, th["dup"], ""),
    ]
    if m.churn is not None and (m.max_ccn > th["churn_ccn"] or m.lines > th["churn_lines"]):
        checks.append(("churn", m.churn, th["churn"], ""))
    out = []
    for metric, value, tiers, where in checks:
        hit = _tier(tiers, value)
        if hit:
            out.append(Deduction(metric, value, hit[0], int(hit[1]), where))
    return max(0, 100 - sum(d.points for d in out)), out


def grade(score: int) -> str:
    if score >= 80:
        return "清爽"
    if score >= 60:
        return "还行"
    if score >= 40:
        return "发臭"
    return "屎山"


def weighted(pairs: list[tuple[float, int]]) -> int | None:
    """按行数加权平均，四舍五入；都是空文件时退回简单平均；没有数据返回 None。"""
    if not pairs:
        return None
    total = sum(w for _, w in pairs)
    avg = sum(v * w for v, w in pairs) / total if total else sum(v for v, _ in pairs) / len(pairs)
    return int(math.floor(avg + 0.5))


def repo_health(pairs: list[tuple[int, int]]) -> int:
    score = weighted(pairs)
    return 100 if score is None else score


def hotspots(ms: list[FileMetrics], healths: dict[str, int], top: int = 10) -> list[str]:
    ranked = []
    for m in ms:
        mess = 100 - healths[m.path]
        if mess <= 0:
            continue
        heat = mess if m.churn is None else mess * math.log2(1 + m.churn)
        ranked.append((-heat, -mess, m.path))
    return [path for _, _, path in sorted(ranked)[:top]]
