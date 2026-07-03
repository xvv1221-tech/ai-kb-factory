"""Configuration loading helpers.

LLM calls are intentionally not implemented in this harness round. These
helpers only load deterministic config so later tools can route through a
Gateway without coupling to Hermes.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class ConfigError(ValueError):
    """Raised when a config file is missing or invalid."""


def load_json_config(path: str | Path, *, required_keys: list[str] | None = None) -> dict[str, Any]:
    path_obj = Path(path)
    if not path_obj.exists():
        raise ConfigError(f"Config file does not exist: {path_obj}")
    with path_obj.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ConfigError(f"Config root must be an object: {path_obj}")
    missing = [key for key in required_keys or [] if key not in data]
    if missing:
        raise ConfigError(f"Config missing required keys: {', '.join(missing)}")
    return data


def load_config(path: str | Path, *, required_keys: list[str] | None = None) -> dict[str, Any]:
    path_obj = Path(path)
    if path_obj.suffix.lower() == ".json":
        return load_json_config(path_obj, required_keys=required_keys)
    if path_obj.suffix.lower() in {".yaml", ".yml"}:
        return _load_simple_yaml(path_obj, required_keys=required_keys)
    raise ConfigError(f"Unsupported config format: {path_obj.suffix}")


def load_llm_gateway_config(config_dir: str | Path) -> dict[str, Any]:
    config_path = Path(config_dir) / "llm_config.example.json"
    return load_json_config(config_path, required_keys=["providers", "defaults"])


def _load_simple_yaml(path: Path, *, required_keys: list[str] | None = None) -> dict[str, Any]:
    data: dict[str, Any] = {}
    current_list_key: str | None = None
    with path.open("r", encoding="utf-8") as handle:
        for raw_line in handle:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("- ") and current_list_key:
                data.setdefault(current_list_key, []).append(_parse_scalar(line[2:].strip()))
                continue
            if ":" not in line:
                raise ConfigError(f"Unsupported YAML line in {path}: {raw_line.rstrip()}")
            key, value = line.split(":", 1)
            key = key.strip()
            value = value.strip()
            if not value:
                data[key] = []
                current_list_key = key
            else:
                data[key] = _parse_scalar(value)
                current_list_key = None
    missing = [key for key in required_keys or [] if key not in data]
    if missing:
        raise ConfigError(f"Config missing required keys: {', '.join(missing)}")
    return data


def _parse_scalar(value: str) -> Any:
    if value.lower() in {"true", "false"}:
        return value.lower() == "true"
    if value.startswith('"') and value.endswith('"'):
        return value[1:-1]
    if value.startswith("'") and value.endswith("'"):
        return value[1:-1]
    try:
        return int(value)
    except ValueError:
        return value
