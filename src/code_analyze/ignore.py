from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from code_analyze.deep import ensure_state_dir, keep_aside_if_unreadable, write_json


def _file(state_dir: Path) -> Path:
    return Path(state_dir) / "ignore.json"


def load_ignores(state_dir: Path) -> dict[str, dict]:
    try:
        entries = json.loads(_file(state_dir).read_text(encoding="utf-8"))["ignored"]
        return {e["fingerprint"]: e for e in entries}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _save(state_dir: Path, entries: dict[str, dict]) -> None:
    ensure_state_dir(Path(state_dir))
    keep_aside_if_unreadable(_file(state_dir))
    write_json(_file(state_dir), {"ignored": [entries[k] for k in sorted(entries)]})


def add_ignore(state_dir: Path, fingerprint: str, reason: str, item: str, file: str) -> None:
    reason = (reason or "").strip()
    if not reason:
        raise ValueError("忽略一条发现要写原因")
    entries = load_ignores(state_dir)
    entries[fingerprint] = {"fingerprint": fingerprint, "reason": reason, "item": item, "file": file,
                            "at": datetime.now(timezone.utc).strftime("%Y-%m-%d")}
    _save(state_dir, entries)


def remove_ignore(state_dir: Path, fingerprint: str) -> bool:
    entries = load_ignores(state_dir)
    if fingerprint not in entries:
        return False
    del entries[fingerprint]
    _save(state_dir, entries)
    return True
