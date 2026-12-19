from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass

from code_analyze.backend import Backend, _kill_tree
from code_analyze.backend.api import ApiBackend
from code_analyze.backend.claude_code import ClaudeCodeBackend
from code_analyze.backend.codex import CodexBackend

VERSION_TIMEOUT_S = 5
NAMES = {"claude-code": "Claude Code", "codex": "Codex", "api": "自配接口"}


class NoBackend(Exception):
    pass


@dataclass(frozen=True)
class BackendInfo:
    id: str          # "claude-code" | "codex" | "api"
    found: bool
    version: str


def _binary(env: dict, override: str, default: str) -> str | None:
    return shutil.which(env.get(override) or default, path=env.get("PATH", ""))


def _version(binary: str | None) -> str | None:
    """只看命令能不能运行、报什么版本；不读也不动它的登录信息和配置。"""
    if binary is None:
        return None
    try:
        proc = subprocess.Popen([binary, "--version"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError:
        return None
    try:
        out, _ = proc.communicate(timeout=VERSION_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        _kill_tree(proc)
        return None
    if proc.returncode != 0:
        return None
    lines = out.decode("utf-8", errors="replace").strip().splitlines()
    return lines[0].strip() if lines else ""


def _api(env: dict) -> ApiBackend:
    return ApiBackend(env.get("CODE_ANALYZE_API_BASE_URL", ""), env.get("CODE_ANALYZE_MODEL", ""), env.get("CODE_ANALYZE_API_KEY", ""))


def _probe(env: dict) -> dict:
    claude = _binary(env, "CODE_ANALYZE_CLAUDE_BIN", "claude")
    codex = _binary(env, "CODE_ANALYZE_CODEX_BIN", "codex")
    return {"claude-code": (claude, _version(claude)), "codex": (codex, _version(codex))}


def _infos(env: dict, probed: dict) -> list[BackendInfo]:
    out = [BackendInfo(key, version is not None, version or "") for key, (_, version) in probed.items()]
    return out + [BackendInfo("api", _api(env).available(), "")]


def detect(env: dict) -> list[BackendInfo]:
    return _infos(env, _probe(env))


def pick(choice: str, env: dict) -> Backend:
    choice = choice or "auto"
    if choice not in ("auto", *NAMES):
        raise NoBackend(f"不认识的 AI 选项：{choice}。可以填 auto、claude-code、codex、api")
    probed = _probe(env)
    found = {i.id: i.found for i in _infos(env, probed)}
    if choice == "auto":
        choice = next((key for key in NAMES if found[key]), "")
        if not choice:
            raise NoBackend("没有可用的 AI：这台机器上没找到 Claude Code 和 Codex，也还没配置接口")
        model = None      # 给接口配的型号，不该被自动选中的命令行拿去用
    else:
        model = env.get("CODE_ANALYZE_MODEL") or None
        if not found[choice]:
            raise NoBackend("接口还没配好：地址、模型名、密钥缺一不可" if choice == "api" else f"没找到 {NAMES[choice]}，或者它运行不了")
    # 专门给这个命令行选的模型优先；按名字选时才退回通用的 CODE_ANALYZE_MODEL
    if choice == "claude-code":
        return ClaudeCodeBackend(binary=probed["claude-code"][0], model=env.get("CODE_ANALYZE_CLAUDE_MODEL") or model)
    if choice == "codex":
        return CodexBackend(binary=probed["codex"][0], model=env.get("CODE_ANALYZE_CODEX_MODEL") or model)
    return _api(env)
