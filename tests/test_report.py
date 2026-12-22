from __future__ import annotations

import hashlib

from code_analyze.config import Config
from code_analyze.deep import FileDeep
from code_analyze.files import list_source_files
from code_analyze.knowledge import load_checklist
from code_analyze.metrics import measure_repo
from code_analyze.report import SCHEMA, build_report, write_report
from code_analyze.validate import Finding, fingerprint

ITEMS = {i.id: i for i in load_checklist()}
BATCH = "def run(orders):\n    for order in orders:\n        charge(order)\n    notify()\n"


def finding(item, severity, file, line, quote, first="customer"):
    return Finding(fingerprint=fingerprint(item, file, "run"), item=item, layer=ITEMS[item].layer, severity=severity, file=file,
                   line=line, function="run", quote=quote, title=f"{item} 的问题", how="h", first_seen_by=first, fix="f", case=ITEMS[item].case)


def deep_of(root, rel, findings, status="checked", covered=None, uncovered=None, dropped=0):
    data = (root / rel).read_bytes()
    n = data.count(b"\n")
    return FileDeep(path=rel, status=status, digest=hashlib.sha256(data).hexdigest(), commit=None, checked_at="2026-12-19T00:00:00Z",
                    backend="fake:1", covered=covered or [(1, n)], uncovered=uncovered or [], findings=findings, dropped=dropped)


def repo(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "batch.py").write_text(BATCH)
    (root / "clean.ts").write_text("".join(f"export const value{i} = {i * 7};\n" for i in range(12)))
    return root


def build(root, state, ignores=None):
    cfg = Config()
    files = list_source_files(root, cfg)
    return build_report(root, cfg, files, measure_repo(root, files, cfg), state, ignores or {})


def test_shape_without_deep(tmp_path):
    root = repo(tmp_path)
    r = build(root, {})
    assert set(r) == {"schema", "engine_version", "root", "commit", "generated_at", "has_git", "shallow", "totals", "scores", "files",
                      "hotspots", "findings", "ignored_count", "ignored", "dropped", "gaps", "git", "scope"}
    assert r["schema"] == SCHEMA == 1 and r["totals"] == {"files": 2, "lines": 16} and r["has_git"] is False
    assert r["scores"] == {"health": 100, "health_grade": "清爽", "impl": None, "guard": None, "alert": None,
                           "total": None, "capped": [], "coverage": 0}
    f = r["files"][0]
    assert (f["path"], f["language"], f["lines"], f["churn"], f["health"], f["grade"], f["deductions"], f["deep"]) == (
        "batch.py", "python", 4, None, 100, "清爽", [], None)
    assert r["findings"] == [] and r["gaps"] == [] and r["hotspots"] == []


def test_findings_scores_gaps_and_order(tmp_path):
    root = repo(tmp_path)
    fs = [finding("A1", "medium", "batch.py", 4, "notify()", first="internal"), finding("G3", "high", "batch.py", 2, "for order in orders:"),
          finding("G1", "medium", "batch.py", 3, "charge(order)")]
    r = build(root, {"batch.py": deep_of(root, "batch.py", fs, dropped=2)})
    assert [x["item"] for x in r["findings"]] == ["G3", "G1", "A1"]                 # 高在前，同级按文件和行
    assert r["findings"][0]["item_name"] == ITEMS["G3"].name and r["findings"][0]["status"] == "active"
    deep = r["files"][0]["deep"]
    assert (deep["status"], deep["backend"], deep["impl"], deep["guard"], deep["alert"]) == ("checked", "fake:1", 100, 58, 88)
    assert deep["covered"] == [[1, 4]] and deep["uncovered"] == []
    s = r["scores"]
    assert (s["impl"], s["guard"], s["alert"], s["capped"], s["coverage"]) == (100, 58, 88, ["guard"], 0.25)
    assert s["total"] == round(0.4 * 100 + 0.2 * (100 + 58 + 88)) and r["dropped"] == 2
    assert r["gaps"] == [{"layer": "guard", "item": "G1", "name": ITEMS["G1"].name, "count": 1},
                         {"layer": "guard", "item": "G3", "name": ITEMS["G3"].name, "count": 1},
                         {"layer": "alert", "item": "A1", "name": ITEMS["A1"].name, "count": 1}]


def test_ignored_findings_leave_report_scores_and_gaps(tmp_path):
    root = repo(tmp_path)
    g3 = finding("G3", "high", "batch.py", 2, "for order in orders:")
    r = build(root, {"batch.py": deep_of(root, "batch.py", [g3])}, {g3.fingerprint: {"reason": "x"}, "someone-elses": {"reason": "y"}})
    assert r["findings"] == [] and r["ignored_count"] == 1 and r["gaps"] == []
    assert r["scores"]["guard"] == 100 and r["scores"]["capped"] == []


def test_changed_file_goes_stale_and_missing_file_is_dropped(tmp_path):
    root = repo(tmp_path)
    state = {"batch.py": deep_of(root, "batch.py", [finding("G3", "high", "batch.py", 2, "for order in orders:"),
                                                    finding("A1", "medium", "batch.py", 4, "notify()")]),
             "gone.py": FileDeep("gone.py", "checked", "d", None, "t", "fake:1", [(1, 9)], [], [finding("G2", "high", "gone.py", 1, "x")], 0)}
    (root / "batch.py").write_text("# 新加的一行\n" + BATCH.replace("    notify()\n", ""))
    r = build(root, state)
    assert r["files"][0]["deep"]["status"] == "stale"
    assert [(x["item"], x["status"], x["line"]) for x in r["findings"]] == [("G3", "stale", 3), ("A1", "recheck", 4)]
    assert all(x["file"] != "gone.py" for x in r["findings"])


def test_partial_file_counts_only_covered_lines(tmp_path):
    root = repo(tmp_path)
    r = build(root, {"batch.py": deep_of(root, "batch.py", [], status="partial", covered=[(1, 2)], uncovered=[(3, 4)])})
    assert r["files"][0]["deep"]["status"] == "partial" and r["scores"]["coverage"] == 0.125


def test_write_report_creates_state_dir_with_gitignore(tmp_path):
    root = repo(tmp_path)
    path = write_report(tmp_path / "state", build(root, {}))
    assert path == tmp_path / "state" / "report.json" and path.is_file()
    assert (tmp_path / "state" / ".gitignore").read_text().split() == ["cache/", "report.json"]
