from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field, fields
from pathlib import Path

# 每个指标是一串 [阈值, 扣分]，从低到高；只取命中的最高一档。
DEFAULT_HEALTH = {
    "lines": [[500, 5], [1000, 10], [2000, 20], [4000, 30]],
    "func_lines": [[60, 5], [120, 10], [250, 20]],
    "ccn": [[10, 5], [20, 10], [40, 20]],
    "nesting": [[4, 5], [6, 10]],
    "dup": [[0.05, 5], [0.15, 10], [0.30, 20]],
    "churn": [[10, 10], [30, 20]],
    # 「又乱又常改」还要满足：圈复杂度超过 churn_ccn，或行数超过 churn_lines
    "churn_ccn": 20,
    "churn_lines": 1000,
}
DEFAULT_EXCLUDE = ["**/node_modules/**", "**/.venv/**", "**/dist/**", "**/build/**", "**/vendor/**", "**/*.min.js"]


class ConfigError(Exception):
    pass


@dataclass
class Config:
    exclude: list[str] = field(default_factory=lambda: list(DEFAULT_EXCLUDE))
    max_file_bytes: int = 1_000_000
    max_line_chars: int = 5000
    churn_days: int = 90
    chunk_max_lines: int = 1200
    deep_timeout_s: int = 600
    alert_entrypoints: list[str] = field(default_factory=list)
    guard_helpers: list[str] = field(default_factory=list)
    health: dict = field(default_factory=lambda: copy.deepcopy(DEFAULT_HEALTH))


def _check(key: str, value: object, default: object) -> None:
    if isinstance(default, bool) or isinstance(value, bool):
        ok = isinstance(value, bool) and isinstance(default, bool)
    elif isinstance(default, int):
        ok = isinstance(value, int) and value > 0
    elif isinstance(default, list):
        ok = isinstance(value, list) and all(isinstance(v, str) for v in value)
    else:
        ok = isinstance(value, type(default))
    if not ok:
        raise ConfigError(f"配置项 {key} 的值不对：{value!r}")


def _check_health(key: str, value: object) -> None:
    default = DEFAULT_HEALTH[key]
    if isinstance(default, list):
        ok = isinstance(value, list) and all(
            isinstance(t, list) and len(t) == 2 and all(isinstance(n, (int, float)) and not isinstance(n, bool) for n in t) for t in value
        )
    else:
        ok = isinstance(value, (int, float)) and not isinstance(value, bool)
    if not ok:
        raise ConfigError(f"配置项 health.{key} 的值不对：{value!r}")


def load_config(state_dir: Path) -> Config:
    path = Path(state_dir) / "config.json"
    cfg = Config()
    if not path.is_file():
        return cfg
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        raise ConfigError(f"{path} 不是 UTF-8 编码，另存成 UTF-8 再试") from None
    except json.JSONDecodeError as e:
        raise ConfigError(f"{path} 不是合法的 JSON：第 {e.lineno} 行第 {e.colno} 列，{e.msg}") from None
    if not isinstance(raw, dict):
        raise ConfigError(f"{path} 最外层要是一个对象")
    known = {f.name for f in fields(Config)}
    for key, value in raw.items():
        if key not in known:
            raise ConfigError(f"{path} 里有不认识的配置项：{key}")
        if key == "health":
            if not isinstance(value, dict):
                raise ConfigError("配置项 health 要是一个对象")
            for hk, hv in value.items():
                if hk not in DEFAULT_HEALTH:
                    raise ConfigError(f"{path} 里有不认识的配置项：health.{hk}")
                _check_health(hk, hv)
                cfg.health[hk] = hv
            continue
        _check(key, value, getattr(cfg, key))
        setattr(cfg, key, value)
    return cfg
