"""装进真的 VS Code 试用后补的测试：每条对应一个试出来的、或者之前记下没修的问题。"""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

from code_analyze import deep as deep_mod
from code_analyze import gitio
from code_analyze.backend import BackendError, run_cli
from code_analyze.backend.api import ApiBackend
from code_analyze.chunks import Chunk
from code_analyze.config import Config
from code_analyze.deep import DeepStore, FileDeep, head_commit
from code_analyze.files import list_source_files
from code_analyze.ignore import add_ignore, load_ignores
from code_analyze.metrics import churn_counts, measure_repo
from code_analyze.report import build_report
from code_analyze.validate import Finding

from conftest import git, script


def _chunk() -> Chunk:
    return Chunk(file="a.py", start=1, end=10, digest="d" * 64)


def test_changing_the_prompt_makes_old_cached_answers_unusable(tmp_path, monkeypatch):
    store = DeepStore(tmp_path)
    old = tmp_path / "old.md"
    old.write_text("老的提示词 {{code}}", encoding="utf-8")
    new = tmp_path / "new.md"
    new.write_text("新的提示词，口径变了 {{code}}", encoding="utf-8")
    monkeypatch.setattr(deep_mod, "_TEMPLATE", old)
    before = store.chunk_key(_chunk(), "v1", "fake:1", [])
    assert before == store.chunk_key(_chunk(), "v1", "fake:1", [])
    monkeypatch.setattr(deep_mod, "_TEMPLATE", new)
    assert store.chunk_key(_chunk(), "v1", "fake:1", []) != before


def test_head_commit_accepts_sha256_repositories(tmp_path, monkeypatch):
    long_id = "ab" * 32

    def fake_run(cmd, **kw):
        return subprocess.CompletedProcess(cmd, 0, stdout=(long_id + "\n").encode(), stderr=b"")

    monkeypatch.setattr(gitio.subprocess, "run", fake_run)
    assert head_commit(tmp_path) == long_id


def test_head_commit_still_rejects_things_that_are_not_a_commit_id(tmp_path, monkeypatch):
    monkeypatch.setattr(gitio.subprocess, "run",
                        lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, stdout=b"HEAD\n", stderr=b""))
    assert head_commit(tmp_path) is None


def test_without_git_installed_packages_and_build_output_are_not_scored(tmp_path):
    for rel in ("app/main.py", "venv/lib/python3.12/site-packages/requests/api.py", ".venv/lib/x.py",
                "node_modules/left-pad/index.js", "web/node_modules/a/b.js", "target/debug/build.rs",
                "pkg/__pycache__/m.py", "dist/bundle.js", "build/lib/app/main.py", "vendor/lib.go"):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x = 1\n", encoding="utf-8")
    paths = [sf.path for sf in list_source_files(tmp_path, Config())]
    assert paths == ["app/main.py"]


def test_claude_code_error_printed_on_stdout_reaches_the_user(tmp_path):
    cli = script(tmp_path, "cat >/dev/null; echo '{\"is_error\": true, \"result\": \"Not logged in · Please run /login\"}'; exit 1")
    with pytest.raises(BackendError) as e:
        run_cli([cli], stdin="x", cwd=tmp_path, timeout_s=10, name="Claude Code")
    assert "登录失效" in str(e.value)


def test_cli_failure_with_nothing_on_stderr_shows_what_it_printed(tmp_path):
    cli = script(tmp_path, "cat >/dev/null; echo 'quota exceeded for this month'; exit 2")
    with pytest.raises(BackendError) as e:
        run_cli([cli], stdin="x", cwd=tmp_path, timeout_s=10, name="Codex")
    assert "quota exceeded for this month" in str(e.value)


def _commit_at(root: Path, days_ago: int, name: str, text: str) -> None:
    (root / name).write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    when = subprocess.run(["date", "-u", "-v", f"-{days_ago}d", "+%Y-%m-%dT%H:%M:%SZ"], capture_output=True, text=True).stdout.strip()
    env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}
    subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false",
                    "commit", "-q", "-m", f"{days_ago} 天前"], check=True, capture_output=True, env=env)


def test_change_counts_do_not_drift_as_days_pass(tmp_path):
    """同一个提交，今天数和半年后数，修改次数要一样：从最后一次提交往前数 90 天，不从今天数。"""
    git(tmp_path, "init", "-q")
    _commit_at(tmp_path, 400, "a.py", "x = 0\n")       # 离最后一次提交超过 90 天，不算
    _commit_at(tmp_path, 230, "a.py", "x = 1\n")
    _commit_at(tmp_path, 200, "a.py", "x = 2\n")       # 最后一次提交
    assert churn_counts(tmp_path, 90) == {"a.py": 2}


def test_api_backend_id_does_not_carry_the_gateway_host():
    """这个名字会写进要提交的 state.json，公司内部网关的主机名不该跟着进仓库。"""
    backend = ApiBackend("https://llm-gw.internal.corp.example:8443/v1", "glm-5", "sk-secret")
    assert backend.id == "api:glm-5"
    assert "corp" not in backend.id


def _finding(fp: str, line: int, title: str) -> Finding:
    return Finding(fingerprint=fp, item="G1", layer="guard", severity="medium", file="a.py", line=line, function="f",
                   quote="x = 1", title=title, how="h", first_seen_by="internal", fix="f", case="")


def test_report_lists_what_was_ignored_and_why(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\ny = 2\n", encoding="utf-8")
    cfg = Config()
    files = list_source_files(tmp_path, cfg)
    metrics = measure_repo(tmp_path, files, cfg)
    digest = files[0].digest
    fd = FileDeep(path="a.py", status="checked", digest=digest, commit=None, checked_at="2026-12-19T00:00:00Z", backend="fake:1",
                  covered=[(1, 2)], uncovered=[], findings=[_finding("aaa", 1, "还在的"), _finding("bbb", 2, "被忽略的")], dropped=0)
    state_dir = tmp_path / ".code-analyze"
    add_ignore(state_dir, "bbb", "上一层统一处理了", "G1", "a.py")
    add_ignore(state_dir, "gone", "对应的发现已经不在了", "G1", "a.py")
    report = build_report(tmp_path, cfg, files, metrics, {"a.py": fd}, load_ignores(state_dir))
    assert [f["fingerprint"] for f in report["findings"]] == ["aaa"]
    assert report["ignored_count"] == 1
    assert report["ignored"] == [{"fingerprint": "bbb", "file": "a.py", "line": 2, "item": "G1", "title": "被忽略的",
                                  "reason": "上一层统一处理了", "at": report["ignored"][0]["at"]}]
