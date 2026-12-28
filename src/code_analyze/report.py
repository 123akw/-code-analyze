from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from code_analyze import __version__
from code_analyze.config import Config
from code_analyze.deep import FileDeep, ensure_state_dir, head_commit
from code_analyze.files import SourceFile, read_text, write_json
from code_analyze.health import file_health, grade, hotspots, repo_health
from code_analyze.knowledge import load_checklist
from code_analyze.metrics import FileMetrics, is_shallow
from code_analyze.scoring import LAYERS, file_layer_scores, refresh, repo_layer_scores, total_score
from code_analyze.validate import SEVERITIES

SCHEMA = 1


def build_report(root: Path, cfg: Config, files: list[SourceFile], metrics: list[FileMetrics],
                 state: dict[str, FileDeep], ignores: dict, scope: dict | None = None, git: dict | None = None) -> dict:
    names = {i.id: i.name for i in load_checklist()}       # 别的版本查出来的编号这里可能没有，那就直接显示编号
    by_path = {sf.path: sf for sf in files}
    commit = head_commit(root)

    # 用现在的文件内容刷新深查状态：文件没了的丢掉，改过的标「已过期」
    deep: dict[str, FileDeep] = {}
    for path, fd in state.items():
        sf = by_path.get(path)
        if sf is None:
            continue
        fresh = fd if sf.digest == fd.digest else refresh(fd, read_text(sf), sf.digest)
        if fresh is not None:
            deep[path] = fresh

    healths: dict[str, int] = {}
    file_rows, checked, findings, ignored = [], [], [], []
    for m in metrics:
        score, deductions = file_health(m, cfg.health)
        healths[m.path] = score
        row = {"path": m.path, "language": by_path[m.path].language, "lines": m.lines, "churn": m.churn, "health": score,
               "grade": grade(score), "deductions": [asdict(d) for d in deductions], "deep": None}
        fd = deep.get(m.path)
        if fd is not None and fd.status == "partial" and not fd.covered:
            fd = None            # 一行都没读过的不算深查过，不给它打分
        if fd is not None:
            live = [f for f in fd.findings if f.fingerprint not in ignores]
            ignored += [{"fingerprint": f.fingerprint, "file": f.file, "line": f.line, "item": f.item, "title": f.title,
                         "reason": ignores[f.fingerprint].get("reason", ""), "at": ignores[f.fingerprint].get("at", "")}
                        for f in fd.findings if f.fingerprint in ignores]
            findings += live
            covered_lines = min(m.lines, sum(b - a + 1 for a, b in fd.covered))
            checked.append((covered_lines, live))
            row["deep"] = {"status": fd.status, "backend": fd.backend, "commit": fd.commit, "checked_at": fd.checked_at,
                           "covered": [list(r) for r in fd.covered], "uncovered": [list(r) for r in fd.uncovered],
                           **file_layer_scores(live, covered_lines)}
        file_rows.append(row)

    total_lines = sum(m.lines for m in metrics)
    health = repo_health([(healths[m.path], m.lines) for m in metrics])
    layers = repo_layer_scores(checked, total_lines)
    findings.sort(key=lambda f: (SEVERITIES.index(f.severity), f.file, f.line, f.item))

    counts = Counter((f.layer, f.item) for f in findings)
    gaps = [{"layer": layer, "item": i, "name": names.get(i, i), "count": n}
            for (layer, i), n in sorted(counts.items(), key=lambda kv: (LAYERS.index(kv[0][0]), -kv[1], kv[0][1]))]

    return {
        "schema": SCHEMA, "engine_version": __version__, "root": str(Path(root).resolve()), "commit": commit,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "has_git": commit is not None or any(m.churn is not None for m in metrics),
        "shallow": is_shallow(root),
        "totals": {"files": len(metrics), "lines": total_lines},
        "scores": {"health": health, "health_grade": grade(health), "impl": layers["impl"], "guard": layers["guard"],
                   "alert": layers["alert"], "total": total_score(health, layers), "capped": layers["capped"],
                   "coverage": layers["coverage"]},
        "files": file_rows,
        "hotspots": hotspots(metrics, healths),
        "findings": [{**asdict(f), "item_name": names.get(f.item, f.item)} for f in findings],
        "ignored_count": len(ignored),
        "ignored": sorted(ignored, key=lambda e: (e["file"], e["line"], e["fingerprint"])),
        "dropped": sum(fd.dropped for fd in deep.values()),
        "gaps": gaps,
        "git": git,              # 分支和提交体检；不是 git 仓库时是 None。不算进任何分数
        # 扫了哪些、哪些没扫、为什么。没传就只说扫了几个
        "scope": scope or {"seen": len(metrics), "scanned": len(metrics), "other": 0, "skipped": [], "dirs": []},
    }


def write_report(state_dir: Path, report: dict) -> Path:
    path = ensure_state_dir(Path(state_dir)) / "report.json"
    write_json(path, report)
    return path
