#!/usr/bin/env python3
"""Semantic Index Builder: value normalization, entity-fact mapping, patent linking.
Builds searchable structured knowledge on top of governance metadata."""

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

TOOL_NAME = "build_semantic_index.py"
STAGE_ID = "stage_semantic_index"

# Value normalization patterns
VALUE_PATTERN = re.compile(
    r'(?:≥|≤|>=|<=|>|<|不大于|不小于|不低于|不高于)?\s*'
    r'(\d+(?:\.\d+)?)\s*'
    r'(万|千|百)?\s*'
    r'(MPa|kN|mm|N·m|N|°|℃|%|h|台套|台|条|次|个|亿|元|年|公里|万公里)?'
)

UNIT_MAP = {
    "MPa": "pressure", "kN": "force", "mm": "length", "N·m": "torque",
    "N": "force", "°": "angle", "℃": "temperature", "%": "percentage",
    "h": "time_hours", "台套": "capacity", "台": "count", "条": "count",
    "次": "count", "个": "count", "亿": "money", "元": "money",
    "年": "duration", "公里": "distance", "万公里": "distance",
}


def normalize_value(text: str) -> list[dict]:
    """Extract and normalize numerical values from text."""
    results = []
    for m in VALUE_PATTERN.finditer(text):
        base = float(m.group(1))
        magnitude = m.group(2)
        unit = m.group(3)
        
        # Apply magnitude
        if magnitude == "万": base *= 10000
        elif magnitude == "千": base *= 1000
        elif magnitude == "百": base *= 100
        elif magnitude == "亿": base *= 100000000
        
        unit_type = UNIT_MAP.get(unit, "unknown") if unit else "count"
        
        results.append({
            "value": base,
            "unit": unit or "",
            "unit_type": unit_type,
            "surface": m.group(0).strip(),
            "numeric": base,
        })
    return results


def build_semantic_index(workspace: Path) -> dict:
    """Build semantic index from governance metadata and chunks."""
    metadata_path = workspace_join(workspace, "metadata/file_metadata.jsonl")
    if not metadata_path.exists():
        return {"metrics": {}, "warnings": ["No metadata found"]}
    
    records = read_jsonl(metadata_path)
    governed = [r for r in records if r.get("governance_status") == "governed"]
    
    # 1. Value index: normalized values → files
    value_index: dict[str, list] = defaultdict(list)
    # 2. Patent index: patent numbers → metadata
    patent_index: dict[str, dict] = {}
    # 3. Entity-fact map: entity name → facts
    entity_facts: dict[str, list] = defaultdict(list)
    # 4. Entity-document map: entity name → source files
    entity_docs: dict[str, set] = defaultdict(set)
    
    total_facts = 0
    total_values = 0
    
    for rec in governed:
        src = rec.get("source_file", "")
        fid = rec.get("file_id", "")
        entities = rec.get("entities", [])
        facts = rec.get("facts", [])
        relations = rec.get("relations", [])
        
        # Process facts → values
        for fact in facts:
            if not isinstance(fact, dict):
                continue
            stmt = fact.get("statement", fact.get("fact", ""))
            if not stmt:
                continue
            total_facts += 1
            
            values = normalize_value(str(stmt))
            for v in values:
                key = f"{v['unit_type']}:{v['numeric']:.0f}:{v['unit']}"
                value_index[key].append({
                    "value": v["numeric"],
                    "unit": v["unit"],
                    "unit_type": v["unit_type"],
                    "surface": v["surface"],
                    "source_file": src,
                    "file_id": fid,
                    "statement": str(stmt)[:200],
                })
                total_values += 1
        
        # Process entities → build entity-fact and entity-doc maps
        for ent in entities:
            if not isinstance(ent, dict):
                continue
            name = ent.get("name", "").strip()
            etype = ent.get("type", "unknown")
            if not name or etype == "unknown":
                continue
            
            entity_docs[name].add(src)
            
            # Link facts to entities
            for fact in facts:
                if isinstance(fact, dict) and name in str(fact.get("statement", ""))[:300]:
                    entity_facts[name].append({
                        "fact": str(fact.get("statement", ""))[:200],
                        "source_file": src,
                    })
        
        # Patent index
        for ent in entities:
            if isinstance(ent, dict) and ent.get("type") == "ENT_PATENT":
                pnum = ent.get("name", "")
                patent_index[pnum] = {
                    "patent_number": pnum,
                    "source_file": src,
                    "file_id": fid,
                    "title": rec.get("summary", ""),
                    "inventor": "",
                }
        
        # Also check relations for patent info
        for rel in relations:
            if isinstance(rel, dict) and rel.get("predicate") == "REL_HOLDS_PATENT":
                pnum = rel.get("object", "")
                if pnum not in patent_index:
                    patent_index[pnum] = {
                        "patent_number": pnum,
                        "source_file": src,
                        "file_id": fid,
                        "inventor": rel.get("subject", ""),
                    }
    
    # Save outputs
    # Value index
    write_json(workspace_join(workspace, "metadata/value_index.json"), 
               {k: v[:10] for k, v in sorted(value_index.items())})
    
    # Patent index
    write_jsonl(workspace_join(workspace, "metadata/patent_index.jsonl"),
                list(patent_index.values()))
    
    # Entity-fact map
    entity_fact_out = []
    for name, facts in entity_facts.items():
        entity_fact_out.append({
            "entity": name,
            "fact_count": len(facts),
            "doc_count": len(entity_docs.get(name, set())),
            "facts": facts[:5],
        })
    write_jsonl(workspace_join(workspace, "metadata/entity_fact_index.jsonl"),
                sorted(entity_fact_out, key=lambda x: x["doc_count"], reverse=True))
    
    return {
        "metrics": {
            "governed_files": len(governed),
            "total_facts": total_facts,
            "total_values": total_values,
            "unique_values": len(value_index),
            "patents_indexed": len(patent_index),
            "entities_with_facts": len(entity_facts),
        },
        "warnings": [],
        "errors": [],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--workspace", required=True)
    args = parser.parse_args()
    
    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    
    try:
        result = build_semantic_index(workspace)
        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="success",
            input_paths=[str(workspace_join(workspace, "metadata/file_metadata.jsonl"))],
            output_paths=[
                str(workspace_join(workspace, "metadata/value_index.json")),
                str(workspace_join(workspace, "metadata/patent_index.jsonl")),
                str(workspace_join(workspace, "metadata/entity_fact_index.jsonl")),
            ],
            metrics=result["metrics"],
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="failed", errors=[{"message": str(exc)}], error_code="SEMANTIC_INDEX_FAILED",
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
