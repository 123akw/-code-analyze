from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from code_analyze.backend import BackendError, extract_json, run_cli


class CodexBackend:
    def __init__(self, binary: str = "codex", model: str | None = None):
        self.binary = binary
        self.model = model
        self.id = f"codex:{model or 'default'}"

    def available(self) -> bool:
        return shutil.which(self.binary) is not None

    def build_argv(self, schema_file: Path, out_file: Path, cwd: Path) -> list[str]:
        argv = [self.binary, "exec", "--sandbox", "read-only", "--output-schema", str(schema_file),
                "--output-last-message", str(out_file), "--cd", str(cwd), "--skip-git-repo-check", "--ephemeral",
                # 不读使用者的 config.toml 和规则文件：里面可能把沙箱整个放开（实测拦不住写文件），登录不受影响
                "--ignore-user-config", "--ignore-rules"]
        if self.model:
            argv += ["--model", self.model]
        return argv + ["-"]      # 提示词从标准输入读

    def analyze(self, *, prompt: str, schema: dict, cwd: Path, timeout_s: int) -> dict:
        if not self.available():
            raise BackendError("not_found", "没找到 Codex")
        # 结构文件和输出文件放在系统临时目录，不放进被检查的项目
        tmp = Path(tempfile.mkdtemp(prefix="code-analyze-"))
        try:
            schema_file, out_file = tmp / "schema.json", tmp / "last-message.json"
            schema_file.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")
            run_cli(self.build_argv(schema_file, out_file, cwd), stdin=prompt, cwd=cwd, timeout_s=timeout_s, name="Codex")
            try:
                text = out_file.read_text(encoding="utf-8")
            except OSError:
                raise BackendError("bad_output", "Codex 没有给出结果") from None
            return extract_json(text)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
