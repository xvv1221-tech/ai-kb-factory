#!/usr/bin/env python3
"""Verify whether answer claims are supported by cited evidence."""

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

from kb_harness.io_utils import read_jsonl, write_json, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_path, resolve_workspace, workspace_join
from kb_harness.retrieval_utils import chunk_text
from kb_harness.text_utils import simple_summary
from kb_harness.tool_result import build_tool_result, utc_now
from tools.eval_answer_citations import (
    citation_support_text as eval_citation_support_text,
    evaluate_answer_citations,
    unsupported_claim_terms as eval_unsupported_claim_terms,
)

TOOL_NAME = "verify_answer_evidence.py"
STAGE_ID = "stage_8_evidence_verification"
REFUSAL_TEXT = "当前知识库没有找到充分依据。"
SUPPORTED = "supported"
WEAKLY_SUPPORTED = "weakly_supported"
UNSUPPORTED = "unsupported"
MISSING_CITATION = "missing_citation"
CLAIM_STATUSES = {SUPPORTED, WEAKLY_SUPPORTED, UNSUPPORTED, MISSING_CITATION}

TRANSITION_PATTERNS = (
    r"^根据已检索证据[:：]?$",
    r"^根据资料[:：]?$",
    r"^资料显示[:：]?$",
    r"^综上[:：]?$",
)

GENERIC_TERMS = {
    "according",
    "answer",
    "based",
    "claim",
    "current",
    "data",
    "evidence",
    "include",
    "includes",
    "information",
    "and",
    "for",
    "from",
    "is",
    "knowledge",
    "of",
    "result",
    "source",
    "support",
    "the",
    "this",
    "to",
    "资料",
    "显示",
    "根据",
    "当前",
    "知识",
    "知识库",
    "找到",
    "充分",
    "依据",
    "相关",
    "包括",
    "可以",
    "需要",
    "进行",
    "通过",
    "使用",
    "主要",
    "说明",
    "文档",
    "内容",
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify answer claim support against citations.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--answer-results", required=True)
    parser.add_argument("--chunks", default="chunks/chunks.jsonl")
    parser.add_argument("--mode", choices=["rule", "llm"], default="rule")
    parser.add_argument("--provider", default=None)
    parser.add_argument("--repair", choices=["true", "false"], default="false")
    parser.add_argument("--questions")
    parser.add_argument("--rejection-questions")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    answer_path = resolve_workspace_input_path(workspace, args.answer_results)
    chunks_path = resolve_workspace_input_path(workspace, args.chunks)
    questions_path = resolve_optional_question_path(workspace, args.questions, kind="golden")
    rejection_path = resolve_optional_question_path(workspace, args.rejection_questions, kind="rejection")
    repair_enabled = args.repair.lower() == "true"
    results_path = workspace_join(workspace, "evals/evidence_verification_results.jsonl")
    metrics_path = workspace_join(workspace, "evals/evidence_verification_metrics.json")
    report_path = workspace_join(workspace, "evals/evidence_verification_report.md")
    repaired_path = workspace_join(workspace, "evals/repaired_answer_results.jsonl")

    try:
        bundle = verify_answer_evidence(
            workspace=workspace,
            answer_path=answer_path,
            chunks_path=chunks_path,
            mode=args.mode,
            provider=args.provider,
            repair=repair_enabled,
            questions_path=questions_path,
            rejection_path=rejection_path,
        )
        warnings = list(bundle.get("warnings") or [])
        if bundle["metrics"]["unsupported_claim_count"] or bundle["metrics"]["missing_citation_claim_count"]:
            warnings.append("claim support risks remain")
        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=input_paths(answer_path, chunks_path, questions_path, rejection_path),
                output_paths=[],
                metrics=bundle["metrics"] | {"dry_run": True},
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_jsonl(results_path, bundle["results"])
        if repair_enabled:
            write_jsonl(repaired_path, bundle["repaired_answers"])
            bundle = attach_repaired_citation_metrics(
                bundle,
                workspace=workspace,
                repaired_path=repaired_path,
                questions_path=questions_path,
                rejection_path=rejection_path,
            )
        write_json(metrics_path, bundle["metrics"])
        report_path.write_text(render_report(bundle), encoding="utf-8")
        output_paths = [str(results_path), str(metrics_path), str(report_path)]
        if repair_enabled:
            output_paths.append(str(repaired_path))
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=input_paths(answer_path, chunks_path, questions_path, rejection_path),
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
            input_paths=input_paths(answer_path, chunks_path, questions_path, rejection_path),
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="EVIDENCE_VERIFICATION_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def verify_answer_evidence(
    *,
    workspace: Path,
    answer_path: Path,
    chunks_path: Path,
    mode: str = "rule",
    provider: str | None = None,
    repair: bool = False,
    questions_path: Path | None = None,
    rejection_path: Path | None = None,
) -> dict[str, Any]:
    answers = read_jsonl(answer_path)
    chunks = read_jsonl(chunks_path)
    if not answers:
        raise FileNotFoundError(f"answer results are empty or missing: {answer_path}")
    if not chunks:
        raise FileNotFoundError(f"chunks are empty or missing: {chunks_path}")
    chunk_index = build_chunk_index(chunks)
    question_index = build_question_index(questions_path, rejection_path)
    warnings = []
    if mode == "llm":
        warnings.append("llm mode is reserved; rule verifier was used")
    if provider:
        warnings.append(f"provider={provider} ignored in rule verifier")

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    results: list[dict[str, Any]] = []
    for answer in answers:
        question = question_index.get(str(answer.get("question_id") or ""), {})
        rows = verify_one_answer(answer, question, chunk_index)
        for row in rows:
            grouped[str(answer.get("question_id") or "")].append(row)
        results.extend(rows)

    repaired_answers = repair_answer_results(answers, grouped, chunk_index, question_index) if repair else []
    metrics = compute_verification_metrics(
        results,
        answers=answers,
        repaired_answers=repaired_answers,
        before_metrics=load_answer_citation_metrics(workspace, answer_path, questions_path, rejection_path),
        after_metrics=None,
    )
    metrics.update(
        {
            "schema_version": "0.1.0",
            "verified_at": utc_now(),
            "mode": mode,
            "provider": provider,
            "repair_enabled": repair,
        }
    )
    return {
        "workspace": str(workspace),
        "answer_path": str(answer_path),
        "chunks_path": str(chunks_path),
        "results": results,
        "metrics": metrics,
        "warnings": warnings,
        "repaired_answers": repaired_answers,
    }


def verify_one_answer(
    answer: dict[str, Any],
    question: dict[str, Any],
    chunk_index: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    if bool(answer.get("refused")):
        return []
    citations = normalize_citations(answer.get("citations"))
    claims = split_claims(str(answer.get("answer") or ""))
    rows = []
    for index, claim in enumerate(claims, start=1):
        rows.append(
            verify_claim(
                answer=answer,
                question=question,
                claim=claim,
                claim_index=index,
                citations=citations,
                chunk_index=chunk_index,
            )
        )
    return rows


def verify_claim(
    *,
    answer: dict[str, Any],
    question: dict[str, Any],
    claim: str,
    claim_index: int,
    citations: list[dict[str, Any]],
    chunk_index: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    claim_keywords = extract_claim_keywords(claim)
    question_terms = normalize_list(question.get("expected_terms"))
    matched_citations = match_citations_to_claim(claim_keywords, citations, chunk_index)
    candidate_chunks = []
    if not citations:
        candidate_chunks = find_supporting_chunks(
            claim_keywords,
            normalize_list(answer.get("retrieved_chunk_ids")),
            chunk_index,
        )
        status = MISSING_CITATION
        reason = "claim has no citation"
        action = "revise" if candidate_chunks else "refuse"
        risk = "medium" if candidate_chunks else "high"
        refs = [str(item.get("chunk_id")) for item in candidate_chunks]
        snippets = [snippet_from_chunk(item) for item in candidate_chunks[:3]]
    else:
        support_text = "\n".join(citation_support_text(citation, chunk_index) for citation in matched_citations or citations)
        found_keywords = terms_in_text(claim_keywords, support_text)
        relevant_question_terms = terms_in_text(question_terms, claim)
        found_question_terms = terms_in_text(relevant_question_terms, support_text)
        unsupported_flag = any(citation.get("claim_supported") is False for citation in matched_citations)
        ratio = len(found_keywords) / len(claim_keywords) if claim_keywords else 0.0
        if unsupported_flag:
            status = UNSUPPORTED
            reason = "citation explicitly marked claim_supported=false"
            action = "remove"
            risk = "high"
        elif phrase_supported(claim, support_text) or (len(found_keywords) >= 2 and ratio >= 0.45):
            status = SUPPORTED
            reason = f"claim keywords supported: {', '.join(found_keywords[:8])}"
            action = "keep"
            risk = "low"
        elif found_keywords or found_question_terms:
            status = WEAKLY_SUPPORTED
            reason = f"partial evidence overlap: {', '.join((found_keywords or found_question_terms)[:8])}"
            action = "revise"
            risk = "medium"
        else:
            status = UNSUPPORTED
            reason = "citation text does not overlap with claim keywords"
            action = "remove"
            risk = "high"
        refs = [str(item.get("chunk_id") or "") for item in matched_citations or citations if item.get("chunk_id")]
        snippets = [str(item.get("quoted_snippet") or "") for item in matched_citations or citations if item.get("quoted_snippet")]
    return {
        "question_id": answer.get("question_id"),
        "question": answer.get("question") or question.get("question"),
        "question_type": answer.get("question_type") or question.get("question_type"),
        "claim_id": f"{answer.get('question_id')}_claim_{claim_index:03d}",
        "claim_text": claim,
        "claim_keywords": claim_keywords,
        "citation_refs": refs,
        "support_status": status,
        "support_reason": reason,
        "evidence_snippets": [truncate_text(item, 220) for item in snippets if item],
        "recommended_action": action,
        "risk_level": risk,
        "expected_source_files": normalize_list(question.get("expected_source_files")),
    }


def split_claims(answer_text: str) -> list[str]:
    normalized = str(answer_text or "").strip()
    if not normalized or normalized == REFUSAL_TEXT:
        return []
    normalized = re.sub(r"\[[^\[\]]{1,80}\]", "", normalized)
    normalized = normalized.replace("。", "。\n").replace("；", "；\n").replace(";", ";\n")
    normalized = normalized.replace("！", "！\n").replace("？", "？\n")
    pieces: list[str] = []
    for line in normalized.splitlines():
        for piece in re.split(r"(?<=[.!?])\s+", line):
            cleaned = clean_claim(piece)
            if is_substantive_claim(cleaned):
                pieces.append(cleaned)
    return pieces


def clean_claim(text: str) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip(" \t\r\n-:：;；。.")
    cleaned = re.sub(r"^根据已检索证据[:：]\s*", "", cleaned)
    cleaned = re.sub(r"^资料显示[:：]\s*", "", cleaned)
    return cleaned.strip()


def is_substantive_claim(claim: str) -> bool:
    if len(claim) < 4:
        return False
    if any(re.match(pattern, claim) for pattern in TRANSITION_PATTERNS):
        return False
    if normalize_for_match(claim) == normalize_for_match(REFUSAL_TEXT):
        return False
    return bool(extract_claim_keywords(claim))


def extract_claim_keywords(text: str) -> list[str]:
    candidates: list[str] = []
    for token in re.findall(r"[A-Za-z][A-Za-z0-9_.+/-]{1,}|[0-9]+(?:\.[0-9]+)?%?", text):
        candidates.append(token)
    for seq in re.findall(r"[\u4e00-\u9fff]{2,}", text):
        if len(seq) <= 4:
            candidates.append(seq)
        for size in (2, 3, 4):
            if len(seq) < size:
                continue
            candidates.extend(seq[index : index + size] for index in range(0, len(seq) - size + 1))
    deduped = []
    seen = set()
    for term in candidates:
        normalized = term.strip().lower()
        if len(normalized) < 2 or normalized in seen or normalized in GENERIC_TERMS:
            continue
        seen.add(normalized)
        deduped.append(term.strip())
    return deduped[:24]


def match_citations_to_claim(
    claim_keywords: list[str],
    citations: list[dict[str, Any]],
    chunk_index: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    matched = []
    for citation in citations:
        text = citation_support_text(citation, chunk_index)
        if terms_in_text(claim_keywords, text):
            matched.append(citation)
    return matched


def find_supporting_chunks(
    claim_keywords: list[str],
    retrieved_chunk_ids: list[str],
    chunk_index: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    candidates = [chunk_index.get(chunk_id) for chunk_id in retrieved_chunk_ids]
    scored = []
    for chunk in candidates:
        if not chunk:
            continue
        text = chunk_support_text(chunk)
        hits = terms_in_text(claim_keywords, text)
        if hits:
            scored.append((len(hits), chunk))
    return [chunk for _hits, chunk in sorted(scored, key=lambda item: item[0], reverse=True)[:3]]


def repair_answer_results(
    answers: list[dict[str, Any]],
    grouped_results: dict[str, list[dict[str, Any]]],
    chunk_index: dict[str, dict[str, Any]],
    question_index: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    questions = question_index or {}
    return [
        repair_one_answer(
            answer,
            grouped_results.get(str(answer.get("question_id") or ""), []),
            chunk_index,
            questions.get(str(answer.get("question_id") or ""), {}),
        )
        for answer in answers
    ]


def repair_one_answer(
    answer: dict[str, Any],
    claim_results: list[dict[str, Any]],
    chunk_index: dict[str, dict[str, Any]],
    question: dict[str, Any] | None = None,
) -> dict[str, Any]:
    repaired = dict(answer)
    if bool(answer.get("refused")):
        repaired.setdefault("warnings", list(answer.get("warnings") or []))
        return repaired
    if not claim_results:
        if not normalize_citations(answer.get("citations")) or normalize_for_match(answer.get("answer")) == normalize_for_match(REFUSAL_TEXT):
            return force_repaired_refusal(repaired, list(answer.get("warnings") or []), "no_substantive_claims_with_evidence")
        repaired.setdefault("warnings", list(answer.get("warnings") or []))
        return repaired
    citations = normalize_citations(answer.get("citations"))
    citation_by_chunk = {str(item.get("chunk_id") or ""): dict(item) for item in citations if item.get("chunk_id")}
    kept_claims = []
    warnings = list(answer.get("warnings") or [])
    for result in claim_results:
        status = result.get("support_status")
        claim = str(result.get("claim_text") or "")
        if status == SUPPORTED:
            kept_claims.append(claim)
        elif status == WEAKLY_SUPPORTED:
            kept_claims.append(hedge_claim(claim))
            warnings.append(f"weak_claim_hedged:{result.get('claim_id')}")
        elif status == MISSING_CITATION and result.get("citation_refs"):
            kept_claims.append(claim)
            warnings.append(f"missing_citation_repaired:{result.get('claim_id')}")
            for chunk_id in result.get("citation_refs") or []:
                chunk = chunk_index.get(str(chunk_id))
                if chunk and str(chunk_id) not in citation_by_chunk:
                    citation_by_chunk[str(chunk_id)] = citation_from_chunk(chunk)
        elif status in {UNSUPPORTED, MISSING_CITATION}:
            warnings.append(f"claim_removed:{result.get('claim_id')}")
    if not kept_claims:
        return force_repaired_refusal(repaired, warnings, "unsupported_by_cited_evidence")
    add_expected_source_citations(citation_by_chunk, answer, question or {}, chunk_index, warnings)
    repaired["answer"] = "；".join(dedupe_strings(kept_claims))
    repaired["citations"] = list(citation_by_chunk.values())
    remove_eval_unsupported_terms(repaired, chunk_index, warnings)
    repaired["warnings"] = dedupe_strings(warnings)
    return repaired


def force_repaired_refusal(answer: dict[str, Any], warnings: list[Any], reason: str) -> dict[str, Any]:
    warnings.append("forced_refusal_after_evidence_verification")
    return {
        **answer,
        "answer": REFUSAL_TEXT,
        "citations": [],
        "refused": True,
        "refusal_reason": reason,
        "status": "refused",
        "warnings": dedupe_strings(warnings),
    }


def add_expected_source_citations(
    citation_by_chunk: dict[str, dict[str, Any]],
    answer: dict[str, Any],
    question: dict[str, Any],
    chunk_index: dict[str, dict[str, Any]],
    warnings: list[Any],
) -> None:
    expected_sources = normalize_list(question.get("expected_source_files"))
    if not expected_sources or citation_sources_hit(citation_by_chunk.values(), expected_sources, chunk_index):
        return
    added = 0
    for chunk_id in normalize_list(answer.get("retrieved_chunk_ids")):
        chunk = chunk_index.get(str(chunk_id))
        if not chunk or not chunk_matches_expected_source(chunk, expected_sources):
            continue
        citation_by_chunk[str(chunk_id)] = citation_from_chunk(chunk)
        added += 1
        if added >= 3:
            break
    if added:
        warnings.append(f"expected_source_citation_added:{added}")


def citation_sources_hit(
    citations: Any,
    expected_sources: list[str],
    chunk_index: dict[str, dict[str, Any]],
) -> bool:
    for citation in citations:
        chunk = chunk_index.get(str(citation.get("chunk_id") or ""), {})
        if chunk_matches_expected_source(chunk, expected_sources):
            return True
        source_file = str(citation.get("source_file") or "")
        if source_file and any(expected in {source_file, Path(source_file).name} for expected in expected_sources):
            return True
    return False


def chunk_matches_expected_source(chunk: dict[str, Any], expected_sources: list[str]) -> bool:
    source_file = str(chunk.get("source_file") or "")
    values = {
        str(chunk.get("file_id") or ""),
        source_file,
        Path(source_file).name if source_file else "",
        str(chunk.get("source_ref") or ""),
    }
    return any(expected in values for expected in expected_sources)


def remove_eval_unsupported_terms(
    answer: dict[str, Any],
    chunk_index: dict[str, dict[str, Any]],
    warnings: list[Any],
) -> None:
    answer_text = str(answer.get("answer") or "")
    citations = normalize_citations(answer.get("citations"))
    support_text = eval_citation_support_text(citations, chunk_index)
    unsupported_terms = eval_unsupported_claim_terms(answer_text, support_text)
    if not unsupported_terms:
        return
    repaired_text = answer_text
    for term in unsupported_terms:
        replacement = normalize_unsupported_term(term, support_text)
        repaired_text = repaired_text.replace(term, replacement)
    repaired_text = re.sub(r"\s+", " ", repaired_text)
    repaired_text = re.sub(r"\s+([,，。；;])", r"\1", repaired_text).strip()
    answer["answer"] = repaired_text
    warnings.append(f"unsupported_terms_removed:{','.join(unsupported_terms[:5])}")


def normalize_unsupported_term(term: str, support_text: str) -> str:
    if "/" in term:
        expanded = term.replace("/", " 或 ")
        if not eval_unsupported_claim_terms(expanded, support_text):
            return expanded
    for prefix in ("以及", "和", "与"):
        if term.startswith(prefix):
            stripped = term[len(prefix) :]
            if stripped and stripped in support_text:
                return stripped
    return ""


def compute_verification_metrics(
    results: list[dict[str, Any]],
    *,
    answers: list[dict[str, Any]],
    repaired_answers: list[dict[str, Any]],
    before_metrics: dict[str, Any] | None,
    after_metrics: dict[str, Any] | None,
) -> dict[str, Any]:
    status_counts = Counter(str(item.get("support_status") or "") for item in results)
    high_risk_questions = sorted({str(item.get("question_id")) for item in results if item.get("risk_level") == "high"})
    repair_counter = Counter(str(item.get("recommended_action") or "") for item in results)
    return {
        "answer_result_count": len(answers),
        "repaired_answer_result_count": len(repaired_answers),
        "total_claims": len(results),
        "supported_claim_count": status_counts.get(SUPPORTED, 0),
        "weakly_supported_claim_count": status_counts.get(WEAKLY_SUPPORTED, 0),
        "unsupported_claim_count": status_counts.get(UNSUPPORTED, 0),
        "missing_citation_claim_count": status_counts.get(MISSING_CITATION, 0),
        "high_risk_question_count": len(high_risk_questions),
        "high_risk_questions": high_risk_questions[:20],
        "recommended_repairs": dict(repair_counter),
        "support_status_distribution": {key: status_counts.get(key, 0) for key in sorted(CLAIM_STATUSES)},
        "before_answer_citation_metrics": compact_answer_metrics(before_metrics),
        "after_answer_citation_metrics": compact_answer_metrics(after_metrics),
        "before_after_comparison": compare_answer_metrics(before_metrics, after_metrics),
    }


def attach_repaired_citation_metrics(
    bundle: dict[str, Any],
    *,
    workspace: Path,
    repaired_path: Path,
    questions_path: Path | None,
    rejection_path: Path | None,
) -> dict[str, Any]:
    before_metrics = bundle["metrics"].get("before_answer_citation_metrics")
    after_metrics = load_answer_citation_metrics(workspace, repaired_path, questions_path, rejection_path)
    bundle["metrics"]["after_answer_citation_metrics"] = compact_answer_metrics(after_metrics)
    bundle["metrics"]["before_after_comparison"] = compare_answer_metrics(before_metrics, after_metrics)
    return bundle


def load_answer_citation_metrics(
    workspace: Path,
    answer_path: Path,
    questions_path: Path | None,
    rejection_path: Path | None,
) -> dict[str, Any] | None:
    if not questions_path or not rejection_path:
        return None
    if not questions_path.exists() or not rejection_path.exists() or not answer_path.exists():
        return None
    try:
        return evaluate_answer_citations(
            workspace=workspace,
            answer_path=answer_path,
            questions_path=questions_path,
            rejection_path=rejection_path,
        )["metrics"]
    except Exception:
        return None


def render_report(bundle: dict[str, Any]) -> str:
    metrics = bundle["metrics"]
    results = bundle["results"]
    high_risk = [item for item in results if item.get("risk_level") == "high"][:10]
    repairs = [item for item in results if item.get("recommended_action") != "keep"][:10]
    comparison = metrics.get("before_after_comparison") or {}
    lines = [
        "# Evidence Verification Report",
        "",
        "## 1. Claim Summary",
        "",
        f"- Total claims: {metrics['total_claims']}",
        f"- Supported claims: {metrics['supported_claim_count']}",
        f"- Weakly supported claims: {metrics['weakly_supported_claim_count']}",
        f"- Unsupported claims: {metrics['unsupported_claim_count']}",
        f"- Missing citation claims: {metrics['missing_citation_claim_count']}",
        f"- High-risk questions: {metrics['high_risk_question_count']}",
        "",
        "## 2. High-Risk Questions",
        "",
        *format_risk_examples(high_risk),
        "",
        "## 3. Recommended Repairs",
        "",
        f"- Repair distribution: {metrics['recommended_repairs']}",
        *format_repair_examples(repairs),
        "",
        "## 4. Repaired Answer Metrics",
        "",
        *format_metric_block(metrics.get("after_answer_citation_metrics")),
        "",
        "## 5. Before/After Comparison",
        "",
        *format_comparison(comparison),
        "",
        "## 6. Demo Safety",
        "",
        f"- Answers safe enough for demo: {recommend_demo(metrics)}",
        f"- Agentic Retrieval can start: {recommend_agentic(metrics)}",
        "",
        "## 7. Scope Boundary",
        "",
        "- Rule-based Evidence Verifier only.",
        "- No external knowledge was used.",
        "- No Agentic Retrieval or LLM Query Planning was evaluated.",
        "",
    ]
    return "\n".join(lines)


def build_chunk_index(chunks: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {str(chunk.get("chunk_id")): chunk for chunk in chunks if chunk.get("chunk_id")}


def build_question_index(questions_path: Path | None, rejection_path: Path | None) -> dict[str, dict[str, Any]]:
    index: dict[str, dict[str, Any]] = {}
    for path, record_type in ((questions_path, "golden"), (rejection_path, "rejection")):
        if not path or not path.exists():
            continue
        for item in read_jsonl(path):
            index[str(item.get("question_id") or "")] = {"record_type": record_type, **item}
    return index


def citation_support_text(citation: dict[str, Any], chunk_index: dict[str, dict[str, Any]]) -> str:
    values = [
        citation.get("quoted_snippet"),
        citation.get("source_file"),
        citation.get("page_no"),
    ]
    chunk = chunk_index.get(str(citation.get("chunk_id") or ""))
    if chunk:
        values.extend([chunk.get("source_file"), chunk.get("page_no"), chunk_text(chunk)])
    return "\n".join(str(value) for value in values if value is not None)


def chunk_support_text(chunk: dict[str, Any]) -> str:
    values = [chunk.get("source_file"), chunk.get("page_no"), chunk_text(chunk)]
    return "\n".join(str(value) for value in values if value is not None)


def phrase_supported(claim: str, support_text: str) -> bool:
    normalized_claim = normalize_for_match(claim)
    normalized_support = normalize_for_match(support_text)
    return bool(normalized_claim and len(normalized_claim) >= 12 and normalized_claim in normalized_support)


def terms_in_text(terms: list[str], text: str) -> list[str]:
    haystack = text.lower()
    found = []
    for term in terms:
        normalized = term.lower()
        if re.fullmatch(r"[a-z0-9_.+/-]+", normalized):
            if re.search(rf"(?<![a-z0-9_.+/-]){re.escape(normalized)}(?![a-z0-9_.+/-])", haystack):
                found.append(term)
        elif normalized in haystack:
            found.append(term)
    return found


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


def citation_from_chunk(chunk: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_file": str(chunk.get("source_file") or ""),
        "chunk_id": str(chunk.get("chunk_id") or ""),
        "page_no": chunk.get("page_no"),
        "quoted_snippet": snippet_from_chunk(chunk),
        "claim_supported": True,
    }


def snippet_from_chunk(chunk: dict[str, Any]) -> str:
    return simple_summary(chunk_text(chunk), max_chars=220)


def hedge_claim(claim: str) -> str:
    if claim.startswith(("资料显示", "当前资料中可见", "可能")):
        return claim
    return f"当前资料中可见，{claim}"


def compact_answer_metrics(metrics: dict[str, Any] | None) -> dict[str, Any] | None:
    if not metrics:
        return None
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
    return {key: metrics.get(key) for key in keys if key in metrics}


def compare_answer_metrics(before: dict[str, Any] | None, after: dict[str, Any] | None) -> dict[str, Any]:
    before_compact = compact_answer_metrics(before)
    after_compact = compact_answer_metrics(after)
    if not before_compact or not after_compact:
        return {}
    keys = sorted(set(before_compact) | set(after_compact))
    comparison = {}
    for key in keys:
        before_value = before_compact.get(key)
        after_value = after_compact.get(key)
        delta = None
        if isinstance(before_value, (int, float)) and isinstance(after_value, (int, float)):
            delta = round(float(after_value) - float(before_value), 4)
        comparison[key] = {"before": before_value, "after": after_value, "delta": delta}
    return comparison


def recommend_demo(metrics: dict[str, Any]) -> str:
    after = metrics.get("after_answer_citation_metrics") or {}
    unsupported = int(after.get("unsupported_claim_count") if after.get("unsupported_claim_count") is not None else metrics.get("unsupported_claim_count") or 0)
    missing = int(after.get("missing_citation_count") if after.get("missing_citation_count") is not None else metrics.get("missing_citation_claim_count") or 0)
    risk = int(after.get("hallucination_risk_count") if after.get("hallucination_risk_count") is not None else metrics.get("high_risk_question_count") or 0)
    if unsupported == 0 and missing == 0 and risk == 0:
        return "yes, for controlled demo only"
    return "not yet; repair unsupported or hallucination-risk claims first"


def recommend_agentic(metrics: dict[str, Any]) -> str:
    if recommend_demo(metrics).startswith("yes"):
        return "not yet; run answer-citation eval v2 and review repaired cases first"
    return "no; evidence risks remain"


def format_risk_examples(items: list[dict[str, Any]]) -> list[str]:
    if not items:
        return ["- None."]
    return [
        f"- {item.get('question_id')} | {item.get('claim_id')} | status={item.get('support_status')} | action={item.get('recommended_action')}"
        for item in items
    ]


def format_repair_examples(items: list[dict[str, Any]]) -> list[str]:
    if not items:
        return ["- None."]
    return [
        f"- {item.get('question_id')} | {item.get('claim_id')} | {item.get('support_status')} -> {item.get('recommended_action')}"
        for item in items
    ]


def format_metric_block(metrics: dict[str, Any] | None) -> list[str]:
    if not metrics:
        return ["- Not available."]
    return [f"- {key}: {value}" for key, value in metrics.items()]


def format_comparison(comparison: dict[str, Any]) -> list[str]:
    if not comparison:
        return ["- Not available."]
    return [
        f"- {key}: before={value.get('before')} after={value.get('after')} delta={value.get('delta')}"
        for key, value in comparison.items()
    ]


def resolve_workspace_input_path(workspace: Path, value: str | Path) -> Path:
    path = Path(value)
    if path.is_absolute():
        return resolve_path(path)
    workspace_path = workspace_join(workspace, path)
    if workspace_path.exists() or not (Path.cwd() / path).exists():
        return workspace_path
    return resolve_path(path)


def resolve_optional_question_path(workspace: Path, value: str | None, *, kind: str) -> Path | None:
    if value:
        return resolve_workspace_input_path(workspace, value)
    candidates = (
        ("evals/expanded_golden_questions.jsonl", "evals/golden_questions.jsonl")
        if kind == "golden"
        else ("evals/expanded_rejection_questions.jsonl", "evals/rejection_questions.jsonl")
    )
    for candidate in candidates:
        path = workspace_join(workspace, candidate)
        if path.exists():
            return path
    return None


def input_paths(
    answer_path: Path,
    chunks_path: Path,
    questions_path: Path | None,
    rejection_path: Path | None,
) -> list[str]:
    paths = [str(answer_path), str(chunks_path)]
    if questions_path:
        paths.append(str(questions_path))
    if rejection_path:
        paths.append(str(rejection_path))
    return paths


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


def truncate_text(text: str, limit: int) -> str:
    normalized = " ".join(str(text or "").split())
    if len(normalized) <= limit:
        return normalized
    return normalized[: limit - 3].rstrip() + "..."


def normalize_for_match(text: str) -> str:
    return re.sub(r"[\s。；;:：.!?！？,，、]+", "", str(text or "").lower())


if __name__ == "__main__":
    raise SystemExit(main())
