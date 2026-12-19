from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from code_analyze.backend import BackendError
from code_analyze.backend.api import ApiBackend, extract_json, tool_read_file, tool_search

from conftest import kind_of


def tool_call(name, **args):
    call = {"id": "c1", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}
    return 200, {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [call]}, "finish_reason": "tool_calls"}]}


def answer(text):
    return 200, {"choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}]}


def status(code, body=None, headers=None):
    return code, body or {"error": "nope"}, headers or {}


class FakeApi:
    def __init__(self):
        self.replies, self.requests = [], []
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                owner.requests.append({**body, "path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}})
                reply = owner.replies.pop(0) if owner.replies else status(500)
                code, payload, extra = (reply + ({},))[:3]
                data = json.dumps(payload).encode()
                self.send_response(code)
                for k, v in {"content-type": "application/json", "content-length": str(len(data)), **extra}.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *a):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}/v1"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def script(self, replies):
        self.replies, self.requests = list(replies), []


@pytest.fixture
def fake_api():
    api = FakeApi()
    yield api
    api.server.shutdown()
    api.server.server_close()


@pytest.fixture
def project_root(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.py").write_text("x = 1\n")
    return root


def test_tool_loop_then_answer(fake_api, project_root):
    fake_api.script([tool_call("read_file", path="a.py"), answer('{"findings": []}')])
    be = ApiBackend(fake_api.url, "m", "sk-secret")
    assert be.analyze(prompt="x", schema={"type": "object"}, cwd=project_root, timeout_s=5) == {"findings": []}
    assert "x = 1" in fake_api.requests[1]["messages"][-1]["content"]          # 工具结果回给了模型
    assert fake_api.requests[0]["headers"]["authorization"] == "Bearer sk-secret"
    assert fake_api.requests[0]["path"] == "/v1/chat/completions" and fake_api.requests[0]["model"] == "m"
    assert [t["function"]["name"] for t in fake_api.requests[0]["tools"]] == ["read_file", "search"]
    assert '"type": "object"' in fake_api.requests[0]["messages"][-1]["content"]   # 结果结构写进了提示词


def test_id_and_available():
    assert ApiBackend("https://api.example.com:8443/v1", "m", "sk-secret").id == "api:api.example.com:m"
    assert ApiBackend("https://h/v1", "m", "k").available() is True
    for args in (("", "m", "k"), ("https://h/v1", "", "k"), ("https://h/v1", "m", ""), ("file:///etc/passwd", "m", "k")):
        assert ApiBackend(*args).available() is False
    assert kind_of(ApiBackend("file:///etc/passwd", "m", "k")) == "failed"


def test_tools_refuse_outside_root(tmp_path):
    (tmp_path / "p").mkdir()
    (tmp_path / "secret.txt").write_text("k")
    (tmp_path / "p" / "link").symlink_to(tmp_path / "secret.txt")
    for path in ("../secret.txt", "/etc/passwd", "link"):
        assert "不允许" in tool_read_file(tmp_path / "p", path)


def test_tools_refuse_dotfiles(project_root):
    (project_root / ".env").write_text("TOKEN=abc123\n")
    (project_root / ".git").mkdir()
    (project_root / ".git" / "config").write_text("token = abc123\n")
    assert "abc123" not in tool_read_file(project_root, ".env") + tool_read_file(project_root, ".git/config")
    assert "abc123" not in tool_search(project_root, "abc123")


def test_read_file_ranges_limits_and_odd_inputs(project_root):
    (project_root / "big.py").write_text("".join(f"line{i}\n" for i in range(1, 1001)))
    out = tool_read_file(project_root, "big.py")
    assert "400: line400" in out and "line401" not in out and "1000" in out      # 说明了总行数
    assert tool_read_file(project_root, "big.py", 990, 995).splitlines()[0] == "990: line990"
    (project_root / "bin.dat").write_bytes(b"\x00\x01")
    assert "不是文本" in tool_read_file(project_root, "bin.dat")
    assert "没有这个文件" in tool_read_file(project_root, "nope.py")
    assert "目录" in tool_read_file(project_root, ".")


def test_search(project_root):
    (project_root / "sub").mkdir()
    (project_root / "sub" / "b.ts").write_text("const y = notify(1)\nconst z = 2\n")
    assert tool_search(project_root, "notify(") == "sub/b.ts:1:const y = notify(1)"       # 按文字找，不是正则
    assert tool_search(project_root, "x = 1", "**/*.ts") == "没有找到"
    assert tool_search(project_root, "") == "要搜什么？给一个词"
    (project_root / "many.py").write_text("hit\n" * 80)
    assert len(tool_search(project_root, "hit").splitlines()) == 51                # 50 条加一行说明


def test_key_never_leaks(fake_api, project_root, capsys):
    fake_api.script([status(401, {"error": "bad key sk-secret"})])
    be = ApiBackend(fake_api.url, "m", "sk-secret")
    with pytest.raises(BackendError) as e:
        be.analyze(prompt="x", schema={}, cwd=project_root, timeout_s=5)
    io = capsys.readouterr()
    assert e.value.kind == "failed" and "接口拒绝了密钥" in str(e.value)
    assert "sk-secret" not in str(e.value) + be.id + io.out + io.err + repr(be)
    fake_api.script([status(500, {"error": "boom sk-secret"})])
    with pytest.raises(BackendError) as e:
        be.analyze(prompt="x", schema={}, cwd=project_root, timeout_s=5)
    assert "sk-secret" not in str(e.value) and "500" in str(e.value)


def test_redirect_is_refused_so_the_key_goes_nowhere_else(fake_api, project_root):
    other = FakeApi()
    try:
        fake_api.script([status(307, headers={"location": other.url + "/chat/completions"})])
        assert kind_of(ApiBackend(fake_api.url, "m", "sk-secret"), cwd=project_root) == "failed"
        assert other.requests == []
    finally:
        other.server.shutdown()
        other.server.server_close()


def test_max_turns_and_garbage(fake_api, project_root):
    fake_api.script([tool_call("search", pattern="x")] * 20)
    assert kind_of(ApiBackend(fake_api.url, "m", "k", max_turns=3), cwd=project_root) == "bad_output"
    assert len(fake_api.requests) == 3
    fake_api.script([answer("我觉得没问题")])
    assert kind_of(ApiBackend(fake_api.url, "m", "k"), cwd=project_root) == "bad_output"
    fake_api.script([(200, {"unexpected": True})])
    assert kind_of(ApiBackend(fake_api.url, "m", "k"), cwd=project_root) == "bad_output"


def test_bad_tool_call_is_answered_not_crashed(fake_api, project_root):
    broken = {"id": "c9", "type": "function", "function": {"name": "delete_file", "arguments": "{not json"}}
    fake_api.script([(200, {"choices": [{"message": {"role": "assistant", "content": None, "tool_calls": [broken]}}]}), answer('{"findings": []}')])
    assert ApiBackend(fake_api.url, "m", "k").analyze(prompt="x", schema={}, cwd=project_root, timeout_s=5) == {"findings": []}
    last = fake_api.requests[1]["messages"][-1]
    assert last["role"] == "tool" and last["tool_call_id"] == "c9" and "没有这个工具" in last["content"]


def test_unreachable_and_timeout(project_root):
    assert kind_of(ApiBackend("http://127.0.0.1:9/v1", "m", "k"), cwd=project_root) == "failed"
    assert kind_of(ApiBackend("http://127.0.0.1:9/v1", "m", "k"), timeout_s=0, cwd=project_root) == "timeout"


def test_extract_json_from_fenced_answer():
    assert extract_json('好的：\n```json\n{"findings": []}\n```') == {"findings": []}
