#!/usr/bin/env python3
"""Search a workspace SQLite FTS5 index."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.io_utils import write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.retrieval_utils import search_fts_index, strip_internal_fields
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "search_fts.py"
STAGE_ID = "stage_8_baseline"


def main() -> int:
    parser = argparse.ArgumentParser(description="Search indexes/fts/fts.sqlite.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--query", required=True)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    results_path = workspace_join(workspace, "retrieval/fts_results.jsonl")
    try:
        results = strip_internal_fields(search_fts_index(workspace, args.query, top_k=args.top_k))
        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if not results else "success",
                input_paths=[str(workspace_join(workspace, "indexes/fts/fts.sqlite"))],
                output_paths=[],
                metrics={"query_count": 1, "result_count": len(results), "dry_run": True},
                warnings=["no FTS results"] if not results else ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_jsonl(results_path, [{"query": args.query, **item} for item in results])
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if not results else "success",
            input_paths=[str(workspace_join(workspace, "indexes/fts/fts.sqlite"))],
            output_paths=[str(results_path)],
            metrics={"query_count": 1, "result_count": len(results)},
            warnings=["no FTS results"] if not results else [],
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
            input_paths=[str(workspace_join(workspace, "indexes/fts/fts.sqlite"))],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="SEARCH_FTS_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
