from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from code_analyze.backend import BackendError
from code_analyze.backend.codex import CodexBackend

from conftest import kind_of, script

FIXTURE = Path(__file__).parent / "fixtures" / "codex_last_message.json"
FIND_OUT = 'while [ $# -gt 0 ]; do case "$1" in --output-last-message) OUT="$2";; --output-schema) SCHEMA="$2";; esac; shift; done\n'


def snapshot(root: Path) -> list[str]:
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*"))


def test_argv_is_read_only(tmp_path):
    argv = CodexBackend().build_argv(tmp_path / "s.json", tmp_path / "o.json", tmp_path)
    assert argv[:2] == ["codex", "exec"]
    assert argv[argv.index("--sandbox") + 1] == "read-only"
    assert "--ephemeral" in argv and "--skip-git-repo-check" in argv
    # 实测（2026-12-19，codex-cli 0.179.0）：使用者配置里写了 sandbox_mode = "danger-full-access" 时，
    # 只加 --sandbox read-only 拦不住写文件；必须不读使用者的配置和规则
    assert "--ignore-user-config" in argv and "--ignore-rules" in argv
    assert not {"workspace-write", "danger-full-access", "--full-auto"} & set(argv)
    assert argv[argv.index("--output-schema") + 1] == str(tmp_path / "s.json")
    assert argv[argv.index("--output-last-message") + 1] == str(tmp_path / "o.json")
    assert argv[argv.index("--cd") + 1] == str(tmp_path)


def test_model_goes_into_argv_and_id(tmp_path):
    assert CodexBackend().id == "codex:default"
    b = CodexBackend(model="some-model")
    argv = b.build_argv(tmp_path / "s", tmp_path / "o", tmp_path)
    assert b.id == "codex:some-model" and argv[argv.index("--model") + 1] == "some-model"


def test_not_found_timeout_bad_output(tmp_path):
    assert CodexBackend(binary="definitely-not-a-binary").available() is False
    assert kind_of(CodexBackend(binary="definitely-not-a-binary")) == "not_found"
    started = time.monotonic()
    assert kind_of(CodexBackend(binary=script(tmp_path, "sleep 5", "slow")), timeout_s=1) == "timeout"
    assert time.monotonic() - started < 4
    assert kind_of(CodexBackend(binary=script(tmp_path, "true", "silent")), timeout_s=5) == "bad_output"     # 没写输出文件
    garbage = script(tmp_path, FIND_OUT + 'echo "我觉得没问题" > "$OUT"', "garbage")
    assert kind_of(CodexBackend(binary=garbage), timeout_s=5) == "bad_output"
    assert kind_of(CodexBackend(binary=script(tmp_path, "echo 'login required' >&2; exit 1", "bad")), timeout_s=5) == "failed"


def test_reads_last_message(tmp_path):
    fake = script(tmp_path, FIND_OUT + f'cp "{FIXTURE}" "$OUT"')
    out = CodexBackend(binary=fake).analyze(prompt="x", schema={}, cwd=tmp_path, timeout_s=5)
    assert [f["item"] for f in out["findings"]] == ["G1"] and out["findings"][0]["line"] == 5     # 样例是实测存下来的


def test_schema_file_and_stdin_prompt(tmp_path):
    seen = tmp_path / "seen"
    seen.mkdir()
    fake = script(tmp_path, FIND_OUT + f'cp "$SCHEMA" "{seen}/schema.json"; cat > "{seen}/stdin.txt"; cp "{FIXTURE}" "$OUT"')
    schema = {"type": "object", "properties": {"findings": {"type": "array"}}}
    CodexBackend(binary=fake).analyze(prompt="秘密提示词", schema=schema, cwd=tmp_path, timeout_s=5)
    assert json.loads((seen / "schema.json").read_text()) == schema
    assert (seen / "stdin.txt").read_text() == "秘密提示词"


def test_temp_files_are_not_left_in_project(tmp_path):
    fake = script(tmp_path / "elsewhere", FIND_OUT + f'cp "{FIXTURE}" "$OUT"; dirname "$OUT" > "{tmp_path}/elsewhere/where.txt"')
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "a.py").write_text("x = 1\n")
    before = snapshot(proj)
    CodexBackend(binary=fake).analyze(prompt="x", schema={}, cwd=proj, timeout_s=5)
    assert snapshot(proj) == before
    used = Path((tmp_path / "elsewhere" / "where.txt").read_text().strip())
    assert not used.exists() and proj.resolve() not in used.resolve().parents


def test_expired_login_is_said_in_plain_words(tmp_path):
    # 实测（2026-12-19，codex-cli 0.142.4）：登录失效时退出码 1，标准错误里是下面这两句英文
    fake = script(tmp_path, 'echo "failed to connect to websocket: HTTP error: 401 Unauthorized" >&2\n'
                            'echo "ERROR: Your access token could not be refreshed because your refresh token was revoked. '
                            'Please log out and sign in again." >&2\nexit 1', "expired")
    with pytest.raises(BackendError) as e:
        CodexBackend(binary=fake).analyze(prompt="x", schema={}, cwd=tmp_path, timeout_s=5)
    assert e.value.kind == "failed"
    assert "登录失效" in str(e.value) and "重新登录" in str(e.value)
    assert "sign in again" in str(e.value)          # 原话留着，方便对照


def test_other_failures_do_not_mention_login(tmp_path):
    fake = script(tmp_path, 'echo "model overloaded" >&2\nexit 1', "busy")
    with pytest.raises(BackendError) as e:
        CodexBackend(binary=fake).analyze(prompt="x", schema={}, cwd=tmp_path, timeout_s=5)
    assert "登录" not in str(e.value)


def _fail_with(tmp_path, stderr_line, name):
    fake = script(tmp_path, f"echo '{stderr_line}' >&2\nexit 1", name)
    with pytest.raises(BackendError) as e:
        CodexBackend(binary=fake).analyze(prompt="x", schema={}, cwd=tmp_path, timeout_s=5)
    return str(e.value)


def test_outdated_cli_and_unusable_model_are_said_in_plain_words(tmp_path):
    # 实测（2026-12-19，codex-cli 0.142.4）：这两句都是服务端回的 400
    old = _fail_with(tmp_path, '{"message":"The model requires a newer version of Codex. Please upgrade to the latest app or CLI and try again."}', "old")
    assert "版本太旧" in old and "升级" in old and "登录" not in old
    # 旧版不认新参数时命令行自己报的错
    flag = _fail_with(tmp_path, "error: unexpected argument --ignore-user-config found", "flag")
    assert "版本太旧" in flag and "升级" in flag
    model = _fail_with(tmp_path, '{"message":"The model is not supported when using Codex with a ChatGPT account.","code":"model_not_found"}', "model")
    assert "模型" in model and "用不了" in model and "登录" not in model
