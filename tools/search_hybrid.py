#!/usr/bin/env python3
"""Search with Vector + FTS5 reciprocal rank fusion."""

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
from kb_harness.retrieval_utils import (
    build_query_vectors,
    load_vector_index,
    reciprocal_rank_fusion,
    search_fts_index,
    search_vector,
    strip_internal_fields,
)
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "search_hybrid.py"
STAGE_ID = "stage_8_baseline"


def main() -> int:
    parser = argparse.ArgumentParser(description="Search with vector + FTS5 + RRF.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--query", required=True)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--vector-top-k", type=int, default=20)
    parser.add_argument("--fts-top-k", type=int, default=20)
    parser.add_argument("--rrf-k", type=int, default=60)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    results_path = workspace_join(workspace, "retrieval/hybrid_results.jsonl")
    try:
        chunks, embedding_by_chunk, manifest = load_vector_index(workspace)
        query_vectors, query_embedding_info = build_query_vectors(
            workspace,
            manifest,
            [args.query],
            task_type="search_hybrid_query_embedding",
            cache_path=workspace_join(workspace, "evals/query_embeddings.jsonl"),
        )
        vector_results = search_vector(
            args.query,
            chunks,
            embedding_by_chunk,
            query_vector=query_vectors.get(args.query),
            top_k=args.vector_top_k,
        )
        fts_results = search_fts_index(workspace, args.query, top_k=args.fts_top_k)
        fused = strip_internal_fields(
            reciprocal_rank_fusion(vector_results, fts_results, top_k=args.top_k, rrf_k=args.rrf_k)
        )
        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if not fused else "success",
                input_paths=[
                    str(workspace_join(workspace, "indexes/vector/embeddings.jsonl")),
                    str(workspace_join(workspace, "indexes/fts/fts.sqlite")),
                ],
                output_paths=[],
                metrics={
                    "query_count": 1,
                    "result_count": len(fused),
                    "vector_result_count": len(vector_results),
                    "fts_result_count": len(fts_results),
                    "rrf_k": args.rrf_k,
                    "dry_run": True,
                    **query_embedding_info,
                },
                warnings=["no hybrid results"] if not fused else ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_jsonl(results_path, [{"query": args.query, **item} for item in fused])
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if not fused else "success",
            input_paths=[
                str(workspace_join(workspace, "indexes/vector/embeddings.jsonl")),
                str(workspace_join(workspace, "indexes/fts/fts.sqlite")),
            ],
            output_paths=[str(results_path)],
            metrics={
                "query_count": 1,
                "result_count": len(fused),
                "vector_result_count": len(vector_results),
                "fts_result_count": len(fts_results),
                "rrf_k": args.rrf_k,
                **query_embedding_info,
            },
            warnings=["no hybrid results"] if not fused else [],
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
            input_paths=[
                str(workspace_join(workspace, "indexes/vector/embeddings.jsonl")),
                str(workspace_join(workspace, "indexes/fts/fts.sqlite")),
            ],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="SEARCH_HYBRID_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
