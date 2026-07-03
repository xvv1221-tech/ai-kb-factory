"""Inventory helpers shared by v0.5a tools."""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

from kb_harness.io_utils import read_json
from kb_harness.path_utils import workspace_join

SUPPORTED_EXTENSIONS = {".docx", ".pdf", ".xlsx", ".txt", ".md", ".pptx", ".png", ".jpg", ".jpeg", ".tiff", ".tif"}


def normalize_extension(value: str) -> str:
    value = value.strip().lower()
    if not value:
        return value
    return value if value.startswith(".") else f".{value}"


def parse_extension_filter(values: list[str] | None) -> set[str] | None:
    if not values:
        return None
    extensions: set[str] = set()
    for value in values:
        for part in value.split(","):
            part = part.strip()
            if part:
                extensions.add(normalize_extension(part))
    return extensions


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def stable_file_id(relative_path: str, sha256: str) -> str:
    source = f"{relative_path}|{sha256}".encode("utf-8")
    return f"file_{hashlib.sha256(source).hexdigest()[:16]}"


def load_inventory(workspace: str | Path) -> dict[str, Any]:
    inventory = read_json(workspace_join(workspace, "file_inventory.json"), default={"files": []})
    if not isinstance(inventory, dict):
        raise ValueError("file_inventory.json must contain a JSON object")
    files = inventory.get("files", inventory.get("items", []))
    if not isinstance(files, list):
        raise ValueError("file_inventory.json files/items must be an array")
    inventory["files"] = files
    inventory.setdefault("items", files)
    return inventory


def inventory_files(workspace: str | Path, *, supported_only: bool = False) -> list[dict[str, Any]]:
    files = load_inventory(workspace).get("files", [])
    if not supported_only:
        return list(files)
    return [item for item in files if item.get("status") == "supported"]


def files_by_type(files: list[dict[str, Any]]) -> dict[str, int]:
    return dict(Counter(str(item.get("extension", "")).lower() or "(none)" for item in files))


def inventory_by_file_id(workspace: str | Path) -> dict[str, dict[str, Any]]:
    return {str(item.get("file_id")): item for item in load_inventory(workspace).get("files", [])}


def json_hash(data: Any, length: int = 16) -> str:
    payload = json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:length]
