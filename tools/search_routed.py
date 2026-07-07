#!/usr/bin/env python3
"""Search using deterministic query-type routing."""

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
from kb_harness.query_type_router import classify_query_type
from kb_harness.retrieval_utils import (
    build_query_vectors,
    load_vector_index,
    reciprocal_rank_fusion,
    search_fts_index,
    search_vector,
    strip_internal_fields,
)
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "search_routed.py"
STAGE_ID = "stage_8_baseline"


def main() -> int:
    parser = argparse.ArgumentParser(description="Search with deterministic query-type routing.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--query", required=True)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--explain", action="store_true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    results_path = workspace_join(workspace, "retrieval/routed_results.jsonl")
    try:
        route = classify_query_type(args.query)
        chunks = []
        embedding_by_chunk = {}
        manifest = {}
        query_vectors = {}
        query_embedding_info = {
            "query_embedding_mode": "not_required",
            "query_embedding_provider": None,
            "query_embedding_model": None,
            "query_embedding_fallback_used": False,
            "query_embedding_cache_hits": 0,
            "query_embedding_cache_misses": 0,
        }
        if route.retriever in {"vector", "hybrid"}:
            chunks, embedding_by_chunk, manifest = load_vector_index(workspace)
            query_vectors, query_embedding_info = build_query_vectors(
                workspace,
                manifest,
                [args.query],
                task_type="search_routed_query_embedding",
                cache_path=workspace_join(workspace, "evals/query_embeddings.jsonl"),
            )
        retrieval_results = run_routed_retrieval(
            workspace=workspace,
            query=args.query,
            route_retriever=route.retriever,
            chunks=chunks,
            embedding_by_chunk=embedding_by_chunk,
            query_vector=query_vectors.get(args.query),
            top_k=args.top_k,
        )
        record = {
            "question": args.query,
            "query_type": route.query_type,
            "original_retriever": route.original_retriever,
            "selected_retriever": route.retriever,
            "routing_confidence": route.confidence,
            "routing_reason": route.reason,
            "matched_rules": route.matched_rules,
            "requires_refusal_check": route.requires_refusal_check,
            "routing_fallback_applied": route.routing_fallback_applied,
            "fallback_reason": route.fallback_reason,
            "retrieval_results": strip_internal_fields(retrieval_results),
        }
        warnings = []
        if not retrieval_results:
            warnings.append("no routed retrieval results")
        if route.requires_refusal_check:
            warnings.append("routing decision requires refusal candidate check")

        output_paths = []
        if not args.dry_run:
            write_jsonl(results_path, [record])
            output_paths.append(str(results_path))
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[
                str(workspace_join(workspace, "chunks/chunks.jsonl")),
                str(retriever_index_path(workspace, route.retriever)),
            ],
            output_paths=output_paths,
            metrics={
                "query_count": 1,
                "result_count": len(retrieval_results),
                "query_type": route.query_type,
                "original_retriever": route.original_retriever,
                "selected_retriever": route.retriever,
                "routing_confidence": route.confidence,
                "requires_refusal_check": route.requires_refusal_check,
                "routing_fallback_applied": route.routing_fallback_applied,
                "fallback_reason": route.fallback_reason,
                "dry_run": bool(args.dry_run),
                **query_embedding_info,
            },
            warnings=warnings + (["dry-run: no files written and no logs appended"] if args.dry_run else []),
        )
        if args.explain:
            result["routing_decision"] = route.to_dict()
        if not args.dry_run:
            safe_log_tool_result(workspace, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="failed",
            input_paths=[str(workspace_join(workspace, "chunks/chunks.jsonl"))],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="SEARCH_ROUTED_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def run_routed_retrieval(
    *,
    workspace: Path,
    query: str,
    route_retriever: str,
    chunks: list[dict],
    embedding_by_chunk: dict,
    query_vector: list[float] | None,
    top_k: int,
) -> list[dict]:
    if route_retriever == "fts":
        return search_fts_index(workspace, query, top_k=top_k)
    if route_retriever == "vector":
        return search_vector(query, chunks, embedding_by_chunk, query_vector=query_vector, top_k=top_k)
    vector_results = search_vector(
        query,
        chunks,
        embedding_by_chunk,
        query_vector=query_vector,
        top_k=max(top_k, 20),
    )
    fts_results = search_fts_index(workspace, query, top_k=max(top_k, 20))
    return reciprocal_rank_fusion(vector_results, fts_results, top_k=top_k)


def retriever_index_path(workspace: Path, retriever: str) -> Path:
    if retriever == "fts":
        return workspace_join(workspace, "indexes/fts/fts.sqlite")
    if retriever == "vector":
        return workspace_join(workspace, "indexes/vector/embeddings.jsonl")
    return workspace_join(workspace, "indexes")


if __name__ == "__main__":
    raise SystemExit(main())
