#!/usr/bin/env python3
"""Compare original and repaired answer citation quality."""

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

from kb_harness.io_utils import read_jsonl, write_json, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_path, resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now
from tools.analyze_weak_support import analyze_weak_support, compute_weak_support_metrics, render_weak_support_report
from tools.eval_answer_citations import evaluate_answer_citations

TOOL_NAME = "eval_answer_citations_v2.py"
STAGE_ID = "stage_8_answer_citation_eval_v2"


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate repaired answers and compare against original answers.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--answer-results", default="evals/answer_results.jsonl")
    parser.add_argument("--repaired-answer-results", default="evals/repaired_answer_results.jsonl")
    parser.add_argument("--evidence-results", default="evals/evidence_verification_results.jsonl")
    parser.add_argument("--weak-support-analysis")
    parser.add_argument("--questions", required=True)
    parser.add_argument("--rejection-questions", required=True)
    parser.add_argument("--chunks", default="chunks/chunks.jsonl")
    parser.add_argument("--output-prefix", default="answer_citation_eval_v2")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    answer_path = resolve_workspace_input_path(workspace, args.answer_results)
    repaired_path = resolve_workspace_input_path(workspace, args.repaired_answer_results)
    evidence_path = resolve_workspace_input_path(workspace, args.evidence_results)
    weak_support_path = resolve_optional_workspace_input_path(workspace, args.weak_support_analysis)
    chunks_path = resolve_workspace_input_path(workspace, args.chunks)
    questions_path = resolve_workspace_input_path(workspace, args.questions)
    rejection_path = resolve_workspace_input_path(workspace, args.rejection_questions)
    output_prefix = sanitize_output_prefix(args.output_prefix)
    results_path = workspace_join(workspace, f"evals/{output_prefix}_results.jsonl")
    metrics_path = workspace_join(workspace, f"evals/{output_prefix}_metrics.json")
    report_path = workspace_join(workspace, f"evals/{output_prefix}_report.md")
    if output_prefix == "answer_citation_eval_v2":
        weak_output_path = workspace_join(workspace, "evals/weak_support_analysis.jsonl")
        weak_report_path = workspace_join(workspace, "evals/weak_support_analysis_report.md")
    else:
        weak_output_path = workspace_join(workspace, f"evals/{output_prefix}_weak_support_analysis.jsonl")
        weak_report_path = workspace_join(workspace, f"evals/{output_prefix}_weak_support_analysis_report.md")

    try:
        bundle = evaluate_answer_citations_v2(
            workspace=workspace,
            answer_path=answer_path,
            repaired_path=repaired_path,
            evidence_path=evidence_path,
            weak_support_path=weak_support_path,
            chunks_path=chunks_path,
            questions_path=questions_path,
            rejection_path=rejection_path,
        )
        warnings = []
        if not bundle["metrics"]["demo_safe_policy"]["demo_safe_candidate"]:
            warnings.append("demo-safe policy not satisfied")
        if not args.dry_run:
            write_jsonl(results_path, bundle["results"])
            write_json(metrics_path, bundle["metrics"])
            report_path.write_text(render_v2_report(bundle), encoding="utf-8")
            write_jsonl(weak_output_path, bundle["weak_support"]["results"])
            weak_report_path.write_text(render_weak_support_report(bundle["weak_support"]), encoding="utf-8")
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[
                str(answer_path),
                str(repaired_path),
                str(evidence_path),
                *( [str(weak_support_path)] if weak_support_path else [] ),
                str(chunks_path),
                str(questions_path),
                str(rejection_path),
            ],
            output_paths=[]
            if args.dry_run
            else [str(results_path), str(metrics_path), str(report_path), str(weak_output_path), str(weak_report_path)],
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
            input_paths=[
                str(answer_path),
                str(repaired_path),
                str(evidence_path),
                *( [str(weak_support_path)] if weak_support_path else [] ),
                str(chunks_path),
                str(questions_path),
                str(rejection_path),
            ],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="ANSWER_CITATION_EVAL_V2_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def evaluate_answer_citations_v2(
    *,
    workspace: Path,
    answer_path: Path,
    repaired_path: Path,
    evidence_path: Path,
    weak_support_path: Path | None,
    chunks_path: Path,
    questions_path: Path,
    rejection_path: Path,
) -> dict[str, Any]:
    before = evaluate_answer_citations(
        workspace=workspace,
        answer_path=answer_path,
        questions_path=questions_path,
        rejection_path=rejection_path,
    )
    after = evaluate_answer_citations(
        workspace=workspace,
        answer_path=repaired_path,
        questions_path=questions_path,
        rejection_path=rejection_path,
    )
    weak_support = load_or_analyze_weak_support(
        weak_support_path=weak_support_path,
        evidence_path=evidence_path,
        answer_path=answer_path,
        chunks_path=chunks_path,
    )
    results = build_question_comparison_results(before["results"], after["results"])
    metrics = compute_v2_metrics(
        before_metrics=before["metrics"],
        after_metrics=after["metrics"],
        comparison_results=results,
        weak_support_metrics=weak_support["metrics"],
    )
    return {
        "workspace": str(workspace),
        "results": results,
        "metrics": metrics,
        "before": before,
        "after": after,
        "weak_support": weak_support,
    }


def load_or_analyze_weak_support(
    *,
    weak_support_path: Path | None,
    evidence_path: Path,
    answer_path: Path,
    chunks_path: Path,
) -> dict[str, Any]:
    if not weak_support_path:
        return analyze_weak_support(
            evidence_path=evidence_path,
            answer_path=answer_path,
            chunks_path=chunks_path,
        )
    rows = [normalize_weak_support_row(row) for row in read_jsonl(weak_support_path)]
    return {
        "results": rows,
        "metrics": compute_weak_support_metrics(rows),
    }


def normalize_weak_support_row(row: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(row)
    if normalized.get("calibrated_weak_support_reason"):
        normalized["weak_support_reason"] = normalized.get("calibrated_weak_support_reason")
    if normalized.get("calibrated_risk_level"):
        normalized["risk_level"] = normalized.get("calibrated_risk_level")
    if normalized.get("action"):
        normalized["recommended_action"] = normalized.get("action")
    return normalized


def build_question_comparison_results(before_results: list[dict[str, Any]], after_results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    before_by_id = {str(item.get("question_id") or ""): item for item in before_results}
    after_by_id = {str(item.get("question_id") or ""): item for item in after_results}
    rows = []
    for question_id in sorted(set(before_by_id) | set(after_by_id)):
        before = before_by_id.get(question_id, {})
        after = after_by_id.get(question_id, {})
        before_risks = set(before.get("hallucination_risks") or [])
        after_risks = set(after.get("hallucination_risks") or [])
        changed = question_changed(before, after)
        improved = bool(before_risks and not after_risks) or metric_improved(before, after)
        worsened = metric_worsened(before, after)
        rows.append(
            {
                "question_id": question_id,
                "question_type": after.get("question_type") or before.get("question_type"),
                "record_type": after.get("record_type") or before.get("record_type"),
                "changed_by_repair": changed,
                "improved_by_repair": improved,
                "worsened_by_repair": worsened,
                "before": compact_question_result(before),
                "after": compact_question_result(after),
            }
        )
    return rows


def compute_v2_metrics(
    *,
    before_metrics: dict[str, Any],
    after_metrics: dict[str, Any],
    comparison_results: list[dict[str, Any]],
    weak_support_metrics: dict[str, Any],
) -> dict[str, Any]:
    comparison = compare_metrics(before_metrics, after_metrics)
    demo_policy = evaluate_demo_safe_policy(after_metrics, weak_support_metrics)
    return {
        "schema_version": "0.1.0",
        "evaluated_at": utc_now(),
        "before_metrics": compact_core_metrics(before_metrics),
        "after_metrics": compact_core_metrics(after_metrics),
        "before_after_comparison": comparison,
        "weakly_supported_claim_count": weak_support_metrics.get("weakly_supported_claim_count", 0),
        "weak_support_reason_distribution": weak_support_metrics.get("weak_support_reason_distribution", {}),
        "weak_support_risk_distribution": weak_support_metrics.get("risk_distribution", {}),
        "high_risk_weak_support_count": weak_support_metrics.get("high_risk_weak_support_count", 0),
        "questions_changed_by_repair_count": sum(1 for item in comparison_results if item.get("changed_by_repair")),
        "questions_improved_by_repair_count": sum(1 for item in comparison_results if item.get("improved_by_repair")),
        "questions_worsened_by_repair_count": sum(1 for item in comparison_results if item.get("worsened_by_repair")),
        "demo_safe_policy": demo_policy,
    }


def evaluate_demo_safe_policy(after_metrics: dict[str, Any], weak_support_metrics: dict[str, Any]) -> dict[str, Any]:
    checks = {
        "unsupported_zero": int(after_metrics.get("unsupported_claim_count") or 0) == 0,
        "missing_citation_zero": int(after_metrics.get("missing_citation_count") or 0) == 0,
        "hallucination_risk_zero": int(after_metrics.get("hallucination_risk_count") or 0) == 0,
        "high_risk_weak_support_zero": int(weak_support_metrics.get("high_risk_weak_support_count") or 0) == 0,
        "refusal_accuracy_min": float(after_metrics.get("refusal_accuracy") or 0) >= 0.9,
        "citation_coverage_min": float(after_metrics.get("citation_coverage_rate") or 0) >= 0.95,
        "over_refusal_max": float(after_metrics.get("over_refusal_rate") or 0) <= 0.05,
    }
    blockers = [name for name, passed in checks.items() if not passed]
    return {
        "demo_safe_candidate": not blockers,
        "checks": checks,
        "blockers": blockers,
    }


def render_v2_report(bundle: dict[str, Any]) -> str:
    metrics = bundle["metrics"]
    after = metrics["after_metrics"]
    policy = metrics["demo_safe_policy"]
    worsened = [item for item in bundle["results"] if item.get("worsened_by_repair")][:10]
    improved = [item for item in bundle["results"] if item.get("improved_by_repair")][:10]
    changed = [item for item in bundle["results"] if item.get("changed_by_repair")][:10]
    lines = [
        "# Answer Citation Eval v2 Report",
        "",
        "## 1. Before/After Comparison",
        "",
        *format_comparison(metrics["before_after_comparison"]),
        "",
        "## 2. Repaired Answer Metrics",
        "",
        f"- Answer Success Rate: {after.get('answer_success_rate')}",
        f"- Citation Presence Rate: {after.get('citation_presence_rate')}",
        f"- Citation Coverage Rate: {after.get('citation_coverage_rate')}",
        f"- Citation Source Hit Rate: {after.get('citation_source_hit_rate')}",
        f"- Refusal Accuracy: {after.get('refusal_accuracy')}",
        f"- Over-refusal Rate: {after.get('over_refusal_rate')}",
        f"- Unsupported Claim Count: {after.get('unsupported_claim_count')}",
        f"- Missing Citation Count: {after.get('missing_citation_count')}",
        f"- Hallucination Risk Count: {after.get('hallucination_risk_count')}",
        "",
        "## 3. Weakly Supported Claims",
        "",
        f"- Weakly Supported Claim Count: {metrics['weakly_supported_claim_count']}",
        f"- Weakly Supported Claim Type Breakdown: {metrics['weak_support_reason_distribution']}",
        f"- Weak Support Risk Distribution: {metrics['weak_support_risk_distribution']}",
        "",
        "## 4. Repair Impact",
        "",
        f"- Questions changed by repair: {metrics['questions_changed_by_repair_count']}",
        f"- Questions improved by repair: {metrics['questions_improved_by_repair_count']}",
        f"- Questions worsened by repair: {metrics['questions_worsened_by_repair_count']}",
        "",
        "### Changed Questions",
        "",
        *format_question_examples(changed),
        "",
        "### Improved Questions",
        "",
        *format_question_examples(improved),
        "",
        "### Worsened Questions",
        "",
        *format_question_examples(worsened),
        "",
        "## 5. Demo-Safe Answer Policy",
        "",
        f"- demo_safe_candidate: {str(policy['demo_safe_candidate']).lower()}",
        f"- blockers: {policy['blockers']}",
        f"- checks: {policy['checks']}",
        "",
        "## 6. Recommendation",
        "",
        "- Do not enter Agentic Retrieval in this milestone.",
        "- Use repaired answers plus Evidence Verifier as the controlled answer-output gate.",
        "- Calibrate weak support before widening demo scope.",
        "",
    ]
    return "\n".join(lines)


def compact_core_metrics(metrics: dict[str, Any]) -> dict[str, Any]:
    keys = [
        "answer_success_rate",
        "citation_presence_rate",
        "citation_coverage_rate",
        "citation_source_hit_rate",
        "expected_term_coverage",
        "refusal_accuracy",
        "over_refusal_rate",
        "unsupported_claim_count",
        "missing_citation_count",
        "hallucination_risk_count",
    ]
    return {key: metrics.get(key) for key in keys}


def compare_metrics(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    before_core = compact_core_metrics(before)
    after_core = compact_core_metrics(after)
    comparison = {}
    for key in sorted(set(before_core) | set(after_core)):
        before_value = before_core.get(key)
        after_value = after_core.get(key)
        delta = None
        if isinstance(before_value, (int, float)) and isinstance(after_value, (int, float)):
            delta = round(float(after_value) - float(before_value), 4)
        comparison[key] = {"before": before_value, "after": after_value, "delta": delta}
    return comparison


def compact_question_result(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "answer_success": item.get("answer_success"),
        "refused": item.get("refused"),
        "over_refusal": item.get("over_refusal"),
        "citation_presence": item.get("citation_presence"),
        "citation_coverage": item.get("citation_coverage"),
        "citation_source_hit": item.get("citation_source_hit"),
        "unsupported_claim_count": item.get("unsupported_claim_count"),
        "missing_citation": item.get("missing_citation"),
        "hallucination_risks": item.get("hallucination_risks") or [],
    }


def question_changed(before: dict[str, Any], after: dict[str, Any]) -> bool:
    keys = ["answer_success", "refused", "over_refusal", "citation_coverage", "citation_source_hit", "unsupported_claim_count", "missing_citation"]
    return any(before.get(key) != after.get(key) for key in keys)


def metric_improved(before: dict[str, Any], after: dict[str, Any]) -> bool:
    if int(before.get("unsupported_claim_count") or 0) > int(after.get("unsupported_claim_count") or 0):
        return True
    if bool(before.get("missing_citation")) and not bool(after.get("missing_citation")):
        return True
    if before.get("citation_source_hit") is False and after.get("citation_source_hit") is True:
        return True
    return False


def metric_worsened(before: dict[str, Any], after: dict[str, Any]) -> bool:
    if not bool(before.get("over_refusal")) and bool(after.get("over_refusal")):
        return True
    if bool(before.get("answer_success")) and not bool(after.get("answer_success")):
        return True
    if before.get("citation_coverage") is True and after.get("citation_coverage") is False:
        return True
    return False


def format_comparison(comparison: dict[str, dict[str, Any]]) -> list[str]:
    return [
        f"- {key}: before={value.get('before')} after={value.get('after')} delta={value.get('delta')}"
        for key, value in comparison.items()
    ]


def format_question_examples(items: list[dict[str, Any]]) -> list[str]:
    if not items:
        return ["- None."]
    return [
        f"- {item.get('question_id')} | type={item.get('question_type')} | improved={item.get('improved_by_repair')} | worsened={item.get('worsened_by_repair')}"
        for item in items
    ]


def resolve_workspace_input_path(workspace: Path, value: str | Path) -> Path:
    path = Path(value)
    if path.is_absolute():
        return resolve_path(path)
    workspace_path = workspace_join(workspace, path)
    if workspace_path.exists() or not (Path.cwd() / path).exists():
        return workspace_path
    return resolve_path(path)


def resolve_optional_workspace_input_path(workspace: Path, value: str | Path | None) -> Path | None:
    if not value:
        return None
    return resolve_workspace_input_path(workspace, value)


def sanitize_output_prefix(value: str) -> str:
    prefix = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(value or "answer_citation_eval_v2")).strip("._-")
    return prefix or "answer_citation_eval_v2"


if __name__ == "__main__":
    raise SystemExit(main())
