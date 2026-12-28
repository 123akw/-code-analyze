from __future__ import annotations

import hashlib

from code_analyze.deep import FileDeep
from code_analyze.knowledge import load_checklist
from code_analyze.scoring import CAP, DEDUCT, WEIGHTS, file_layer_scores, refresh, repo_layer_scores, total_score
from code_analyze.validate import Finding

ITEMS = {i.id: i for i in load_checklist()}


def f(item, severity, quote="q", line=1, status="active"):
    return Finding(fingerprint=item + quote, item=item, layer=ITEMS[item].layer, severity=severity, file="x.py", line=line,
                   function="run", quote=quote, title="t", how="h", first_seen_by="customer", fix="f", case="c", status=status)


def file_deep(text, quotes, status="checked"):
    findings = [f("G3", "high", quote=q, line=text.split("\n").index(q) + 1) for q in quotes]
    return FileDeep(path="x.py", status=status, digest=hashlib.sha256(text.encode()).hexdigest(), commit=None,
                    checked_at="2026-12-19T00:00:00Z", backend="fake:1", covered=[(1, 2)], uncovered=[], findings=findings, dropped=0)


BATCH = (1310, [f("G3", "high"), f("A1", "medium"), f("I1", "medium")])
SYNC = (960, [f("G2", "high"), f("G1", "medium"), f("G7", "low")])
ALERT = (410, [f("A2", "high"), f("A5", "low")])


def test_constants():
    assert DEDUCT == {"high": 30, "medium": 12, "low": 4} and CAP == 59
    assert WEIGHTS == {"health": 0.4, "impl": 0.2, "guard": 0.2, "alert": 0.2}


def test_matches_mockup_numbers():
    s = repo_layer_scores([BATCH, SYNC, ALERT], total_lines=14900)
    assert (s["impl"], s["guard"], s["alert"]) == (96, 59, 59)
    assert sorted(s["capped"]) == ["alert", "guard"] and round(s["coverage"], 2) == 0.18
    assert total_score(41, s) == 59


def test_no_cap_without_high():
    s = repo_layer_scores([(1000, [f("G1", "medium")])], 1000)
    assert s["guard"] == 88 and s["capped"] == [] and s["coverage"] == 1


def test_high_is_flagged_even_when_score_is_already_low_and_stale_still_counts():
    s = repo_layer_scores([(100, [f("G3", "high", status="stale")] * 3)], 100)
    assert s["guard"] == 10 and s["capped"] == ["guard"]


def test_nothing_checked():
    s = repo_layer_scores([], 5000)
    assert s["impl"] is None and s["coverage"] == 0 and total_score(41, s) is None


def test_empty_files_do_not_divide_by_zero():
    s = repo_layer_scores([(0, [f("G1", "medium")]), (0, [])], 0)
    assert s["guard"] == 94 and s["coverage"] == 0


def test_file_floor_is_zero():
    assert file_layer_scores([f("G3", "high")] * 5, 900)["guard"] == 0
    assert file_layer_scores([], 900) == {"impl": 100, "guard": 100, "alert": 100}


def test_big_files_are_judged_per_thousand_lines():
    ten = [f("G1", "medium", quote=str(n)) for n in range(10)]
    assert file_layer_scores(ten, 1000)["guard"] == 0                  # 1000 行以内照原数扣
    assert file_layer_scores(ten, 8000)["guard"] == 85                 # 同样 10 条，摊在 8000 行里
    assert file_layer_scores(ten[:5], 8000)["guard"] == 93             # 修掉一半，分数要动


def test_splitting_a_big_file_does_not_change_the_score():
    a, b = [f("G1", "medium", quote=str(n)) for n in range(4)], [f("G1", "medium", quote=str(n)) for n in range(4, 10)]
    whole, parts = repo_layer_scores([(4000, a + b)], 4000), repo_layer_scores([(2000, a), (2000, b)], 4000)
    assert whole["guard"] == parts["guard"] == 70


def test_refresh_marks_stale_and_recheck():
    fd = file_deep(text="a = 1\ncharge(order)\n", quotes=["charge(order)", "a = 1"])
    out = refresh(fd, "a = 1\n# changed\n")
    assert out.status == "stale" and [x.status for x in out.findings] == ["recheck", "stale"]
    assert refresh(fd, None) is None and refresh(fd, "a = 1\ncharge(order)\n") is fd
    assert [x.status for x in fd.findings] == ["active", "active"]            # 原来的对象不被改动


def test_refresh_follows_code_that_moved():
    fd = file_deep(text="a = 1\ncharge(order)\n", quotes=["charge(order)"])
    out = refresh(fd, "# new\n# lines\n# above\n# it\n# here\n# and\n# more\na = 1\ncharge(order)\n")
    assert (out.findings[0].status, out.findings[0].line) == ("stale", 9)
    assert out.findings[0].fingerprint == fd.findings[0].fingerprint
