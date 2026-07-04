#!/usr/bin/env python3
"""Apply the demo-safe answer output gate to calibrated answer results."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.io_utils import read_json, read_jsonl, write_json, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_path, resolve_workspace, workspace_join
from kb_harness.retrieval_utils import chunk_text
from kb_harness.tool_result import build_tool_result, utc_now
from tools.eval_answer_citations import citation_valid, normalize_citations

TOOL_NAME = "apply_demo_answer_safety_gate.py"
STAGE_ID = "stage_8_demo_answer_safety_gate"
REFUSAL_TEXT = "当前知识库没有找到充分依据。"


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply demo-safe policy to calibrated answer results.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--answer-results", default="evals/calibrated_answer_results.jsonl")
    parser.add_argument("--metrics", default="evals/answer_citation_eval_v2_calibrated_metrics.json")
    parser.add_argument("--weak-support-results", default="evals/weak_support_calibration_results.jsonl")
    parser.add_argument("--chunks", default="chunks/chunks.jsonl")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    answer_path = resolve_workspace_input_path(workspace, args.answer_results)
    metrics_path = resolve_workspace_input_path(workspace, args.metrics)
    weak_path = resolve_workspace_input_path(workspace, args.weak_support_results)
    chunks_path = resolve_workspace_input_path(workspace, args.chunks)
    results_path = workspace_join(workspace, "evals/demo_safe_answer_results.jsonl")
    metrics_output_path = workspace_join(workspace, "evals/demo_answer_safety_metrics.json")
    report_path = workspace_join(workspace, "evals/demo_answer_safety_report.md")
    readiness_path = workspace_join(workspace, "reports/demo_readiness_summary.md")

    try:
        bundle = apply_demo_answer_safety_gate(
            answer_path=answer_path,
            metrics_path=metrics_path,
            weak_path=weak_path,
            chunks_path=chunks_path,
        )
        warnings = []
        if not bundle["metrics"]["demo_safe_candidate"]:
            warnings.append("overall demo-safe policy not satisfied")
        if bundle["metrics"]["blocked_for_demo_count"]:
            warnings.append(f"{bundle['metrics']['blocked_for_demo_count']} answers blocked for demo")
        if not args.dry_run:
            write_jsonl(results_path, bundle["results"])
            write_json(metrics_output_path, bundle["metrics"])
            report_path.write_text(render_demo_safety_report(bundle), encoding="utf-8")
            readiness_path.parent.mkdir(parents=True, exist_ok=True)
            readiness_path.write_text(render_demo_readiness_summary(bundle), encoding="utf-8")
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[str(answer_path), str(metrics_path), str(weak_path), str(chunks_path)],
            output_paths=[]
            if args.dry_run
            else [str(results_path), str(metrics_output_path), str(report_path), str(readiness_path)],
            metrics=bundle["metrics"] | ({"dry_run": True} if args.dry_run else {}),
            warnings=warnings + (["dry-run: no files written and no logs appended"] if args.dry_run else []),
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
            input_paths=[str(answer_path), str(metrics_path), str(weak_path), str(chunks_path)],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="DEMO_ANSWER_SAFETY_GATE_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def apply_demo_answer_safety_gate(
    *,
    answer_path: Path,
    metrics_path: Path,
    weak_path: Path,
    chunks_path: Path,
) -> dict[str, Any]:
    answers = read_jsonl(answer_path)
    metrics = read_json(metrics_path, default={}) or {}
    weak_rows = read_jsonl(weak_path)
    chunks = read_jsonl(chunks_path)
    if not answers:
        raise FileNotFoundError(f"answer results are empty or missing: {answer_path}")
    if not metrics:
        raise FileNotFoundError(f"metrics are empty or missing: {metrics_path}")
    chunk_index = {str(item.get("chunk_id") or ""): item for item in chunks if item.get("chunk_id")}
    weak_by_question = group_weak_support_by_question(weak_rows)
    overall_policy = evaluate_overall_demo_policy(metrics, weak_rows)
    results = [
        gate_one_answer(answer, weak_by_question.get(str(answer.get("question_id") or ""), []), chunk_index, overall_policy)
        for answer in answers
    ]
    safety_metrics = compute_demo_safety_metrics(results, overall_policy, metrics, weak_rows)
    return {
        "results": results,
        "metrics": safety_metrics,
        "source_metrics": metrics,
        "weak_support_results": weak_rows,
    }


def gate_one_answer(
    answer: dict[str, Any],
    weak_rows: list[dict[str, Any]],
    chunk_index: dict[str, dict[str, Any]],
    overall_policy: dict[str, Any],
) -> dict[str, Any]:
    question_id = str(answer.get("question_id") or "")
    record_type = str(answer.get("record_type") or "golden")
    refused = bool(answer.get("refused"))
    citations = normalize_citations(answer.get("citations"))
    block_reasons = []
    demo_notes = []

    if not overall_policy["demo_safe_candidate"]:
        block_reasons.extend(f"overall_policy:{item}" for item in overall_policy["blockers"])

    high_risk_claims = [
        str(item.get("claim_id") or "")
        for item in weak_rows
        if str(item.get("risk_level") or item.get("calibrated_risk_level") or "") == "high"
    ]
    if high_risk_claims:
        block_reasons.append("high_risk_weak_support")

    if record_type == "rejection":
        if refused:
            return build_demo_result(
                answer,
                final_answer=refusal_answer(answer),
                status="refused",
                citations=[],
                safety_gate_passed=not block_reasons,
                block_reasons=block_reasons,
                demo_notes=demo_notes + ["rejection question correctly refused"],
            )
        block_reasons.append("rejection_not_refused")

    if refused:
        return build_demo_result(
            answer,
            final_answer=refusal_answer(answer),
            status="refused" if not block_reasons else "blocked_for_demo",
            citations=[],
            safety_gate_passed=not block_reasons,
            block_reasons=block_reasons,
            demo_notes=demo_notes + ["answer refused due to insufficient evidence"],
        )

    if not citations:
        block_reasons.append("missing_citation")
    invalid_citations = [citation for citation in citations if not citation_valid(citation, chunk_index)]
    if invalid_citations:
        block_reasons.append("invalid_citation")
    if any(citation.get("claim_supported") is False for citation in citations):
        block_reasons.append("unsupported_claim")
    if not has_nonempty_answer(answer):
        block_reasons.append("empty_answer")

    status = "blocked_for_demo" if block_reasons else "approved"
    return build_demo_result(
        answer,
        final_answer=str(answer.get("answer") or "") if status == "approved" else REFUSAL_TEXT,
        status=status,
        citations=citations if status == "approved" else [],
        safety_gate_passed=status == "approved",
        block_reasons=dedupe_strings(block_reasons),
        demo_notes=demo_notes + notes_for_weak_support(weak_rows),
    )


def build_demo_result(
    answer: dict[str, Any],
    *,
    final_answer: str,
    status: str,
    citations: list[dict[str, Any]],
    safety_gate_passed: bool,
    block_reasons: list[str],
    demo_notes: list[str],
) -> dict[str, Any]:
    return {
        "question_id": answer.get("question_id"),
        "question": answer.get("question"),
        "question_type": answer.get("question_type"),
        "record_type": answer.get("record_type") or "golden",
        "final_answer": final_answer,
        "status": status,
        "citations": citations,
        "safety_gate_passed": safety_gate_passed,
        "block_reasons": dedupe_strings(block_reasons),
        "demo_notes": dedupe_strings(demo_notes),
    }


def evaluate_overall_demo_policy(metrics: dict[str, Any], weak_rows: list[dict[str, Any]]) -> dict[str, Any]:
    after = metrics.get("after_metrics") if isinstance(metrics.get("after_metrics"), dict) else metrics
    high_risk = sum(1 for item in weak_rows if str(item.get("risk_level") or item.get("calibrated_risk_level") or "") == "high")
    checks = {
        "unsupported_zero": int(after.get("unsupported_claim_count") or 0) == 0,
        "missing_citation_zero": int(after.get("missing_citation_count") or 0) == 0,
        "hallucination_risk_zero": int(after.get("hallucination_risk_count") or 0) == 0,
        "high_risk_weak_support_zero": high_risk == 0 and int(metrics.get("high_risk_weak_support_count") or 0) == 0,
        "citation_coverage_min": float(after.get("citation_coverage_rate") or 0) >= 0.95,
        "refusal_accuracy_min": float(after.get("refusal_accuracy") or 0) >= 0.9,
        "over_refusal_max": float(after.get("over_refusal_rate") or 0) <= 0.05,
    }
    blockers = [name for name, passed in checks.items() if not passed]
    return {
        "demo_safe_candidate": not blockers,
        "checks": checks,
        "blockers": blockers,
        "after_metrics": after,
    }


def compute_demo_safety_metrics(
    results: list[dict[str, Any]],
    overall_policy: dict[str, Any],
    source_metrics: dict[str, Any],
    weak_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    status_counts = Counter(str(item.get("status") or "") for item in results)
    block_counts = Counter(reason for item in results for reason in item.get("block_reasons") or [])
    weak_risk_counts = Counter(str(item.get("risk_level") or item.get("calibrated_risk_level") or "") for item in weak_rows)
    weak_reason_counts = Counter(str(item.get("weak_support_reason") or item.get("calibrated_weak_support_reason") or "") for item in weak_rows)
    internal_safe = bool(overall_policy["demo_safe_candidate"] and status_counts.get("blocked_for_demo", 0) == 0)
    return {
        "schema_version": "0.1.0",
        "evaluated_at": utc_now(),
        "demo_safe_candidate": overall_policy["demo_safe_candidate"],
        "overall_policy_checks": overall_policy["checks"],
        "overall_policy_blockers": overall_policy["blockers"],
        "total_questions": len(results),
        "approved_count": status_counts.get("approved", 0),
        "refused_count": status_counts.get("refused", 0),
        "blocked_for_demo_count": status_counts.get("blocked_for_demo", 0),
        "block_reason_distribution": dict(block_counts),
        "weak_support_risk_distribution": dict(weak_risk_counts),
        "weak_support_reason_distribution": dict(weak_reason_counts),
        "citation_coverage_rate": overall_policy["after_metrics"].get("citation_coverage_rate"),
        "refusal_accuracy": overall_policy["after_metrics"].get("refusal_accuracy"),
        "over_refusal_rate": overall_policy["after_metrics"].get("over_refusal_rate"),
        "unsupported_claim_count": overall_policy["after_metrics"].get("unsupported_claim_count"),
        "missing_citation_count": overall_policy["after_metrics"].get("missing_citation_count"),
        "hallucination_risk_count": overall_policy["after_metrics"].get("hallucination_risk_count"),
        "high_risk_weak_support_count": weak_risk_counts.get("high", 0),
        "internal_demo_safe": internal_safe,
        "external_demo_safe": False,
        "external_demo_blockers": external_demo_blockers(internal_safe),
        "source_metric_schema_version": source_metrics.get("schema_version"),
    }


def render_demo_safety_report(bundle: dict[str, Any]) -> str:
    metrics = bundle["metrics"]
    results = bundle["results"]
    approved = [item for item in results if item.get("status") == "approved"][:5]
    blocked = [item for item in results if item.get("status") == "blocked_for_demo"][:5]
    lines = [
        "# Demo Answer Safety Report",
        "",
        "## 1. Overall Demo-Safe Candidate",
        "",
        f"- demo_safe_candidate: {str(metrics['demo_safe_candidate']).lower()}",
        f"- internal_demo_safe: {str(metrics['internal_demo_safe']).lower()}",
        f"- external_demo_safe: {str(metrics['external_demo_safe']).lower()}",
        f"- overall_policy_blockers: {metrics['overall_policy_blockers']}",
        "",
        "## 2. Question Summary",
        "",
        f"- Total questions: {metrics['total_questions']}",
        f"- Approved answers: {metrics['approved_count']}",
        f"- Refused answers: {metrics['refused_count']}",
        f"- Blocked for demo answers: {metrics['blocked_for_demo_count']}",
        f"- Block reasons: {metrics['block_reason_distribution']}",
        "",
        "## 3. Citation and Weak Support",
        "",
        f"- Citation coverage: {metrics['citation_coverage_rate']}",
        f"- Weak support summary: {metrics['weak_support_reason_distribution']}",
        f"- Weak support risk distribution: {metrics['weak_support_risk_distribution']}",
        "",
        "## 4. Rejection Question Behavior",
        "",
        f"- Refusal accuracy: {metrics['refusal_accuracy']}",
        f"- Over-refusal rate: {metrics['over_refusal_rate']}",
        "",
        "## 5. Approved Demo-Safe Examples",
        "",
        *format_demo_examples(approved),
        "",
        "## 6. Blocked Answer Examples",
        "",
        *format_demo_examples(blocked),
        "",
        "## 7. Demo Readiness",
        "",
        f"- Safe for internal demo: {str(metrics['internal_demo_safe']).lower()}",
        f"- Safe for external demo: {str(metrics['external_demo_safe']).lower()}",
        "",
        "## 8. Remaining Risks",
        "",
        "- Medium weak-support claims remain and should be reviewed before widening the demo scope.",
        "- External demo still requires manual redaction review and a packaged demo workspace.",
        "- This gate does not validate Agentic Retrieval or production readiness.",
        "",
    ]
    return "\n".join(lines)


def render_demo_readiness_summary(bundle: dict[str, Any]) -> str:
    metrics = bundle["metrics"]
    lines = [
        "# Demo Readiness Summary",
        "",
        "## 1. Current Milestone",
        "",
        "- v0.5b-demo-answer-safety.1",
        "",
        "## 2. Internal Demo",
        "",
        f"- Ready for internal demo: {str(metrics['internal_demo_safe']).lower()}",
        "",
        "## 3. External Demo",
        "",
        f"- Ready for external demo: {str(metrics['external_demo_safe']).lower()}",
        f"- External demo blockers: {metrics['external_demo_blockers']}",
        "",
        "## 4. Do Not Show",
        "",
        "- Raw source documents.",
        "- Raw workspace logs, caches, vector indexes, or local config files.",
        "- API keys, provider config, or local absolute paths.",
        "- Long source snippets beyond short cited evidence previews.",
        "",
        "## 5. Still Needs Human Confirmation",
        "",
        "- Medium weak-support claims.",
        "- Demo question selection and business wording.",
        "- Any externally shared screenshots or exports.",
        "",
        "## 6. Retrieval Quality Summary",
        "",
        "- Routed retrieval and retrieval evaluation were validated in earlier milestones.",
        "- This milestone does not rerun retrieval evaluation.",
        "",
        "## 7. Answer Safety Summary",
        "",
        f"- demo_safe_candidate: {str(metrics['demo_safe_candidate']).lower()}",
        f"- approved/refused/blocked: {metrics['approved_count']}/{metrics['refused_count']}/{metrics['blocked_for_demo_count']}",
        f"- unsupported/missing/hallucination: {metrics['unsupported_claim_count']}/{metrics['missing_citation_count']}/{metrics['hallucination_risk_count']}",
        "",
        "## 8. Recommended Demo Script",
        "",
        "1. Use only the prevalidated non-sensitive demo workspace.",
        "2. Show routed retrieval, answer output, and citations together.",
        "3. Include at least one rejection question to show refusal behavior.",
        "4. Do not expose raw source files or local paths.",
        "5. Treat the demo as internal until manual redaction review is complete.",
        "",
    ]
    return "\n".join(lines)


def group_weak_support_by_question(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row.get("question_id") or "")].append(row)
    return grouped


def notes_for_weak_support(rows: list[dict[str, Any]]) -> list[str]:
    if not rows:
        return []
    risk_counts = Counter(str(row.get("risk_level") or row.get("calibrated_risk_level") or "") for row in rows)
    return [f"weak_support_risks={dict(risk_counts)}"]


def external_demo_blockers(internal_safe: bool) -> list[str]:
    blockers = ["manual_redaction_review_required", "packaged_demo_workspace_required"]
    if not internal_safe:
        blockers.insert(0, "internal_demo_safety_not_satisfied")
    return blockers


def format_demo_examples(items: list[dict[str, Any]]) -> list[str]:
    if not items:
        return ["- None."]
    return [
        f"- {item.get('question_id')} | status={item.get('status')} | preview={redacted_preview(item.get('final_answer'))} | citations={len(item.get('citations') or [])} | blocks={item.get('block_reasons')}"
        for item in items
    ]


def redacted_preview(text: Any, limit: int = 80) -> str:
    value = re.sub(r"/Users/[^\s，。；;]+", "[local-path]", str(text or ""))
    value = re.sub(r"sk-[A-Za-z0-9]{8,}", "[secret]", value)
    value = re.sub(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+", "[email]", value)
    value = re.sub(r"《[^》]{1,120}\.(?:md|pdf|docx|xlsx|pptx|txt)》", "《[file]》", value, flags=re.IGNORECASE)
    value = re.sub(r"[“\"]([^“”\"]{1,120}\.(?:md|pdf|docx|xlsx|pptx|txt))[”\"]", "\"[file]\"", value, flags=re.IGNORECASE)
    value = re.sub(r"[\w\u4e00-\u9fff ._+()-]{1,120}\.(?:md|pdf|docx|xlsx|pptx|txt)", "[file]", value, flags=re.IGNORECASE)
    value = " ".join(value.split())
    if len(value) <= limit:
        return value
    return value[: limit - 3].rstrip() + "..."


def has_nonempty_answer(answer: dict[str, Any]) -> bool:
    return bool(str(answer.get("answer") or "").strip())


def refusal_answer(answer: dict[str, Any]) -> str:
    text = str(answer.get("answer") or "").strip()
    return text or REFUSAL_TEXT


def resolve_workspace_input_path(workspace: Path, value: str | Path) -> Path:
    path = Path(value)
    if path.is_absolute():
        return resolve_path(path)
    workspace_path = workspace_join(workspace, path)
    if workspace_path.exists() or not (Path.cwd() / path).exists():
        return workspace_path
    return resolve_path(path)


def dedupe_strings(values: list[Any]) -> list[str]:
    deduped = []
    seen = set()
    for value in values:
        text = str(value)
        if not text or text in seen:
            continue
        seen.add(text)
        deduped.append(text)
    return deduped


if __name__ == "__main__":
    raise SystemExit(main())
