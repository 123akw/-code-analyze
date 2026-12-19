from __future__ import annotations

import json
import os
import re
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from code_analyze.backend import BackendError, extract_json
from code_analyze.files import _glob_re

__all__ = ["ApiBackend", "extract_json", "tool_read_file", "tool_search"]

MAX_READ_LINES = 400
MAX_HITS = 50
MAX_SEARCH_BYTES = 1_000_000
SKIP_DIRS = {"node_modules", "__pycache__"}

SYSTEM = "你是一个只读的代码审查助手。需要看代码时用 read_file 和 search 两个工具，它们只能读这个项目里的文件。"
TOOLS = [
    {"type": "function", "function": {
        "name": "read_file", "description": f"读项目里的一个文本文件，返回带行号的内容，一次最多 {MAX_READ_LINES} 行。",
        "parameters": {"type": "object", "required": ["path"], "properties": {
            "path": {"type": "string", "description": "相对项目根的路径"},
            "start": {"type": "integer", "description": "从第几行开始，缺省 1"},
            "end": {"type": "integer", "description": "读到第几行"}}}}},
    {"type": "function", "function": {
        "name": "search", "description": f"用正则在项目里搜索，返回「路径:行号:内容」，最多 {MAX_HITS} 条。",
        "parameters": {"type": "object", "required": ["pattern"], "properties": {
            "pattern": {"type": "string", "description": "正则表达式"},
            "glob": {"type": "string", "description": "只搜匹配的路径，如 **/*.py"}}}}},
]


def _inside(root: Path, path: str) -> Path | str:
    """把模型给的路径解析成项目内的真实路径；不允许的返回一句说明。"""
    real_root = Path(root).resolve()
    raw = Path(str(path))
    try:
        real = (raw if raw.is_absolute() else real_root / raw).resolve()
        rel = real.relative_to(real_root)
    except (ValueError, OSError, RuntimeError):
        return "不允许读项目外的文件"
    if any(part.startswith(".") for part in rel.parts):
        return "不允许读以点开头的文件或目录"
    return real


def tool_read_file(root: Path, path: str, start: int = 1, end: int | None = None) -> str:
    real = _inside(root, path)
    if isinstance(real, str):
        return real
    if real.is_dir():
        return "这是一个目录，不是文件"
    if not real.is_file():
        return "没有这个文件"
    try:
        data = real.read_bytes()
    except OSError:
        return "这个文件读不了"
    if b"\0" in data[:8192]:
        return "这不是文本文件"
    lines = data.decode("utf-8", errors="replace").splitlines()
    try:
        first = max(1, int(start))
        last = len(lines) if end is None else min(len(lines), int(end))
    except (TypeError, ValueError):
        return "start 和 end 要是整数"
    last = min(last, first + MAX_READ_LINES - 1)
    body = [f"{n}: {lines[n - 1]}" for n in range(first, last + 1)]
    if last < len(lines):
        body.append(f"（只显示到第 {last} 行，这个文件共 {len(lines)} 行）")
    return "\n".join(body) if body else "（空）"


def tool_search(root: Path, pattern: str, glob: str = "**/*") -> str:
    try:
        rx = re.compile(str(pattern))
    except re.error:
        return "正则写得不对"
    want = _glob_re(str(glob or "**/*"))
    real_root = Path(root).resolve()
    hits: list[str] = []
    for base, dirs, names in os.walk(real_root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS)
        for name in sorted(names):
            p = Path(base, name)
            rel = p.relative_to(real_root).as_posix()
            if name.startswith(".") or p.is_symlink() or not want.match(rel):
                continue
            try:
                if p.stat().st_size > MAX_SEARCH_BYTES:
                    continue
                data = p.read_bytes()
            except OSError:
                continue
            if b"\0" in data[:8192]:
                continue
            for n, line in enumerate(data.decode("utf-8", errors="replace").splitlines(), 1):
                if rx.search(line):
                    if len(hits) == MAX_HITS:
                        return "\n".join(hits + [f"（只显示前 {MAX_HITS} 条，把条件写细一点再搜）"])
                    hits.append(f"{rel}:{n}:{line.strip()[:200]}")
    return "\n".join(hits) if hits else "没有找到"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None      # 不跟着跳转，免得把密钥带到别的地址


class ApiBackend:
    def __init__(self, base_url: str, model: str, api_key: str, max_turns: int = 12):
        self.base_url = (base_url or "").strip().rstrip("/")
        self.model = (model or "").strip()
        self._key = api_key or ""
        self.max_turns = max_turns
        parsed = urlparse(self.base_url)
        self.host = parsed.hostname or ""
        self._scheme_ok = parsed.scheme in ("http", "https") and bool(self.host)
        self.id = f"api:{self.host}:{self.model}"

    def __repr__(self) -> str:
        return f"ApiBackend({self.id})"

    def available(self) -> bool:
        return bool(self._scheme_ok and self.model and self._key)

    def _post(self, payload: dict, timeout: float) -> dict:
        req = urllib.request.Request(
            self.base_url + "/chat/completions", data=json.dumps(payload).encode("utf-8"), method="POST",
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self._key}"})
        try:
            with urllib.request.build_opener(_NoRedirect).open(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403):
                raise BackendError("failed", f"接口拒绝了密钥（{self.host} 返回 {e.code}）") from None
            if 300 <= e.code < 400:
                raise BackendError("failed", f"{self.host} 要跳转到别的地址，请直接填最终的接口地址") from None
            raise BackendError("failed", f"接口出错：{self.host} 返回 {e.code}") from None
        except (socket.timeout, TimeoutError):
            raise BackendError("timeout", f"接口 {self.host} 超时没有回应") from None
        except urllib.error.URLError as e:
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                raise BackendError("timeout", f"接口 {self.host} 超时没有回应") from None
            raise BackendError("failed", f"连不上接口 {self.host}") from None
        except ValueError:
            raise BackendError("bad_output", f"接口 {self.host} 返回的不是 JSON") from None

    def _run_tool(self, root: Path, call: dict) -> str:
        fn = call.get("function") or {}
        name = fn.get("name")
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except ValueError:
            args = None
        if name not in ("read_file", "search"):
            return "没有这个工具，只能用 read_file 和 search"
        if not isinstance(args, dict):
            return "参数不是合法的 JSON 对象"
        try:
            if name == "read_file":
                return tool_read_file(root, args.get("path", ""), args.get("start", 1), args.get("end"))
            return tool_search(root, args.get("pattern", ""), args.get("glob") or "**/*")
        except Exception:
            return "这次工具调用没有成功，换个参数再试"

    def analyze(self, *, prompt: str, schema: dict, cwd: Path, timeout_s: int) -> dict:
        if not self._scheme_ok:
            raise BackendError("failed", "接口地址要以 http:// 或 https:// 开头")
        if not self.available():
            raise BackendError("not_found", "接口还没配好：地址、模型名、密钥缺一不可")
        deadline = time.monotonic() + timeout_s
        ask = prompt + "\n\n最后只输出一个 JSON 对象，不要别的文字，结构必须符合：\n" + json.dumps(schema, ensure_ascii=False)
        messages: list[dict] = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": ask}]
        for _ in range(self.max_turns):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BackendError("timeout", f"接口 {self.host} 超过 {timeout_s} 秒没有查完")
            data = self._post({"model": self.model, "messages": messages, "tools": TOOLS}, remaining)
            try:
                message = data["choices"][0]["message"]
                calls = message.get("tool_calls") or []
            except (KeyError, IndexError, TypeError, AttributeError):
                raise BackendError("bad_output", f"接口 {self.host} 返回的结构不认识") from None
            if not calls:
                return extract_json(str(message.get("content") or ""))
            messages.append({"role": "assistant", "content": message.get("content"), "tool_calls": calls})
            for call in calls:
                call = call if isinstance(call, dict) else {}
                messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": self._run_tool(Path(cwd), call)})
        raise BackendError("bad_output", f"AI 读了 {self.max_turns} 轮代码还没给出结果")
