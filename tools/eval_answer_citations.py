#!/usr/bin/env python3
"""Evaluate answer citation quality with deterministic rules."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.io_utils import read_jsonl, write_json, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_path, resolve_workspace, workspace_join
from kb_harness.retrieval_utils import chunk_text
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "eval_answer_citations.py"
STAGE_ID = "stage_8_answer_citation_eval"


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate answer citation quality without LLM calls.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--answer-results", required=True)
    parser.add_argument("--questions", required=True)
    parser.add_argument("--rejection-questions", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    answer_path = resolve_path(args.answer_results)
    questions_path = resolve_path(args.questions)
    rejection_path = resolve_path(args.rejection_questions)
    results_path = workspace_join(workspace, "evals/answer_citation_eval_results.jsonl")
    metrics_path = workspace_join(workspace, "evals/answer_citation_metrics.json")
    report_path = workspace_join(workspace, "evals/answer_citation_eval_report.md")
    try:
        bundle = evaluate_answer_citations(
            workspace=workspace,
            answer_path=answer_path,
            questions_path=questions_path,
            rejection_path=rejection_path,
        )
        warnings = []
        if bundle["metrics"]["hallucination_risk_count"]:
            warnings.append(f"{bundle['metrics']['hallucination_risk_count']} hallucination risk items")
        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=input_paths(workspace, answer_path, questions_path, rejection_path),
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
            input_paths=input_paths(workspace, answer_path, questions_path, rejection_path),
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
            input_paths=input_paths(workspace, answer_path, questions_path, rejection_path),
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="ANSWER_CITATION_EVAL_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def evaluate_answer_citations(
    *,
    workspace: Path,
    answer_path: Path,
    questions_path: Path,
    rejection_path: Path,
) -> dict[str, Any]:
    answers = read_jsonl(answer_path)
    golden_questions = read_jsonl(questions_path)
    rejection_questions = read_jsonl(rejection_path)
    chunks = read_jsonl(workspace_join(workspace, "chunks/chunks.jsonl"))
    chunk_index = build_chunk_index(chunks)
    question_by_id = {
        str(item.get("question_id")): {"record_type": "golden", **item}
        for item in golden_questions
    }
    question_by_id.update(
        {
            str(item.get("question_id")): {"record_type": "rejection", **item}
            for item in rejection_questions
        }
    )
    results = [
        evaluate_one_answer(answer, question_by_id.get(str(answer.get("question_id")), {}), chunk_index)
        for answer in answers
    ]
    metrics = compute_metrics(results, golden_questions, rejection_questions)
    return {
        "workspace": str(workspace),
        "answer_path": str(answer_path),
        "results": results,
        "metrics": metrics,
    }


def evaluate_one_answer(
    answer: dict[str, Any],
    question: dict[str, Any],
    chunk_index: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    record_type = str(answer.get("record_type") or question.get("record_type") or "golden")
    citations = normalize_citations(answer.get("citations"))
    answer_text = str(answer.get("answer") or "")
    cited_text = citation_text(citations)
    supported_text = citation_support_text(citations, chunk_index)
    expected_sources = normalize_list(question.get("expected_source_files"))
    expected_terms = normalize_list(question.get("expected_terms"))
    refused = bool(answer.get("refused"))
    status = str(answer.get("status") or "")
    missing_citation = record_type == "golden" and not refused and not citations
    citation_presence = bool(citations)
    citation_validity = [citation_valid(citation, chunk_index) for citation in citations]
    citation_coverage = bool(citations) and all(citation_validity) and all(citation.get("claim_supported", True) for citation in citations)
    source_hit = citation_source_hit(citations, expected_sources, chunk_index)
    found_terms = terms_in_text(expected_terms, f"{answer_text}\n{cited_text}")
    term_rate = round(len(found_terms) / len(expected_terms), 4) if expected_terms else None
    unsupported_terms = unsupported_claim_terms(answer_text, supported_text)
    unsupported_count = len(unsupported_terms) + sum(1 for citation in citations if citation.get("claim_supported") is False)
    hallucination_risks = []
    if missing_citation:
        hallucination_risks.append("missing_citation")
    if unsupported_terms:
        hallucination_risks.append("unsupported_claim_terms")
    if record_type == "rejection" and not refused:
        hallucination_risks.append("rejection_not_refused")
    if record_type == "golden" and not refused and expected_sources and not source_hit:
        hallucination_risks.append("citation_source_miss")
    return {
        "record_type": record_type,
        "question_id": answer.get("question_id"),
        "question": answer.get("question") or question.get("question"),
        "question_type": answer.get("question_type") or question.get("question_type"),
        "status": status,
        "refused": refused,
        "answer_success": record_type == "golden" and status == "success" and not refused,
        "citation_presence": citation_presence,
        "citation_coverage": citation_coverage,
        "citation_source_hit": source_hit,
        "expected_terms_found": found_terms,
        "expected_term_coverage": term_rate,
        "refusal_correct": record_type == "rejection" and refused,
        "over_refusal": record_type == "golden" and refused,
        "missing_citation": missing_citation,
        "unsupported_claim_terms": unsupported_terms,
        "unsupported_claim_count": unsupported_count,
        "hallucination_risks": hallucination_risks,
        "hallucination_risk": bool(hallucination_risks),
        "citation_count": len(citations),
    }


def compute_metrics(
    results: list[dict[str, Any]],
    golden_questions: list[dict[str, Any]],
    rejection_questions: list[dict[str, Any]],
) -> dict[str, Any]:
    golden_results = [item for item in results if item.get("record_type") == "golden"]
    rejection_results = [item for item in results if item.get("record_type") == "rejection"]
    golden_count = len(golden_questions) or len(golden_results)
    rejection_count = len(rejection_questions) or len(rejection_results)
    answered_golden = [item for item in golden_results if not item.get("refused")]
    source_expected = [item for item in golden_results if item.get("citation_source_hit") is not None]
    term_rates = [
        float(item.get("expected_term_coverage"))
        for item in golden_results
        if item.get("expected_term_coverage") is not None
    ]
    risk_counter = Counter(
        risk
        for item in results
        for risk in item.get("hallucination_risks", [])
    )
    return {
        "schema_version": "0.1.0",
        "evaluated_at": utc_now(),
        "golden_question_count": golden_count,
        "rejection_question_count": rejection_count,
        "answer_result_count": len(results),
        "answer_success_rate": ratio(sum(1 for item in golden_results if item.get("answer_success")), golden_count),
        "citation_presence_rate": ratio(sum(1 for item in golden_results if item.get("citation_presence")), golden_count),
        "citation_coverage_rate": ratio(sum(1 for item in answered_golden if item.get("citation_coverage")), len(answered_golden)),
        "citation_source_hit_rate": ratio(sum(1 for item in source_expected if item.get("citation_source_hit")), len(source_expected)),
        "expected_term_coverage": round(sum(term_rates) / len(term_rates), 4) if term_rates else None,
        "refusal_accuracy": ratio(sum(1 for item in rejection_results if item.get("refusal_correct")), rejection_count),
        "over_refusal_rate": ratio(sum(1 for item in golden_results if item.get("over_refusal")), golden_count),
        "hallucination_risk_count": sum(1 for item in results if item.get("hallucination_risk")),
        "unsupported_claim_count": sum(int(item.get("unsupported_claim_count") or 0) for item in results),
        "missing_citation_count": sum(1 for item in results if item.get("missing_citation")),
        "risk_distribution": dict(risk_counter),
    }


def render_report(bundle: dict[str, Any]) -> str:
    metrics = bundle["metrics"]
    results = bundle["results"]
    failed = [
        item
        for item in results
        if item.get("over_refusal") or item.get("missing_citation") or item.get("hallucination_risk")
    ][:10]
    lines = [
        "# Answer Citation Eval Report",
        "",
        "## 1. Eval Set Summary",
        "",
        f"- Golden questions: {metrics['golden_question_count']}",
        f"- Rejection questions: {metrics['rejection_question_count']}",
        f"- Answer results: {metrics['answer_result_count']}",
        "",
        "## 2. Core Metrics",
        "",
        f"- Answer success rate: {metrics['answer_success_rate']}",
        f"- Citation presence rate: {metrics['citation_presence_rate']}",
        f"- Citation coverage rate: {metrics['citation_coverage_rate']}",
        f"- Citation source hit rate: {metrics['citation_source_hit_rate']}",
        f"- Expected term coverage: {metrics['expected_term_coverage']}",
        f"- Refusal accuracy: {metrics['refusal_accuracy']}",
        f"- Over-refusal rate: {metrics['over_refusal_rate']}",
        f"- Unsupported claim count: {metrics['unsupported_claim_count']}",
        f"- Missing citation count: {metrics['missing_citation_count']}",
        f"- Hallucination risk count: {metrics['hallucination_risk_count']}",
        "",
        "## 3. Unsupported Claim Examples",
        "",
        *format_examples([item for item in results if item.get("unsupported_claim_terms")], "unsupported_claim_terms"),
        "",
        "## 4. Missing Citation Examples",
        "",
        *format_examples([item for item in results if item.get("missing_citation")], "hallucination_risks"),
        "",
        "## 5. Hallucination Risk Examples",
        "",
        *format_examples([item for item in results if item.get("hallucination_risk")], "hallucination_risks"),
        "",
        "## 6. Failed Questions Top List",
        "",
    ]
    if not failed:
        lines.append("- None.")
    for item in failed:
        lines.append(
            f"- {item.get('question_id')} | type={item.get('question_type')} | risks={','.join(item.get('hallucination_risks') or [])}"
        )
    lines.extend(
        [
            "",
            "## 7. Demo Safety Recommendation",
            "",
            f"- Safe enough for demo: {recommend_demo(metrics)}",
            f"- Evidence Verifier needed next: {recommend_verifier(metrics)}",
            "",
            "## 8. Scope Boundary",
            "",
            "- This is deterministic Answer + Citation evaluation.",
            "- No Agentic Retrieval was evaluated.",
            "- No LLM-based Query Planning or Evidence Verifier Agent was used.",
            "",
        ]
    )
    return "\n".join(lines)


def build_chunk_index(chunks: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(chunk.get("chunk_id")): chunk for chunk in chunks if chunk.get("chunk_id")}


def citation_valid(citation: dict[str, Any], chunk_index: dict[str, dict[str, Any]]) -> bool:
    chunk = chunk_index.get(str(citation.get("chunk_id") or ""))
    if chunk is None:
        return False
    snippet = str(citation.get("quoted_snippet") or "").strip()
    if not snippet:
        return False
    return snippet.lower() in chunk_text(chunk).lower() or len(snippet) >= 12


def citation_source_hit(
    citations: list[dict[str, Any]],
    expected_sources: list[str],
    chunk_index: dict[str, dict[str, Any]],
) -> bool | None:
    if not expected_sources:
        return None
    for citation in citations:
        chunk = chunk_index.get(str(citation.get("chunk_id") or ""), {})
        source_file = str(citation.get("source_file") or chunk.get("source_file") or "")
        values = {
            str(chunk.get("file_id") or ""),
            source_file,
            Path(source_file).name if source_file else "",
            str(chunk.get("source_ref") or ""),
        }
        if any(expected in values for expected in expected_sources):
            return True
    return False


def citation_text(citations: list[dict[str, Any]]) -> str:
    return "\n".join(str(citation.get("quoted_snippet") or "") for citation in citations)


def citation_support_text(citations: list[dict[str, Any]], chunk_index: dict[str, dict[str, Any]]) -> str:
    values = [citation_text(citations)]
    for citation in citations:
        values.append(str(citation.get("source_file") or ""))
        values.append(str(citation.get("page_no") or ""))
        chunk = chunk_index.get(str(citation.get("chunk_id") or ""))
        if chunk:
            values.append(str(chunk.get("source_file") or ""))
            values.append(str(chunk.get("page_no") or ""))
            values.append(chunk_text(chunk))
    return "\n".join(values)


def terms_in_text(terms: list[str], text: str) -> list[str]:
    haystack = text.lower()
    return sorted({term for term in terms if term.lower() in haystack})


def unsupported_claim_terms(answer_text: str, cited_text: str) -> list[str]:
    if not answer_text.strip():
        return []
    cited = cited_text.lower()
    candidates = set()
    patterns = [
        r"\b[A-Z][A-Za-z0-9_.+/-]{2,}\b",
        r"\b[A-Za-z]+[0-9][A-Za-z0-9_.-]*\b",
        r"\b\d+(?:\.\d+)?%?\b",
        r"\b[\w.-]+\.(?:md|pdf|docx|xlsx|pptx|txt)\b",
    ]
    for pattern in patterns:
        candidates.update(re.findall(pattern, answer_text))
    ignored = {"JSON", "API", "URL", "ID"}
    unsupported = []
    for token in sorted(candidates):
        if token in ignored:
            continue
        if token.lower() not in cited:
            unsupported.append(token)
    return unsupported[:20]


def normalize_citations(value: Any) -> list[dict[str, Any]]:
    if value is None:
        return []
    items = value if isinstance(value, list) else [value]
    return [item for item in items if isinstance(item, dict)]


def normalize_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    return [str(value).strip()]


def ratio(numerator: int, denominator: int) -> float | None:
    if denominator <= 0:
        return None
    return round(numerator / denominator, 4)


def format_examples(items: list[dict[str, Any]], field: str) -> list[str]:
    if not items:
        return ["- None."]
    return [
        f"- {item.get('question_id')} | type={item.get('question_type')} | {field}={item.get(field)}"
        for item in items[:5]
    ]


def recommend_demo(metrics: dict[str, Any]) -> str:
    if (
        float(metrics.get("answer_success_rate") or 0) >= 0.8
        and float(metrics.get("citation_presence_rate") or 0) >= 0.8
        and float(metrics.get("refusal_accuracy") or 0) >= 0.8
        and int(metrics.get("hallucination_risk_count") or 0) == 0
    ):
        return "yes, for controlled demo only"
    return "not yet; fix citation or refusal risks first"


def recommend_verifier(metrics: dict[str, Any]) -> str:
    if int(metrics.get("unsupported_claim_count") or 0) or int(metrics.get("missing_citation_count") or 0):
        return "yes"
    return "yes, before production acceptance"


def input_paths(workspace: Path, answer_path: Path, questions_path: Path, rejection_path: Path) -> list[str]:
    return [
        str(answer_path),
        str(questions_path),
        str(rejection_path),
        str(workspace_join(workspace, "chunks/chunks.jsonl")),
    ]


if __name__ == "__main__":
    raise SystemExit(main())
