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


# 命令行工具几种常见失败的说法（都按小写比），换成使用者看得懂、知道下一步做什么的话
FAILURE_HINTS = [
    (("requires a newer version", "unexpected argument"), "{name} 版本太旧，服务端不让用了，请把 {name} 升级到最新版后再试。"),
    (("model_not_found", "model is not supported"), "{name} 里选的模型这个账号用不了，请在 {name} 里换一个能用的模型，或者在代码体检里另选一个 AI。"),
    (("sign in again", "401 unauthorized", "not logged in", "please run /login", "invalid api key"),
     "{name} 的登录失效了，请在终端里重新登录 {name} 后再试。"),
]


_running: set = set()       # 正在跑的命令行
_stopped: set = set()       # 其中被叫停的


def stop_running() -> None:
    """把正在跑的命令行连同它起的子进程马上结束。使用者点了停止时用，可以在信号处理里调。"""
    for proc in list(_running):
        _stopped.add(proc)
        _signal_tree(proc)


def _clean_env() -> dict:
    """命令行拿不到代码体检自己的环境变量——里面可能有自配接口的密钥。"""
    return {k: v for k, v in os.environ.items() if not k.startswith("CODE_ANALYZE_")}


def run_cli(argv: list[str], *, stdin: str, cwd: Path, timeout_s: int, name: str) -> str:
    """跑一个本机命令行，返回它的标准输出。超时或被叫停，就连同它起的子进程一起结束。"""
    if shutil.which(argv[0]) is None:
        raise BackendError("not_found", f"没找到 {name}")
    try:
        proc = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                cwd=str(cwd), start_new_session=True, env=_clean_env())
    except OSError as e:
        raise BackendError("not_found", f"{name} 启动不了：{e.strerror or e}") from None
    _running.add(proc)
    try:
        out, err = proc.communicate(stdin.encode("utf-8"), timeout=timeout_s)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        raise BackendError("timeout", f"{name} 超过 {timeout_s} 秒没有回应") from None
    except BaseException:
        _kill_tree(proc)
        raise
    finally:
        _running.discard(proc)
        was_stopped = proc in _stopped
        _stopped.discard(proc)
    if was_stopped:
        raise BackendError("stopped", "已停止")
    if proc.returncode != 0:
        # 有的命令行把出错原因印在标准输出里（Claude Code 的 JSON 输出就是），标准错误是空的
        tail = (err.decode("utf-8", errors="replace").strip() or out.decode("utf-8", errors="replace").strip())[-400:]
        for marks, hint in FAILURE_HINTS:
            if any(mark in tail.lower() for mark in marks):
                raise BackendError("failed", hint.format(name=name) + f"原话：{tail}")
        raise BackendError("failed", f"{name} 运行失败（退出码 {proc.returncode}）：{tail or '没有给出原因'}")
    return out.decode("utf-8", errors="replace")


def _signal_tree(proc: subprocess.Popen) -> None:
    try:
        if hasattr(os, "killpg"):
            os.killpg(proc.pid, signal.SIGKILL)
        else:  # pragma: no cover
            proc.kill()
    except OSError:
        pass


def _kill_tree(proc: subprocess.Popen) -> None:
    _signal_tree(proc)
    try:
        proc.communicate(timeout=5)
    except Exception:
        pass
