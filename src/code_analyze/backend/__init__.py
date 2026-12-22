from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
from contextlib import contextmanager
from pathlib import Path

try:
    from typing import Protocol
except ImportError:  # pragma: no cover
    Protocol = object  # type: ignore


class BackendError(Exception):
    """kind: not_found | timeout | bad_output | failed | stopped。信息是给人看的中文。"""

    def __init__(self, kind: str, message: str = ""):
        super().__init__(message or kind)
        self.kind = kind


class Backend(Protocol):
    id: str

    def available(self) -> bool: ...

    def analyze(self, *, prompt: str, schema: dict, cwd: Path, timeout_s: int) -> dict: ...


def extract_json(text: str) -> dict:
    """从一段回答里取出结果。先认带 findings 的那个对象——前面的说明文字里可能引用了 `{}` 这样的代码；都没有才用第一个。"""
    decoder, first, at = json.JSONDecoder(), None, text.find("{")
    while at != -1:
        try:
            value, end = decoder.raw_decode(text, at)
        except ValueError:
            end = at + 1
        else:
            if "findings" in value:
                return value
            first = value if first is None else first
        at = text.find("{", end)
    if first is not None:
        return first
    raise BackendError("bad_output", "AI 的回答里没有找到结果")


# 命令行工具几种常见失败的说法（都按小写比），换成使用者看得懂、知道下一步做什么的话
FAILURE_HINTS = [
    (("requires a newer version", "unexpected argument"), "{name} 版本太旧，服务端不让用了，请把 {name} 升级到最新版后再试。"),
    (("model_not_found", "model is not supported"), "{name} 里选的模型这个账号用不了，请在 {name} 里换一个能用的模型，或者在代码体检里另选一个 AI。"),
    (("sign in again", "401 unauthorized", "not logged in", "please run /login", "invalid api key"),
     "{name} 的登录失效了，请在终端里重新登录 {name} 后再试。"),
    (("usage limit", "session limit", "weekly limit", "rate limit", "quota", "credit balance is too low"),
     "{name} 的额度用完了，等额度恢复后再接着查，或者在代码体检里另选一个 AI。"),
]


def explain_failure(name: str, said: str) -> str:
    """把命令行说的失败原因变成一句看得懂的话，后面附上原话。"""
    said = said.strip()[-400:]
    for marks, hint in FAILURE_HINTS:
        if any(mark in said.lower() for mark in marks):
            return hint.format(name=name) + f"原话：{said}"
    return ""


def _reason_in(out: str) -> str:
    """Claude Code 出错时把一整个 JSON 印在标准输出里，真正的原因只是其中的 result 一项。"""
    try:
        result = json.loads(out).get("result")
    except (ValueError, AttributeError):
        return out
    return result if isinstance(result, str) and result.strip() else out


_running: set = set()       # 正在跑的命令行
_stopped: set = set()       # 其中被叫停的
_waiting = False            # 主线程正等着接口回话，叫停时要当场打断


@contextmanager
def interruptible():
    """这段里没有子进程可杀（在等网络），叫停就直接在主线程里抛 stopped。"""
    global _waiting
    _waiting = True
    try:
        yield
    finally:
        _waiting = False


def stop_running() -> None:
    """马上停下手上这一块：结束正在跑的命令行和它起的子进程，或者打断正在等的接口。使用者点了停止时用，在主线程的信号处理里调。"""
    global _waiting
    for proc in list(_running):
        _stopped.add(proc)
        _signal_tree(proc)
    if _waiting:
        _waiting = False
        raise BackendError("stopped", "已停止")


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
        # 有的命令行把出错原因印在标准输出里（Claude Code 就是），标准错误是空的
        said = err.decode("utf-8", errors="replace").strip() or _reason_in(out.decode("utf-8", errors="replace").strip())
        raise BackendError("failed", explain_failure(name, said) or f"{name} 运行失败（退出码 {proc.returncode}）：{said[-400:] or '没有给出原因'}")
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
