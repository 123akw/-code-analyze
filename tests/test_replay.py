from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evals"))

import check_leak  # noqa: E402
import replay  # noqa: E402
from replay import export_commit, is_hit, main, passes, planned_calls  # noqa: E402

from code_analyze.validate import Finding  # noqa: E402
from conftest import git  # noqa: E402
from fakes import FakeBackend  # noqa: E402

BAD = "def run(orders):\n    for order in orders:\n        charge(order)\n"
GOOD = BAD + "        stop_if_failing()\n"
HIT = dict(item="G3", severity="high", file="pkg/batch.py", line=2, quote="for order in orders:",
           title="t", how="h", first_seen_by="customer", fix="f")


def finding(**kw):
    base = dict(fingerprint="fp", item="G3", layer="guard", severity="high", file="pkg/batch.py", line=2, function="run",
                quote="q", title="t", how="h", first_seen_by="customer", fix="f", case="c")
    return Finding(**{**base, **kw})


@pytest.fixture
def incident_repo(tmp_path):
    repo = tmp_path / "sample-repo"
    (repo / "pkg").mkdir(parents=True)
    git(repo, "init", "-q")
    (repo / "pkg" / "batch.py").write_text(BAD)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "before")
    (repo / "pkg" / "batch.py").write_text(GOOD)
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "fix")
    return repo


@pytest.fixture
def incidents_file(tmp_path, incident_repo):
    post = git(incident_repo, "rev-parse", "HEAD").strip()
    pre = git(incident_repo, "rev-parse", "HEAD~1").strip()
    f = tmp_path / "private" / "incidents.json"
    f.parent.mkdir()
    f.write_text(json.dumps({"incidents": [{"id": "case-1", "repo": str(incident_repo), "pre": pre, "post": post,
                                            "target": "pkg", "item": "G3", "changed_files": ["pkg/batch.py"]}]}))
    return f


def test_is_hit_needs_same_item_in_changed_file():
    f = finding(item="G3", file="pkg/batch.py")
    assert is_hit([f], "G3", ["pkg/batch.py"])
    assert not is_hit([f], "G2", ["pkg/batch.py"]) and not is_hit([f], "G3", ["pkg/other.py"])


def test_passes_two_of_three():
    assert passes([True, False, True]) and not passes([True, False, False])
    assert passes([True, True]) and not passes([False, False]) and not passes([])


def test_export_leaves_worktree_alone(incident_repo, tmp_path):
    head, status = git(incident_repo, "rev-parse", "HEAD"), git(incident_repo, "status", "--porcelain")
    branch = git(incident_repo, "rev-parse", "--abbrev-ref", "HEAD")
    export_commit(incident_repo, git(incident_repo, "rev-parse", "HEAD~1").strip(), tmp_path / "out")
    assert (tmp_path / "out" / "pkg" / "batch.py").read_text() == BAD
    assert (incident_repo / "pkg" / "batch.py").read_text() == GOOD
    assert (git(incident_repo, "rev-parse", "HEAD"), git(incident_repo, "status", "--porcelain"),
            git(incident_repo, "rev-parse", "--abbrev-ref", "HEAD")) == (head, status, branch)


def test_refuses_without_yes(capsys, incidents_file, monkeypatch):
    monkeypatch.setattr(replay, "make_backend", lambda: pytest.fail("不带 --yes 不该去找后端"))
    assert main(["--incidents", str(incidents_file)]) == 0
    out = capsys.readouterr().out
    assert "6 次" in out and "--yes" in out      # 1 起 × 修复前后 × 最多 3 次
    assert planned_calls(json.loads(incidents_file.read_text())["incidents"], 3) == 6


def test_run_stops_early_and_prints_only_a_table(capsys, incidents_file, incident_repo, monkeypatch, tmp_path):
    # 修复前：两次都点到（第三次不用跑）；修复后：两次都没报
    be = FakeBackend([{"findings": [HIT]}, {"findings": [HIT]}, {"findings": []}, {"findings": []}])
    monkeypatch.setattr(replay, "make_backend", lambda: be)
    before = git(incident_repo, "status", "--porcelain")
    assert main(["--incidents", str(incidents_file), "--yes", "--work-dir", str(tmp_path / "work")]) == 0
    out = capsys.readouterr().out
    assert len(be.calls) == 4          # 两次结果一样就定了，不跑第三次
    assert "case-1" in out and "点到" in out and "不再报" in out and "修复前点到 1/1" in out
    assert "batch.py" not in out and "charge" not in out and str(incident_repo) not in out
    assert git(incident_repo, "status", "--porcelain") == before and not (incident_repo / ".code-analyze").exists()


def test_only_filter_and_miss(capsys, incidents_file, monkeypatch, tmp_path):
    be = FakeBackend([{"findings": []}] * 6)
    monkeypatch.setattr(replay, "make_backend", lambda: be)
    assert main(["--incidents", str(incidents_file), "--yes", "--only", "nope", "--work-dir", str(tmp_path / "w1")]) == 2
    assert main(["--incidents", str(incidents_file), "--yes", "--only", "case-1", "--work-dir", str(tmp_path / "w2")]) == 0
    assert "没点到" in capsys.readouterr().out


def test_check_leak(tmp_path, capsys):
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x = 1\n# 提到了 SecretCustomer 的名字\n")
    (tmp_path / "README.md").write_text("干净的说明\n")
    terms = tmp_path / "terms.txt"
    terms.write_text("# 注释行不算\nsecretcustomer\n\nNeverAppears\n")
    assert check_leak.main(["--terms", str(terms), "--root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "src/a.py:2" in out and "1 处" in out and "secretcustomer" not in out.lower()   # 只报位置，不把词本身打出来
    terms.write_text("NeverAppears\n")
    assert check_leak.main(["--terms", str(terms), "--root", str(tmp_path)]) == 0


def test_still_reported_means_the_same_finding_not_just_the_same_item():
    from dataclasses import replace

    from replay import still_reported

    old = replace(finding(item="G3", file="pkg/batch.py"), fingerprint="aaa")
    assert still_reported([old], "G3", ["pkg/batch.py"], {"aaa"})
    # 修复后同一个文件里另一处的同类问题（指纹不同）不算「还在报同一条」
    assert not still_reported([replace(old, fingerprint="bbb")], "G3", ["pkg/batch.py"], {"aaa"})
    assert not still_reported([old], "G3", ["pkg/batch.py"], set())
    assert not still_reported([replace(old, item="G2")], "G3", ["pkg/batch.py"], {"aaa"})


def test_check_leak_short_words_must_stand_alone(tmp_path, capsys):
    # 三个字母的词不该命中哈希值、别的单词中间的一段
    (tmp_path / "lock.json").write_text('{"integrity": "sha512-Qxabc9ZzabcQ=="}\n')
    (tmp_path / "a.py").write_text("import abc_tools\nname = 'abc'\nabcdef = 1\n")
    terms = tmp_path / "terms.txt"
    terms.write_text("abc\n")
    assert check_leak.main(["--terms", str(terms), "--root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "a.py:1" in out and "a.py:2" in out and "2 处" in out
    assert "a.py:3" not in out and "lock.json" not in out


def test_check_leak_only_looks_at_what_would_be_committed(tmp_path, capsys):
    git(tmp_path, "init", "-q")
    (tmp_path / ".gitignore").write_text("vendored/\n")
    (tmp_path / "vendored").mkdir()
    (tmp_path / "vendored" / "lib.py").write_text("# SecretCustomer\n")
    (tmp_path / "new.py").write_text("# SecretCustomer，还没提交也要查\n")
    terms = tmp_path / "terms.txt"
    terms.write_text("secretcustomer\n")
    assert check_leak.main(["--terms", str(terms), "--root", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "new.py:1" in out and "vendored" not in out and "1 处" in out
