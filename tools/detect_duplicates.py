#!/usr/bin/env python3
"""Detect exact duplicate files and possible version clusters."""

from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.inventory_utils import load_inventory
from kb_harness.io_utils import read_jsonl, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "detect_duplicates.py"
STAGE_ID = "stage_5_dedupe"


def main() -> int:
    parser = argparse.ArgumentParser(description="Detect duplicates and possible versions without deleting files.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--similarity-threshold", type=float, default=0.86)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    output_path = workspace_join(workspace, "review/duplicate_report.jsonl")
    try:
        if not workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {workspace}")
        inventory = load_inventory(workspace)
        metadata = read_jsonl(workspace_join(workspace, "metadata/file_metadata.jsonl"))
        records = detect(inventory.get("files", []), metadata, similarity_threshold=args.similarity_threshold)
        warnings = [f"{len(records)} duplicate/version/quality records found"] if records else []

        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=[str(workspace_join(workspace, "file_inventory.json"))],
                output_paths=[],
                metrics={"records": len(records), "dry_run": True},
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_jsonl(output_path, records)
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[str(workspace_join(workspace, "file_inventory.json")), str(workspace_join(workspace, "metadata/file_metadata.jsonl"))],
            output_paths=[str(output_path)],
            metrics={"records": len(records)},
            warnings=warnings,
        )
        safe_log_tool_result(workspace, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="failed",
            input_paths=[str(workspace_join(workspace, "file_inventory.json"))],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="DETECT_DUPLICATES_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def detect(files: list[dict[str, Any]], metadata: list[dict[str, Any]], *, similarity_threshold: float) -> list[dict[str, Any]]:
    """Detect duplicates and versions with tiered confidence levels.
    
    Returns records with 'level' field:
      L1: confirmed duplicate (same sha256) → action='skip'
      L2: high-confidence version (same filename + size diff <5%) → action='skip_older'  
      L3: suspected version (similar filename) → action='review'
      L4: low quality / unsupported → action='review'
    """
    records: list[dict[str, Any]] = []
    metadata_by_file = {item.get("file_id"): item for item in metadata}
    
    # L1: exact sha256 duplicates
    by_hash: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in files:
        sha = str(item.get("sha256", ""))
        if sha:
            by_hash[sha].append(item)
    
    duplicate_group_index = 1
    duplicate_pairs: set[tuple[str, str]] = set()
    for digest, group in by_hash.items():
        if len(group) <= 1 or not digest:
            continue
        canonical = group[0]
        group_id = f"dup_sha256_{duplicate_group_index:03d}"
        duplicate_group_index += 1
        for item in group[1:]:
            duplicate_pairs.add(tuple(sorted([str(canonical.get("file_id")), str(item.get("file_id"))])))
            records.append(make_record("duplicate", item, reason="same sha256",
                level="L1", action="skip", group_id=group_id, duplicate_of=canonical.get("file_id"), sha256=digest,
                metadata=metadata_by_file.get(item.get("file_id"))))
    
    comparable = [item for item in files if item.get("status") == "supported"]
    
    # L2: same filename + similar size (high-confidence versions)
    by_name: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in comparable:
        name = item.get("file_name", "")
        by_name[name].append(item)
    
    for name, group in by_name.items():
        if len(group) <= 1:
            continue
        group.sort(key=lambda x: x.get("mtime", x.get("modified_at", "")), reverse=True)
        newest = group[0]
        newest_size = int(newest.get("file_size", newest.get("size", 0)) or 0)
        for item in group[1:]:
            item_size = int(item.get("file_size", item.get("size", 0)) or 0)
            if newest_size > 0:
                diff = abs(newest_size - item_size) / newest_size
            else:
                diff = 0
            if diff < 0.05:
                pair_key = tuple(sorted([str(newest.get("file_id")), str(item.get("file_id"))]))
                if pair_key not in duplicate_pairs:
                    duplicate_pairs.add(pair_key)
                    records.append(make_record("high_confidence_version", item,
                        reason=f"same filename, size diff {diff:.1%}",
                        level="L2", action="skip_older",
                        group_id=f"version_name_{name}",
                        version_of=newest.get("file_id"),
                        metadata=metadata_by_file.get(item.get("file_id"))))
    
    # L3: similar filename (suspected versions)
    for left_index, left in enumerate(comparable):
        for right in comparable[left_index + 1:]:
            pair_key = tuple(sorted([str(left.get("file_id")), str(right.get("file_id"))]))
            if pair_key in duplicate_pairs:
                continue
            score = difflib.SequenceMatcher(None, normalized_name(left), normalized_name(right)).ratio()
            if score >= similarity_threshold:
                duplicate_pairs.add(pair_key)
                records.append(make_record("possible_version", right,
                    reason="similar filename",
                    level="L3", action="review",
                    group_id=f"version_{left.get('file_id')}_{right.get('file_id')}",
                    possible_version_of=left.get("file_id"),
                    similarity=round(score, 4),
                    metadata=metadata_by_file.get(right.get("file_id"))))
    
    # L4: low quality / unsupported (informational)
    for item in files:
        if int(item.get("file_size", item.get("size", 0)) or 0) == 0:
            records.append(make_record("low_quality", item, reason="zero byte file", level="L4", action="review"))
        if item.get("status") == "unsupported":
            records.append(make_record("low_quality", item, reason="unsupported file type", level="L4", action="review"))
    
    return records

def make_record(issue_type: str, item: dict[str, Any], *, reason: str, level: str = "L4", action: str = "review", metadata: dict[str, Any] | None = None, **extra) -> dict[str, Any]:
    record = {
        "detected_at": utc_now(),
        "issue_type": issue_type,
        "level": level,
        "file_id": item.get("file_id"),
        "source_file": item.get("source_path"),
        "relative_path": item.get("relative_path"),
        "file_name": item.get("file_name"),
        "reason": reason,
        "category": (metadata or {}).get("category"),
        "action": action,
    }
    record.update(extra)
    return record


def normalized_name(item: dict[str, Any]) -> str:
    name = str(item.get("file_name", "")).lower()
    name = re.sub(r"\.[a-z0-9]+$", "", name)
    name = re.sub(r"v?\d+(?:\.\d+)*|final|最终|定稿|修订|copy|副本|版本", "", name, flags=re.IGNORECASE)
    name = re.sub(r"[_\-\s（）()]+", "", name)
    return name


if __name__ == "__main__":
    raise SystemExit(main())
