from __future__ import annotations

import json

import pytest

from code_analyze.ignore import add_ignore, load_ignores, remove_ignore


def test_ignore_needs_reason_and_round_trips(tmp_path):
    with pytest.raises(ValueError):
        add_ignore(tmp_path, "abc", "  ", "G3", "b.py")
    add_ignore(tmp_path, "abc", "  上一层统一重试了 ", "G3", "b.py")
    got = load_ignores(tmp_path)["abc"]
    assert (got["reason"], got["item"], got["file"]) == ("上一层统一重试了", "G3", "b.py") and got["at"]
    assert remove_ignore(tmp_path, "abc") and load_ignores(tmp_path) == {}
    assert remove_ignore(tmp_path, "abc") is False


def test_file_is_sorted_and_readable_for_diffs(tmp_path):
    add_ignore(tmp_path, "zzz", "原因一", "G3", "b.py")
    add_ignore(tmp_path, "aaa", "原因二", "A1", "a.py")
    add_ignore(tmp_path, "zzz", "改了原因", "G3", "b.py")
    text = (tmp_path / "ignore.json").read_text(encoding="utf-8")
    assert [e["fingerprint"] for e in json.loads(text)["ignored"]] == ["aaa", "zzz"]
    assert "改了原因" in text and "原因一" not in text and text.count("\n") > 5


def test_missing_or_broken_file_is_empty(tmp_path):
    assert load_ignores(tmp_path / "nope") == {}
    (tmp_path / "ignore.json").write_text("{broken")
    assert load_ignores(tmp_path) == {}
