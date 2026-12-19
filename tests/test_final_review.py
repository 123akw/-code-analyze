"""整条分支复核后补的测试：每条对应复核指出的一个问题。"""
from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from code_analyze import backend as backend_mod
from code_analyze.backend import BackendError, run_cli
from code_analyze.backend.api import ApiBackend, tool_read_file, tool_search
from code_analyze.chunks import Chunk
from code_analyze.config import Config
from code_analyze.deep import DeepStore, FileDeep, run_deep
from code_analyze.files import list_source_files
from code_analyze.ignore import add_ignore, load_ignores
from code_analyze.knowledge import load_checklist
from code_analyze.metrics import churn_counts, measure_file, measure_repo
from code_analyze.report import build_report
from code_analyze.validate import validate

from conftest import git, make_sf, script
from fakes import FakeBackend
from test_deep import make_project

ITEMS = load_checklist()
BIG = "".join(f"def f{i}():\n" + "    x = 1\n" * 499 for i in range(6))       # 3 块


# ---- 一块都没查成的文件，不算深查过 ----

def test_file_whose_first_deep_failed_everywhere_is_not_recorded(tmp_path):
    p = make_project(tmp_path / "big", "big.py", BIG)
    fd, = run_deep(**p, backend=FakeBackend([BackendError("timeout"), BackendError("timeout")]))
    assert fd.status == "partial" and fd.covered == []
    assert p["store"].load_state() == {}                       # 没留下「查过」的痕迹


def test_report_never_scores_a_file_nothing_was_read_of(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.py").write_text("def f():\n    return 1\n")
    cfg = Config()
    files = list_source_files(root, cfg)
    # 老版本留下的状态：没查完，而且一行都没读
    state = {"a.py": FileDeep(path="a.py", status="partial", digest=files[0].digest, commit=None, checked_at="2026-01-01T00:00:00Z",
                              backend="fake:1", covered=[], uncovered=[(1, 2)], findings=[], dropped=0)}
    report = build_report(root, cfg, files, measure_repo(root, files, cfg), state, {})
    assert report["files"][0]["deep"] is None
    assert (report["scores"]["impl"], report["scores"]["guard"], report["scores"]["alert"], report["scores"]["total"]) == (None, None, None, None)


# ---- 停止：正在跑的命令行马上结束，不等这一块跑完 ----

def test_stop_running_ends_the_cli_at_once(tmp_path):
    slow = script(tmp_path, "sleep 30")
    threading.Timer(0.3, backend_mod.stop_running).start()
    began = time.monotonic()
    with pytest.raises(BackendError) as e:
        run_cli([slow], stdin="", cwd=tmp_path, timeout_s=60, name="假命令")
    assert e.value.kind == "stopped" and time.monotonic() - began < 5


def test_a_stopped_chunk_is_not_a_failure_and_ends_the_run(tmp_path):
    p = make_project(tmp_path / "big", "big.py", BIG)
    be, events = FakeBackend([{"findings": []}, BackendError("stopped", "已停止"), {"findings": []}]), []
    fd, = run_deep(**p, backend=be, on_event=events.append)
    assert len(be.calls) == 2 and fd.covered == [(1, 1000)] and fd.uncovered == [(1001, 3000)]
    assert not [e for e in events if e["event"] == "error"]


def test_sigterm_stops_a_real_deep_within_seconds(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.py").write_text("def f():\n    return 1\n")
    slow = script(tmp_path, 'if [ "$1" = "--version" ]; then echo "9.9.9 (fake)"; exit 0; fi\nsleep 30', name="claude")
    env = {**os.environ, "CODE_ANALYZE_BACKEND": "claude-code", "CODE_ANALYZE_CLAUDE_BIN": slow, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
    proc = subprocess.Popen([sys.executable, "-m", "code_analyze", "deep", "--json-events", "--root", str(root), "--", "a.py"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, cwd=str(tmp_path))
    assert json.loads(proc.stdout.readline())["event"] == "start"
    time.sleep(0.5)
    began = time.monotonic()
    proc.send_signal(signal.SIGTERM)
    out, _ = proc.communicate(timeout=20)
    assert proc.returncode == 4 and time.monotonic() - began < 10
    assert json.loads(out.decode().strip().splitlines()[-1]) == {"event": "done", "status": "partial", "findings": 0}


# ---- 后端出了没想到的错：这一块没查成，不是整个崩掉 ----

def test_connection_cut_midway_is_a_backend_error(tmp_path):
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)

    def serve():
        conn, _ = server.accept()
        conn.recv(65536)
        conn.sendall(b"HTTP/1.1 200 OK\r\ncontent-type: application/json\r\ncontent-length: 500\r\n\r\n{\"choices\": [")
        conn.close()

    threading.Thread(target=serve, daemon=True).start()
    be = ApiBackend(f"http://127.0.0.1:{server.getsockname()[1]}/v1", "m", "sk-test-key")
    with pytest.raises(BackendError) as e:
        be.analyze(prompt="p", schema={}, cwd=tmp_path, timeout_s=10)
    server.close()
    assert e.value.kind == "failed" and "sk-test-key" not in str(e.value)


def test_unexpected_backend_exception_only_loses_that_chunk(tmp_path):
    p = make_project(tmp_path / "big", "big.py", BIG)

    class Odd(FakeBackend):
        def analyze(self, **kw):
            self.calls.append(kw["prompt"])
            if len(self.calls) == 2:
                raise RuntimeError("内部细节不该给人看")
            return {"findings": []}

    events = []
    fd, = run_deep(**p, backend=Odd([]), on_event=events.append)
    assert fd.covered == [(1, 1000), (2001, 3000)] and fd.uncovered == [(1001, 2000)]
    err, = [e for e in events if e["event"] == "error"]
    assert err["kind"] == "failed" and "内部细节" not in err["message"]


# ---- 自配接口的两个工具：只给体检会看到的文件，量有上限，搜索不会卡死 ----

@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    git(root, "init", "-q")
    (root / ".gitignore").write_text("local_dump/\n")
    (root / "a.py").write_text("x = 1\nnotify(x)\n")
    (root / "local_dump").mkdir()
    (root / "local_dump" / "customers.csv").write_text("13800000000,someone\n")
    (root / "secrets.json").write_text('{"password": "hunter2"}\n')
    (root / "deploy.pem").write_text("-----BEGIN PRIVATE KEY-----\n")
    (root / "secret_store.py").write_text("def load():\n    return 1\n")
    return root


def test_tools_refuse_git_ignored_files(repo):
    assert tool_read_file(repo, "local_dump/customers.csv") == "这个文件被 git 忽略了，不读"
    assert tool_search(repo, "13800000000") == "没有找到"


def test_tools_refuse_files_that_look_like_secrets(repo):
    for name in ("secrets.json", "deploy.pem"):
        assert tool_read_file(repo, name) == "这个文件看起来是放密钥的，不读"
    assert tool_search(repo, "hunter2|PRIVATE KEY") == "没有找到"
    assert tool_read_file(repo, "secret_store.py").startswith("1: def load():")      # 源码不受影响


def test_read_file_caps_long_lines_and_big_files(repo):
    (repo / "min.js").write_text("a" * 5000 + "\n")
    out = tool_read_file(repo, "min.js")
    assert len(out) < 700 and "这一行太长" in out
    (repo / "huge.txt").write_text("x\n" * 600_000)
    assert tool_read_file(repo, "huge.txt") == "这个文件太大了，不读"


def test_search_is_plain_text_so_it_cannot_hang(repo):
    (repo / "b.py").write_text("a" * 26 + "\nprice (a+)+$b\nsend_alert()\n")
    began = time.monotonic()
    assert tool_search(repo, "(a+)+$b") == "b.py:2:price (a+)+$b"            # 当普通文字找，不当正则
    assert time.monotonic() - began < 2
    assert tool_search(repo, "notify(|send_alert(").splitlines() == ["a.py:2:notify(x)", "b.py:3:send_alert()"]   # | 分开几个词
    assert tool_search(repo, " | ") == "要搜什么？给一个词"


# ---- 指纹：同名函数、匿名函数不该并成一条 ----

def raw(line, quote, item="G1"):
    return dict(item=item, severity="high", file="s.py", line=line, quote=quote, title="t", how="h", first_seen_by="customer", fix="f")


def test_same_named_functions_get_different_fingerprints(tmp_path):
    text = "class A:\n    def run(self):\n        wait_a()\n\nclass B:\n    def run(self):\n        wait_b()\n\ndef only():\n    wait_c()\n"
    sf = make_sf(tmp_path, "s.py", text, "python")
    lines, funcs = text.split("\n"), measure_file(sf)
    chunk = Chunk(file="s.py", start=1, end=10, digest="d")
    kept, dropped = validate([raw(3, "wait_a()"), raw(7, "wait_b()"), raw(10, "wait_c()")], chunk, lines, funcs, {i.id: i for i in ITEMS})
    a, b, c = kept
    assert dropped == 0 and a.fingerprint != b.fingerprint and (a.function, b.function) == ("run", "run")
    # 名字在文件里独一份的，指纹算法不变（老结果还对得上）
    from code_analyze.validate import fingerprint
    assert c.fingerprint == fingerprint("G1", "s.py", "only") and a.fingerprint == fingerprint("G1", "s.py", "run")


# ---- 命令行后端拿不到代码体检自己的环境变量（里面可能有接口密钥）----

def test_cli_backend_does_not_inherit_our_own_env(tmp_path, monkeypatch):
    monkeypatch.setenv("CODE_ANALYZE_API_KEY", "sk-should-not-travel")
    monkeypatch.setenv("KEEP_ME", "yes")
    out = run_cli([script(tmp_path, "env")], stdin="", cwd=tmp_path, timeout_s=20, name="假命令")
    assert "sk-should-not-travel" not in out and "CODE_ANALYZE_" not in out and "KEEP_ME=yes" in out


# ---- 要提交的两个文件读不懂时，先留一份再写新的 ----

def test_unreadable_state_and_ignore_files_are_kept_aside_not_silently_replaced(tmp_path):
    state_dir = tmp_path / ".code-analyze"
    state_dir.mkdir()
    conflicted = '<<<<<<< HEAD\n{"version": 1}\n=======\n{"version": 1}\n>>>>>>> other\n'
    (state_dir / "state.json").write_text(conflicted)
    (state_dir / "ignore.json").write_text(conflicted)
    DeepStore(state_dir).save_state({})
    add_ignore(state_dir, "abc", "有意为之", "G1", "a.py")
    assert (state_dir / "state.json.broken").read_text() == conflicted
    assert (state_dir / "ignore.json.broken").read_text() == conflicted
    assert "abc" in load_ignores(state_dir)


# ---- 浅克隆：提交历史不全，不拿它算修改次数 ----

def test_shallow_clone_has_no_churn_and_says_so(git_repo, tmp_path):
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{git_repo}", str(shallow)], check=True, capture_output=True)
    assert churn_counts(shallow, 90) is None
    cfg = Config()
    files = list_source_files(shallow, cfg)
    report = build_report(shallow, cfg, files, measure_repo(shallow, files, cfg), {}, {})
    assert report["has_git"] is True and report["shallow"] is True and all(f["churn"] is None for f in report["files"])
    full = list_source_files(git_repo, cfg)
    assert build_report(git_repo, cfg, full, measure_repo(git_repo, full, cfg), {}, {})["shallow"] is False
