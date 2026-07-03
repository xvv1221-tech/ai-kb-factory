"""Stage Contract loading and verification primitives."""

from __future__ import annotations

import glob
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from kb_harness.path_utils import workspace_join


class StageContractError(ValueError):
    """Raised when stage contracts are missing or malformed."""


@dataclass(frozen=True)
class ContractEntry:
    path: str
    type: str = "file"
    format: str | None = None
    required_fields: tuple[str, ...] = ()
    optional: bool = False


def load_stage_contracts(workspace: str | Path) -> dict[str, Any]:
    path = workspace_join(workspace, "stage_contracts.json")
    if not path.exists():
        raise StageContractError("stage_contracts.json does not exist")
    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or not isinstance(data.get("stages"), list):
        raise StageContractError("stage_contracts.json must contain a stages array")
    return data


def find_stage_contract(contracts: dict[str, Any], stage_id: str) -> dict[str, Any]:
    for stage in contracts.get("stages", []):
        if stage.get("stage_id") == stage_id:
            return stage
    raise StageContractError(f"Unknown stage_id: {stage_id}")


def normalize_entries(entries: list[Any]) -> list[ContractEntry]:
    normalized: list[ContractEntry] = []
    for entry in entries:
        if isinstance(entry, str):
            normalized.append(ContractEntry(path=entry))
            continue
        if not isinstance(entry, dict) or "path" not in entry:
            raise StageContractError(f"Invalid contract entry: {entry!r}")
        normalized.append(
            ContractEntry(
                path=str(entry["path"]),
                type=str(entry.get("type", "file")),
                format=entry.get("format"),
                required_fields=tuple(entry.get("required_fields", [])),
                optional=bool(entry.get("optional", False)),
            )
        )
    return normalized


def expand_entry_paths(workspace: str | Path, entry: ContractEntry) -> list[Path]:
    if any(mark in entry.path for mark in ["*", "?", "["]):
        pattern = str(workspace_join(workspace, entry.path))
        return [Path(path) for path in glob.glob(pattern, recursive=True)]
    return [workspace_join(workspace, entry.path)]


def get_nested_field(data: Any, field_path: str) -> Any:
    current = data
    for part in field_path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            raise KeyError(field_path)
    return current


def validate_json_file(path: Path, required_fields: tuple[str, ...]) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    try:
        with path.open("r", encoding="utf-8") as handle:
            data = json.load(handle)
    except Exception as exc:
        return [{"path": str(path), "message": str(exc)}]

    for field in required_fields:
        try:
            get_nested_field(data, field)
        except KeyError:
            errors.append({"path": str(path), "field": field, "message": "missing required field"})
    return errors


def validate_jsonl_file(path: Path, required_fields: tuple[str, ...]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    invalid_files: list[dict[str, Any]] = []
    field_errors: list[dict[str, Any]] = []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except Exception as exc:
        return [{"path": str(path), "message": str(exc)}], []

    for index, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except Exception as exc:
            invalid_files.append({"path": str(path), "line": index, "message": str(exc)})
            continue
        for field in required_fields:
            try:
                get_nested_field(record, field)
            except KeyError:
                field_errors.append(
                    {"path": str(path), "line": index, "field": field, "message": "missing required field"}
                )
    return invalid_files, field_errors
