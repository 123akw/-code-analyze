from __future__ import annotations

import time
from pathlib import Path

import pytest

import code_analyze.backend.select as select
from code_analyze.backend.select import NoBackend, detect, pick


class FakeBins:
    def __init__(self, tmp_path: Path):
        self.tmp = tmp_path
        self.env = self._env({"claude": "echo '2.1.0 (Claude Code)'", "codex": "echo 'codex-cli 0.1.2'"}, "all")

    def _env(self, bodies: dict, name: str) -> dict:
        d = self.tmp / name
        d.mkdir(parents=True, exist_ok=True)
        for cmd, body in bodies.items():
            p = d / cmd
            p.write_text("#!/bin/sh\n" + body + "\n")
            p.chmod(0o755)
        return {"PATH": str(d)}

    def without(self, *names: str) -> dict:
        bodies = {"claude": "echo '2.1.0 (Claude Code)'", "codex": "echo 'codex-cli 0.1.2'"}
        return self._env({k: v for k, v in bodies.items() if k not in names}, "without-" + "-".join(names))

    def with_bodies(self, **bodies: str) -> dict:
        return self._env(bodies, "custom-" + "-".join(sorted(bodies)))


@pytest.fixture
def fake_bins(tmp_path):
    return FakeBins(tmp_path)


API = {"CODE_ANALYZE_API_BASE_URL": "http://h/v1", "CODE_ANALYZE_MODEL": "m", "CODE_ANALYZE_API_KEY": "k"}


def test_detect_order_and_versions(fake_bins):
    infos = detect(fake_bins.env)
    assert [(i.id, i.found) for i in infos] == [("claude-code", True), ("codex", True), ("api", False)]
    assert [i.version for i in infos] == ["2.1.0 (Claude Code)", "codex-cli 0.1.2", ""]


def test_detect_nothing(fake_bins):
    assert [(i.id, i.found) for i in detect(fake_bins.without("claude", "codex"))] == [("claude-code", False), ("codex", False), ("api", False)]
    assert [i.found for i in detect({})] == [False, False, False]


def test_api_needs_all_three_and_a_real_url(fake_bins):
    none = fake_bins.without("claude", "codex")
    assert detect({**none, **API})[2].found is True
    for missing in API:
        assert detect({**none, **{k: v for k, v in API.items() if k != missing}})[2].found is False
    assert detect({**none, **API, "CODE_ANALYZE_API_BASE_URL": "h/v1"})[2].found is False


def test_auto_prefers_claude_then_codex_then_api(fake_bins):
    assert pick("auto", fake_bins.env).id.startswith("claude-code")
    assert pick("auto", fake_bins.without("claude")).id.startswith("codex")
    env = {**fake_bins.without("claude", "codex"), **API}
    assert pick("auto", env).id == "api:h:m"


def test_named_choice_never_falls_back(fake_bins):
    with pytest.raises(NoBackend, match="Codex"):
        pick("codex", fake_bins.without("codex"))
    with pytest.raises(NoBackend, match="Claude Code"):
        pick("claude-code", fake_bins.without("claude"))
    with pytest.raises(NoBackend, match="接口"):
        pick("api", fake_bins.env)
    with pytest.raises(NoBackend, match="gemini"):
        pick("gemini", fake_bins.env)


def test_nothing_available(fake_bins):
    with pytest.raises(NoBackend):
        pick("auto", fake_bins.without("claude", "codex"))


def test_model_only_reaches_a_backend_chosen_by_name(fake_bins):
    env = {**fake_bins.env, "CODE_ANALYZE_MODEL": "my-api-model"}
    assert pick("auto", env).id == "claude-code:default"          # 给接口配的型号不会被自动选中的命令行拿去用
    assert pick("claude-code", env).id == "claude-code:my-api-model"
    assert pick("codex", env).id == "codex:my-api-model"


def test_custom_binary_paths(fake_bins, tmp_path):
    other = tmp_path / "elsewhere" / "my claude"
    other.parent.mkdir()
    other.write_text("#!/bin/sh\necho '9.9.9'\n")
    other.chmod(0o755)
    env = {**fake_bins.without("claude", "codex"), "CODE_ANALYZE_CLAUDE_BIN": str(other)}
    assert detect(env)[0] == select.BackendInfo("claude-code", True, "9.9.9")
    assert pick("auto", env).binary == str(other)


def test_broken_binary_counts_as_not_found(fake_bins):
    env = fake_bins.with_bodies(claude="exit 1", codex="echo 'codex-cli 0.1.2'")
    assert [i.found for i in detect(env)][:2] == [False, True]
    assert pick("auto", env).id.startswith("codex")


def test_hanging_version_check_is_cut_off(fake_bins, monkeypatch):
    monkeypatch.setattr(select, "VERSION_TIMEOUT_S", 1)
    env = fake_bins.with_bodies(claude="/bin/sleep 60")
    started = time.monotonic()
    assert detect(env)[0].found is False
    assert time.monotonic() - started < 4


def test_each_cli_has_its_own_model_setting(fake_bins):
    # 用户 2026-12-19：用 Claude Code、Codex 时也要能自己选模型
    env = {**fake_bins.env, "CODE_ANALYZE_CLAUDE_MODEL": "opus", "CODE_ANALYZE_CODEX_MODEL": "some-codex-model"}
    assert pick("auto", env).id == "claude-code:opus"                 # 自动选中时也生效
    assert pick("claude-code", env).id == "claude-code:opus"
    assert pick("codex", env).id == "codex:some-codex-model"
    # 各管各的：给接口配的模型名盖不过专门给这个命令行选的
    assert pick("claude-code", {**env, "CODE_ANALYZE_MODEL": "my-api-model"}).id == "claude-code:opus"
    assert pick("auto", {**fake_bins.env, "CODE_ANALYZE_CODEX_MODEL": "x"}).id == "claude-code:default"
