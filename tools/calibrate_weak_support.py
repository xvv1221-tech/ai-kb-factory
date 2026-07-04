#!/usr/bin/env python3
"""Calibrate weak-support classifications and produce demo-safety inputs."""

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
from kb_harness.tool_result import build_tool_result, utc_now
from tools.verify_answer_evidence import REFUSAL_TEXT, hedge_claim, normalize_for_match, split_claims, terms_in_text

TOOL_NAME = "calibrate_weak_support.py"
STAGE_ID = "stage_8_weak_support_calibration"
HIGH_RISK_REASON = "should_be_unsupported"
ACCEPTED_REASONS = {"valid_but_rule_too_strict", "expected_terms_too_strict"}

GENERIC_CJK_TERMS = {
    "企业",
    "资料",
    "显示",
    "当前",
    "进行",
    "需要",
    "可以",
    "相关",
    "包括",
    "材料",
    "更新",
    "基础",
    "类型",
    "内容",
    "文档",
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Calibrate weak-support analysis and answer output.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--weak-support-analysis", default="evals/weak_support_analysis.jsonl")
    parser.add_argument("--evidence-results", default="evals/evidence_verification_results.jsonl")
    parser.add_argument("--repaired-answer-results", default="evals/repaired_answer_results.jsonl")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    weak_path = resolve_workspace_input_path(workspace, args.weak_support_analysis)
    evidence_path = resolve_workspace_input_path(workspace, args.evidence_results)
    repaired_path = resolve_workspace_input_path(workspace, args.repaired_answer_results)
    calibrated_answers_path = workspace_join(workspace, "evals/calibrated_answer_results.jsonl")
    calibration_results_path = workspace_join(workspace, "evals/weak_support_calibration_results.jsonl")
    metrics_path = workspace_join(workspace, "evals/weak_support_calibration_metrics.json")
    report_path = workspace_join(workspace, "evals/weak_support_calibration_report.md")

    try:
        bundle = calibrate_weak_support(
            weak_path=weak_path,
            evidence_path=evidence_path,
            repaired_path=repaired_path,
        )
        warnings = []
        if bundle["metrics"]["high_risk_weak_support_after"]:
            warnings.append("high-risk weak support remains after calibration")
        if not args.dry_run:
            write_jsonl(calibrated_answers_path, bundle["calibrated_answers"])
            write_jsonl(calibration_results_path, bundle["calibration_results"])
            write_json(metrics_path, bundle["metrics"])
            report_path.write_text(render_calibration_report(bundle), encoding="utf-8")
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[str(weak_path), str(evidence_path), str(repaired_path)],
            output_paths=[]
            if args.dry_run
            else [str(calibrated_answers_path), str(calibration_results_path), str(metrics_path), str(report_path)],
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
            input_paths=[str(weak_path), str(evidence_path), str(repaired_path)],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="WEAK_SUPPORT_CALIBRATION_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def calibrate_weak_support(*, weak_path: Path, evidence_path: Path, repaired_path: Path) -> dict[str, Any]:
    weak_rows = read_jsonl(weak_path)
    evidence_rows = read_jsonl(evidence_path)
    repaired_answers = read_jsonl(repaired_path)
    evidence_by_claim = {str(item.get("claim_id") or ""): item for item in evidence_rows}
    calibration_results = [
        calibrate_one_weak_support(row, evidence_by_claim.get(str(row.get("claim_id") or ""), {}))
        for row in weak_rows
    ]
    calibrated_answers = apply_calibration_to_answers(repaired_answers, calibration_results)
    metrics = compute_calibration_metrics(weak_rows, calibration_results, repaired_answers, calibrated_answers)
    return {
        "calibration_results": calibration_results,
        "calibrated_answers": calibrated_answers,
        "metrics": metrics,
    }


def calibrate_one_weak_support(row: dict[str, Any], evidence: dict[str, Any]) -> dict[str, Any]:
    claim = str(evidence.get("claim_text") or row.get("claim_text") or "")
    evidence_snippets = [str(item) for item in evidence.get("evidence_snippets") or []]
    source_refs = [str(item) for item in evidence.get("citation_refs") or []]
    original_reason = str(row.get("weak_support_reason") or "")
    original_risk = str(row.get("risk_level") or "")
    support_terms = salient_support_terms(claim)
    evidence_text = "\n".join(evidence_snippets)
    support_hits = terms_in_text(support_terms, evidence_text)
    support_hit_rate = round(len(support_hits) / len(support_terms), 4) if support_terms else 0.0

    calibrated_reason = original_reason
    calibrated_risk = original_risk or "medium"
    status = "unchanged"
    action = str(row.get("recommended_action") or "keep")
    calibrated_claim = claim
    reason = "weak support retained"

    if original_reason == HIGH_RISK_REASON and original_risk == "high":
        if support_hits:
            calibrated_reason = "valid_but_rule_too_strict"
            calibrated_risk = "low"
            status = "accepted"
            action = "keep"
            calibrated_claim = hedge_claim(claim)
            reason = "calibrated as false high-risk weak support because cited evidence overlaps salient claim terms"
        else:
            calibrated_reason = HIGH_RISK_REASON
            calibrated_risk = "high"
            status = "removed"
            action = "remove_claim"
            calibrated_claim = ""
            reason = "high-risk weak support has no salient overlap with cited evidence"
    elif original_reason == "valid_but_rule_too_strict":
        calibrated_risk = "low"
        status = "accepted"
        action = "keep"
        reason = "rule was too strict; low-risk weak support accepted"
    elif original_reason == "citation_too_short":
        calibrated_risk = "medium"
        status = "needs_context_expansion"
        action = "keep_weak"
        reason = "citation is short; keep weak support until more context is available"
    elif original_reason == "claim_too_broad":
        calibrated_risk = "medium"
        status = "downgraded_claim"
        action = "downgrade_claim"
        calibrated_claim = hedge_claim(claim)
        reason = "claim is broad; keep only with cautious wording"
    elif original_reason == "needs_more_context":
        calibrated_risk = "medium"
        status = "needs_context_expansion"
        action = "keep_weak"
        reason = "additional context is needed before marking the claim fully supported"
    elif original_reason in ACCEPTED_REASONS:
        calibrated_risk = "low"
        status = "accepted"
        action = "keep"
        reason = "weak support accepted after calibration"

    return {
        "question_id": row.get("question_id"),
        "claim_id": row.get("claim_id"),
        "question_type": row.get("question_type") or evidence.get("question_type"),
        "original_weak_support_reason": original_reason,
        "weak_support_reason": calibrated_reason,
        "calibrated_weak_support_reason": calibrated_reason,
        "original_risk_level": original_risk,
        "risk_level": calibrated_risk,
        "calibrated_risk_level": calibrated_risk,
        "calibration_status": status,
        "recommended_action": action,
        "action": action,
        "reason": reason,
        "original_claim": claim,
        "calibrated_claim": calibrated_claim,
        "source_refs": source_refs,
        "salient_support_hit_rate": support_hit_rate,
        "salient_support_hits": support_hits[:10],
    }


def apply_calibration_to_answers(
    answers: list[dict[str, Any]],
    calibration_results: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    by_question: dict[str, list[dict[str, Any]]] = {}
    for item in calibration_results:
        by_question.setdefault(str(item.get("question_id") or ""), []).append(item)
    return [calibrate_one_answer(answer, by_question.get(str(answer.get("question_id") or ""), [])) for answer in answers]


def calibrate_one_answer(answer: dict[str, Any], actions: list[dict[str, Any]]) -> dict[str, Any]:
    calibrated = dict(answer)
    warnings = list(answer.get("warnings") or [])
    if bool(answer.get("refused")):
        calibrated["warnings"] = dedupe_strings(warnings)
        return calibrated
    answer_text = str(answer.get("answer") or "")
    removed_claims = []
    downgraded_claims = []
    for action in actions:
        original_claim = str(action.get("original_claim") or "")
        calibrated_claim = str(action.get("calibrated_claim") or "")
        if action.get("action") == "remove_claim" and original_claim:
            answer_text, removed = remove_claim_text(answer_text, original_claim)
            if removed:
                removed_claims.append(str(action.get("claim_id") or ""))
        elif action.get("action") == "downgrade_claim" and original_claim and calibrated_claim:
            answer_text, changed = replace_claim_text(answer_text, original_claim, calibrated_claim)
            if changed:
                downgraded_claims.append(str(action.get("claim_id") or ""))
    if removed_claims:
        warnings.append(f"weak_support_claim_removed:{','.join(removed_claims)}")
    if downgraded_claims:
        warnings.append(f"weak_support_claim_downgraded:{','.join(downgraded_claims)}")
    remaining_claims = [claim for claim in split_claims(answer_text) if not is_transition_residue(claim)]
    if removed_claims and not remaining_claims:
        calibrated.update(
            {
                "answer": REFUSAL_TEXT,
                "citations": [],
                "refused": True,
                "refusal_reason": "high_risk_weak_support_removed",
                "status": "refused",
                "warnings": dedupe_strings(warnings + ["forced_refusal_after_weak_support_calibration"]),
            }
        )
        return calibrated
    calibrated["answer"] = clean_answer_text(answer_text)
    calibrated["warnings"] = dedupe_strings(warnings)
    return calibrated


def remove_claim_text(answer_text: str, claim: str) -> tuple[str, bool]:
    candidates = claim_variants(claim)
    updated = answer_text
    changed = False
    for candidate in candidates:
        if candidate and candidate in updated:
            updated = updated.replace(candidate, "")
            changed = True
    if not changed:
        kept = [piece for piece in split_claims(updated) if normalize_for_match(piece) != normalize_for_match(claim)]
        if len(kept) != len(split_claims(updated)):
            updated = "；".join(kept)
            changed = True
    return clean_answer_text(updated), changed


def replace_claim_text(answer_text: str, claim: str, replacement: str) -> tuple[str, bool]:
    for candidate in claim_variants(claim):
        if candidate and candidate in answer_text:
            return clean_answer_text(answer_text.replace(candidate, replacement)), True
    return answer_text, False


def claim_variants(claim: str) -> list[str]:
    claim = str(claim or "").strip()
    variants = [claim, hedge_claim(claim), f"资料显示，{claim}", f"根据已检索证据，{claim}"]
    return dedupe_strings(variants)


def clean_answer_text(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or ""))
    cleaned = re.sub(r"^[,，。；;:：\\s]+|[,，。；;:：\\s]+$", "", cleaned)
    cleaned = re.sub(r"([；;。]){2,}", r"\1", cleaned)
    cleaned = re.sub(r"\s+([,，。；;])", r"\1", cleaned)
    if is_transition_residue(cleaned):
        return ""
    return cleaned.strip()


def is_transition_residue(text: str) -> bool:
    normalized = normalize_for_match(text)
    return normalized in {
        normalize_for_match("当前资料中可见"),
        normalize_for_match("资料显示"),
        normalize_for_match("根据已检索证据"),
        normalize_for_match("根据资料"),
    }


def salient_support_terms(claim: str) -> list[str]:
    terms: list[str] = []
    text = str(claim or "")
    terms.extend(re.findall(r"[A-Za-z][A-Za-z0-9_.+/-]{1,}|[0-9]+(?:\.[0-9]+)?%?", text))
    for seq in re.findall(r"[\u4e00-\u9fff]{2,}", text):
        if len(seq) <= 6 and seq not in GENERIC_CJK_TERMS:
            terms.append(seq)
        for size in range(2, min(7, len(seq) + 1)):
            for index in range(0, len(seq) - size + 1):
                token = seq[index : index + size]
                if token in GENERIC_CJK_TERMS:
                    continue
                if is_salient_cjk_token(token):
                    terms.append(token)
    return dedupe_strings(terms)[:80]


def is_salient_cjk_token(token: str) -> bool:
    if len(token) >= 4:
        return True
    return token.endswith(("报告", "执照", "资质", "认证", "申报", "配置", "风险", "标准", "工具", "平台"))


def compute_calibration_metrics(
    weak_rows: list[dict[str, Any]],
    calibration_results: list[dict[str, Any]],
    repaired_answers: list[dict[str, Any]],
    calibrated_answers: list[dict[str, Any]],
) -> dict[str, Any]:
    before_risks = Counter(str(item.get("risk_level") or "") for item in weak_rows)
    after_risks = Counter(str(item.get("risk_level") or "") for item in calibration_results)
    before_reasons = Counter(str(item.get("weak_support_reason") or "") for item in weak_rows)
    after_reasons = Counter(str(item.get("weak_support_reason") or "") for item in calibration_results)
    statuses = Counter(str(item.get("calibration_status") or "") for item in calibration_results)
    actions = Counter(str(item.get("action") or "") for item in calibration_results)
    changed_answers = sum(
        1
        for before, after in zip(repaired_answers, calibrated_answers)
        if before.get("answer") != after.get("answer") or before.get("refused") != after.get("refused")
    )
    return {
        "schema_version": "0.1.0",
        "calibrated_at": utc_now(),
        "weak_support_count": len(weak_rows),
        "high_risk_weak_support_before": before_risks.get("high", 0),
        "high_risk_weak_support_after": after_risks.get("high", 0),
        "reason_distribution_before": dict(before_reasons),
        "reason_distribution_after": dict(after_reasons),
        "risk_distribution_before": dict(before_risks),
        "risk_distribution_after": dict(after_risks),
        "calibration_status_distribution": dict(statuses),
        "action_distribution": dict(actions),
        "changed_answer_count": changed_answers,
        "refused_answer_count": sum(1 for item in calibrated_answers if item.get("refused")),
    }


def render_calibration_report(bundle: dict[str, Any]) -> str:
    metrics = bundle["metrics"]
    high_after = [item for item in bundle["calibration_results"] if item.get("risk_level") == "high"][:10]
    changed = [item for item in bundle["calibration_results"] if item.get("calibration_status") != "unchanged"][:12]
    lines = [
        "# Weak Support Calibration Report",
        "",
        "## Summary",
        "",
        f"- Weak support count: {metrics['weak_support_count']}",
        f"- High-risk weak support before: {metrics['high_risk_weak_support_before']}",
        f"- High-risk weak support after: {metrics['high_risk_weak_support_after']}",
        f"- Changed answer count: {metrics['changed_answer_count']}",
        f"- Calibration status distribution: {metrics['calibration_status_distribution']}",
        f"- Risk distribution after: {metrics['risk_distribution_after']}",
        "",
        "## Calibrated Items",
        "",
        *format_calibrated_items(changed),
        "",
        "## Remaining High-Risk Items",
        "",
        *format_calibrated_items(high_after),
        "",
        "## Boundary",
        "",
        "- Rule-based calibration only.",
        "- No external knowledge or LLM call was used.",
        "- Source text is not reproduced in this report.",
        "",
    ]
    return "\n".join(lines)


def format_calibrated_items(items: list[dict[str, Any]]) -> list[str]:
    if not items:
        return ["- None."]
    return [
        f"- {item.get('question_id')} | {item.get('claim_id')} | {item.get('original_weak_support_reason')} -> {item.get('weak_support_reason')} | risk={item.get('risk_level')} | status={item.get('calibration_status')}"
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
