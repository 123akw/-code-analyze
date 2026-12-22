from __future__ import annotations

import json
import shutil
from pathlib import Path

from code_analyze.backend import BackendError, explain_failure, extract_json, run_cli

READ_ONLY_TOOLS = ["Read", "Grep", "Glob"]


class ClaudeCodeBackend:
    def __init__(self, binary: str = "claude", model: str | None = None):
        self.binary = binary
        self.model = model
        self.id = f"claude-code:{model or 'default'}"

    def available(self) -> bool:
        return shutil.which(self.binary) is not None

    def build_argv(self, schema: dict) -> list[str]:
        argv = [self.binary, "-p", "--output-format", "json", "--json-schema", json.dumps(schema, ensure_ascii=False),
                "--tools", *READ_ONLY_TOOLS, "--strict-mcp-config", "--no-session-persistence",
                # 不带使用者自己的设置、插件、钩子和技能：结果不受各人配置影响，也更省
                "--restricted", "--disable-slash-commands"]
        if self.model:
            argv += ["--model", self.model]
        return argv

    @staticmethod
    def parse_envelope(stdout: str) -> dict:
        try:
            env = json.loads(stdout)
        except ValueError:
            raise BackendError("bad_output", "Claude Code 返回的不是 JSON") from None
        if not isinstance(env, dict):
            raise BackendError("bad_output", "Claude Code 返回的结构不认识")
        if env.get("is_error"):
            said = str(env.get("result") or "没有给出原因")
            raise BackendError("failed", explain_failure("Claude Code", said) or f"Claude Code 报错：{said[:400]}")
        structured = env.get("structured_output")
        if isinstance(structured, dict):
            return structured
        result = env.get("result")
        if isinstance(result, str):
            return extract_json(result)
        raise BackendError("bad_output", "Claude Code 的回答里没有找到结果")

    def analyze(self, *, prompt: str, schema: dict, cwd: Path, timeout_s: int) -> dict:
        out = run_cli(self.build_argv(schema), stdin=prompt, cwd=cwd, timeout_s=timeout_s, name="Claude Code")
        return self.parse_envelope(out)
