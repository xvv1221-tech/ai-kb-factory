#!/usr/bin/env python3
"""Time tagger: extract time references from chunks and tag them for search.
Runs as part of indexing pipeline or standalone.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "tag_time.py"
STAGE_ID = "stage_time_tag"

# Time patterns for extraction
TIME_PATTERNS = {
    "full_date": re.compile(r"(\d{4})[年\\-./](\d{1,2})[月\\-./](\d{1,2})日?"),
    "year_month": re.compile(r"(\d{4})[年\\-./](\d{1,2})月?"),
    "year": re.compile(r"(?<!\d)(\d{4})(?!\d)年"),
    "warranty": re.compile(r"(\d+)年[/／](\d+)万公里"),
    "period": re.compile(r"(\d{4})[年\\-./](\d{1,2})[至到\\-~]+(\d{4})[年\\-./](\d{1,2})"),
}

def extract_times(text: str) -> list[dict[str, str]]:
    """Extract time references from text. Returns list of {type, value, surface}."""
    times = []
    
    for m in TIME_PATTERNS["full_date"].finditer(text):
        y, mo, d = m.group(1), m.group(2), m.group(3)
        times.append({"type": "date", "value": f"{y}-{mo.zfill(2)}-{d.zfill(2)}", "surface": m.group(0)})
    
    for m in TIME_PATTERNS["warranty"].finditer(text):
        years, km = m.group(1), m.group(2)
        times.append({"type": "warranty", "value": f"{years}年/{km}万公里", "surface": m.group(0)})
    
    for m in TIME_PATTERNS["period"].finditer(text):
        y1, m1, y2, m2 = m.group(1), m.group(2), m.group(3), m.group(4)
        times.append({"type": "period", "value": f"{y1}-{m1.zfill(2)}~{y2}-{m2.zfill(2)}", "surface": m.group(0)})
    
    years = TIME_PATTERNS["year"].findall(text)
    for y in years:
        if 1990 <= int(y) <= 2030:
            times.append({"type": "year", "value": y, "surface": f"{y}年"})
    
    return times


def tag_chunks(workspace: Path) -> dict[str, Any]:
    """Tag all chunks with time metadata."""
    from kb_harness.io_utils import read_jsonl, write_jsonl
    
    chunks_path = workspace_join(workspace, "chunks/chunks.jsonl")
    if not chunks_path.exists():
        return {"metrics": {"chunks_tagged": 0}, "warnings": ["No chunks found"]}
    
    chunks = read_jsonl(chunks_path)
    tagged = 0
    total_times = 0
    
    for chunk in chunks:
        text = str(chunk.get("text", ""))
        times = extract_times(text)
        if times:
            chunk["time_tags"] = times
            tagged += 1
            total_times += len(times)
    
    write_jsonl(chunks_path, chunks)
    
    return {
        "metrics": {
            "total_chunks": len(chunks),
            "chunks_tagged": tagged,
            "total_time_refs": total_times,
        },
        "warnings": [],
        "errors": [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Tag chunks with time metadata.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    
    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    
    try:
        if args.dry_run:
            # Show sample extractions
            from kb_harness.io_utils import read_jsonl
            chunks = read_jsonl(workspace_join(workspace, "chunks/chunks.jsonl"))
            samples = [c for c in chunks if extract_times(str(c.get("text", "")))]
            print(f"Chunks with time: {len(samples)}/{len(chunks)}")
            for c in samples[:5]:
                times = extract_times(str(c.get("text", "")))
                print(f"  {[t['surface'] for t in times]}")
            return 0
        
        result = tag_chunks(workspace)
        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="success_with_warnings" if result["warnings"] else "success",
            input_paths=[str(workspace_join(workspace, "chunks/chunks.jsonl"))],
            output_paths=[str(workspace_join(workspace, "chunks/chunks.jsonl"))],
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
            status="failed", errors=[{"message": str(exc)}], error_code="TIME_TAG_FAILED",
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
