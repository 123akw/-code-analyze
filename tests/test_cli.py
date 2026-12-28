from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import pytest

import code_analyze.cli as cli
from code_analyze.backend import BackendError

from conftest import git
from fakes import FakeBackend

A_PY = "def run(orders):\n    for order in orders:\n        charge(order)\n    notify()\n"
G3 = dict(item="G3", severity="high", file="a.py", line=2, quote="for order in orders:",
          title="批量没有熔断", how="同一个错会连着出", first_seen_by="customer", fix="连续失败就停")
A1 = dict(item="A1", severity="medium", file="a.py", line=4, quote="notify()", title="t", how="h", first_seen_by="internal", fix="f")


def run_cli(*args, root: Path, state: Path | None = None, env: dict | None = None):
    argv = [args[0], "--root", str(root)] + (["--state-dir", str(state)] if state else []) + [str(a) for a in args[1:]]
    out, err = io.StringIO(), io.StringIO()
    with mock.patch.dict(os.environ, env or {}), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv)
    where = state or root / ".code-analyze"
    report = json.loads((where / "report.json").read_text()) if (where / "report.json").is_file() else None
    return SimpleNamespace(code=code, stdout=out.getvalue(), stderr=err.getvalue(), report=report, root=root, state=where)


def snapshot(root: Path) -> dict:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file() and ".git" not in p.parts}


def all_text_under(root: Path) -> str:
    return "".join(p.read_text(errors="replace") for p in root.rglob("*") if p.is_file())


def strip_time(report: dict) -> dict:
    return {k: v for k, v in report.items() if k != "generated_at"}


@pytest.fixture
def sample_repo(tmp_path):
    root = tmp_path / "sample"
    root.mkdir()
    git(root, "init", "-q")
    (root / "a.py").write_text(A_PY)
    (root / "web").mkdir()
    (root / "web" / "b.ts").write_text("export function f(n: number) { if (n) { return 1; } return 2; }\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "c1")
    return root


@pytest.fixture
def use_backend(monkeypatch):
    def install(backend):
        monkeypatch.setattr(cli, "pick", lambda choice, env: backend)
        return backend
    return install


@pytest.fixture
def deep_done(sample_repo, tmp_path, use_backend):
    use_backend(FakeBackend([{"findings": [G3, A1]}]))
    return run_cli("deep", "a.py", root=sample_repo, state=tmp_path / "state")


def test_scan_is_deterministic(sample_repo, tmp_path):
    a = run_cli("scan", root=sample_repo, state=tmp_path / "s1")
    b = run_cli("scan", root=sample_repo, state=tmp_path / "s2")
    assert a.code == 0 and strip_time(a.report) == strip_time(b.report) and a.report["schema"] == 1
    assert a.report["has_git"] is True and [f["churn"] for f in a.report["files"]] == [1, 1]
    assert "健康分 100" in a.stdout and "2 个文件" in a.stdout


def test_scan_without_git(tmp_path):
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "a.py").write_text("x = 1\n")
    r = run_cli("scan", root=tmp_path / "p", state=tmp_path / "s").report
    assert r["has_git"] is False and r["files"][0]["churn"] is None and r["scores"]["health"] == 100
    assert r["scores"]["total"] is None and r["scores"]["guard"] is None


def test_scan_says_when_there_is_no_git_history(tmp_path):
    (tmp_path / "p").mkdir()
    (tmp_path / "p" / "a.py").write_text("x = 1\n")
    assert "没有 git 历史" in run_cli("scan", root=tmp_path / "p", state=tmp_path / "s").stdout


def test_state_dir_keeps_project_clean(sample_repo, tmp_path):
    before = snapshot(sample_repo)
    run_cli("scan", root=sample_repo, state=tmp_path / "s")
    assert snapshot(sample_repo) == before


def test_default_state_dir_is_inside_the_project(sample_repo):
    r = run_cli("scan", root=sample_repo)
    assert r.state == sample_repo / ".code-analyze" and r.report["schema"] == 1
    assert git(sample_repo, "status", "--porcelain").split() == ["??", ".code-analyze/"]


def test_deep_writes_findings_and_scores(deep_done):
    r = deep_done.report
    assert deep_done.code == 0 and [f["item"] for f in r["findings"]] == ["G3", "A1"]
    assert r["scores"]["guard"] == 59 and r["scores"]["capped"] == ["guard"] and r["scores"]["total"] is not None
    assert r["files"][0]["deep"]["status"] == "checked" and r["files"][1]["deep"] is None


def test_deep_json_events_are_one_json_per_line(sample_repo, tmp_path, use_backend):
    use_backend(FakeBackend([{"findings": [G3]}]))
    out = run_cli("deep", "a.py", "--json-events", root=sample_repo, state=tmp_path / "s").stdout
    events = [json.loads(line) for line in out.splitlines()]
    assert [e["event"] for e in events] == ["start", "chunk", "file", "done"]
    assert events[-1] == {"event": "done", "status": "checked", "findings": 1}


def test_deep_partial_exits_4_and_second_run_uses_cache(sample_repo, tmp_path, use_backend):
    be = use_backend(FakeBackend([BackendError("timeout", "超时了"), {"findings": [G3]}]))
    first = run_cli("deep", "a.py", root=sample_repo, state=tmp_path / "s")
    assert first.code == 4 and "超时了" in first.stdout + first.stderr and first.report["files"][0]["deep"] is None      # 一块都没查成：不算查过，不给分
    assert run_cli("deep", "a.py", root=sample_repo, state=tmp_path / "s").code == 0
    assert run_cli("deep", "a.py", root=sample_repo, state=tmp_path / "s").code == 0 and len(be.calls) == 2


def test_deep_directory_and_several_targets(sample_repo, tmp_path, use_backend):
    be = use_backend(FakeBackend([{"findings": []}, {"findings": []}]))
    r = run_cli("deep", "a.py", "web", "a.py", root=sample_repo, state=tmp_path / "s")
    assert r.code == 0 and len(be.calls) == 2 and all(f["deep"] for f in r.report["files"])


def test_scan_after_edit_marks_stale(deep_done):
    (deep_done.root / "a.py").write_text("# 改过了\n" + A_PY.replace("    notify()\n", ""))
    r = run_cli("scan", root=deep_done.root, state=deep_done.state).report
    assert r["files"][0]["deep"]["status"] == "stale"
    assert [(f["item"], f["status"]) for f in r["findings"]] == [("G3", "stale"), ("A1", "recheck")]


def test_ignored_finding_leaves_report_and_score(deep_done):
    fp = deep_done.report["findings"][0]["fingerprint"]
    r = run_cli("ignore", fp, "--reason", "有意为之", root=deep_done.root, state=deep_done.state)
    assert r.code == 0 and fp not in [x["fingerprint"] for x in r.report["findings"]] and r.report["ignored_count"] == 1
    assert r.report["scores"]["capped"] == []
    back = run_cli("unignore", fp, root=deep_done.root, state=deep_done.state)
    assert back.code == 0 and back.report["ignored_count"] == 0 and len(back.report["findings"]) == 2


def test_ignore_refuses_bad_input(deep_done):
    fp = deep_done.report["findings"][0]["fingerprint"]
    assert run_cli("ignore", "nope", "--reason", "x", root=deep_done.root, state=deep_done.state).code == 2
    assert run_cli("ignore", fp, "--reason", "   ", root=deep_done.root, state=deep_done.state).code == 2
    assert run_cli("unignore", fp, root=deep_done.root, state=deep_done.state).code == 2
    assert not (deep_done.state / "ignore.json").exists()


def test_deep_exit_codes(sample_repo, tmp_path):
    assert run_cli("deep", "../x.py", root=sample_repo, state=tmp_path).code == 2
    r = run_cli("deep", "a.py", root=sample_repo, state=tmp_path, env={"PATH": "", "CODE_ANALYZE_BACKEND": "auto"})
    assert r.code == 3 and "没有可用的 AI" in r.stderr


def test_backend_that_vanishes_mid_run_exits_3(sample_repo, tmp_path, use_backend):
    use_backend(FakeBackend([BackendError("not_found", "没找到 Claude Code")]))
    r = run_cli("deep", "a.py", root=sample_repo, state=tmp_path)
    assert r.code == 3 and "没找到 Claude Code" in r.stderr


def test_estimate_prints_json(sample_repo, tmp_path, use_backend):
    env = {"PATH": "", "CODE_ANALYZE_BACKEND": "auto"}
    out = json.loads(run_cli("deep", "a.py", "--estimate", root=sample_repo, state=tmp_path, env=env).stdout)
    assert out == {"lines": 4, "chunks": 1, "cached_chunks": 0, "todo_lines": 4, "minutes": 1, "backend": None}
    be = use_backend(FakeBackend([{"findings": []}]))
    run_cli("deep", "a.py", root=sample_repo, state=tmp_path)
    out = json.loads(run_cli("deep", "a.py", "--estimate", root=sample_repo, state=tmp_path).stdout)
    assert out == {"lines": 4, "chunks": 1, "cached_chunks": 1, "todo_lines": 0, "minutes": 0, "backend": "fake:1"} and len(be.calls) == 1


def test_key_not_in_any_output(sample_repo, tmp_path):
    env = {"PATH": "", "CODE_ANALYZE_BACKEND": "api", "CODE_ANALYZE_API_BASE_URL": "http://127.0.0.1:9/v1",
           "CODE_ANALYZE_MODEL": "m", "CODE_ANALYZE_API_KEY": "sk-secret", "no_proxy": "127.0.0.1"}      # 不绕过的话，本机代理会回 502，白等几次重试
    r = run_cli("deep", "a.py", "--json-events", root=sample_repo, state=tmp_path, env=env)
    assert r.code == 4 and "sk-secret" not in r.stdout + r.stderr + all_text_under(tmp_path)


def test_gitignore_written(sample_repo, tmp_path):
    run_cli("scan", root=sample_repo, state=tmp_path / "s")
    assert (tmp_path / "s" / ".gitignore").read_text().split() == ["cache/", "report.json"]


def test_doctor(sample_repo, tmp_path):
    env = {"PATH": "", "CODE_ANALYZE_BACKEND": "auto"}
    d = json.loads(run_cli("doctor", "--json", root=sample_repo, state=tmp_path, env=env).stdout)
    assert set(d) == {"engine", "python", "git", "backends", "selected"} and d["selected"] is None and d["git"] is False
    assert [b["id"] for b in d["backends"]] == ["claude-code", "codex", "api"] and set(d["backends"][0]) == {"id", "found", "version"}
    human = run_cli("doctor", root=sample_repo, state=tmp_path, env=env)
    assert human.code == 0 and "Claude Code" in human.stdout and "没找到" in human.stdout


def test_bad_config_is_explained(sample_repo, tmp_path):
    (tmp_path / "config.json").write_text('{"chunk_max_line": 9}')
    r = run_cli("scan", root=sample_repo, state=tmp_path)
    assert r.code == 2 and "chunk_max_line" in r.stderr


def test_root_that_does_not_exist(tmp_path):
    r = run_cli("scan", root=tmp_path / "nope", state=tmp_path / "s")
    assert r.code == 2 and "没找到" in r.stderr
