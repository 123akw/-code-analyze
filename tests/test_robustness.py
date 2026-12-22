"""整仓复查时坐实的问题：坏输入不崩、不悄悄丢记录、不说错话。"""
from __future__ import annotations

import hashlib
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from code_analyze import __version__
from code_analyze.backend import BackendError, extract_json
from code_analyze.backend import api as api_module
from code_analyze.backend.api import ApiBackend
from code_analyze.backend.claude_code import ClaudeCodeBackend
from code_analyze.chunks import estimate, make_chunks
from code_analyze.cli import main
from code_analyze.config import Config
from code_analyze.deep import DeepStore, run_deep
from code_analyze.files import list_source_files, resolve_target
from code_analyze.ignore import add_ignore, load_ignores
from code_analyze.metrics import measure_file

from conftest import git, script
from fakes import FakeBackend
from test_backend_api import answer, fake_api, status  # noqa: F401
from test_deep import RAW, RAW_IN_CHUNK1, big_project, project  # noqa: F401

REPO = Path(__file__).resolve().parents[1]


def report_of(root: Path) -> dict:
    return json.loads((root / ".code-analyze" / "report.json").read_text(encoding="utf-8"))


def write_state(root: Path, version: int = 1, **finding) -> Path:
    f = dict(fingerprint="abc", item="G1", layer="guard", severity="high", file="a.py", line=1, function="f", quote="x = 2", title="t",
             how="h", first_seen_by="internal", fix="x", case="c", status="active", **{k: v for k, v in finding.items() if k == "note"})
    f.update(finding)
    digest = hashlib.sha256((root / "a.py").read_bytes()).hexdigest()
    entry = dict(path="a.py", status="checked", digest=digest, commit=None, checked_at="", backend="x", covered=[[1, 1]], uncovered=[], findings=[f], dropped=0)
    path = root / ".code-analyze" / "state.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({"version": version, "files": {"a.py": entry}}), encoding="utf-8")
    return path


# ---- 坏输入要说人话，不能甩一屏英文堆栈 ----

def test_config_in_another_encoding_is_explained(git_repo, capsys):
    (git_repo / ".code-analyze").mkdir()
    (git_repo / ".code-analyze" / "config.json").write_bytes(b"\xff\xfe{}")
    assert main(["scan", "--root", str(git_repo)]) == 2
    assert "UTF-8" in capsys.readouterr().err


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="要靠目录权限")
def test_read_only_project_is_explained(git_repo, capsys):
    git_repo.chmod(0o555)
    try:
        assert main(["scan", "--root", str(git_repo)]) == 2
    finally:
        git_repo.chmod(0o755)
    err = capsys.readouterr().err
    assert ".code-analyze" in err and "Traceback" not in err


# ---- state.json 是提交给同事的：版本不一样的引擎写的，不能崩，也不能悄悄丢 ----

def test_finding_with_an_item_this_version_does_not_know(git_repo):
    write_state(git_repo, item="G99")
    assert main(["scan", "--root", str(git_repo)]) == 0
    r = report_of(git_repo)
    assert [(f["item"], f["item_name"]) for f in r["findings"]] == [("G99", "G99")]
    assert r["gaps"] == [{"layer": "guard", "item": "G99", "name": "G99", "count": 1}]


def test_fields_added_by_a_newer_engine_are_ignored(git_repo):
    write_state(git_repo, note="以后才有的字段")
    main(["scan", "--root", str(git_repo)])
    assert len(report_of(git_repo)["findings"]) == 1


@pytest.mark.parametrize("change", [{"version": 2}, {"severity": "fatal"}])
def test_state_we_cannot_understand_is_kept_aside_before_overwriting(git_repo, change):
    path = write_state(git_repo, **change)
    before = path.read_text(encoding="utf-8")
    store = DeepStore(path.parent)
    assert store.load_state() == {}
    store.save_state({})
    assert (path.parent / "state.json.broken").read_text(encoding="utf-8") == before


def test_ignore_file_of_another_shape_is_kept_aside_before_overwriting(tmp_path):
    (tmp_path / "ignore.json").write_text('{"ignored": [{"id": "old"}]}', encoding="utf-8")
    add_ignore(tmp_path, "abc", "原因", "G1", "a.py")
    assert list(load_ignores(tmp_path)) == ["abc"]
    assert "old" in (tmp_path / "ignore.json.broken").read_text(encoding="utf-8")


# ---- 体检范围要说实话 ----

def test_a_deleted_file_is_not_reported_as_unreadable(git_repo):
    (git_repo / "b.py").unlink()
    main(["scan", "--root", str(git_repo)])
    scope = report_of(git_repo)["scope"]
    assert scope["skipped"] == [] and scope["seen"] == 1


def test_opening_a_folder_its_parent_repo_ignores_still_scans_it(git_repo):
    (git_repo / ".gitignore").write_text("sub/\n")
    (git_repo / "sub").mkdir()
    (git_repo / "sub" / "c.py").write_text("z = 1\n")
    assert [sf.path for sf in list_source_files(git_repo / "sub", Config())] == ["c.py"]


def test_repositories_inside_the_repository_are_named(git_repo):
    inner = git_repo / "inner"
    inner.mkdir()
    git(inner, "init", "-q")
    (inner / "z.py").write_text("z = 1\n")
    main(["scan", "--root", str(git_repo)])
    scope = report_of(git_repo)["scope"]
    assert scope["dirs"] == ["inner"] and scope["other"] == 0


def test_git_never_runs_a_command_the_repository_configured(git_repo, tmp_path):
    mark = tmp_path / "ran"
    hook = script(tmp_path, f"touch '{mark}'; exit 1", "hook")
    git(git_repo, "config", "core.fsmonitor", hook)
    main(["scan", "--root", str(git_repo)])
    assert not mark.exists()


# ---- 深查 ----

def test_after_a_stop_chunks_already_answered_still_count(big_project):          # 3 块，后两块以前查过
    run_deep(**big_project, backend=FakeBackend([{"findings": []}] * 3))
    keep = big_project["store"]
    first = make_chunks(big_project["targets"][0], measure_file(big_project["targets"][0]), 1200)[0]
    from code_analyze.deep import declarations_of
    from code_analyze.knowledge import checklist_version
    key = keep.chunk_key(first, checklist_version(big_project["items"]), "fake:1", declarations_of(big_project["cfg"]))
    (keep.chunk_dir / f"{key}.json").unlink()
    fd, = run_deep(**big_project, backend=FakeBackend([]), should_stop=lambda: True)
    assert fd.uncovered == [(1, 1000)] and fd.covered == [(1001, 3000)]


def test_an_interrupted_recheck_can_be_continued_without_paying_twice(big_project):
    run_deep(**big_project, backend=FakeBackend([{"findings": [RAW_IN_CHUNK1]}, {"findings": []}, {"findings": []}]))
    n = iter([False, True])
    run_deep(**big_project, backend=FakeBackend([{"findings": []}]), force=True, should_stop=lambda: next(n, True))
    rest = FakeBackend([{"findings": []}, {"findings": []}])
    fd, = run_deep(**big_project, backend=rest)                       # 接着查：不带强制
    assert len(rest.calls) == 2                                       # 第 1 块刚查过，不重查；后两块不拿重查之前的旧结果充数
    assert fd.status == "checked" and fd.findings == []


def test_estimate_does_not_call_a_copy_cached(tmp_path):
    for name in ("a.py", "b.py"):
        (tmp_path / name).write_text("x = 1\n" * 10)
    a, b = (make_chunks(sf, (), 1200)[0] for sf in resolve_target(tmp_path, ".", Config()))
    assert estimate([a, b], {a})["cached_chunks"] == 1


# ---- AI 的回答和报错 ----

def test_the_result_wins_over_an_earlier_pair_of_braces():
    assert extract_json('这里的 cache = {} 没有上限。\n{"findings": [{"item": "G1"}]}') == {"findings": [{"item": "G1"}]}
    assert extract_json('{"oops": 1}') == {"oops": 1}


ENVELOPE = {"type": "result", "is_error": True, "result": "Not logged in · Please run /login", "usage": {"filler": "x" * 900}, "uuid": "u-1"}


@pytest.mark.parametrize("code", [0, 1])
def test_claude_code_error_shows_its_words_not_a_lump_of_json(tmp_path, code):
    bad = script(tmp_path, f"cat <<'END'\n{json.dumps(ENVELOPE, ensure_ascii=False)}\nEND\nexit {code}")
    with pytest.raises(BackendError) as e:
        ClaudeCodeBackend(binary=bad).analyze(prompt="x", schema={}, cwd=tmp_path, timeout_s=5)
    said = str(e.value)
    assert "登录失效" in said and "Not logged in" in said and "filler" not in said and "uuid" not in said


def test_running_out_of_quota_is_said_plainly(tmp_path):
    envelope = {**ENVELOPE, "result": "You've hit your session limit · resets 3pm"}
    bad = script(tmp_path, f"cat <<'END'\n{json.dumps(envelope, ensure_ascii=False)}\nEND\nexit 1")
    with pytest.raises(BackendError, match="额度用完") as e:
        ClaudeCodeBackend(binary=bad).analyze(prompt="x", schema={}, cwd=tmp_path, timeout_s=5)
    assert "resets 3pm" in str(e.value)


def test_busy_endpoint_is_tried_again(fake_api, tmp_path, monkeypatch):
    monkeypatch.setattr(api_module, "RETRY_WAIT_S", 0)
    fake_api.script([status(429), status(503), answer('{"findings": []}')])
    assert ApiBackend(fake_api.url, "m", "sk-x").analyze(prompt="p", schema={}, cwd=tmp_path, timeout_s=10) == {"findings": []}
    assert len(fake_api.requests) == 3


def test_refusal_carries_the_reason_but_never_the_key(fake_api, tmp_path):
    fake_api.script([status(400, {"error": {"message": "model m does not exist (key sk-secret-1)"}})])
    with pytest.raises(BackendError) as e:
        ApiBackend(fake_api.url, "m", "sk-secret-1").analyze(prompt="p", schema={}, cwd=tmp_path, timeout_s=10)
    assert "does not exist" in str(e.value) and "sk-secret-1" not in str(e.value)
    assert len(fake_api.requests) == 1


@pytest.mark.skipif(os.name == "nt", reason="没有 SIGTERM")
def test_sigterm_stops_an_endpoint_that_does_not_answer(tmp_path):
    import socket
    silent = socket.create_server(("127.0.0.1", 0))        # 接了连接但一句话不回
    (tmp_path / "a.py").write_text("x = 1\n")
    env = {**os.environ, "CODE_ANALYZE_BACKEND": "api", "CODE_ANALYZE_API_BASE_URL": f"http://127.0.0.1:{silent.getsockname()[1]}/v1",
           "CODE_ANALYZE_MODEL": "m", "CODE_ANALYZE_API_KEY": "k", "no_proxy": "127.0.0.1"}
    p = subprocess.Popen([sys.executable, "-m", "code_analyze", "deep", "a.py", "--root", str(tmp_path)], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        silent.settimeout(20)
        conn, _ = silent.accept()
        time.sleep(0.3)
        p.send_signal(signal.SIGTERM)
        assert p.wait(timeout=5) == 4
        conn.close()
    finally:
        p.kill()
        p.communicate()
        silent.close()


# ---- 缓存 ----

def test_a_cut_short_cache_write_leaves_the_old_cache_usable(git_repo, monkeypatch):
    main(["scan", "--root", str(git_repo)])
    cache = next((git_repo / ".code-analyze" / "cache").glob("*.json"))
    before = cache.read_text(encoding="utf-8")
    real = Path.write_text

    def half(self, text, *a, **kw):
        if self.name.startswith(cache.name):
            real(self, text[:5], *a, **kw)
            raise OSError("磁盘满了")
        return real(self, text, *a, **kw)

    monkeypatch.setattr(Path, "write_text", half)
    assert main(["scan", "--root", str(git_repo)]) == 2
    assert cache.read_text(encoding="utf-8") == before


# ---- 版本号 ----

def test_engine_and_extension_carry_one_version():
    package = json.loads((REPO / "extension" / "package.json").read_text(encoding="utf-8"))
    assert __version__ == package["version"]
