#!/usr/bin/env python3
"""Classify weakly supported answer claims for follow-up calibration."""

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

from kb_harness.io_utils import read_jsonl, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_path, resolve_workspace, workspace_join
from kb_harness.retrieval_utils import chunk_text
from kb_harness.tool_result import build_tool_result, utc_now
from tools.verify_answer_evidence import terms_in_text, truncate_text

TOOL_NAME = "analyze_weak_support.py"
STAGE_ID = "stage_8_weak_support_analysis"
REASONS = {
    "claim_too_broad",
    "citation_too_short",
    "citation_missing_expected_term",
    "expected_terms_too_strict",
    "weak_keyword_overlap",
    "valid_but_rule_too_strict",
    "needs_more_context",
    "should_be_unsupported",
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Analyze weakly supported answer claims.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--evidence-results", required=True)
    parser.add_argument("--answer-results", required=True)
    parser.add_argument("--chunks", default="chunks/chunks.jsonl")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    evidence_path = resolve_workspace_input_path(workspace, args.evidence_results)
    answer_path = resolve_workspace_input_path(workspace, args.answer_results)
    chunks_path = resolve_workspace_input_path(workspace, args.chunks)
    output_path = workspace_join(workspace, "evals/weak_support_analysis.jsonl")
    report_path = workspace_join(workspace, "evals/weak_support_analysis_report.md")

    try:
        bundle = analyze_weak_support(
            evidence_path=evidence_path,
            answer_path=answer_path,
            chunks_path=chunks_path,
        )
        if not args.dry_run:
            write_jsonl(output_path, bundle["results"])
            report_path.write_text(render_weak_support_report(bundle), encoding="utf-8")
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if bundle["metrics"]["high_risk_weak_support_count"] else "success",
            input_paths=[str(evidence_path), str(answer_path), str(chunks_path)],
            output_paths=[] if args.dry_run else [str(output_path), str(report_path)],
            metrics=bundle["metrics"] | ({"dry_run": True} if args.dry_run else {}),
            warnings=(["high-risk weak support exists"] if bundle["metrics"]["high_risk_weak_support_count"] else [])
            + (["dry-run: no files written and no logs appended"] if args.dry_run else []),
        )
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
            input_paths=[str(evidence_path), str(answer_path), str(chunks_path)],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="WEAK_SUPPORT_ANALYSIS_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def analyze_weak_support(*, evidence_path: Path, answer_path: Path, chunks_path: Path) -> dict[str, Any]:
    evidence_rows = read_jsonl(evidence_path)
    answers = read_jsonl(answer_path)
    chunks = read_jsonl(chunks_path)
    answer_by_id = {str(item.get("question_id") or ""): item for item in answers}
    chunk_index = {str(item.get("chunk_id") or ""): item for item in chunks if item.get("chunk_id")}
    weak_rows = [item for item in evidence_rows if item.get("support_status") == "weakly_supported"]
    results = [
        classify_weak_support(row, answer_by_id.get(str(row.get("question_id") or ""), {}), chunk_index)
        for row in weak_rows
    ]
    return {
        "results": results,
        "metrics": compute_weak_support_metrics(results),
    }


def classify_weak_support(
    row: dict[str, Any],
    answer: dict[str, Any],
    chunk_index: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    claim = str(row.get("claim_text") or "")
    claim_keywords = [str(item) for item in row.get("claim_keywords") or []]
    evidence_snippets = [str(item) for item in row.get("evidence_snippets") or []]
    citation_refs = [str(item) for item in row.get("citation_refs") or []]
    support_text = "\n".join(
        [
            *evidence_snippets,
            *[chunk_text(chunk_index.get(ref, {})) for ref in citation_refs],
        ]
    )
    keyword_hits = terms_in_text(claim_keywords, support_text)
    keyword_hit_rate = round(len(keyword_hits) / len(claim_keywords), 4) if claim_keywords else 0.0
    citation_count = len(citation_refs)
    snippet_chars = sum(len(item) for item in evidence_snippets)
    reason = choose_weak_support_reason(
        claim=claim,
        claim_keywords=claim_keywords,
        keyword_hit_rate=keyword_hit_rate,
        citation_count=citation_count,
        snippet_chars=snippet_chars,
        support_reason=str(row.get("support_reason") or ""),
    )
    action, risk = action_for_reason(reason, row=row, answer=answer)
    return {
        "question_id": row.get("question_id"),
        "claim_id": row.get("claim_id"),
        "claim_text": claim,
        "question_type": row.get("question_type") or answer.get("question_type"),
        "weak_support_reason": reason,
        "recommended_action": action,
        "risk_level": risk,
        "keyword_hit_rate": keyword_hit_rate,
        "citation_count": citation_count,
        "evidence_snippet_count": len(evidence_snippets),
    }


def choose_weak_support_reason(
    *,
    claim: str,
    claim_keywords: list[str],
    keyword_hit_rate: float,
    citation_count: int,
    snippet_chars: int,
    support_reason: str,
) -> str:
    if keyword_hit_rate == 0:
        return "should_be_unsupported"
    if snippet_chars and snippet_chars < 40:
        return "citation_too_short"
    if is_broad_claim(claim):
        return "claim_too_broad"
    if "partial evidence overlap" in support_reason and keyword_hit_rate >= 0.35 and citation_count >= 2:
        return "valid_but_rule_too_strict"
    if "partial evidence overlap" in support_reason and has_specific_identifier(claim):
        return "valid_but_rule_too_strict"
    if len(claim_keywords) >= 12 and keyword_hit_rate < 0.35:
        return "needs_more_context"
    if keyword_hit_rate < 0.25:
        return "citation_missing_expected_term"
    if keyword_hit_rate < 0.45:
        return "weak_keyword_overlap"
    return "expected_terms_too_strict"


def action_for_reason(reason: str, *, row: dict[str, Any], answer: dict[str, Any]) -> tuple[str, str]:
    if reason == "should_be_unsupported":
        return "remove_claim", "high"
    if reason == "citation_too_short":
        return "expand_context", "medium"
    if reason == "citation_missing_expected_term":
        return "add_citation", "medium"
    if reason == "needs_more_context":
        return "expand_context", "medium"
    if reason == "claim_too_broad":
        return "downgrade_claim", "medium"
    if reason == "weak_keyword_overlap":
        return "downgrade_claim", "medium"
    if reason in {"valid_but_rule_too_strict", "expected_terms_too_strict"}:
        return "mark_supported", "low"
    return "keep", "low"


def compute_weak_support_metrics(results: list[dict[str, Any]]) -> dict[str, Any]:
    reason_counts = Counter(str(item.get("weak_support_reason") or "") for item in results)
    action_counts = Counter(str(item.get("recommended_action") or "") for item in results)
    risk_counts = Counter(str(item.get("risk_level") or "") for item in results)
    return {
        "schema_version": "0.1.0",
        "analyzed_at": utc_now(),
        "weakly_supported_claim_count": len(results),
        "weak_support_reason_distribution": dict(reason_counts),
        "recommended_action_distribution": dict(action_counts),
        "risk_distribution": dict(risk_counts),
        "high_risk_weak_support_count": risk_counts.get("high", 0),
    }


def render_weak_support_report(bundle: dict[str, Any]) -> str:
    metrics = bundle["metrics"]
    high_risk = [item for item in bundle["results"] if item.get("risk_level") == "high"][:10]
    lines = [
        "# Weak Support Analysis Report",
        "",
        "## Summary",
        "",
        f"- Weakly supported claims: {metrics['weakly_supported_claim_count']}",
        f"- High-risk weak support: {metrics['high_risk_weak_support_count']}",
        f"- Reason distribution: {metrics['weak_support_reason_distribution']}",
        f"- Recommended action distribution: {metrics['recommended_action_distribution']}",
        f"- Risk distribution: {metrics['risk_distribution']}",
        "",
        "## High-Risk Weak Support",
        "",
    ]
    if not high_risk:
        lines.append("- None.")
    else:
        for item in high_risk:
            lines.append(
                f"- {item.get('question_id')} | {item.get('claim_id')} | reason={item.get('weak_support_reason')} | action={item.get('recommended_action')}"
            )
    lines.extend(
        [
            "",
            "## Scope Boundary",
            "",
            "- Rule-based weak support classification only.",
            "- No external knowledge or LLM verification was used.",
            "",
        ]
    )
    return "\n".join(lines)


def is_broad_claim(claim: str) -> bool:
    return len(claim) > 90 or bool(re.search(r"以下|包括|多个|全部|同时|两者|具体而言|差异|流程|方向", claim))


def has_specific_identifier(claim: str) -> bool:
    return bool(re.search(r"[A-Z][A-Za-z0-9_.+/-]{2,}|\d{4,}|[\w.-]+\.(?:md|pdf|docx|xlsx|pptx|txt)", claim))


def resolve_workspace_input_path(workspace: Path, value: str | Path) -> Path:
    path = Path(value)
    if path.is_absolute():
        return resolve_path(path)
    workspace_path = workspace_join(workspace, path)
    if workspace_path.exists() or not (Path.cwd() / path).exists():
        return workspace_path
    return resolve_path(path)


if __name__ == "__main__":
    raise SystemExit(main())
