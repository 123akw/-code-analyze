from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
from pathlib import Path

try:
    from typing import Protocol
except ImportError:  # pragma: no cover
    Protocol = object  # type: ignore


class BackendError(Exception):
    """kind: not_found | timeout | bad_output | failed。信息是给人看的中文。"""

    def __init__(self, kind: str, message: str = ""):
        super().__init__(message or kind)
        self.kind = kind


class Backend(Protocol):
    id: str

    def available(self) -> bool: ...

    def analyze(self, *, prompt: str, schema: dict, cwd: Path, timeout_s: int) -> dict: ...


def extract_json(text: str) -> dict:
    """从一段回答里取出第一个完整的 JSON 对象。"""
    decoder = json.JSONDecoder()
    start = text.find("{")
    while start != -1:
        try:
            value, _ = decoder.raw_decode(text, start)
        except ValueError:
            value = None
        if isinstance(value, dict):
            return value
        start = text.find("{", start + 1)
    raise BackendError("bad_output", "AI 的回答里没有找到结果")


# 命令行工具说「登录失效」时的几种说法（都按小写比）
LOGIN_MARKS = ("sign in again", "401 unauthorized", "not logged in", "please run /login", "invalid api key")


def run_cli(argv: list[str], *, stdin: str, cwd: Path, timeout_s: int, name: str) -> str:
    """跑一个本机命令行，返回它的标准输出。超时就连同它起的子进程一起结束。"""
    if shutil.which(argv[0]) is None:
        raise BackendError("not_found", f"没找到 {name}")
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                cwd=str(cwd), start_new_session=True)
    except OSError as e:
        raise BackendError("not_found", f"{name} 启动不了：{e.strerror or e}") from None
    try:
        out, err = proc.communicate(stdin.encode("utf-8"), timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        raise BackendError("timeout", f"{name} 超过 {timeout_s} 秒没有回应") from None
    except BaseException:
        _kill_tree(proc)
        raise
    if proc.returncode != 0:
        tail = err.decode("utf-8", errors="replace").strip()[-400:]
        if any(mark in tail.lower() for mark in LOGIN_MARKS):
            raise BackendError("failed", f"{name} 的登录失效了，请在终端里重新登录 {name} 后再试。原话：{tail}")
        raise BackendError("failed", f"{name} 运行失败（退出码 {proc.returncode}）：{tail or '没有给出原因'}")
    return out.decode("utf-8", errors="replace")


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if hasattr(os, "killpg"):
            os.killpg(proc.pid, signal.SIGKILL)
        else:  # pragma: no cover
            proc.kill()
    except OSError:
        pass
    try:
        proc.communicate(timeout=5)
    except Exception:
        pass
