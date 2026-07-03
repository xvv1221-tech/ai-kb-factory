#!/usr/bin/env python3
"""Run v0.5a Shadow Baseline smoke retrieval."""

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

from kb_harness.embedding_gateway import EmbeddingGateway
from kb_harness.io_utils import read_json, read_jsonl, write_json, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.text_utils import simple_summary, top_terms
from kb_harness.tool_result import build_tool_result, utc_now
from kb_harness.vector_utils import cosine_similarity, fake_embedding

TOOL_NAME = "search_baseline.py"
STAGE_ID = "stage_8_baseline"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run smoke retrieval over chunks and mock vector index.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--query", action="append", help="Query text. Can be repeated.")
    parser.add_argument("--auto-smoke", action="store_true", help="Explicitly use auto-generated smoke queries when --query is omitted.")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    results_path = workspace_join(workspace, "retrieval/baseline_smoke_results.jsonl")
    metrics_path = workspace_join(workspace, "evals/baseline_metrics.json")
    try:
        if not workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {workspace}")
        chunks = read_jsonl(workspace_join(workspace, "chunks/chunks.jsonl"))
        embeddings = {item.get("chunk_id"): item.get("vector") for item in read_jsonl(workspace_join(workspace, "indexes/vector/embeddings.jsonl"))}
        queries = args.query or auto_queries(chunks)
        query_vectors, query_embedding_info = build_query_vectors(workspace, queries)
        records = [
            search_one(query, chunks, embeddings, query_vector=query_vectors.get(query), top_k=args.top_k)
            for query in queries
        ]
        total_results = sum(len(record["results"]) for record in records)
        metrics = {
            "schema_version": "0.1.0",
            "checked_at": utc_now(),
            "baseline_type": "shadow_smoke_test",
            "formal_evaluation": false_bool(),
            "queries": len(records),
            "chunks_available": len(chunks),
            "total_results": total_results,
            "avg_results_per_query": round(total_results / len(records), 4) if records else 0,
            "avg_top_score": round(sum((record["results"][0]["score"] if record["results"] else 0) for record in records) / len(records), 4) if records else 0,
            "passed": bool(chunks and records and total_results),
            **query_embedding_info,
        }
        warnings = []
        if not metrics["passed"]:
            warnings.append("baseline smoke test did not return results")
        if metrics.get("query_embedding_mode") == "mock" and metrics.get("index_embedding_mode") == "real":
            warnings.append("real vector index was searched with mock query embeddings")

        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=[str(workspace_join(workspace, "chunks/chunks.jsonl")), str(workspace_join(workspace, "indexes/vector"))],
                output_paths=[],
                metrics={**metrics, "dry_run": True},
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_jsonl(results_path, records)
        write_json(metrics_path, metrics)
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[str(workspace_join(workspace, "chunks/chunks.jsonl")), str(workspace_join(workspace, "indexes/vector"))],
            output_paths=[str(results_path), str(metrics_path)],
            metrics=metrics,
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
            input_paths=[str(workspace_join(workspace, "chunks/chunks.jsonl"))],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="SEARCH_BASELINE_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def build_query_vectors(workspace: Path, queries: list[str]) -> tuple[dict[str, list[float]], dict[str, Any]]:
    manifest = read_json(workspace_join(workspace, "indexes/vector_manifest.json"), default={}) or {}
    index_mode = manifest.get("embedding_mode", "mock")
    dimension = int(manifest.get("dimension") or 32)
    if index_mode == "real" and manifest.get("fallback_used") is False:
        gateway = EmbeddingGateway(
            workspace,
            mode="real",
            provider=manifest.get("provider"),
            model=manifest.get("model"),
            dimensions=dimension,
            require_real=True,
        )
        vectors = gateway.embed(queries, task_type="search_baseline_query_embedding")
        return dict(zip(queries, vectors)), {
            "index_embedding_mode": index_mode,
            "query_embedding_mode": gateway.mode,
            "query_embedding_provider": gateway.provider,
            "query_embedding_model": gateway.model,
            "query_embedding_fallback_used": gateway.fallback_used,
        }
    return {query: fake_embedding(query, dimensions=dimension) for query in queries}, {
        "index_embedding_mode": index_mode,
        "query_embedding_mode": "mock",
        "query_embedding_provider": "fake",
        "query_embedding_model": "fake-embedding",
        "query_embedding_fallback_used": False,
    }


def search_one(query: str, chunks: list[dict[str, Any]], embeddings: dict[Any, Any], *, query_vector: list[float] | None, top_k: int) -> dict[str, Any]:
    query_terms = set(tokenize(query))
    scored = []
    for chunk in chunks:
        text = str(chunk.get("text", ""))
        lexical = lexical_score(query_terms, text)
        vector = embeddings.get(chunk.get("chunk_id"))
        vector_score = cosine_similarity(query_vector or [], vector) if isinstance(vector, list) else 0.0
        score = lexical + max(0.0, vector_score)
        scored.append((score, chunk))
    top = sorted(scored, key=lambda item: item[0], reverse=True)[:top_k]
    return {
        "query": query,
        "generated_at": utc_now(),
        "baseline_type": "shadow_smoke_test",
        "results": [
            {
                "chunk_id": chunk.get("chunk_id"),
                "source_file": chunk.get("source_file"),
                "page_no": chunk.get("page_no"),
                "score": round(float(score), 6),
                "content_snippet": simple_summary(str(chunk.get("chunk_text", chunk.get("text", ""))), max_chars=180),
            }
            for score, chunk in top
            if score > 0 or chunks
        ],
    }


def auto_queries(chunks: list[dict[str, Any]]) -> list[str]:
    terms = top_terms([str(chunk.get("chunk_text", chunk.get("text", ""))) for chunk in chunks], limit=8)
    queries = terms[:5]
    fallback = ["质量 问题", "产品 工艺", "客户 需求", "标准 规范", "项目 交付"]
    for query in fallback:
        if len(queries) >= 5:
            break
        queries.append(query)
    return queries[:5]


def tokenize(text: str) -> list[str]:
    return [token.lower() for token in re.findall(r"[A-Za-z0-9_\u4e00-\u9fff]{2,}", text)]


def lexical_score(query_terms: set[str], text: str) -> float:
    if not query_terms:
        return 0.0
    haystack = text.lower()
    hits = sum(1 for term in query_terms if term.lower() in haystack)
    return hits / len(query_terms)


def false_bool() -> bool:
    return False


if __name__ == "__main__":
    raise SystemExit(main())
