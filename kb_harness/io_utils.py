"""Small JSON/JSONL and text IO helpers for workspace tools."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

from kb_harness.path_utils import workspace_join


def read_json(path: str | Path, default: Any = None) -> Any:
    path_obj = Path(path)
    if not path_obj.exists():
        return default
    with path_obj.open("r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path: str | Path, data: Any) -> None:
    path_obj = Path(path)
    path_obj.parent.mkdir(parents=True, exist_ok=True)
    path_obj.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read_jsonl(path: str | Path) -> list[dict[str, Any]]:
    path_obj = Path(path)
    if not path_obj.exists():
        return []
    raw = path_obj.read_text(encoding="utf-8")
    # Try whole-file JSON first (handles multiline text fields in .json files)
    if path_obj.suffix == '.json':
        try:
            obj = json.loads(raw)
            if isinstance(obj, list):
                return [r for r in obj if isinstance(r, dict)]
            if isinstance(obj, dict):
                return [obj]
        except (json.JSONDecodeError, ValueError):
            pass
    # JSONL: line-by-line parsing using readlines for fidelity
    records: list[dict[str, Any]] = []
    with path_obj.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            record = json.loads(stripped)
            if not isinstance(record, dict):
                raise ValueError(f"JSONL record must be an object: {path_obj}:{line_no}")
            records.append(record)
    return records


def write_jsonl(path: str | Path, records: Iterable[dict[str, Any]]) -> None:
    path_obj = Path(path)
    path_obj.parent.mkdir(parents=True, exist_ok=True)
    with path_obj.open("w", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True))
            handle.write("\n")


def read_text_with_fallback(path: str | Path) -> tuple[str, str]:
    path_obj = Path(path)
    encodings = ("utf-8", "utf-8-sig", "gb18030", "latin-1")
    last_error: Exception | None = None
    for encoding in encodings:
        try:
            return path_obj.read_text(encoding=encoding), encoding
        except UnicodeDecodeError as exc:
            last_error = exc
    raise UnicodeDecodeError("unknown", b"", 0, 1, str(last_error))


def load_workspace_json(workspace: str | Path, relative_path: str, default: Any = None) -> Any:
    return read_json(workspace_join(workspace, relative_path), default=default)


def load_workspace_jsonl(workspace: str | Path, relative_path: str) -> list[dict[str, Any]]:
    return read_jsonl(workspace_join(workspace, relative_path))
