from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "evals"))

import run_samples  # noqa: E402
import run_skill_check  # noqa: E402
from run_samples import rates, sample_pairs, sample_passes  # noqa: E402

from code_analyze.config import Config  # noqa: E402
from code_analyze.files import list_source_files  # noqa: E402
from code_analyze.knowledge import load_checklist  # noqa: E402
from fakes import FakeBackend  # noqa: E402


def test_every_item_has_a_python_pair_and_five_have_typescript():
    pairs = sample_pairs(REPO / "samples")
    assert {p[0] for p in pairs if p[1] == "py"} == {i.id for i in load_checklist()}
    assert {p[0] for p in pairs if p[1] == "ts"} == {"G1", "G2", "G3", "A1", "A2"}
    assert all(len(f.read_text().splitlines()) <= 80 for p in pairs for f in p[2:])
    assert len(pairs) == 24


def test_samples_are_real_source_and_do_not_give_the_answer_away():
    files = list_source_files(REPO / "samples", Config())
    assert len(files) == 48 and all(f.lines >= 8 for f in files)
    ids = [i.id for i in load_checklist()]
    for pair in sample_pairs(REPO / "samples"):
        for f in pair[2:]:
            text = f.read_text()
            assert not any(i in text for i in ids), f           # 文件里不出现清单编号
            assert "坏例" not in text and "好例" not in text
        assert pair[2].read_text() != pair[3].read_text()


def test_pass_rule_and_rates():
    assert sample_passes([False, True, True]) and not sample_passes([True, False, False])
    assert rates({"bad": [True] * 17 + [False] * 3, "good": [True] * 20}) == (0.85, 0.0)
    assert rates({"bad": [True, False], "good": [True, False, False, False]}) == (0.5, 0.75)


def test_refuses_without_yes(capsys, monkeypatch):
    monkeypatch.setattr(run_samples, "make_backend", lambda: (_ for _ in ()).throw(AssertionError("不该去找后端")))
    assert run_samples.main([]) == 0
    out = capsys.readouterr().out
    assert "144 次" in out and "--yes" in out
    assert run_samples.main(["--only", "G3"]) == 0 and "12 次" in capsys.readouterr().out      # py、ts 两对 × 坏好 × 3


def test_run_hides_the_sample_name_from_the_model_and_scores(capsys, monkeypatch, tmp_path):
    hit = dict(item="I3", severity="low", file="service.py", line=1, quote="def ", title="t", how="h", first_seen_by="internal", fix="f")
    be = FakeBackend([{"findings": [hit]}, {"findings": [hit]}, {"findings": []}, {"findings": []}])
    monkeypatch.setattr(run_samples, "make_backend", lambda: be)
    assert run_samples.main(["--only", "I3", "--yes", "--work-dir", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert len(be.calls) == 4 and "检出率 100%" in out and "误报率 0%" in out and "通过" in out
    assert all("service.py" in p and "samples" not in p and "good" not in p for p in be.calls)


def test_run_fails_the_line_when_the_bad_sample_is_missed(capsys, monkeypatch, tmp_path):
    be = FakeBackend([{"findings": []}] * 4)
    monkeypatch.setattr(run_samples, "make_backend", lambda: be)
    assert run_samples.main(["--only", "I3", "--yes", "--work-dir", str(tmp_path)]) == 1
    assert "没过" in capsys.readouterr().out


def test_skill_check_rules():
    table = "| 环节 | 会出什么错 | 防护做法 | 告警做法 | 不做的理由 |\n|---|---|---|---|---|\n"
    batch = table + "| 写外部 | 重复写 | 带幂等键防重复；连续失败 5 单就熔断 | 失败通知值班群 | — |"
    assert run_skill_check.check_output("batch", batch)
    assert not run_skill_check.check_output("batch", table + "| 写外部 | 重复写 | 带幂等键 | 失败通知 | — |")       # 少了熔断
    assert not run_skill_check.check_output("batch", "要防重复、要熔断、失败要通知")                               # 没有表
    assert run_skill_check.check_output("cron", table + "| 拉对账单 | 卡住 | 请求设超时 | 30 分钟没进展就告警 | — |")
    assert not run_skill_check.check_output("cron", table + "| 拉对账单 | 失败 | 重试 | 失败通知 | — |")
    assert run_skill_check.check_output("ui", "这次只改按钮文字，不涉及防护和告警。")
    assert not run_skill_check.check_output("ui", "不涉及防护和告警。\n" + table)
    assert [c[0] for c in run_skill_check.CASES] == ["batch", "cron", "ui"]


def test_skill_check_refuses_without_yes(capsys):
    assert run_skill_check.main([]) == 0
    assert "3 次" in capsys.readouterr().out


def test_skill_check_can_run_one_case(capsys):
    import run_skill_check

    assert run_skill_check.main(["--only", "ui"]) == 0
    assert "1 个固定需求" in capsys.readouterr().out


def test_one_run_is_decided_by_that_one_run():
    # 只跑一次（跑通检查）时，这一次的结果就是结论；不能因为「凑不够两次」一律算没报
    assert run_samples._decide(lambda: True, 1) is True
    assert run_samples._decide(lambda: False, 1) is False
    assert sample_passes([True]) and not sample_passes([False])
    # 跑三次时仍然是多数说了算
    assert sample_passes([True, False, True]) and not sample_passes([True, False, False])
    assert not sample_passes([True, False])
