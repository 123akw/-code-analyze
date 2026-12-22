from __future__ import annotations

import fnmatch
import http.client
import json
import os
import socket
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

from code_analyze.backend import BackendError, extract_json, interruptible
from code_analyze.files import _glob_re, language_of
from code_analyze.gitio import run_git, tracked_paths

__all__ = ["ApiBackend", "extract_json", "tool_read_file", "tool_search"]

MAX_READ_LINES = 400
MAX_HITS = 50
MAX_SEARCH_BYTES = 1_000_000
MAX_LINE_CHARS = 500
BUSY = (429, 502, 503, 504)     # 接口忙或者临时不可用：等一下再试
TRIES = 3
RETRY_WAIT_S = 3
# 看名字就像放密钥的文件：不读、不搜，不管 git 有没有忽略它
SECRET_NAMES = ("*.pem", "*.key", "*.p12", "*.pfx", "*.jks", "*.keystore", "id_rsa*", "id_dsa*", "id_ecdsa*", "id_ed25519*", "*.env", "env.*")
SECRET_WORDS = ("secret", "credential", "password", "passwd", "apikey", "api_key", "private_key")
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
        "name": "search", "description": f"在项目里按文字搜索（不是正则，区分大小写），返回「路径:行号:内容」，最多 {MAX_HITS} 条。",
        "parameters": {"type": "object", "required": ["pattern"], "properties": {
            "pattern": {"type": "string", "description": "要找的文字；想找几个词中的任意一个，用 | 分开，如 notify(|send_alert("},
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


def _looks_secret(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1].lower()
    if any(fnmatch.fnmatchcase(name, pat) for pat in SECRET_NAMES):
        return True
    return language_of(rel) is None and any(word in name for word in SECRET_WORDS)     # 源码文件不按名字拦


def _git_ignored(root: Path, rel: str) -> bool:
    r = run_git(root, "check-ignore", "-q", "--", rel)
    return r is not None and r.returncode == 0


def tool_read_file(root: Path, path: str, start: int = 1, end: int | None = None) -> str:
    real = _inside(root, path)
    if isinstance(real, str):
        return real
    if real.is_dir():
        return "这是一个目录，不是文件"
    if not real.is_file():
        return "没有这个文件"
    real_root = Path(root).resolve()
    rel = real.relative_to(real_root).as_posix()
    if _looks_secret(rel):
        return "这个文件看起来是放密钥的，不读"
    if _git_ignored(real_root, rel):
        return "这个文件被 git 忽略了，不读"
    try:
        if real.stat().st_size > MAX_SEARCH_BYTES:
            return "这个文件太大了，不读"
        data = real.read_bytes()
    except OSError:
        return "这个文件读不了"
    if b"\0" in data[:8192]:
        return "这不是文本文件"
    lines = [line if len(line) <= MAX_LINE_CHARS else line[:MAX_LINE_CHARS] + "…（这一行太长，后面省略）"
             for line in data.decode("utf-8", errors="replace").split("\n")]
    if lines and lines[-1] == "":
        lines.pop()                 # 和引擎别处数行的办法一致：按 \n 分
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
    # 当普通文字找，不当正则：模型给的正则没法限时，一个写坏的就能把整次深查卡死
    words = [w for w in (part.strip() for part in str(pattern).split("|")) if w]
    if not words:
        return "要搜什么？给一个词"
    want = _glob_re(str(glob or "**/*"))
    real_root = Path(root).resolve()
    paths = tracked_paths(real_root)            # 只搜 git 没忽略的文件；不是 git 仓库时整个目录都算
    if paths is None:
        paths = []
        for base, dirs, names in os.walk(real_root):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
            paths += [Path(base, name).relative_to(real_root).as_posix() for name in names]
    hits: list[str] = []
    for rel in sorted(set(paths)):
        parts = rel.split("/")
        if any(part.startswith(".") or part in SKIP_DIRS for part in parts) or _looks_secret(rel) or not want.match(rel):
            continue
        p = real_root / rel
        try:
            if p.is_symlink() or not p.is_file() or p.stat().st_size > MAX_SEARCH_BYTES:
                continue
            data = p.read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue
        for n, line in enumerate(data.decode("utf-8", errors="replace").split("\n"), 1):
            if any(word in line for word in words):
                if len(hits) == MAX_HITS:
                    return "\n".join(hits + [f"（只显示前 {MAX_HITS} 条，把条件写细一点再搜）"])
                hits.append(f"{rel}:{n}:{line.strip()[:200]}")
    return "\n".join(hits) if hits else "没有找到"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None      # 不跟着跳转，免得把密钥带到别的地址


class _Busy(BackendError):
    pass


class ApiBackend:
    def __init__(self, base_url: str, model: str, api_key: str, max_turns: int = 12):
        self.base_url = (base_url or "").strip().rstrip("/")
        self.model = (model or "").strip()
        self._key = api_key or ""
        self.max_turns = max_turns
        parsed = urlparse(self.base_url)
        self.host = parsed.hostname or ""
        self._scheme_ok = parsed.scheme in ("http", "https") and bool(self.host)
        self.id = f"api:{self.model}"            # 会写进要提交的 state.json，不带主机名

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
            kind = _Busy if e.code in BUSY else BackendError
            raise kind("failed", f"接口出错：{self.host} 返回 {e.code}{self._said(e)}") from None
        except (socket.timeout, TimeoutError):
            raise BackendError("timeout", f"接口 {self.host} 超时没有回应") from None
        except urllib.error.URLError as e:
            if isinstance(e.reason, (socket.timeout, TimeoutError)):
                raise BackendError("timeout", f"接口 {self.host} 超时没有回应") from None
            raise BackendError("failed", f"连不上接口 {self.host}") from None
        except ValueError:
            raise BackendError("bad_output", f"接口 {self.host} 返回的不是 JSON") from None
        except (OSError, http.client.HTTPException):
            raise BackendError("failed", f"和接口 {self.host} 的连接中途断了") from None

    def _said(self, e: urllib.error.HTTPError) -> str:
        """接口自己说的原因，截短；万一里面带着密钥就抹掉。"""
        try:
            error = json.loads(e.read(20_000).decode("utf-8", errors="replace")).get("error")
        except (ValueError, OSError, AttributeError, http.client.HTTPException):
            return ""
        text = error.get("message") if isinstance(error, dict) else error
        return f"：{text.replace(self._key, '***')[:200]}" if isinstance(text, str) and text else ""

    def _ask(self, payload: dict, deadline: float, timeout_s: int) -> dict:
        for left in range(TRIES - 1, -1, -1):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise BackendError("timeout", f"接口 {self.host} 超过 {timeout_s} 秒没有查完")
            try:
                return self._post(payload, remaining)
            except _Busy:
                wait = RETRY_WAIT_S * (TRIES - left)
                if not left or wait >= deadline - time.monotonic():      # 等不起了就把接口说的原因报出去，不改说成超时
                    raise
                time.sleep(wait)
        raise AssertionError("到不了这里")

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
        except BackendError:        # 被叫停
            raise
        except Exception:
            return "这次工具调用没有成功，换个参数再试"

    def analyze(self, *, prompt: str, schema: dict, cwd: Path, timeout_s: int) -> dict:
        if not self._scheme_ok:
            raise BackendError("failed", "接口地址要以 http:// 或 https:// 开头")
        if not self.available():
            raise BackendError("not_found", "接口还没配好：地址、模型名、密钥缺一不可")
        with interruptible():
            return self._converse(prompt, schema, Path(cwd), timeout_s)

    def _converse(self, prompt: str, schema: dict, root: Path, timeout_s: int) -> dict:
        deadline = time.monotonic() + timeout_s
        ask = prompt + "\n\n最后只输出一个 JSON 对象，不要别的文字，结构必须符合：\n" + json.dumps(schema, ensure_ascii=False)
        messages: list[dict] = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": ask}]
        for _ in range(self.max_turns):
            data = self._ask({"model": self.model, "messages": messages, "tools": TOOLS}, deadline, timeout_s)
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
                messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": self._run_tool(root, call)})
        raise BackendError("bad_output", f"AI 读了 {self.max_turns} 轮代码还没给出结果")
