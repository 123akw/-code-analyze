from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import pytest

from code_analyze.files import SourceFile


def make_sf(root: Path, rel: str, text: str, language: str = "") -> SourceFile:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return SourceFile(path=rel, abs=p, language=language, lines=text.count("\n"), digest=hashlib.sha256(text.encode()).hexdigest())


def git(root: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", *args],
                          check=True, capture_output=True, text=True).stdout


@pytest.fixture
def git_repo(tmp_path: Path) -> Path:
    git(tmp_path, "init", "-q")
    for n in range(3):
        (tmp_path / "a.py").write_text(f"x = {n}\n")
        if n == 0:
            (tmp_path / "b.py").write_text("y = 1\n")
        git(tmp_path, "add", "-A")
        git(tmp_path, "commit", "-q", "-m", f"c{n}")
    return tmp_path


def script(tmp_path: Path, body: str, name: str = "fake-cli") -> str:
    """造一个可执行的假命令，返回它的路径。"""
    p = tmp_path / "bin" / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("#!/bin/sh\n" + body + "\n")
    p.chmod(0o755)
    return str(p)


def kind_of(backend, timeout_s: int = 5, cwd: Path | None = None) -> str:
    from code_analyze.backend import BackendError

    with pytest.raises(BackendError) as e:
        backend.analyze(prompt="x", schema={}, cwd=cwd or Path("."), timeout_s=timeout_s)
    return e.value.kind


@pytest.fixture
def sf(tmp_path: Path):
    """造一个有 N 行的源文件。"""
    def make(lines: int, rel: str = "big.py") -> SourceFile:
        return make_sf(tmp_path, rel, "".join(f"line_{i} = {i}\n" for i in range(1, lines + 1)))
    return make
