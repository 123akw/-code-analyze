from __future__ import annotations

from code_analyze.config import Config
from code_analyze.health import Deduction, file_health, grade, hotspots, repo_health
from code_analyze.metrics import FileMetrics, Func

TH = Config().health


def fm(path="a.py", lines=100, max_func_lines=10, max_ccn=1, max_nesting=1, dup_ratio=0.0, churn=0, funcs=()):
    return FileMetrics(path=path, lines=lines, funcs=funcs, max_ccn=max_ccn, max_func_lines=max_func_lines,
                       max_nesting=max_nesting, dup_ratio=dup_ratio, churn=churn)


def test_clean_file_is_100():
    assert file_health(fm(lines=120, max_func_lines=30, max_ccn=4, max_nesting=2, dup_ratio=0, churn=1), TH) == (100, [])


def test_worst_case_adds_up():
    score, ds = file_health(fm(lines=4820, max_func_lines=300, max_ccn=45, max_nesting=7, dup_ratio=0.2, churn=47), TH)
    assert score == 0          # 100 − 30 − 20 − 20 − 10 − 10 − 20 小于 0，取下限 0
    assert {d.metric for d in ds} == {"lines", "func_lines", "ccn", "nesting", "dup", "churn"}
    assert sum(d.points for d in ds) == 110


def test_only_the_highest_tier_counts_and_boundaries_are_exclusive():
    assert file_health(fm(lines=500), TH) == (100, [])
    assert file_health(fm(lines=501), TH) == (95, [Deduction("lines", 501, 500, 5, "")])
    assert file_health(fm(lines=2001), TH)[0] == 80
    assert file_health(fm(dup_ratio=0.31), TH)[0] == 80


def test_deduction_names_the_function():
    funcs = (Func("small", 1, 5, 2, 5, 1), Func("tangled", 10, 30, 25, 20, 7), Func("long", 40, 200, 3, 160, 2))
    _, ds = file_health(fm(max_ccn=25, max_func_lines=161, max_nesting=7, funcs=funcs), TH)
    assert {d.metric: d.where for d in ds} == {"ccn": "tangled", "func_lines": "long", "nesting": "tangled"}


def test_churn_needs_mess_too():
    assert file_health(fm(lines=200, max_ccn=5, churn=47), TH) == (100, [])           # 常改但不乱：不扣
    assert file_health(fm(lines=200, max_ccn=21, churn=11), TH)[0] == 100 - 10 - 10   # 圈复杂度一档 + 又乱又常改一档


def test_churn_none_skips_churn_rule():
    _, ds = file_health(fm(lines=1500, max_ccn=25, churn=None), TH)
    assert "churn" not in {d.metric for d in ds}


def test_thresholds_come_from_config():
    th = {**TH, "lines": [[50, 40]]}
    assert file_health(fm(lines=100), th)[0] == 60


def test_grade_boundaries():
    assert [grade(v) for v in (80, 79, 60, 59, 40, 39)] == ["清爽", "还行", "还行", "发臭", "发臭", "屎山"]


def test_repo_health_is_weighted_by_lines():
    assert repo_health([(100, 100), (0, 300)]) == 25
    assert repo_health([(41, 10)]) == 41 and repo_health([]) == 100 and repo_health([(50, 0), (70, 0)]) == 60


def test_hotspots_rank_messy_and_busy_first():
    ms = [fm(path="calm.py", churn=0), fm(path="busy.py", churn=40), fm(path="mid.py", churn=5)]
    assert hotspots(ms, {"calm.py": 20, "busy.py": 30, "mid.py": 30})[:2] == ["busy.py", "mid.py"]


def test_hotspots_without_git_ties_and_limits():
    ms = [fm(path=p, churn=None) for p in ("b.py", "a.py", "fine.py", "worst.py")]
    assert hotspots(ms, {"b.py": 50, "a.py": 50, "fine.py": 100, "worst.py": 10}) == ["worst.py", "a.py", "b.py"]
    assert hotspots(ms, {"b.py": 50, "a.py": 50, "fine.py": 100, "worst.py": 10}, top=1) == ["worst.py"]
    quiet = [fm(path="old.py", churn=0), fm(path="older.py", churn=0)]
    assert hotspots(quiet, {"old.py": 30, "older.py": 60}) == ["old.py", "older.py"]      # 都没人改时按健康分排
