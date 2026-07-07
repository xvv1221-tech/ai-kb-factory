#!/usr/bin/env python3
"""Entity Linker: normalize and link entities across documents.

Reads governed metadata, extracts entities, normalizes names,
and builds an entity index for cross-document search.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.io_utils import read_jsonl, write_jsonl, write_json
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "link_entities.py"
STAGE_ID = "stage_entity_link"


def normalize_entity(name: str, etype: str = "") -> str:
    """Normalize entity name for linking."""
    n = name.strip()
    
    # Standard numbers: normalize spaces and case
    if etype == "ENT_STANDARD" or re.match(r'^[A-Z]+/[A-Z]+\s+\d+', n, re.I):
        n = re.sub(r'\s+', ' ', n.upper())
        n = re.sub(r'[：:]', '', n)
        return n
    
    # Patent numbers: normalize format
    if etype == "ENT_PATENT" or re.match(r'^(ZL|CN|US)\d+', n, re.I):
        return n.upper().replace(' ', '')
    
    # Company names: remove legal suffixes for matching
    if etype == "ENT_COMPANY":
        for suffix in ['有限公司', '股份有限公司', '有限责任公司', '（', '）', '(', ')']:
            n = n.replace(suffix, '')
        return n.strip()
    
    # General: lowercase, remove extra spaces
    n = re.sub(r'\s+', '', n)
    return n.lower()


def link_entities(workspace: Path) -> dict[str, Any]:
    """Link entities across files and build index."""
    metadata_path = workspace_join(workspace, "metadata/file_metadata.jsonl")
    if not metadata_path.exists():
        return {"metrics": {"files_processed": 0}, "warnings": ["No metadata found"]}
    
    records = read_jsonl(metadata_path)
    governed = [r for r in records if r.get("governance_status") == "governed"]
    
    # Build entity index
    entity_index: dict[str, dict[str, Any]] = {}
    file_entity_map: dict[str, list[str]] = defaultdict(list)
    
    for rec in governed:
        fid = rec.get("file_id", "")
        src = rec.get("source_file", "")
        entities = rec.get("entities", [])
        
        if isinstance(entities, list):
            for ent in entities:
                if isinstance(ent, dict):
                    name = ent.get("name", ent.get("entity", ""))
                    etype = ent.get("type", ent.get("entity_type", ""))
                elif isinstance(ent, str):
                    name = ent
                    etype = ""
                else:
                    continue
                
                if not name:
                    continue
                
                norm = normalize_entity(name, etype)
                if not norm:
                    continue
                
                if norm not in entity_index:
                    entity_index[norm] = {
                        "canonical_name": name,
                        "type": etype,
                        "mentions": [],
                        "files": [],
                    }
                
                entity_index[norm]["mentions"].append({
                    "file": src,
                    "file_id": fid,
                    "surface": name,
                })
                if src not in entity_index[norm]["files"]:
                    entity_index[norm]["files"].append(src)
                
                file_entity_map[fid].append(norm)
    
    # Resolve conflicts: merge entities that share the same normalized name
    # (already done by dict key)
    
    # Save entity index
    out_path = workspace_join(workspace, "metadata/entity_index.jsonl")
    sorted_entities = sorted(entity_index.items(), key=lambda x: len(x[1]["files"]), reverse=True)
    
    records_out = []
    for norm, info in sorted_entities:
        records_out.append({
            "normalized": norm,
            "canonical_name": info["canonical_name"],
            "type": info["type"],
            "file_count": len(info["files"]),
            "mention_count": len(info["mentions"]),
            "files": info["files"][:20],  # Cap for large entities
        })
    
    write_jsonl(out_path, records_out)
    
    # Save file-entity map for quick lookup
    fem_path = workspace_join(workspace, "metadata/file_entity_map.json")
    write_json(fem_path, dict(file_entity_map))
    
    # Stats
    all_files_with_entities = set()
    for info in entity_index.values():
        all_files_with_entities.update(info["files"])
    
    top_entities = sorted(entity_index.items(), key=lambda x: len(x[1]["files"]), reverse=True)[:20]
    
    return {
        "metrics": {
            "files_processed": len(governed),
            "total_entities": len(entity_index),
            "files_with_entities": len(all_files_with_entities),
            "top_entity": top_entities[0][0] if top_entities else "",
            "top_entity_files": len(top_entities[0][1]["files"]) if top_entities else 0,
        },
        "warnings": [],
        "errors": [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Link entities across documents.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    
    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    
    try:
        result = link_entities(workspace)
        
        if args.dry_run:
            from kb_harness.io_utils import read_jsonl
            idx_path = workspace_join(workspace, "metadata/entity_index.jsonl")
            if idx_path.exists():
                entities = read_jsonl(idx_path)
                print(f"Top entities:")
                for e in entities[:10]:
                    print(f"  {e['canonical_name'][:40]:40s} [{e['type']:15s}] {e['file_count']} files, {e['mention_count']} mentions")
            return 0
        
        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="success",
            input_paths=[str(workspace_join(workspace, "metadata/file_metadata.jsonl"))],
            output_paths=[
                str(workspace_join(workspace, "metadata/entity_index.jsonl")),
                str(workspace_join(workspace, "metadata/file_entity_map.json")),
            ],
            metrics=result["metrics"],
            warnings=result.get("warnings", []),
            errors=result.get("errors", []),
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="failed", errors=[{"message": str(exc)}], error_code="ENTITY_LINK_FAILED",
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
