from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from pathlib import Path

LAYER_CN = {"impl": "实现", "guard": "防护", "alert": "告警"}
_DIR = Path(__file__).resolve().parent / "knowledge"


@dataclass(frozen=True)
class Item:
    id: str
    layer: str
    name: str
    pattern: str
    look_for: list[str]
    not_a_problem: list[str]
    severity: str
    system_level: bool
    case: str


def load_checklist() -> list[Item]:
    raw = json.loads((_DIR / "checklist.json").read_text(encoding="utf-8"))
    return [Item(**entry) for entry in raw["items"]]


def checklist_version(items: list[Item]) -> str:
    canon = json.dumps([asdict(i) for i in items], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha1(canon.encode("utf-8")).hexdigest()[:12]
