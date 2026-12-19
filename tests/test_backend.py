from __future__ import annotations

import time
from pathlib import Path

import pytest

from code_analyze.backend import BackendError, extract_json
from code_analyze.backend.claude_code import ClaudeCodeBackend
from code_analyze.validate import FINDINGS_SCHEMA

from conftest import kind_of, script

FIXTURES = Path(__file__).parent / "fixtures"


def test_argv_is_read_only():
    argv = ClaudeCodeBackend().build_argv({"type": "object"})
    tools = argv[argv.index("--tools") + 1:][:3]
    assert sorted(tools) == ["Glob", "Grep", "Read"]
    assert not {"Bash", "Edit", "Write"} & set(argv)
    assert "--no-session-persistence" in argv and "--strict-mcp-config" in argv
    # 实测（2026-12-19，Claude Code 2.1.348）：这两个参数让使用者自己的设置、插件、钩子和技能不参与，订阅登录照常可用
    assert "--restricted" in argv and "--disable-slash-commands" in argv
    assert argv[argv.index("--output-format") + 1] == "json" and "-p" in argv
    assert argv[argv.index("--json-schema") + 1] == '{"type": "object"}'


def test_model_goes_into_argv_and_id():
    assert ClaudeCodeBackend().id == "claude-code:default"
    b = ClaudeCodeBackend(model="some-model")
    argv = b.build_argv({})
    assert b.id == "claude-code:some-model" and argv[argv.index("--model") + 1] == "some-model"


def test_not_found():
    b = ClaudeCodeBackend(binary="definitely-not-a-binary")
    assert b.available() is False
    with pytest.raises(BackendError) as e:
        b.analyze(prompt="x", schema={}, cwd=Path("."), timeout_s=5)
    assert e.value.kind == "not_found"


def test_timeout_and_bad_output(tmp_path):
    slow = script(tmp_path, "sleep 5", "slow")
    junk = script(tmp_path, "echo not-json", "junk")
    started = time.monotonic()
    assert kind_of(ClaudeCodeBackend(binary=slow), timeout_s=1) == "timeout"
    assert time.monotonic() - started < 4          # 超时后不等子进程自己结束
    assert kind_of(ClaudeCodeBackend(binary=junk), timeout_s=5) == "bad_output"


def test_nonzero_exit_is_failed_with_reason(tmp_path):
    bad = script(tmp_path, "echo 'not logged in' >&2; exit 3")
    with pytest.raises(BackendError) as e:
        ClaudeCodeBackend(binary=bad).analyze(prompt="x", schema={}, cwd=tmp_path, timeout_s=5)
    assert e.value.kind == "failed" and "not logged in" in str(e.value)


def test_prompt_goes_through_stdin_and_runs_in_cwd(tmp_path):
    out = tmp_path / "seen"
    out.mkdir()
    cli = script(tmp_path, f'cat > "{out}/stdin.txt"; pwd > "{out}/cwd.txt"; echo "$@" > "{out}/argv.txt"; '
                           'echo \'{"structured_output": {"findings": []}}\'')
    work = tmp_path / "proj"
    work.mkdir()
    got = ClaudeCodeBackend(binary=cli).analyze(prompt="秘密提示词", schema={}, cwd=work, timeout_s=5)
    assert got == {"findings": []}
    assert (out / "stdin.txt").read_text() == "秘密提示词"
    assert "秘密提示词" not in (out / "argv.txt").read_text()
    assert Path((out / "cwd.txt").read_text().strip()).resolve() == work.resolve()


def test_parse_real_envelope():
    out = ClaudeCodeBackend.parse_envelope((FIXTURES / "claude_envelope.json").read_text())
    assert [f["item"] for f in out["findings"]] == ["G1"] and out["findings"][0]["line"] == 5
    assert set(out["findings"][0]) == set(FINDINGS_SCHEMA["properties"]["findings"]["items"]["required"])


def test_parse_envelope_falls_back_to_result_text_and_reports_errors():
    assert ClaudeCodeBackend.parse_envelope('{"result": "好的：\\n```json\\n{\\"findings\\": []}\\n```"}') == {"findings": []}
    for bad, kind in (('{"is_error": true, "result": "额度用完了"}', "failed"), ('{"result": "我觉得没问题"}', "bad_output"), ("[1, 2]", "bad_output")):
        with pytest.raises(BackendError) as e:
            ClaudeCodeBackend.parse_envelope(bad)
        assert e.value.kind == kind
    with pytest.raises(BackendError, match="额度用完了"):
        ClaudeCodeBackend.parse_envelope('{"is_error": true, "result": "额度用完了"}')


def test_extract_json():
    assert extract_json('好的：\n```json\n{"findings": []}\n```') == {"findings": []}
    assert extract_json('前面 {"a": {"b": "}"}} 后面 {"c": 1}') == {"a": {"b": "}"}}
    with pytest.raises(BackendError):
        extract_json("没有对象")
