from __future__ import annotations

import hashlib
from dataclasses import replace

from code_analyze.deep import FileDeep
from code_analyze.files import split_lines
from code_analyze.health import weighted
from code_analyze.validate import Finding, locate_quote, needle_of

DEDUCT = {"high": 30, "medium": 12, "low": 4}
CAP = 59
WEIGHTS = {"health": 0.4, "impl": 0.2, "guard": 0.2, "alert": 0.2}
BIG_FILE = 1000                    # 超过这么多行的文件，按每千行扣多少来算
LAYERS = ("impl", "guard", "alert")


def file_layer_scores(findings: list[Finding], lines: int) -> dict[str, int]:
    """大文件的问题总数天然多，照原数扣很快就到 0，修好一半分数也不动。所以超过 1000 行的按每千行算。"""
    share = max(1.0, lines / BIG_FILE)
    return {layer: max(0, int(100 - sum(DEDUCT[f.severity] for f in findings if f.layer == layer) / share + 0.5)) for layer in LAYERS}


def repo_layer_scores(checked: list[tuple[int, list[Finding]]], total_lines: int) -> dict:
    """checked：[(文件行数, 没被忽略的发现)]。大模型不参与，全是算术。"""
    out: dict = {"capped": []}
    per_file = [(lines, file_layer_scores(findings, lines)) for lines, findings in checked]
    for layer in LAYERS:
        score = weighted([(scores[layer], lines) for lines, scores in per_file])
        if score is not None and any(f.layer == layer and f.severity == "high" for _, fs in checked for f in fs):
            score = min(score, CAP)
            out["capped"].append(layer)
        out[layer] = score
    out["coverage"] = sum(lines for lines, _ in checked) / total_lines if total_lines else 0
    return out


def total_score(health: int, layers: dict) -> int | None:
    if any(layers[layer] is None for layer in LAYERS):
        return None
    return int(WEIGHTS["health"] * health + sum(WEIGHTS[layer] * layers[layer] for layer in LAYERS) + 0.5)


def refresh(fd: FileDeep, text: str | None, digest: str | None = None) -> FileDeep | None:
    """文件没了 → None；没变 → 原样；变了 → 标「已过期」，引用的代码找不到的发现标「待重查」。"""
    if text is None:
        return None
    if (digest or hashlib.sha256(text.encode("utf-8")).hexdigest()) == fd.digest:
        return fd
    lines = split_lines(text)
    normed = [" ".join(line.split()) for line in lines]
    findings = []
    for f in fd.findings:
        needle = needle_of(f.quote)
        if not needle or not any(needle in line for line in normed):
            findings.append(replace(f, status="recheck"))
            continue
        moved = locate_quote(lines, f.quote, f.line, 1, len(lines))
        findings.append(replace(f, status="stale", line=moved or f.line))
    return replace(fd, status="stale", findings=findings)
