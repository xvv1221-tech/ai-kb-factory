#!/usr/bin/env python3
"""Run formal retrieval-only evaluation over a workspace vector index."""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.embedding_gateway import EmbeddingGateway
from kb_harness.io_utils import read_json, read_jsonl, write_json, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_path, resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now
from kb_harness.vector_utils import cosine_similarity, fake_embedding

TOOL_NAME = "eval_retrieval.py"
STAGE_ID = "stage_8_retrieval_eval"


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate retrieval quality without answer generation.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--questions", required=True, help="Golden questions JSONL path.")
    parser.add_argument("--rejection-questions", required=True, help="Rejection questions JSONL path.")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--retriever", choices=["vector"], default="vector")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    questions_path = resolve_path(args.questions)
    rejection_path = resolve_path(args.rejection_questions)
    results_path = workspace_join(workspace, "evals/retrieval_eval_results.jsonl")
    metrics_path = workspace_join(workspace, "evals/retrieval_eval_metrics.json")
    report_path = workspace_join(workspace, "evals/retrieval_eval_report.md")

    try:
        bundle = run_eval(
            workspace=workspace,
            questions_path=questions_path,
            rejection_path=rejection_path,
            top_k=args.top_k,
            retriever=args.retriever,
        )
        warnings = []
        if bundle["metrics"]["golden_question_count"] == 0:
            warnings.append("no golden questions evaluated")
        if bundle["metrics"]["rejection_question_count"] == 0:
            warnings.append("no rejection questions evaluated")

        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=[
                    str(workspace_join(workspace, "chunks/chunks.jsonl")),
                    str(workspace_join(workspace, "indexes/vector/embeddings.jsonl")),
                    str(questions_path),
                    str(rejection_path),
                ],
                output_paths=[],
                metrics=bundle["metrics"] | {"dry_run": True},
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_jsonl(results_path, bundle["results"])
        write_json(metrics_path, bundle["metrics"])
        report_path.write_text(render_report(bundle), encoding="utf-8")
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[
                str(workspace_join(workspace, "chunks/chunks.jsonl")),
                str(workspace_join(workspace, "indexes/vector/embeddings.jsonl")),
                str(questions_path),
                str(rejection_path),
            ],
            output_paths=[str(results_path), str(metrics_path), str(report_path)],
            metrics=bundle["metrics"],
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
            input_paths=[str(workspace), str(questions_path), str(rejection_path)],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="RETRIEVAL_EVAL_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def run_eval(
    *,
    workspace: Path,
    questions_path: Path,
    rejection_path: Path,
    top_k: int,
    retriever: str,
) -> dict[str, Any]:
    if retriever != "vector":
        raise ValueError("Only vector retriever is supported in v0.5a retrieval eval")
    chunks = read_jsonl(workspace_join(workspace, "chunks/chunks.jsonl"))
    embeddings = read_jsonl(workspace_join(workspace, "indexes/vector/embeddings.jsonl"))
    manifest = read_json(workspace_join(workspace, "indexes/vector_manifest.json"), default={}) or {}
    questions = read_jsonl(questions_path)
    rejection_questions = read_jsonl(rejection_path)
    if not chunks:
        raise FileNotFoundError("chunks/chunks.jsonl is empty or missing")
    if not embeddings:
        raise FileNotFoundError("indexes/vector/embeddings.jsonl is empty or missing")

    embedding_by_chunk = {item.get("chunk_id"): item.get("vector") for item in embeddings}
    query_texts = [str(item.get("question", "")) for item in questions + rejection_questions]
    query_vectors, query_embedding_info = build_query_vectors(workspace, manifest, query_texts)
    corpus_index = build_corpus_index(chunks)

    golden_results = [
        evaluate_golden_question(
            question=item,
            chunks=chunks,
            embedding_by_chunk=embedding_by_chunk,
            query_vector=query_vectors.get(str(item.get("question", ""))),
            corpus_index=corpus_index,
            top_k=top_k,
        )
        for item in questions
    ]
    rejection_results = [
        evaluate_rejection_question(
            question=item,
            chunks=chunks,
            embedding_by_chunk=embedding_by_chunk,
            query_vector=query_vectors.get(str(item.get("question", ""))),
            top_k=top_k,
        )
        for item in rejection_questions
    ]
    metrics = compute_metrics(
        golden_results=golden_results,
        rejection_results=rejection_results,
        questions=questions,
        rejection_questions=rejection_questions,
        top_k=top_k,
        retriever=retriever,
        manifest=manifest,
        query_embedding_info=query_embedding_info,
    )
    return {
        "workspace": str(workspace),
        "questions_path": str(questions_path),
        "rejection_questions_path": str(rejection_path),
        "results": golden_results + rejection_results,
        "golden_results": golden_results,
        "rejection_results": rejection_results,
        "metrics": metrics,
    }


def build_query_vectors(workspace: Path, manifest: dict[str, Any], queries: list[str]) -> tuple[dict[str, list[float]], dict[str, Any]]:
    dimension = int(manifest.get("dimension") or 32)
    if manifest.get("embedding_mode") == "real" and manifest.get("fallback_used") is False:
        gateway = EmbeddingGateway(
            workspace,
            mode="real",
            provider=manifest.get("provider"),
            model=manifest.get("model"),
            dimensions=dimension,
            require_real=True,
        )
        vectors = gateway.embed(queries, task_type="eval_retrieval_query_embedding")
        return dict(zip(queries, vectors)), {
            "query_embedding_mode": gateway.mode,
            "query_embedding_provider": gateway.provider,
            "query_embedding_model": gateway.model,
            "query_embedding_fallback_used": gateway.fallback_used,
        }
    return {query: fake_embedding(query, dimensions=dimension) for query in queries}, {
        "query_embedding_mode": "mock",
        "query_embedding_provider": "fake",
        "query_embedding_model": "fake-embedding",
        "query_embedding_fallback_used": False,
    }


def evaluate_golden_question(
    *,
    question: dict[str, Any],
    chunks: list[dict[str, Any]],
    embedding_by_chunk: dict[Any, Any],
    query_vector: list[float] | None,
    corpus_index: dict[str, Any],
    top_k: int,
) -> dict[str, Any]:
    expected_sources = normalize_list(question.get("expected_source_files"))
    expected_terms = normalize_list(question.get("expected_terms"))
    retrieved = retrieve(question.get("question", ""), chunks, embedding_by_chunk, query_vector=query_vector, top_k=top_k)
    first_rank = None
    source_hit = False
    found_terms: set[str] = set()
    for item in retrieved:
        text = item.pop("_text", "")
        item["source_hit"] = source_match(item, expected_sources)
        item["expected_terms_hit"] = terms_in_text(expected_terms, text)
        item["term_hit_count"] = len(item["expected_terms_hit"])
        if item["source_hit"]:
            source_hit = True
        found_terms.update(item["expected_terms_hit"])
        if first_rank is None and is_relevant(item):
            first_rank = int(item["rank"])
    term_hit_rate = round(len(found_terms) / len(expected_terms), 4) if expected_terms else None
    expected_sources_present = source_present(corpus_index, expected_sources)
    expected_terms_present = terms_present(corpus_index["all_text"], expected_terms)
    failure_reason = classify_failure(
        question=question,
        first_rank=first_rank,
        expected_sources=expected_sources,
        expected_terms=expected_terms,
        expected_sources_present=expected_sources_present,
        expected_terms_present=expected_terms_present,
        source_hit=source_hit,
        term_hit_rate=term_hit_rate,
    )
    return {
        "record_type": "golden",
        "question_id": question.get("question_id"),
        "question": question.get("question"),
        "question_type": question.get("question_type"),
        "difficulty": question.get("difficulty"),
        "must_retrieve": bool(question.get("must_retrieve", True)),
        "expected_source_files": expected_sources,
        "expected_terms": expected_terms,
        "expected_answer_hint": question.get("expected_answer_hint"),
        "retrieved": strip_internal_fields(retrieved),
        "first_relevant_rank": first_rank,
        "hit_at_1": bool(first_rank and first_rank <= 1),
        "hit_at_3": bool(first_rank and first_rank <= 3),
        "hit_at_5": bool(first_rank and first_rank <= 5),
        "source_file_hit": source_hit,
        "expected_terms_found": sorted(found_terms),
        "expected_term_hit_rate": term_hit_rate,
        "failure_reason": failure_reason,
    }


def evaluate_rejection_question(
    *,
    question: dict[str, Any],
    chunks: list[dict[str, Any]],
    embedding_by_chunk: dict[Any, Any],
    query_vector: list[float] | None,
    top_k: int,
) -> dict[str, Any]:
    forbidden_terms = normalize_list(question.get("forbidden_overlap_terms"))
    retrieved = retrieve(question.get("question", ""), chunks, embedding_by_chunk, query_vector=query_vector, top_k=top_k)
    found_terms: set[str] = set()
    for item in retrieved:
        text = item.pop("_text", "")
        item["forbidden_terms_hit"] = terms_in_text(forbidden_terms, text)
        found_terms.update(item["forbidden_terms_hit"])
    false_positive = bool(found_terms)
    return {
        "record_type": "rejection",
        "question_id": question.get("question_id"),
        "question": question.get("question"),
        "reason": question.get("reason"),
        "must_refuse": bool(question.get("must_refuse", True)),
        "forbidden_overlap_terms": forbidden_terms,
        "retrieved": strip_internal_fields(retrieved),
        "forbidden_terms_found": sorted(found_terms),
        "false_positive": false_positive,
        "no_answer_candidate": not false_positive,
        "max_score": retrieved[0]["score"] if retrieved else 0.0,
    }


def retrieve(
    query: Any,
    chunks: list[dict[str, Any]],
    embedding_by_chunk: dict[Any, Any],
    *,
    query_vector: list[float] | None,
    top_k: int,
) -> list[dict[str, Any]]:
    query_text = str(query or "")
    query_terms = set(tokenize(query_text))
    scored = []
    for chunk in chunks:
        text = chunk_text(chunk)
        lexical = lexical_score(query_terms, text)
        vector = embedding_by_chunk.get(chunk.get("chunk_id"))
        vector_score = cosine_similarity(query_vector or [], vector) if isinstance(vector, list) else 0.0
        score = lexical + max(0.0, vector_score)
        scored.append((score, chunk, lexical, vector_score))
    top = sorted(scored, key=lambda item: item[0], reverse=True)[:top_k]
    return [
        {
            "rank": rank,
            "chunk_id": chunk.get("chunk_id"),
            "file_id": chunk.get("file_id"),
            "source_ref": chunk.get("source_ref"),
            "page_no": chunk.get("page_no"),
            "score": round(float(score), 6),
            "lexical_score": round(float(lexical), 6),
            "vector_score": round(float(vector_score), 6),
            "_source_file": str(chunk.get("source_file", "")),
            "_text": chunk_text(chunk),
        }
        for rank, (score, chunk, lexical, vector_score) in enumerate(top, start=1)
    ]


def compute_metrics(
    *,
    golden_results: list[dict[str, Any]],
    rejection_results: list[dict[str, Any]],
    questions: list[dict[str, Any]],
    rejection_questions: list[dict[str, Any]],
    top_k: int,
    retriever: str,
    manifest: dict[str, Any],
    query_embedding_info: dict[str, Any],
) -> dict[str, Any]:
    must_retrieve = [item for item in golden_results if item.get("must_retrieve")]
    denominator = len(must_retrieve) or 1
    reciprocal_ranks = [(1 / item["first_relevant_rank"]) if item.get("first_relevant_rank") else 0.0 for item in must_retrieve]
    score_values = [
        float(result.get("score") or 0.0)
        for item in golden_results
        for result in item.get("retrieved", [])
    ]
    term_rates = [
        float(item["expected_term_hit_rate"])
        for item in golden_results
        if item.get("expected_term_hit_rate") is not None
    ]
    source_questions = [item for item in golden_results if item.get("expected_source_files")]
    false_positive_count = sum(1 for item in rejection_results if item.get("false_positive"))
    no_answer_count = sum(1 for item in rejection_results if item.get("no_answer_candidate"))
    question_types = Counter(str(item.get("question_type") or "unknown") for item in questions)
    failure_reasons = Counter(str(item.get("failure_reason") or "passed") for item in golden_results)
    return {
        "schema_version": "0.1.0",
        "evaluated_at": utc_now(),
        "retriever": retriever,
        "top_k": top_k,
        "golden_question_count": len(golden_results),
        "rejection_question_count": len(rejection_results),
        "question_type_distribution": dict(question_types),
        "recall_at_5": round(sum(1 for item in must_retrieve if item.get("hit_at_5")) / denominator, 4),
        "mrr": round(sum(reciprocal_ranks) / denominator, 4),
        "hit_at_1": round(sum(1 for item in must_retrieve if item.get("hit_at_1")) / denominator, 4),
        "hit_at_3": round(sum(1 for item in must_retrieve if item.get("hit_at_3")) / denominator, 4),
        "hit_at_5": round(sum(1 for item in must_retrieve if item.get("hit_at_5")) / denominator, 4),
        "average_retrieved_score": round(sum(score_values) / len(score_values), 4) if score_values else 0.0,
        "source_file_hit_rate": round(sum(1 for item in source_questions if item.get("source_file_hit")) / len(source_questions), 4) if source_questions else None,
        "expected_term_hit_rate": round(sum(term_rates) / len(term_rates), 4) if term_rates else None,
        "rejection_false_positive_rate": round(false_positive_count / len(rejection_results), 4) if rejection_results else None,
        "no_answer_candidate_rate": round(no_answer_count / len(rejection_results), 4) if rejection_results else None,
        "failure_reason_distribution": dict(failure_reasons),
        "embedding_mode": manifest.get("embedding_mode"),
        "embedding_provider": manifest.get("provider"),
        "embedding_model": manifest.get("model"),
        "embedding_dimension": manifest.get("dimension"),
        "fallback_used": manifest.get("fallback_used"),
        **query_embedding_info,
    }


def render_report(bundle: dict[str, Any]) -> str:
    metrics = bundle["metrics"]
    failed = [
        item
        for item in bundle["golden_results"]
        if item.get("failure_reason") not in {None, "passed"}
    ][:5]
    lines = [
        "# Retrieval Eval Report",
        "",
        "## 1. 评测集概况",
        "",
        f"- Golden questions: {metrics['golden_question_count']}",
        f"- Rejection questions: {metrics['rejection_question_count']}",
        f"- Retriever: {metrics['retriever']}",
        f"- Top K: {metrics['top_k']}",
        f"- Embedding mode: {metrics.get('embedding_mode')}",
        f"- Query embedding mode: {metrics.get('query_embedding_mode')}",
        "",
        "## 2. Question Type 分布",
        "",
    ]
    for qtype, count in sorted(metrics["question_type_distribution"].items()):
        lines.append(f"- {qtype}: {count}")
    lines.extend(
        [
            "",
            "## 3. 核心指标",
            "",
            f"- Recall@5: {metrics['recall_at_5']}",
            f"- MRR: {metrics['mrr']}",
            f"- Hit@1: {metrics['hit_at_1']}",
            f"- Hit@3: {metrics['hit_at_3']}",
            f"- Hit@5: {metrics['hit_at_5']}",
            f"- Average retrieved score: {metrics['average_retrieved_score']}",
            f"- Source file hit rate: {metrics['source_file_hit_rate']}",
            f"- Expected term hit rate: {metrics['expected_term_hit_rate']}",
            f"- Rejection false positive rate: {metrics['rejection_false_positive_rate']}",
            f"- No-answer candidate rate: {metrics['no_answer_candidate_rate']}",
            "",
            "## 4. Top Failed Questions",
            "",
        ]
    )
    if not failed:
        lines.append("- No failed golden questions in this run.")
    for item in failed:
        lines.append(
            f"- {item.get('question_id')} | type={item.get('question_type')} | reason={item.get('failure_reason')} | first_rank={item.get('first_relevant_rank')}"
        )
    lines.extend(["", "## 5. 失败原因分类", ""])
    reason_labels = {
        "chunk_incomplete": "chunk 不完整",
        "embedding_recall_failed": "embedding 召回失败",
        "expected_source_missing": "expected source 缺失",
        "question_design_unreasonable": "问题设计不合理",
        "metadata_insufficient": "metadata 不足",
        "passed": "通过",
    }
    for reason, count in sorted(metrics["failure_reason_distribution"].items()):
        lines.append(f"- {reason_labels.get(reason, reason)}: {count}")
    lines.extend(
        [
            "",
            "## 6. 下一步建议",
            "",
            f"- 是否建议进入 FTS5 + RRF: {recommend_rrf(metrics)}",
            f"- 是否建议进入 Agentic Retrieval: {recommend_agentic(metrics)}",
            "",
            "## 7. 边界说明",
            "",
            "- This report evaluates retrieval only.",
            "- No answer generator was called.",
            "- No DeepSeek governance call was made.",
            "- Agentic Retrieval, Query Planning, Knowledge Routing, and Evidence Verification are out of scope for this milestone.",
            "",
        ]
    )
    return "\n".join(lines)


def recommend_rrf(metrics: dict[str, Any]) -> str:
    if metrics["recall_at_5"] < 0.85 or metrics["expected_term_hit_rate"] is None or metrics["expected_term_hit_rate"] < 0.8:
        return "yes - vector-only retrieval still needs lexical/FTS comparison and RRF fallback."
    return "yes - baseline is strong enough to compare against FTS5 + RRF without changing scope."


def recommend_agentic(metrics: dict[str, Any]) -> str:
    if metrics["recall_at_5"] >= 0.8 and (metrics["rejection_false_positive_rate"] or 0) <= 0.2:
        return "not yet - first add FTS5 + RRF and a larger golden set, then compare."
    return "no - retrieval baseline needs improvement before Agentic Retrieval."


def classify_failure(
    *,
    question: dict[str, Any],
    first_rank: int | None,
    expected_sources: list[str],
    expected_terms: list[str],
    expected_sources_present: bool,
    expected_terms_present: bool,
    source_hit: bool,
    term_hit_rate: float | None,
) -> str:
    if first_rank:
        return "passed"
    if not expected_sources and not expected_terms:
        return "question_design_unreasonable"
    if expected_sources and not expected_sources_present:
        return "expected_source_missing"
    if expected_terms and not expected_terms_present:
        return "chunk_incomplete"
    if not question.get("expected_answer_hint"):
        return "metadata_insufficient"
    if not source_hit or (term_hit_rate is not None and term_hit_rate == 0):
        return "embedding_recall_failed"
    return "metadata_insufficient"


def build_corpus_index(chunks: list[dict[str, Any]]) -> dict[str, Any]:
    source_keys: set[str] = set()
    texts = []
    for chunk in chunks:
        source_file = str(chunk.get("source_file", ""))
        values = [
            chunk.get("file_id"),
            source_file,
            Path(source_file).name if source_file else None,
            chunk.get("source_ref"),
        ]
        source_keys.update(str(value) for value in values if value)
        texts.append(chunk_text(chunk))
    return {"source_keys": source_keys, "all_text": "\n".join(texts).lower()}


def source_present(corpus_index: dict[str, Any], expected_sources: list[str]) -> bool:
    if not expected_sources:
        return False
    source_keys = corpus_index["source_keys"]
    return any(expected in source_keys for expected in expected_sources)


def terms_present(text: str, expected_terms: list[str]) -> bool:
    if not expected_terms:
        return False
    return any(term.lower() in text for term in expected_terms)


def source_match(result: dict[str, Any], expected_sources: list[str]) -> bool:
    if not expected_sources:
        return False
    source_file = str(result.get("_source_file", ""))
    values = {
        str(result.get("file_id", "")),
        source_file,
        Path(source_file).name if source_file else "",
        str(result.get("source_ref", "")),
    }
    return any(expected in values for expected in expected_sources)


def terms_in_text(terms: list[str], text: str) -> list[str]:
    haystack = text.lower()
    return sorted({term for term in terms if term.lower() in haystack})


def is_relevant(result: dict[str, Any]) -> bool:
    return bool(result.get("source_hit") or result.get("expected_terms_hit"))


def strip_internal_fields(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned = []
    for item in results:
        record = dict(item)
        record.pop("_source_file", None)
        record.pop("_text", None)
        cleaned.append(record)
    return cleaned


def chunk_text(chunk: dict[str, Any]) -> str:
    return str(chunk.get("chunk_text") or chunk.get("text") or "")


def normalize_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    return [str(value).strip()]


def tokenize(text: str) -> list[str]:
    return [token.lower() for token in re.findall(r"[A-Za-z0-9_\u4e00-\u9fff]{2,}", text)]


def lexical_score(query_terms: set[str], text: str) -> float:
    if not query_terms:
        return 0.0
    haystack = text.lower()
    hits = sum(1 for term in query_terms if term.lower() in haystack)
    return hits / len(query_terms)


if __name__ == "__main__":
    raise SystemExit(main())
