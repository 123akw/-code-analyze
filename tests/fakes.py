from __future__ import annotations

from pathlib import Path

from code_analyze.backend import BackendError


class FakeBackend:
    """按调用顺序返回事先给好的回答；calls 记下每次收到的提示词。"""

    def __init__(self, replies: list, id: str = "fake:1"):
        self.id = id
        self.replies = list(replies)
        self.calls: list[str] = []

    def available(self) -> bool:
        return True

    def analyze(self, *, prompt: str, schema: dict, cwd: Path, timeout_s: int) -> dict:
        self.calls.append(prompt)
        if not self.replies:
            raise AssertionError("后端被多调了一次")
        reply = self.replies.pop(0)
        if isinstance(reply, BackendError):
            raise reply
        return reply
