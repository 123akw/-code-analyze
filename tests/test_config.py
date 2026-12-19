from __future__ import annotations

import pytest

from code_analyze.config import Config, ConfigError, load_config


def test_defaults_without_file(tmp_path):
    cfg = load_config(tmp_path)
    assert cfg == Config() and cfg.chunk_max_lines == 1200 and cfg.churn_days == 90


def test_overrides(tmp_path):
    (tmp_path / "config.json").write_text('{"chunk_max_lines": 300, "alert_entrypoints": ["notify"], "health": {"ccn": [[12, 5]]}}')
    cfg = load_config(tmp_path)
    assert cfg.chunk_max_lines == 300 and cfg.alert_entrypoints == ["notify"]
    assert cfg.health["ccn"] == [[12, 5]] and cfg.health["lines"] == Config().health["lines"]


def test_unknown_config_key(tmp_path):
    (tmp_path / "config.json").write_text('{"chunk_max_line": 9}')
    with pytest.raises(ConfigError, match="chunk_max_line"):
        load_config(tmp_path)


def test_bad_json_and_wrong_type(tmp_path):
    (tmp_path / "config.json").write_text("{not json")
    with pytest.raises(ConfigError, match="第 1 行"):
        load_config(tmp_path)
    (tmp_path / "config.json").write_text('{"chunk_max_lines": "many"}')
    with pytest.raises(ConfigError, match="chunk_max_lines"):
        load_config(tmp_path)
    (tmp_path / "config.json").write_text('{"health": {"nope": 1}}')
    with pytest.raises(ConfigError, match="nope"):
        load_config(tmp_path)
