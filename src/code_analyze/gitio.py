"""所有对 git 的调用都走这里，只读。"""
from __future__ import annotations

import subprocess
from pathlib import Path

# 被检查的仓库可以在自己的 .git/config 里写一条命令，让 git 列文件时顺手执行；一律不让它跑
_SAFE = ("-c", "core.fsmonitor=false", "-c", "core.quotepath=false", "-c", "log.showSignature=false")


def run_git(root: Path, *args: str, timeout: int = 30) -> subprocess.CompletedProcess | None:
    """跑一条只读的 git 命令。没有 git、超时返回 None；git 自己说不行时看 returncode。"""
    try:
        return subprocess.run(["git", "-C", str(root), *_SAFE, *args], capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def git_output(root: Path, *args: str, timeout: int = 30) -> bytes | None:
    """同上，只要输出；没跑成就是 None。"""
    r = run_git(root, *args, timeout=timeout)
    return r.stdout if r is not None and r.returncode == 0 else None


def tracked_paths(root: Path) -> list[str] | None:
    """git 知道的、没被忽略的文件（相对 root）；不是 git 仓库时是 None。"""
    out = git_output(root, "ls-files", "-co", "--exclude-standard", "-z", timeout=60)
    return None if out is None else [p for p in out.decode("utf-8", errors="surrogateescape").split("\0") if p]
