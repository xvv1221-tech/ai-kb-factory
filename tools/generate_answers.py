#!/usr/bin/env python3
"""Generate retrieval-grounded answers with citations for evaluation."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.io_utils import read_json, read_jsonl, write_jsonl
from kb_harness.llm_gateway import LLMGateway, LLMGatewayError
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_path, resolve_workspace, workspace_join
from kb_harness.query_type_router import QueryRoute, classify_query_type
from kb_harness.retrieval_utils import (
    build_query_vectors,
    reciprocal_rank_fusion,
    search_fts_index,
    search_vector,
)
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "generate_answers.py"
STAGE_ID = "stage_8_answer_generation"
PROMPT_VERSION = "v0.5b-answer-citation"
SUPPORTED_RETRIEVERS = {"vector", "fts", "hybrid", "routed"}
ANSWER_REQUIRED_FIELDS = ["answer", "citations", "refused", "refusal_reason", "warnings"]
ANSWER_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ANSWER_REQUIRED_FIELDS,
    "properties": {},
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate cited answers from retrieval results.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--questions", help="Path to questions JSONL (required unless --question is used)")
    parser.add_argument("--rejection-questions", help="Path to rejection questions JSONL")
    parser.add_argument("--question", help="Single question to answer (writes temp JSONL, no rejection questions needed)")
    parser.add_argument("--retriever", choices=sorted(SUPPORTED_RETRIEVERS), default="routed")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--provider", default=None)
    parser.add_argument("--mode", choices=["real", "mock"], default="mock")
    parser.add_argument("--max-llm-calls", type=int)
    parser.add_argument("--max-token-budget", type=int)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    
    # Handle --question: write temp file
    import tempfile
    temp_questions = None
    temp_rejection = None
    if args.question:
        if args.questions:
            parser.error("Cannot use both --questions and --question")
        temp_questions = tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False)
        json.dump({"question_id": "adhoc_001", "question": args.question, "question_type": "exact_lookup", "record_type": "golden"}, temp_questions)
        temp_questions.close()
        questions_path = Path(temp_questions.name)
        
        temp_rejection = tempfile.NamedTemporaryFile(mode='w', suffix='.jsonl', delete=False)
        temp_rejection.close()
        rejection_path = Path(temp_rejection.name)
    else:
        if not args.questions:
            parser.error("Either --questions or --question is required")
        questions_path = resolve_path(args.questions)
        rejection_path = resolve_path(args.rejection_questions) if args.rejection_questions else None
        if not rejection_path:
            parser.error("--rejection-questions is required when using --questions")
    
    output_path = workspace_join(workspace, "evals/answer_results.jsonl")
    try:
        bundle = generate_answer_bundle(
            workspace=workspace,
            questions_path=questions_path,
            rejection_path=rejection_path,
            retriever=args.retriever,
            top_k=args.top_k,
            mode=args.mode,
            provider_override=args.provider,
            max_llm_calls=args.max_llm_calls or 200,
            max_token_budget=args.max_token_budget or 1_000_000,
        )
        warnings = list(bundle.get("warnings", []) or [])
        
        # For single --question, print answer directly
        if args.question and bundle.get("results"):
            result = bundle["results"][0]
            print(json.dumps({
                "question": args.question,
                "answer": result.get("final_answer", ""),
                "citations": result.get("citations", []),
                "status": result.get("status", "unknown"),
            }, ensure_ascii=False, indent=2))
        
        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=input_paths(workspace, questions_path, rejection_path),
                output_paths=[], metrics=bundle.get("metrics", {}) | {"dry_run": True},
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_jsonl(output_path, bundle.get("results", []))
        result = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=input_paths(workspace, questions_path, rejection_path),
            output_paths=[str(output_path)], metrics=bundle.get("metrics", {}),
            warnings=warnings,
        )
        safe_log_tool_result(workspace, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["status"] == "success" else 1
    except Exception as exc:
        result = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="failed",
            input_paths=input_paths(workspace, questions_path, rejection_path) if not args.question else [],
            output_paths=[], errors=[{"message": str(exc)}],
            error_code="GENERATE_ANSWERS_FAILED",
        )
        safe_log_tool_result(workspace, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1
    finally:
        if temp_questions:
            os.unlink(temp_questions.name)
        if temp_rejection:
            os.unlink(temp_rejection.name)

def generate_answer_bundle(
    *,
    workspace: Path,
    questions_path: Path,
    rejection_path: Path,
    retriever: str,
    top_k: int,
    mode: str,
    provider: str | None,
    max_llm_calls: int | None = None,
    max_token_budget: int | None = None,
) -> dict[str, Any]:
    if retriever not in SUPPORTED_RETRIEVERS:
        raise ValueError(f"Unsupported retriever: {retriever}")
    chunks = read_jsonl(workspace_join(workspace, "chunks/chunks.jsonl"))
    embeddings = read_jsonl(workspace_join(workspace, "indexes/vector/embeddings.jsonl"))
    manifest = read_json(workspace_join(workspace, "indexes/vector_manifest.json"), default={}) or {}
    questions = read_jsonl(questions_path)
    rejection_questions = read_jsonl(rejection_path)
    if not chunks:
        raise FileNotFoundError("chunks/chunks.jsonl is empty or missing")
    if retriever in {"vector", "hybrid", "routed"} and not embeddings:
        raise FileNotFoundError("indexes/vector/embeddings.jsonl is empty or missing")
    if retriever in {"fts", "hybrid", "routed"} and not workspace_join(workspace, "indexes/fts/fts.sqlite").exists():
        raise FileNotFoundError("indexes/fts/fts.sqlite is missing; run tools/build_fts_index.py first")

    query_records = [
        {"record_type": "golden", **item}
        for item in questions
    ] + [
        {"record_type": "rejection", **item}
        for item in rejection_questions
    ]
    embedding_by_chunk = {item.get("chunk_id"): item.get("vector") for item in embeddings}
    query_texts = [str(item.get("question", "")) for item in query_records]
    query_vectors: dict[str, list[float]] = {}
    query_embedding_info: dict[str, Any] = {
        "query_embedding_mode": "not_required",
        "query_embedding_provider": None,
        "query_embedding_model": None,
        "query_embedding_fallback_used": False,
        "query_embedding_cache_hits": 0,
        "query_embedding_cache_misses": 0,
    }
    if retriever in {"vector", "hybrid", "routed"}:
        query_vectors, query_embedding_info = build_query_vectors(
            workspace,
            manifest,
            query_texts,
            task_type=f"generate_answers_{retriever}_query_embedding",
            cache_path=workspace_join(workspace, "evals/query_embeddings.jsonl"),
        )

    gateway = LLMGateway.from_workspace(
        workspace,
        mode=mode,
        provider=provider,
        max_calls=max_llm_calls,
        max_tokens=max_token_budget,
    )
    results = [
        generate_one_answer(
            workspace=workspace,
            question_record=record,
            retriever=retriever,
            top_k=top_k,
            chunks=chunks,
            embedding_by_chunk=embedding_by_chunk,
            query_vector=query_vectors.get(str(record.get("question", ""))),
            gateway=gateway,
        )
        for record in query_records
    ]
    refused_count = sum(1 for item in results if item.get("refused"))
    failed_count = sum(1 for item in results if item.get("status") == "failed")
    success_count = sum(1 for item in results if item.get("status") == "success")
    metrics = {
        "schema_version": "0.1.0",
        "generated_at": utc_now(),
        "retriever": retriever,
        "top_k": top_k,
        "mode": mode,
        "provider": gateway.config.provider,
        "llm_model": gateway.config.model,
        "question_count": len(questions),
        "rejection_question_count": len(rejection_questions),
        "answer_result_count": len(results),
        "success_count": success_count,
        "refused_count": refused_count,
        "failed_count": failed_count,
        "llm_calls_attempted": len(query_records),
        "llm_provider_calls": gateway.budget.calls_used,
        "llm_cost_estimate_usd": round(gateway.budget.cost_used, 6),
        **query_embedding_info,
    }
    return {"results": results, "metrics": metrics}


def generate_one_answer(
    *,
    workspace: Path,
    question_record: dict[str, Any],
    retriever: str,
    top_k: int,
    chunks: list[dict[str, Any]],
    embedding_by_chunk: dict[Any, Any],
    query_vector: list[float] | None,
    gateway: LLMGateway,
) -> dict[str, Any]:
    question = str(question_record.get("question", ""))
    route = classify_query_type(question) if retriever == "routed" else None
    selected_retriever = route.retriever if route else retriever
    retrieved = retrieve(
        query=question,
        chunks=chunks,
        embedding_by_chunk=embedding_by_chunk,
        query_vector=query_vector,
        top_k=top_k,
        workspace=workspace,
        retriever=selected_retriever,
    )
    evidence_chunks = build_evidence_chunks(retrieved)
    evidence_sufficient = bool(evidence_chunks) and not should_force_refusal(question_record, route)
    payload = {
        "question_id": question_record.get("question_id"),
        "question": question,
        "question_type": question_record.get("question_type"),
        "retriever": retriever,
        "selected_retriever": selected_retriever,
        "routing": route.to_dict() if route else None,
        "evidence_sufficient": evidence_sufficient,
        "retrieved_chunks": evidence_chunks,
    }
    base_record = {
        "record_type": question_record.get("record_type"),
        "question_id": question_record.get("question_id"),
        "question": question,
        "question_type": question_record.get("question_type") or ("rejection" if question_record.get("record_type") == "rejection" else None),
        "retriever": retriever,
        "selected_retriever": selected_retriever,
        "retrieved_chunk_ids": [item.get("chunk_id") for item in retrieved if item.get("chunk_id")],
        "routing": route.to_dict() if route else None,
        "llm_model": gateway.config.model,
    }
    try:
        data = gateway.call_json(
            task_type=f"generate_answers:{retriever}",
            prompt_version=PROMPT_VERSION,
            messages=build_answer_messages(payload),
            required_fields=ANSWER_REQUIRED_FIELDS,
            file_hash=answer_file_hash(question, retrieved),
            input_payload=payload,
            schema=ANSWER_SCHEMA,
        )
        normalized = normalize_answer(data)
        if not evidence_sufficient:
            normalized = force_refusal(normalized)
        status = "refused" if normalized["refused"] else "success"
        warnings = list(normalized.get("warnings") or [])
        if not normalized["refused"] and not normalized["citations"]:
            warnings.append("missing_citations")
        return {
            **base_record,
            **normalized,
            "status": status,
            "warnings": warnings,
        }
    except LLMGatewayError as exc:
        return {
            **base_record,
            "answer": "",
            "citations": [],
            "refused": False,
            "refusal_reason": "",
            "status": "failed",
            "warnings": [],
            "error": str(exc),
        }


def build_answer_messages(payload: dict[str, Any]) -> list[dict[str, str]]:
    system = (
        "You are a controlled knowledge-base answer generator. "
        "Use only the retrieved chunks supplied by the user. "
        "Do not use external knowledge or assumptions. "
        "Return one JSON object only."
    )
    user = "\n".join(
        [
            "Generate a concise answer under these rules:",
            "1. Only use the provided retrieved chunks.",
            "2. Do not use external knowledge.",
            "3. Every key claim must cite chunk_id or source_file.",
            "4. If evidence is insufficient, answer exactly: 当前知识库没有找到充分依据。",
            "5. If sources conflict, list the different sources.",
            "6. Do not output deterministic claims without citations.",
            "7. Do not output Markdown tables unless the question asks for one.",
            "8. Keep the answer concise.",
            "",
            "Return JSON with fields: answer, citations, refused, refusal_reason, warnings.",
            "Each citation must include source_file, chunk_id, page_no, quoted_snippet, claim_supported.",
            "",
            "ANSWER_CONTEXT_JSON:",
            json.dumps(payload, ensure_ascii=False, indent=2),
            "END_ANSWER_CONTEXT_JSON",
        ]
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def retrieve(
    *,
    query: str,
    chunks: list[dict[str, Any]],
    embedding_by_chunk: dict[Any, Any],
    query_vector: list[float] | None,
    top_k: int,
    workspace: Path,
    retriever: str,
) -> list[dict[str, Any]]:
    if retriever == "vector":
        return search_vector(query, chunks, embedding_by_chunk, query_vector=query_vector, top_k=top_k)
    if retriever == "fts":
        return search_fts_index(workspace, query, top_k=top_k)
    if retriever == "hybrid":
        vector_results = search_vector(query, chunks, embedding_by_chunk, query_vector=query_vector, top_k=max(top_k, 20))
        fts_results = search_fts_index(workspace, query, top_k=max(top_k, 20))
        return reciprocal_rank_fusion(vector_results, fts_results, top_k=top_k)
    raise ValueError(f"Unsupported retriever: {retriever}")


def build_evidence_chunks(retrieved: list[dict[str, Any]]) -> list[dict[str, Any]]:
    evidence = []
    for item in retrieved:
        text = str(item.get("_text") or item.get("content_snippet") or "")
        evidence.append(
            {
                "rank": item.get("rank"),
                "chunk_id": item.get("chunk_id"),
                "file_id": item.get("file_id"),
                "source_file": item.get("source_file") or item.get("_source_file"),
                "page_no": item.get("page_no"),
                "score": item.get("score"),
                "context_header": item.get("context_header"),
                "content_snippet": item.get("content_snippet"),
                "content": truncate_text(text, 1200),
            }
        )
    return evidence


def should_force_refusal(question_record: dict[str, Any], route: QueryRoute | None) -> bool:
    if question_record.get("record_type") == "rejection":
        return True
    return bool(route and route.requires_refusal_check)


def normalize_answer(data: dict[str, Any]) -> dict[str, Any]:
    answer = str(data.get("answer") or "").strip()
    refused = bool(data.get("refused"))
    refusal_reason = str(data.get("refusal_reason") or "").strip()
    citations = normalize_citations(data.get("citations"))
    warnings = normalize_string_list(data.get("warnings"))
    if refused and not answer:
        answer = "当前知识库没有找到充分依据。"
    if refused and not refusal_reason:
        refusal_reason = "insufficient_retrieved_evidence"
    return {
        "answer": truncate_text(answer, 2000),
        "citations": citations,
        "refused": refused,
        "refusal_reason": refusal_reason,
        "warnings": warnings,
    }


def force_refusal(answer: dict[str, Any]) -> dict[str, Any]:
    warnings = list(answer.get("warnings") or [])
    if not answer.get("refused"):
        warnings.append("forced_refusal_due_to_insufficient_evidence")
    return {
        **answer,
        "answer": "当前知识库没有找到充分依据。",
        "citations": [],
        "refused": True,
        "refusal_reason": answer.get("refusal_reason") or "insufficient_retrieved_evidence",
        "warnings": warnings,
    }


def normalize_citations(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    items = value if isinstance(value, list) else [value]
    citations = []
    for item in items:
        if not isinstance(item, dict):
            continue
        chunk_id = str(item.get("chunk_id") or "").strip()
        source_file = str(item.get("source_file") or "").strip()
        snippet = str(item.get("quoted_snippet") or item.get("snippet") or "").strip()
        if not chunk_id and not source_file:
            continue
        citations.append(
            {
                "source_file": source_file,
                "chunk_id": chunk_id,
                "page_no": item.get("page_no"),
                "quoted_snippet": truncate_text(snippet, 260),
                "claim_supported": bool(item.get("claim_supported", True)),
            }
        )
    return citations


def normalize_string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item) for item in value if str(item)]
    return [str(value)]


def answer_file_hash(question: str, retrieved: list[dict[str, Any]]) -> str:
    payload = {
        "question": question,
        "chunk_ids": [item.get("chunk_id") for item in retrieved],
        "snippets": [item.get("content_snippet") for item in retrieved],
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def truncate_text(text: str, limit: int) -> str:
    normalized = " ".join(str(text or "").split())
    if len(normalized) <= limit:
        return normalized
    return normalized[: limit - 3].rstrip() + "..."


def input_paths(workspace: Path, questions_path: Path, rejection_path: Path) -> list[str]:
    return [
        str(workspace_join(workspace, "chunks/chunks.jsonl")),
        str(workspace_join(workspace, "indexes/vector/embeddings.jsonl")),
        str(workspace_join(workspace, "indexes/fts/fts.sqlite")),
        str(questions_path),
        str(rejection_path),
    ]


if __name__ == "__main__":
    raise SystemExit(main())
