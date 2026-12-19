from __future__ import annotations

import pytest

from code_analyze.config import Config
from code_analyze.files import TargetError, list_source_files, resolve_target

from conftest import git


def test_skips_binary_minified_and_survives_bad_encoding(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "bin.py").write_bytes(b"\x00\x01\x02")
    (tmp_path / "min.js").write_text("a=1;" * 3000)
    (tmp_path / "latin.py").write_bytes("s = 'caf\xe9'\n".encode("latin-1"))
    (tmp_path / "empty.py").write_text("")
    paths = [f.path for f in list_source_files(tmp_path, Config())]
    assert paths == ["a.py", "empty.py", "latin.py"]


def test_paths_with_space_and_cjk(tmp_path):
    d = tmp_path / "我的 模块"
    d.mkdir()
    (d / "b.py").write_text("y = 2\n")
    assert [f.path for f in resolve_target(tmp_path, "我的 模块", Config())] == ["我的 模块/b.py"]


def test_resolve_target_rejects_outside_root(tmp_path):
    with pytest.raises(TargetError):
        resolve_target(tmp_path, "../x.py", Config())
    with pytest.raises(TargetError):
        resolve_target(tmp_path, "nope.py", Config())


def test_symlinks_are_not_followed(tmp_path):
    outside = tmp_path / "outside.py"
    outside.write_text("secret = 1\n")
    root = tmp_path / "proj"
    root.mkdir()
    (root / "a.py").write_text("x = 1\n")
    (root / "link.py").symlink_to(outside)
    assert [f.path for f in list_source_files(root, Config())] == ["a.py"]
    with pytest.raises(TargetError):
        resolve_target(root, "link.py", Config())


def test_git_ignored_excluded_untracked_included_and_default_excludes(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / ".gitignore").write_text("gen/\n")
    for rel in ("a.py", "gen/out.py", "node_modules/x/i.js", "new.ts", "notes.txt", "sub/c.go"):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x = 1\n")
    git(tmp_path, "add", "a.py", ".gitignore")
    git(tmp_path, "commit", "-q", "-m", "c")
    fs = list_source_files(tmp_path, Config())
    assert [f.path for f in fs] == ["a.py", "new.ts", "sub/c.go"]
    assert [f.language for f in fs] == ["python", "typescript", "go"]
    assert fs[0].lines == 1 and len(fs[0].digest) == 64


def test_without_git_skips_dot_dirs(tmp_path):
    for rel in ("a.py", ".hidden/b.py"):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x = 1\n")
    assert [f.path for f in list_source_files(tmp_path, Config())] == ["a.py"]


def test_resolve_single_file_and_non_source(tmp_path):
    (tmp_path / "a.py").write_text("x = 1\n")
    (tmp_path / "notes.txt").write_text("hi\n")
    assert [f.path for f in resolve_target(tmp_path, "a.py", Config())] == ["a.py"]
    with pytest.raises(TargetError):
        resolve_target(tmp_path, "notes.txt", Config())
