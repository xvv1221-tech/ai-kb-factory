#!/usr/bin/env python3
"""Run formal retrieval-only evaluation over workspace retrievers."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.io_utils import read_json, read_jsonl, write_json, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_path, resolve_workspace, workspace_join
from kb_harness.query_type_router import QueryRoute, classify_query_type
from kb_harness.retrieval_utils import (
    build_query_vectors,
    chunk_text,
    reciprocal_rank_fusion,
    search_fts_index,
    search_vector,
    strip_internal_fields,
)
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "eval_retrieval.py"
STAGE_ID = "stage_8_retrieval_eval"
BASELINE_RETRIEVERS = ("vector", "fts", "hybrid")
RETRIEVERS = (*BASELINE_RETRIEVERS, "routed")


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate retrieval quality without answer generation.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--questions", required=True, help="Golden questions JSONL path.")
    parser.add_argument("--rejection-questions", required=True, help="Rejection questions JSONL path.")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--retriever", choices=RETRIEVERS, default="vector")
    parser.add_argument("--output-prefix", default=None, help="Optional eval output prefix, e.g. expanded.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    questions_path = resolve_path(args.questions)
    rejection_path = resolve_path(args.rejection_questions)
    output_prefix = args.output_prefix or infer_output_prefix(questions_path, rejection_path)
    results_path, metrics_path, report_path = eval_output_paths(workspace, args.retriever, output_prefix)
    comparison_path = comparison_report_path(workspace, output_prefix)
    routed_comparison_path = routed_comparison_report_path(workspace, output_prefix)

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
                    str(retriever_index_path(workspace, args.retriever)),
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
        output_paths = [str(results_path), str(metrics_path), str(report_path)]
        if args.retriever == "vector" and not output_prefix:
            write_legacy_vector_outputs(workspace, bundle)
        comparison_report = render_comparison_report(workspace, output_prefix=output_prefix)
        if comparison_report:
            comparison_path.write_text(comparison_report, encoding="utf-8")
            output_paths.append(str(comparison_path))
        routed_comparison_report = render_routed_comparison_report(workspace, output_prefix=output_prefix)
        if routed_comparison_report:
            routed_comparison_path.write_text(routed_comparison_report, encoding="utf-8")
            output_paths.append(str(routed_comparison_path))
            if output_prefix:
                legacy_routed_path = routed_comparison_report_path(workspace, None)
                legacy_routed_path.write_text(routed_comparison_report, encoding="utf-8")
                output_paths.append(str(legacy_routed_path))
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[
                str(workspace_join(workspace, "chunks/chunks.jsonl")),
                str(retriever_index_path(workspace, args.retriever)),
                str(questions_path),
                str(rejection_path),
            ],
            output_paths=output_paths,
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
    chunks = read_jsonl(workspace_join(workspace, "chunks/chunks.jsonl"))
    manifest = read_json(workspace_join(workspace, "indexes/vector_manifest.json"), default={}) or {}
    questions = read_jsonl(questions_path)
    rejection_questions = read_jsonl(rejection_path)
    if not chunks:
        raise FileNotFoundError("chunks/chunks.jsonl is empty or missing")
    if retriever not in RETRIEVERS:
        raise ValueError(f"Unsupported retriever: {retriever}")

    embedding_by_chunk: dict[Any, Any] = {}
    if retriever in {"vector", "hybrid", "routed"}:
        embeddings = read_jsonl(workspace_join(workspace, "indexes/vector/embeddings.jsonl"))
        if not embeddings:
            raise FileNotFoundError("indexes/vector/embeddings.jsonl is empty or missing")
        embedding_by_chunk = {item.get("chunk_id"): item.get("vector") for item in embeddings}
    if retriever in {"fts", "hybrid", "routed"} and not workspace_join(workspace, "indexes/fts/fts.sqlite").exists():
        raise FileNotFoundError("indexes/fts/fts.sqlite is missing; run tools/build_fts_index.py first")

    query_texts = [str(item.get("question", "")) for item in questions + rejection_questions]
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
            task_type=f"eval_retrieval_{retriever}_query_embedding",
            cache_path=workspace_join(workspace, "evals/query_embeddings.jsonl"),
        )
    corpus_index = build_corpus_index(chunks)

    golden_results = [
        evaluate_golden_question(
            question=item,
            chunks=chunks,
            embedding_by_chunk=embedding_by_chunk,
            query_vector=query_vectors.get(str(item.get("question", ""))),
            corpus_index=corpus_index,
            top_k=top_k,
            workspace=workspace,
            retriever=retriever,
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
            workspace=workspace,
            retriever=retriever,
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


def evaluate_golden_question(
    *,
    question: dict[str, Any],
    chunks: list[dict[str, Any]],
    embedding_by_chunk: dict[Any, Any],
    query_vector: list[float] | None,
    corpus_index: dict[str, Any],
    top_k: int,
    workspace: Path,
    retriever: str,
) -> dict[str, Any]:
    expected_sources = normalize_list(question.get("expected_source_files"))
    expected_terms = normalize_list(question.get("expected_terms"))
    route = route_for_query(retriever, question.get("question", ""))
    retrieved = retrieve(
        question.get("question", ""),
        chunks,
        embedding_by_chunk,
        query_vector=query_vector,
        top_k=top_k,
        workspace=workspace,
        retriever=route.retriever if route else retriever,
    )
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
        **route_fields(route),
    }


def evaluate_rejection_question(
    *,
    question: dict[str, Any],
    chunks: list[dict[str, Any]],
    embedding_by_chunk: dict[Any, Any],
    query_vector: list[float] | None,
    top_k: int,
    workspace: Path,
    retriever: str,
) -> dict[str, Any]:
    forbidden_terms = normalize_list(question.get("forbidden_overlap_terms"))
    route = route_for_query(retriever, question.get("question", ""))
    retrieved = retrieve(
        question.get("question", ""),
        chunks,
        embedding_by_chunk,
        query_vector=query_vector,
        top_k=top_k,
        workspace=workspace,
        retriever=route.retriever if route else retriever,
    )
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
        **route_fields(route),
    }


def route_for_query(retriever: str, query: Any) -> QueryRoute | None:
    if retriever != "routed":
        return None
    return classify_query_type(str(query or ""))


def route_fields(route: QueryRoute | None) -> dict[str, Any]:
    if route is None:
        return {}
    return {
        "routed_query_type": route.query_type,
        "original_retriever": route.original_retriever,
        "selected_retriever": route.retriever,
        "routing_confidence": route.confidence,
        "routing_reason": route.reason,
        "matched_rules": route.matched_rules,
        "requires_refusal_check": route.requires_refusal_check,
        "routing_fallback_applied": route.routing_fallback_applied,
        "fallback_reason": route.fallback_reason,
    }


def retrieve(
    query: Any,
    chunks: list[dict[str, Any]],
    embedding_by_chunk: dict[Any, Any],
    *,
    query_vector: list[float] | None,
    top_k: int,
    workspace: Path,
    retriever: str,
) -> list[dict[str, Any]]:
    query_text = str(query or "")
    if retriever == "vector":
        return search_vector(query_text, chunks, embedding_by_chunk, query_vector=query_vector, top_k=top_k)
    if retriever == "fts":
        return search_fts_index(workspace, query_text, top_k=top_k)
    if retriever == "hybrid":
        vector_results = search_vector(
            query_text,
            chunks,
            embedding_by_chunk,
            query_vector=query_vector,
            top_k=max(top_k, 20),
        )
        fts_results = search_fts_index(workspace, query_text, top_k=max(top_k, 20))
        return reciprocal_rank_fusion(vector_results, fts_results, top_k=top_k)
    raise ValueError(f"Unsupported retriever: {retriever}")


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
    difficulties = Counter(str(item.get("difficulty") or "unknown") for item in questions)
    failure_reasons = Counter(str(item.get("failure_reason") or "passed") for item in golden_results)
    routing_metrics = compute_routing_metrics(golden_results, rejection_results)
    return {
        "schema_version": "0.1.0",
        "evaluated_at": utc_now(),
        "retriever": retriever,
        "top_k": top_k,
        "golden_question_count": len(golden_results),
        "rejection_question_count": len(rejection_results),
        "question_type_distribution": dict(question_types),
        "difficulty_distribution": dict(difficulties),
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
        "metrics_by_question_type": grouped_retrieval_metrics(golden_results, group_field="question_type"),
        "metrics_by_difficulty": grouped_retrieval_metrics(golden_results, group_field="difficulty"),
        "failure_reason_distribution": dict(failure_reasons),
        **routing_metrics,
        "embedding_mode": manifest.get("embedding_mode"),
        "embedding_provider": manifest.get("provider"),
        "embedding_model": manifest.get("model"),
        "embedding_dimension": manifest.get("dimension"),
        "fallback_used": manifest.get("fallback_used"),
        **query_embedding_info,
    }


def grouped_retrieval_metrics(golden_results: list[dict[str, Any]], *, group_field: str) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in golden_results:
        grouped.setdefault(str(item.get(group_field) or "unknown"), []).append(item)
    return {group: summarize_golden_group(items) for group, items in sorted(grouped.items())}


def compute_routing_metrics(
    golden_results: list[dict[str, Any]],
    rejection_results: list[dict[str, Any]],
) -> dict[str, Any]:
    routed_records = [item for item in [*golden_results, *rejection_results] if item.get("selected_retriever")]
    if not routed_records:
        return {
            "routing_accuracy": None,
            "routing_match_count": 0,
            "routing_mismatch_count": 0,
            "selected_retriever_distribution": {},
            "requires_refusal_check_count": 0,
            "routing_fallback_count": 0,
            "fallback_reason_distribution": {},
            "changed_route_questions": [],
            "average_routing_confidence": None,
            "routing_mismatches": [],
        }
    matches = [item for item in routed_records if route_matches_label(item)]
    confidences = [float(item.get("routing_confidence") or 0.0) for item in routed_records]
    selected_distribution = Counter(str(item.get("selected_retriever") or "unknown") for item in routed_records)
    fallback_records = [item for item in routed_records if item.get("routing_fallback_applied")]
    fallback_reasons = Counter(str(item.get("fallback_reason") or "unspecified") for item in fallback_records)
    changed_route_questions = [
        {
            "question_id": item.get("question_id"),
            "question_type": item.get("question_type") or expected_route_type(item),
            "original_retriever": item.get("original_retriever"),
            "selected_retriever": item.get("selected_retriever"),
            "fallback_reason": item.get("fallback_reason"),
        }
        for item in fallback_records
    ][:20]
    mismatches = [
        {
            "question_id": item.get("question_id"),
            "expected_question_type": expected_route_type(item),
            "routed_query_type": item.get("routed_query_type"),
            "selected_retriever": item.get("selected_retriever"),
            "matched_rules": item.get("matched_rules") or [],
        }
        for item in routed_records
        if not route_matches_label(item)
    ][:20]
    return {
        "routing_accuracy": round(len(matches) / len(routed_records), 4),
        "routing_match_count": len(matches),
        "routing_mismatch_count": len(routed_records) - len(matches),
        "selected_retriever_distribution": dict(selected_distribution),
        "requires_refusal_check_count": sum(1 for item in routed_records if item.get("requires_refusal_check")),
        "routing_fallback_count": len(fallback_records),
        "fallback_reason_distribution": dict(fallback_reasons),
        "changed_route_questions": changed_route_questions,
        "average_routing_confidence": round(sum(confidences) / len(confidences), 4),
        "routing_mismatches": mismatches,
    }


def route_matches_label(item: dict[str, Any]) -> bool:
    return str(item.get("routed_query_type") or "") == expected_route_type(item)


def expected_route_type(item: dict[str, Any]) -> str:
    if item.get("record_type") == "rejection":
        return "rejection_candidate"
    question_type = str(item.get("question_type") or "unknown")
    if question_type == "rejection":
        return "rejection_candidate"
    return question_type


def summarize_golden_group(items: list[dict[str, Any]]) -> dict[str, Any]:
    must_retrieve = [item for item in items if item.get("must_retrieve")]
    denominator = len(must_retrieve) or 1
    reciprocal_ranks = [(1 / item["first_relevant_rank"]) if item.get("first_relevant_rank") else 0.0 for item in must_retrieve]
    term_rates = [
        float(item["expected_term_hit_rate"])
        for item in items
        if item.get("expected_term_hit_rate") is not None
    ]
    source_questions = [item for item in items if item.get("expected_source_files")]
    return {
        "question_count": len(items),
        "recall_at_5": round(sum(1 for item in must_retrieve if item.get("hit_at_5")) / denominator, 4),
        "mrr": round(sum(reciprocal_ranks) / denominator, 4),
        "hit_at_1": round(sum(1 for item in must_retrieve if item.get("hit_at_1")) / denominator, 4),
        "hit_at_3": round(sum(1 for item in must_retrieve if item.get("hit_at_3")) / denominator, 4),
        "hit_at_5": round(sum(1 for item in must_retrieve if item.get("hit_at_5")) / denominator, 4),
        "source_file_hit_rate": round(sum(1 for item in source_questions if item.get("source_file_hit")) / len(source_questions), 4) if source_questions else None,
        "expected_term_hit_rate": round(sum(term_rates) / len(term_rates), 4) if term_rates else None,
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
            "## 2.1 Difficulty 分布",
            "",
        ]
    )
    for difficulty, count in sorted(metrics.get("difficulty_distribution", {}).items()):
        lines.append(f"- {difficulty}: {count}")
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
            *format_routing_metrics_block(metrics),
            "",
            "## 3.1 Metrics By Question Type",
            "",
            *format_group_metrics(metrics.get("metrics_by_question_type", {})),
            "",
            "## 3.2 Metrics By Difficulty",
            "",
            *format_group_metrics(metrics.get("metrics_by_difficulty", {})),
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


def eval_output_paths(workspace: Path, retriever: str, output_prefix: str | None = None) -> tuple[Path, Path, Path]:
    prefix = f"{output_prefix}_" if output_prefix else ""
    return (
        workspace_join(workspace, f"evals/{prefix}{retriever}_eval_results.jsonl"),
        workspace_join(workspace, f"evals/{prefix}{retriever}_eval_metrics.json"),
        workspace_join(workspace, f"evals/{prefix}{retriever}_eval_report.md"),
    )


def infer_output_prefix(questions_path: Path, rejection_path: Path) -> str | None:
    stems = {questions_path.stem, rejection_path.stem}
    if any(stem.startswith("expanded_") for stem in stems):
        return "expanded"
    return None


def comparison_report_path(workspace: Path, output_prefix: str | None = None) -> Path:
    if output_prefix:
        return workspace_join(workspace, f"evals/{output_prefix}_retrieval_comparison_report.md")
    return workspace_join(workspace, "evals/hybrid_comparison_report.md")


def routed_comparison_report_path(workspace: Path, output_prefix: str | None = None) -> Path:
    if output_prefix:
        return workspace_join(workspace, f"evals/{output_prefix}_routed_comparison_report.md")
    return workspace_join(workspace, "evals/routed_comparison_report.md")


def retriever_index_path(workspace: Path, retriever: str) -> Path:
    if retriever == "fts":
        return workspace_join(workspace, "indexes/fts/fts.sqlite")
    if retriever in {"hybrid", "routed"}:
        return workspace_join(workspace, "indexes")
    return workspace_join(workspace, "indexes/vector/embeddings.jsonl")


def write_legacy_vector_outputs(workspace: Path, bundle: dict[str, Any]) -> None:
    write_jsonl(workspace_join(workspace, "evals/retrieval_eval_results.jsonl"), bundle["results"])
    write_json(workspace_join(workspace, "evals/retrieval_eval_metrics.json"), bundle["metrics"])
    workspace_join(workspace, "evals/retrieval_eval_report.md").write_text(render_report(bundle), encoding="utf-8")


def render_comparison_report(workspace: Path, *, output_prefix: str | None = None) -> str:
    metrics_by_retriever = {
        retriever: read_json(eval_output_paths(workspace, retriever, output_prefix)[1], default=None)
        for retriever in BASELINE_RETRIEVERS
    }
    results_by_retriever = {
        retriever: read_jsonl(eval_output_paths(workspace, retriever, output_prefix)[0])
        for retriever in BASELINE_RETRIEVERS
    }
    if not any(metrics_by_retriever.values()):
        return ""

    reference = next((metrics for metrics in metrics_by_retriever.values() if metrics), {})
    lines = [
        "# Hybrid Retrieval Comparison Report",
        "",
        "## 1. Eval Set Summary",
        "",
        f"- Golden questions: {reference.get('golden_question_count', 'not_run')}",
        f"- Rejection questions: {reference.get('rejection_question_count', 'not_run')}",
        f"- Top K: {reference.get('top_k', 'not_run')}",
        "",
        "## 2. Overall Metrics",
        "",
        *format_overall_metrics_table(metrics_by_retriever),
        "",
        "## 3. Metrics By Question Type",
        "",
        *format_comparison_group_metrics(metrics_by_retriever, "metrics_by_question_type"),
        "",
        "## 4. Metrics By Difficulty",
        "",
        *format_comparison_group_metrics(metrics_by_retriever, "metrics_by_difficulty"),
        "",
        "## 5. Vector-only Metrics",
        "",
        *format_metrics_block(metrics_by_retriever.get("vector")),
        "",
        "## 6. FTS-only Metrics",
        "",
        *format_metrics_block(metrics_by_retriever.get("fts")),
        "",
        "## 7. Hybrid RRF Metrics",
        "",
        *format_metrics_block(metrics_by_retriever.get("hybrid")),
        "",
        "## 8. Which Retriever Wins By Question Type",
        "",
    ]
    winners = question_type_winners(results_by_retriever)
    if not winners:
        lines.append("- Not enough completed retriever runs to compare.")
    for qtype, winner in sorted(winners.items()):
        lines.append(f"- {qtype}: {winner}")

    comparisons = compare_question_ranks(results_by_retriever)
    lines.extend(["", "## 9. Vector Wins", ""])
    lines.extend(format_case_block(comparisons["vector_wins"]))
    lines.extend(["", "## 10. FTS Wins", ""])
    lines.extend(format_case_block(comparisons["fts_wins"]))
    lines.extend(["", "## 11. Hybrid Wins", ""])
    lines.extend(format_case_block(comparisons["hybrid_wins"]))
    lines.extend(["", "## 12. Cases Where FTS Beats Vector", ""])
    lines.extend(format_case_block(comparisons["fts_beats_vector"]))
    lines.extend(["", "## 13. Cases Where Vector Beats FTS", ""])
    lines.extend(format_case_block(comparisons["vector_beats_fts"]))
    lines.extend(["", "## 14. Cases Where Hybrid Improves", ""])
    lines.extend(format_case_block(comparisons["hybrid_improves"]))
    lines.extend(["", "## 15. Hybrid Hurts Cases", ""])
    lines.extend(format_case_block(comparisons["hybrid_hurts"]))
    lines.extend(["", "## 16. FTS-only Overfitting Exact Lookup Cases", ""])
    lines.extend(format_case_block(comparisons["fts_exact_lookup_cases"]))
    lines.extend(["", "## 17. Vector Semantic Wins Cases", ""])
    lines.extend(format_case_block(comparisons["vector_semantic_wins"]))
    lines.extend(["", "## 18. Recommendation For Default Retrieval Policy", ""])
    lines.extend(format_retriever_recommendation(metrics_by_retriever))
    lines.append("")
    return "\n".join(lines)


def render_routed_comparison_report(workspace: Path, *, output_prefix: str | None = None) -> str:
    metrics_by_retriever = {
        retriever: read_json(eval_output_paths(workspace, retriever, output_prefix)[1], default=None)
        for retriever in RETRIEVERS
    }
    results_by_retriever = {
        retriever: read_jsonl(eval_output_paths(workspace, retriever, output_prefix)[0])
        for retriever in RETRIEVERS
    }
    routed_metrics = metrics_by_retriever.get("routed")
    if not routed_metrics:
        return ""

    reference = routed_metrics
    lines = [
        "# Routed Retrieval Comparison Report",
        "",
        "## 1. Eval Set Summary",
        "",
        f"- Golden questions: {reference.get('golden_question_count', 'not_run')}",
        f"- Rejection questions: {reference.get('rejection_question_count', 'not_run')}",
        f"- Top K: {reference.get('top_k', 'not_run')}",
        "",
        "## 2. Overall Metrics",
        "",
        *format_overall_metrics_table(metrics_by_retriever, RETRIEVERS),
        "",
        "## 3. Metrics By Question Type",
        "",
        *format_comparison_group_metrics(metrics_by_retriever, "metrics_by_question_type", RETRIEVERS),
        "",
        "## 4. Routing Accuracy",
        "",
        f"- Routing accuracy: {routed_metrics.get('routing_accuracy')}",
        f"- Routing match count: {routed_metrics.get('routing_match_count')}",
        f"- Routing mismatch count: {routed_metrics.get('routing_mismatch_count')}",
        f"- Average routing confidence: {routed_metrics.get('average_routing_confidence')}",
        f"- Requires refusal check count: {routed_metrics.get('requires_refusal_check_count')}",
        f"- Routing fallback count: {routed_metrics.get('routing_fallback_count')}",
        "",
        "## 5. Retriever Selected Distribution",
        "",
        *format_distribution(routed_metrics.get("selected_retriever_distribution") or {}),
        "",
        "## 6. Semantic Lookup Before/After",
        "",
        *format_semantic_before_after(metrics_by_retriever),
        "",
        "## 7. Changed Route Questions",
        "",
        *format_changed_route_questions(routed_metrics.get("changed_route_questions") or []),
        "",
        "## 8. Cases Where Routing Chose Wrong Retriever",
        "",
        *format_routed_case_block(cases_where_routing_chose_non_best(results_by_retriever)),
        "",
        "## 9. Cases Where Routing Type Mismatched Labels",
        "",
        *format_routing_mismatch_block(routed_metrics.get("routing_mismatches") or []),
    ]
    routed_vs_hybrid = compare_routed_vs_hybrid(results_by_retriever)
    routed_vs_original = compare_routed_vs_original(results_by_retriever)
    lines.extend(["", "## 10. Cases Improved By Fallback", ""])
    lines.extend(format_routed_case_block(routed_vs_original["improved"]))
    lines.extend(["", "## 11. Cases Worsened By Fallback", ""])
    lines.extend(format_routed_case_block(routed_vs_original["worsened"]))
    lines.extend(["", "## 12. Cases Where Routed Beats Default Hybrid", ""])
    lines.extend(format_routed_case_block(routed_vs_hybrid["routed_beats_hybrid"]))
    lines.extend(["", "## 13. Cases Where Routed Hurts", ""])
    lines.extend(format_routed_case_block(routed_vs_hybrid["routed_hurts"]))
    lines.extend(["", "## 14. Recommendation", ""])
    lines.extend(format_routed_recommendation(metrics_by_retriever))
    lines.append("")
    return "\n".join(lines)


def format_metrics_block(metrics: dict[str, Any] | None) -> list[str]:
    if not metrics:
        return ["- Not run yet."]
    keys = [
        "recall_at_5",
        "mrr",
        "hit_at_1",
        "hit_at_3",
        "hit_at_5",
        "source_file_hit_rate",
        "expected_term_hit_rate",
        "rejection_false_positive_rate",
    ]
    return [f"- {key}: {metrics.get(key)}" for key in keys]


def format_routing_metrics_block(metrics: dict[str, Any]) -> list[str]:
    if metrics.get("retriever") != "routed":
        return []
    lines = [
        "## 3.0 Routing Metrics",
        "",
        f"- Routing accuracy: {metrics.get('routing_accuracy')}",
        f"- Routing match count: {metrics.get('routing_match_count')}",
        f"- Routing mismatch count: {metrics.get('routing_mismatch_count')}",
        f"- Average routing confidence: {metrics.get('average_routing_confidence')}",
        f"- Requires refusal check count: {metrics.get('requires_refusal_check_count')}",
        f"- Routing fallback count: {metrics.get('routing_fallback_count')}",
        "- Selected retriever distribution:",
    ]
    distribution = metrics.get("selected_retriever_distribution") or {}
    if not distribution:
        lines.append("  - none: 0")
    for retriever, count in sorted(distribution.items()):
        lines.append(f"  - {retriever}: {count}")
    fallback_reasons = metrics.get("fallback_reason_distribution") or {}
    lines.append("- Fallback reason distribution:")
    if not fallback_reasons:
        lines.append("  - none: 0")
    for reason, count in sorted(fallback_reasons.items()):
        lines.append(f"  - {reason}: {count}")
    return lines


def format_group_metrics(grouped: dict[str, dict[str, Any]]) -> list[str]:
    if not grouped:
        return ["- Not available."]
    return [
        "- {group}: count={question_count}, Recall@5={recall_at_5}, MRR={mrr}, Hit@1={hit_at_1}, Hit@3={hit_at_3}, Hit@5={hit_at_5}".format(
            group=group,
            **metrics,
        )
        for group, metrics in sorted(grouped.items())
    ]


def format_overall_metrics_table(
    metrics_by_retriever: dict[str, dict[str, Any] | None],
    retrievers: tuple[str, ...] = BASELINE_RETRIEVERS,
) -> list[str]:
    lines = ["| Retriever | Recall@5 | MRR | Hit@1 | Hit@3 | Hit@5 | Source Hit | Term Hit | Rejection FP |", "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for retriever in retrievers:
        metrics = metrics_by_retriever.get(retriever)
        if not metrics:
            lines.append(f"| {retriever} | not_run | not_run | not_run | not_run | not_run | not_run | not_run | not_run |")
            continue
        lines.append(
            f"| {retriever} | {metrics.get('recall_at_5')} | {metrics.get('mrr')} | {metrics.get('hit_at_1')} | {metrics.get('hit_at_3')} | {metrics.get('hit_at_5')} | {metrics.get('source_file_hit_rate')} | {metrics.get('expected_term_hit_rate')} | {metrics.get('rejection_false_positive_rate')} |"
        )
    return lines


def format_comparison_group_metrics(
    metrics_by_retriever: dict[str, dict[str, Any] | None],
    group_key: str,
    retrievers: tuple[str, ...] = BASELINE_RETRIEVERS,
) -> list[str]:
    group_names = sorted(
        {
            group
            for metrics in metrics_by_retriever.values()
            if metrics
            for group in (metrics.get(group_key) or {})
        }
    )
    if not group_names:
        return ["- Not available."]
    title_by_retriever = {"vector": "Vector MRR", "fts": "FTS MRR", "hybrid": "Hybrid MRR", "routed": "Routed MRR"}
    header = ["Group", *[title_by_retriever.get(retriever, retriever) for retriever in retrievers], "Winner"]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(["---", *["---:" for _ in retrievers], "---"]) + " |",
    ]
    for group in group_names:
        values = {}
        for retriever in retrievers:
            metrics = metrics_by_retriever.get(retriever) or {}
            values[retriever] = ((metrics.get(group_key) or {}).get(group) or {}).get("mrr")
        numeric = {retriever: value for retriever, value in values.items() if isinstance(value, (int, float))}
        if numeric:
            best = max(numeric.values())
            winners = "/".join(sorted(retriever for retriever, value in numeric.items() if round(value, 8) == round(best, 8)))
        else:
            winners = "not_run"
        row_values = [str(values.get(retriever)) for retriever in retrievers]
        lines.append("| " + " | ".join([group, *row_values, winners]) + " |")
    return lines


def question_type_winners(results_by_retriever: dict[str, list[dict[str, Any]]]) -> dict[str, str]:
    scores: dict[str, dict[str, list[float]]] = {}
    for retriever, results in results_by_retriever.items():
        for item in golden_only(results):
            qtype = str(item.get("question_type") or "unknown")
            rank = item.get("first_relevant_rank")
            score = 1.0 / int(rank) if rank else 0.0
            scores.setdefault(qtype, {}).setdefault(retriever, []).append(score)
    winners = {}
    for qtype, by_retriever in scores.items():
        averages = {
            retriever: sum(values) / len(values)
            for retriever, values in by_retriever.items()
            if values
        }
        if averages:
            best_score = max(averages.values())
            best_retrievers = sorted(
                retriever for retriever, score in averages.items() if round(score, 8) == round(best_score, 8)
            )
            winners[qtype] = f"{'/'.join(best_retrievers)} (avg reciprocal rank={round(best_score, 4)})"
    return winners


def compare_question_ranks(results_by_retriever: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    by_retriever = {
        retriever: {item.get("question_id"): item for item in golden_only(results)}
        for retriever, results in results_by_retriever.items()
    }
    question_ids = set().union(*(set(items.keys()) for items in by_retriever.values()))
    output = {
        "fts_beats_vector": [],
        "vector_beats_fts": [],
        "hybrid_improves": [],
        "hybrid_hurts": [],
        "vector_wins": [],
        "fts_wins": [],
        "hybrid_wins": [],
        "fts_exact_lookup_cases": [],
        "vector_semantic_wins": [],
    }
    for question_id in sorted(question_ids):
        vector = by_retriever.get("vector", {}).get(question_id)
        fts = by_retriever.get("fts", {}).get(question_id)
        hybrid = by_retriever.get("hybrid", {}).get(question_id)
        ranks = {
            "vector": rank_value(vector),
            "fts": rank_value(fts),
            "hybrid": rank_value(hybrid),
        }
        qtype = next((item.get("question_type") for item in (vector, fts, hybrid) if item), "unknown")
        case = {"question_id": question_id, "question_type": qtype, **ranks}
        best_rank = min(ranks.values())
        best_retrievers = [retriever for retriever, rank in ranks.items() if rank == best_rank]
        if "vector" in best_retrievers:
            output["vector_wins"].append(case)
        if "fts" in best_retrievers:
            output["fts_wins"].append(case)
        if "hybrid" in best_retrievers:
            output["hybrid_wins"].append(case)
        if vector and fts and ranks["fts"] < ranks["vector"]:
            output["fts_beats_vector"].append(case)
            if qtype == "exact_lookup":
                output["fts_exact_lookup_cases"].append(case)
        if vector and fts and ranks["vector"] < ranks["fts"]:
            output["vector_beats_fts"].append(case)
            if qtype == "semantic_lookup":
                output["vector_semantic_wins"].append(case)
        if hybrid and (vector or fts) and ranks["hybrid"] < min(ranks["vector"], ranks["fts"]):
            output["hybrid_improves"].append(case)
        if hybrid and (vector or fts) and ranks["hybrid"] > min(ranks["vector"], ranks["fts"]):
            output["hybrid_hurts"].append(case)
    return output


def golden_only(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [item for item in results if item.get("record_type") == "golden"]


def rank_value(item: dict[str, Any] | None) -> int:
    if not item or not item.get("first_relevant_rank"):
        return 10**6
    return int(item["first_relevant_rank"])


def format_case_block(cases: list[dict[str, Any]]) -> list[str]:
    if not cases:
        return ["- None."]
    return [
        "- {question_id} | type={question_type} | vector={vector} | fts={fts} | hybrid={hybrid}".format(**case)
        for case in cases[:10]
    ]


def format_routed_case_block(cases: list[dict[str, Any]]) -> list[str]:
    if not cases:
        return ["- None."]
    lines = []
    for case in cases[:10]:
        lines.append(
            "- {question_id} | type={question_type} | selected={selected_retriever} | vector={vector} | fts={fts} | hybrid={hybrid} | routed={routed}".format(
                **case
            )
        )
    return lines


def format_routing_mismatch_block(cases: list[dict[str, Any]]) -> list[str]:
    if not cases:
        return ["- None."]
    return [
        "- {question_id} | expected={expected_question_type} | routed={routed_query_type} | selected={selected_retriever} | rules={rules}".format(
            question_id=case.get("question_id"),
            expected_question_type=case.get("expected_question_type"),
            routed_query_type=case.get("routed_query_type"),
            selected_retriever=case.get("selected_retriever"),
            rules=",".join(str(rule) for rule in case.get("matched_rules", [])),
        )
        for case in cases[:10]
    ]


def format_distribution(distribution: dict[str, Any]) -> list[str]:
    if not distribution:
        return ["- None."]
    return [f"- {key}: {value}" for key, value in sorted(distribution.items())]


def cases_where_routing_chose_non_best(results_by_retriever: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    by_retriever = {
        retriever: {item.get("question_id"): item for item in golden_only(results)}
        for retriever, results in results_by_retriever.items()
    }
    output = []
    for question_id, routed in sorted(by_retriever.get("routed", {}).items()):
        selected = str(routed.get("selected_retriever") or "")
        if selected not in BASELINE_RETRIEVERS:
            continue
        ranks = {
            "vector": rank_value(by_retriever.get("vector", {}).get(question_id)),
            "fts": rank_value(by_retriever.get("fts", {}).get(question_id)),
            "hybrid": rank_value(by_retriever.get("hybrid", {}).get(question_id)),
            "routed": rank_value(routed),
        }
        best_rank = min(ranks[retriever] for retriever in BASELINE_RETRIEVERS)
        if ranks[selected] > best_rank:
            output.append(
                {
                    "question_id": question_id,
                    "question_type": routed.get("question_type"),
                    "selected_retriever": selected,
                    **ranks,
                }
            )
    return output


def compare_routed_vs_hybrid(results_by_retriever: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    routed_by_id = {item.get("question_id"): item for item in golden_only(results_by_retriever.get("routed", []))}
    hybrid_by_id = {item.get("question_id"): item for item in golden_only(results_by_retriever.get("hybrid", []))}
    vector_by_id = {item.get("question_id"): item for item in golden_only(results_by_retriever.get("vector", []))}
    fts_by_id = {item.get("question_id"): item for item in golden_only(results_by_retriever.get("fts", []))}
    output = {"routed_beats_hybrid": [], "routed_hurts": []}
    for question_id, routed in sorted(routed_by_id.items()):
        hybrid = hybrid_by_id.get(question_id)
        if not hybrid:
            continue
        ranks = {
            "vector": rank_value(vector_by_id.get(question_id)),
            "fts": rank_value(fts_by_id.get(question_id)),
            "hybrid": rank_value(hybrid),
            "routed": rank_value(routed),
        }
        case = {
            "question_id": question_id,
            "question_type": routed.get("question_type"),
            "selected_retriever": routed.get("selected_retriever"),
            **ranks,
        }
        if ranks["routed"] < ranks["hybrid"]:
            output["routed_beats_hybrid"].append(case)
        if ranks["routed"] > ranks["hybrid"]:
            output["routed_hurts"].append(case)
    return output


def compare_routed_vs_original(results_by_retriever: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    routed_by_id = {item.get("question_id"): item for item in golden_only(results_by_retriever.get("routed", []))}
    baseline_by_retriever = {
        retriever: {item.get("question_id"): item for item in golden_only(results_by_retriever.get(retriever, []))}
        for retriever in BASELINE_RETRIEVERS
    }
    output = {"improved": [], "worsened": []}
    for question_id, routed in sorted(routed_by_id.items()):
        original = str(routed.get("original_retriever") or routed.get("selected_retriever") or "")
        selected = str(routed.get("selected_retriever") or "")
        if original == selected or original not in BASELINE_RETRIEVERS:
            continue
        original_item = baseline_by_retriever.get(original, {}).get(question_id)
        if not original_item:
            continue
        ranks = {
            "vector": rank_value(baseline_by_retriever.get("vector", {}).get(question_id)),
            "fts": rank_value(baseline_by_retriever.get("fts", {}).get(question_id)),
            "hybrid": rank_value(baseline_by_retriever.get("hybrid", {}).get(question_id)),
            "routed": rank_value(routed),
        }
        case = {
            "question_id": question_id,
            "question_type": routed.get("question_type"),
            "selected_retriever": f"{original}->{selected}",
            **ranks,
        }
        if ranks["routed"] < rank_value(original_item):
            output["improved"].append(case)
        elif ranks["routed"] > rank_value(original_item):
            output["worsened"].append(case)
    return output


def format_semantic_before_after(metrics_by_retriever: dict[str, dict[str, Any] | None]) -> list[str]:
    rows = []
    labels = {
        "vector": "Before: vector",
        "hybrid": "Hybrid reference",
        "routed": "After: routed",
    }
    for retriever in ("vector", "hybrid", "routed"):
        metrics = metrics_by_retriever.get(retriever) or {}
        semantic = (metrics.get("metrics_by_question_type") or {}).get("semantic_lookup")
        if not semantic:
            continue
        rows.append((labels[retriever], semantic))
    if not rows:
        return ["- semantic_lookup metrics are not available."]
    lines = [
        "| Run | Count | Recall@5 | MRR | Hit@1 | Hit@3 | Hit@5 |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for label, semantic in rows:
        lines.append(
            f"| {label} | {semantic.get('question_count')} | {semantic.get('recall_at_5')} | {semantic.get('mrr')} | {semantic.get('hit_at_1')} | {semantic.get('hit_at_3')} | {semantic.get('hit_at_5')} |"
        )
    return lines


def format_changed_route_questions(cases: list[dict[str, Any]]) -> list[str]:
    if not cases:
        return ["- None."]
    return [
        "- {question_id} | type={question_type} | route={original_retriever}->{selected_retriever} | reason={fallback_reason}".format(
            question_id=case.get("question_id"),
            question_type=case.get("question_type"),
            original_retriever=case.get("original_retriever"),
            selected_retriever=case.get("selected_retriever"),
            fallback_reason=case.get("fallback_reason"),
        )
        for case in cases[:20]
    ]


def format_retriever_recommendation(metrics_by_retriever: dict[str, dict[str, Any] | None]) -> list[str]:
    vector = metrics_by_retriever.get("vector") or {}
    fts = metrics_by_retriever.get("fts") or {}
    hybrid = metrics_by_retriever.get("hybrid") or {}
    if not vector or not fts or not hybrid:
        return [
            "- keep vector-only: yes until all comparison runs complete.",
            "- add FTS: yes, but run all metrics before defaulting it.",
            "- enable hybrid by default: no, comparison is incomplete.",
            "- use query-type routing later: yes, after an expanded eval baseline exists.",
        ]
    hybrid_not_worse_than_vector = (
        float(hybrid.get("recall_at_5") or 0) >= float(vector.get("recall_at_5") or 0)
        and float(hybrid.get("mrr") or 0) >= float(vector.get("mrr") or 0)
        and float(hybrid.get("rejection_false_positive_rate") or 1) <= float(vector.get("rejection_false_positive_rate") or 1)
    )
    hybrid_not_worse_than_fts = (
        float(hybrid.get("recall_at_5") or 0) >= float(fts.get("recall_at_5") or 0)
        and float(hybrid.get("mrr") or 0) >= float(fts.get("mrr") or 0)
        and float(hybrid.get("rejection_false_positive_rate") or 1) <= float(fts.get("rejection_false_positive_rate") or 1)
    )
    return [
        f"- keep vector-only: {'no as sole default' if hybrid_not_worse_than_vector else 'yes as fallback/default'}",
        "- add FTS: yes, it provides a lexical baseline and comparison surface.",
        f"- enable hybrid by default: {'yes for smoke-stage retrieval' if hybrid_not_worse_than_vector and hybrid_not_worse_than_fts else 'not yet; keep behind a flag while FTS-only wins this small eval'}",
        "- use query-type routing later: yes, implement deterministic query-type routing next using this expanded eval as the baseline.",
        "- default policy candidate: exact_lookup / standard_id / file_name / API_name -> FTS-first.",
        "- default policy candidate: semantic_lookup / broad concept -> Vector-first.",
        "- default policy candidate: cross_doc_summary / comparison / mixed query -> Hybrid RRF.",
        "- default policy candidate: no-answer / rejection -> refusal candidate check.",
    ]


def format_routed_recommendation(metrics_by_retriever: dict[str, dict[str, Any] | None]) -> list[str]:
    routed = metrics_by_retriever.get("routed") or {}
    hybrid = metrics_by_retriever.get("hybrid") or {}
    fts = metrics_by_retriever.get("fts") or {}
    if not routed:
        return ["- routed retrieval has not been evaluated yet."]
    routed_fp = float(routed.get("rejection_false_positive_rate") or 0)
    hybrid_fp = float(hybrid.get("rejection_false_positive_rate") or 0) if hybrid else routed_fp
    routed_mrr = float(routed.get("mrr") or 0)
    hybrid_mrr = float(hybrid.get("mrr") or 0) if hybrid else 0
    fts_mrr = float(fts.get("mrr") or 0) if fts else 0
    semantic = (routed.get("metrics_by_question_type") or {}).get("semantic_lookup") or {}
    default_recommendation = (
        "yes, as a deterministic policy layer"
        if routed_mrr >= hybrid_mrr and routed_fp <= hybrid_fp
        else "not yet; keep as an experimental policy until routing errors are reduced"
    )
    return [
        f"- make routed default: {default_recommendation}.",
        f"- routed vs hybrid MRR: {routed_mrr} vs {hybrid_mrr}.",
        f"- routed vs FTS MRR: {routed_mrr} vs {fts_mrr}.",
        f"- routing accuracy: {routed.get('routing_accuracy')}.",
        f"- routing fallback count: {routed.get('routing_fallback_count')}.",
        f"- semantic_lookup MRR after routing: {semantic.get('mrr')}.",
        "- keep FTS-first for exact_lookup, document_lookup, and setup_usage.",
        "- route semantic_lookup through hybrid by default until vector scoring is calibrated.",
        "- keep hybrid for comparison, cross_doc_summary, risk_trace, and rejection_candidate.",
        "- do not enter Agentic Retrieval until Answer + Citation Eval is added.",
    ]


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


def normalize_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    return [str(value).strip()]


if __name__ == "__main__":
    raise SystemExit(main())
