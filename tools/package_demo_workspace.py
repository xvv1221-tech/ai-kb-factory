#!/usr/bin/env python3
"""Create a redacted demo package from a validated demo-safe workspace."""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.io_utils import read_json, read_jsonl, write_json, write_jsonl
from kb_harness.path_utils import resolve_path, resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "package_demo_workspace.py"
STAGE_ID = "stage_8_demo_packager"
SOURCE_MILESTONE = "v0.5b-demo-answer-safety.1"
PACKAGE_SCHEMA_VERSION = "0.1.0"
REFUSAL_TEXT = "当前知识库没有找到充分依据。"

REPORT_SOURCES = {
    "reports/build_report_redacted.md": "reports/build_report.md",
    "reports/quality_report_redacted.md": "reports/quality_report.md",
    "reports/cost_report_redacted.md": "reports/cost_report.md",
    "reports/demo_readiness_summary_redacted.md": "reports/demo_readiness_summary.md",
    "reports/demo_answer_safety_report_redacted.md": "evals/demo_answer_safety_report.md",
    "wiki/index_redacted.md": "wiki/index.md",
}

RETRIEVAL_METRIC_CANDIDATES = [
    "evals/expanded_routed_eval_metrics.json",
    "evals/routed_eval_metrics.json",
    "evals/expanded_hybrid_eval_metrics.json",
    "evals/hybrid_eval_metrics.json",
    "evals/retrieval_eval_metrics.json",
]
ANSWER_METRIC_CANDIDATES = [
    "evals/answer_citation_eval_v2_calibrated_metrics.json",
    "evals/answer_citation_eval_v2_metrics.json",
    "evals/answer_citation_metrics.json",
]
DEMO_METRIC_CANDIDATES = ["evals/demo_answer_safety_metrics.json"]


class Redactor:
    """Small deterministic redactor for demo-package text fields."""

    def __init__(self, *, enabled: bool, redact_document_names: bool = True) -> None:
        self.enabled = enabled
        self.redact_document_names = redact_document_names
        self._document_map: dict[str, str] = {}
        self._home_usernames = {Path.home().name}
        try:
            import getpass

            self._home_usernames.add(getpass.getuser())
        except Exception:
            pass

    def redact_text(self, value: Any, *, max_chars: int | None = None) -> str:
        text = "" if value is None else str(value)
        if not self.enabled:
            return self._truncate(" ".join(text.split()), max_chars)
        text = self._redact_secrets(text)
        text = self._redact_business_sensitive(text)
        text = self._redact_absolute_paths(text)
        text = self._redact_document_names(text)
        for username in sorted(self._home_usernames, key=len, reverse=True):
            if username:
                text = re.sub(rf"(?<![A-Za-z0-9_]){re.escape(username)}(?![A-Za-z0-9_])", "<USER>", text)
        text = " ".join(text.split())
        return self._truncate(text, max_chars)

    def redact_json(self, value: Any, *, max_text_chars: int | None = None) -> Any:
        if isinstance(value, dict):
            return {str(key): self.redact_json(item, max_text_chars=max_text_chars) for key, item in value.items()}
        if isinstance(value, list):
            return [self.redact_json(item, max_text_chars=max_text_chars) for item in value]
        if isinstance(value, str):
            return self.redact_text(value, max_chars=max_text_chars)
        return value

    def document_label(self, original: str) -> str:
        key = Path(str(original)).name or str(original)
        if key not in self._document_map:
            self._document_map[key] = f"Document_{len(self._document_map) + 1:03d}"
        return self._document_map[key]

    @property
    def document_map(self) -> dict[str, str]:
        return dict(self._document_map)

    def _redact_secrets(self, text: str) -> str:
        text = re.sub(r"Bearer\s+[A-Za-z0-9._~+/=-]{8,}", "Bearer <SECRET>", text, flags=re.IGNORECASE)
        text = re.sub(r"\bsk-[A-Za-z0-9_-]{8,}\b", "<SECRET>", text)
        text = re.sub(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "<EMAIL>", text)
        text = re.sub(r"(?<!\d)1[3-9]\d{9}(?!\d)", "<PHONE>", text)
        text = re.sub(r"(?<!\d)\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)", "<ID_CARD>", text)
        return text

    def _redact_business_sensitive(self, text: str) -> str:
        business_terms = ("合同", "报价", "付款", "发票", "采购", "订单", "薪资", "客户")
        lines = []
        for line in text.splitlines() or [text]:
            if any(term in line for term in business_terms):
                lines.append("<BUSINESS_SENSITIVE>")
            else:
                lines.append(line)
        return "\n".join(lines)

    def _redact_absolute_paths(self, text: str) -> str:
        pattern = re.compile(r"(?<![A-Za-z0-9_])/(?:Users|Volumes|private|tmp|var|opt|home)/[^\s,，。；;)\]}>\"']+")

        def replace(match: re.Match[str]) -> str:
            value = match.group(0)
            basename = Path(value).name
            if basename and self.redact_document_names and self._looks_like_document(basename):
                return f"<LOCAL_PATH>/{self.document_label(basename)}"
            return "<LOCAL_PATH>"

        return pattern.sub(replace, text)

    def _redact_document_names(self, text: str) -> str:
        if not self.redact_document_names:
            return text
        pattern = re.compile(r"(?<![A-Za-z0-9_])([\w\u4e00-\u9fff ._+()（）-]{1,120}\.(?:md|pdf|docx|xlsx|pptx|txt))(?![A-Za-z0-9_])", re.IGNORECASE)

        def replace(match: re.Match[str]) -> str:
            name = match.group(1).strip()
            if not self._looks_like_document(name):
                return name
            return self.document_label(name)

        return pattern.sub(replace, text)

    @staticmethod
    def _looks_like_document(value: str) -> bool:
        return bool(re.search(r"\.(?:md|pdf|docx|xlsx|pptx|txt)$", value, flags=re.IGNORECASE))

    @staticmethod
    def _truncate(text: str, max_chars: int | None) -> str:
        if max_chars is None or len(text) <= max_chars:
            return text
        return text[: max_chars - 3].rstrip() + "..."


def main() -> int:
    parser = argparse.ArgumentParser(description="Package a clean redacted demo workspace.")
    parser.add_argument("--source-workspace", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--mode", choices=["internal", "external"], default="internal")
    parser.add_argument("--redact", choices=["true", "false"], default="true")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    source_workspace = resolve_workspace(args.source_workspace)
    output_dir = resolve_path(args.output_dir)
    redaction_enabled = args.redact.lower() == "true"

    try:
        package = build_demo_package(
            source_workspace=source_workspace,
            output_dir=output_dir,
            mode=args.mode,
            redaction_enabled=redaction_enabled,
            dry_run=args.dry_run,
        )
        status = "success_with_warnings" if package["warnings"] else "success"
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status=status,
            input_paths=[str(source_workspace)],
            output_paths=[] if args.dry_run else [str(output_dir)],
            metrics=package["tool_metrics"] | ({"dry_run": True} if args.dry_run else {}),
            warnings=package["warnings"] + (["dry-run: no files written"] if args.dry_run else []),
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="failed",
            input_paths=[str(source_workspace)],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="DEMO_PACKAGER_FAILED",
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def build_demo_package(
    *,
    source_workspace: Path,
    output_dir: Path,
    mode: str,
    redaction_enabled: bool,
    dry_run: bool = False,
) -> dict[str, Any]:
    if not source_workspace.exists():
        raise FileNotFoundError(f"source workspace does not exist: {source_workspace}")
    safe_answer_path = workspace_join(source_workspace, "evals/demo_safe_answer_results.jsonl")
    safety_metrics_path = workspace_join(source_workspace, "evals/demo_answer_safety_metrics.json")
    answers = read_jsonl(safe_answer_path)
    safety_metrics = read_json(safety_metrics_path, default={}) or {}
    if not answers:
        raise FileNotFoundError(f"demo-safe answer results are empty or missing: {safe_answer_path}")
    if not safety_metrics:
        raise FileNotFoundError(f"demo safety metrics are empty or missing: {safety_metrics_path}")

    redactor = Redactor(enabled=redaction_enabled)
    safe_answers = sanitize_demo_answers(answers, redactor)
    demo_questions = select_demo_questions(safe_answers)
    metrics_bundle, excluded_metric_files = collect_metrics(source_workspace)
    rendered_files, excluded_files = render_package_files(
        source_workspace=source_workspace,
        output_dir=output_dir,
        mode=mode,
        redactor=redactor,
        safe_answers=safe_answers,
        demo_questions=demo_questions,
        metrics_bundle=metrics_bundle,
        safety_metrics=safety_metrics,
    )
    excluded_files.extend(excluded_metric_files)
    manifest = build_manifest(
        output_dir=output_dir,
        source_workspace=source_workspace,
        mode=mode,
        redaction_enabled=redaction_enabled,
        rendered_files=rendered_files,
        excluded_files=excluded_files,
        safe_answers=safe_answers,
        demo_questions=demo_questions,
        metrics_bundle=metrics_bundle,
        safety_metrics=safety_metrics,
        redactor=redactor,
    )
    rendered_files["manifest.json"] = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"

    if not dry_run:
        write_package(output_dir, rendered_files, safe_answers, demo_questions, metrics_bundle)

    status_counts = Counter(row.get("status") for row in safe_answers)
    warnings = demo_selection_warnings(demo_questions)
    return {
        "tool_metrics": {
            "package_file_count": len(rendered_files) + 5,
            "demo_question_count": len(demo_questions),
            "demo_safe_answer_count": len(safe_answers),
            "approved_count": status_counts.get("approved", 0),
            "refused_count": status_counts.get("refused", 0),
            "blocked_for_demo_count": status_counts.get("blocked_for_demo", 0),
            "redaction_enabled": redaction_enabled,
            "internal_demo_safe": bool(safety_metrics.get("internal_demo_safe")),
            "external_demo_safe": bool(safety_metrics.get("external_demo_safe")),
        },
        "warnings": warnings,
    }


def sanitize_demo_answers(rows: list[dict[str, Any]], redactor: Redactor) -> list[dict[str, Any]]:
    safe_rows = []
    for row in rows:
        status = str(row.get("status") or "")
        if status not in {"approved", "refused"} or not row.get("safety_gate_passed"):
            continue
        citations = []
        for citation in row.get("citations") or []:
            citations.append(
                {
                    "source_file": redactor.redact_text(citation.get("source_file"), max_chars=120),
                    "chunk_id": redactor.redact_text(citation.get("chunk_id"), max_chars=80),
                    "page_no": citation.get("page_no"),
                    "quoted_snippet_preview": redactor.redact_text(citation.get("quoted_snippet"), max_chars=140),
                    "claim_supported": bool(citation.get("claim_supported", True)),
                }
            )
        safe_rows.append(
            {
                "question_id": redactor.redact_text(row.get("question_id"), max_chars=80),
                "question": redactor.redact_text(row.get("question"), max_chars=180),
                "question_type": redactor.redact_text(row.get("question_type"), max_chars=80),
                "record_type": redactor.redact_text(row.get("record_type") or "golden", max_chars=80),
                "final_answer": redactor.redact_text(row.get("final_answer") or row.get("answer"), max_chars=280),
                "status": status,
                "citations": citations,
                "safety_gate_passed": True,
                "block_reasons": [],
                "demo_notes": redactor.redact_json(row.get("demo_notes") or [], max_text_chars=120),
            }
        )
    return safe_rows


def select_demo_questions(safe_answers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    selected_ids: set[str] = set()
    targets = [
        ("rejection", {"rejection", "rejection_candidate"}, 2),
        ("knowledge_query", {"exact_lookup", "entity_lookup", "semantic_lookup", "setup_usage", "risk_trace"}, 3),
        ("document_lookup", {"document_lookup"}, 2),
        ("cross_doc_summary", {"cross_doc_summary", "comparison"}, 2),
    ]
    for category, question_types, limit in targets:
        candidates = [
            row
            for row in safe_answers
            if str(row.get("question_id")) not in selected_ids
            and (str(row.get("question_type")) in question_types or (category == "rejection" and row.get("status") == "refused"))
        ]
        if category == "rejection":
            candidates.sort(key=lambda row: (str(row.get("record_type") or "") != "rejection", str(row.get("question_id") or "")))
        for row in candidates[:limit]:
            selected.append(build_demo_question(row, category))
            selected_ids.add(str(row.get("question_id")))
    return selected


def build_demo_question(row: dict[str, Any], category: str) -> dict[str, Any]:
    status = str(row.get("status") or "")
    return {
        "question_id": row.get("question_id"),
        "question": row.get("question"),
        "question_type": row.get("question_type"),
        "demo_reason": demo_reason(category, status),
        "expected_behavior": "refuse with insufficient-evidence message" if status == "refused" else "answer with citations",
        "safe_for_internal_demo": True,
        "safe_for_external_demo": False,
    }


def demo_reason(category: str, status: str) -> str:
    if status == "refused":
        return "Shows refusal behavior for out-of-scope or unsupported questions."
    reasons = {
        "knowledge_query": "Shows direct knowledge lookup with cited evidence.",
        "document_lookup": "Shows document-level navigation without exposing raw source files.",
        "cross_doc_summary": "Shows routed retrieval over broader multi-document style questions.",
    }
    return reasons.get(category, "Shows a safe demo question.")


def collect_metrics(source_workspace: Path) -> tuple[dict[str, Any], list[str]]:
    excluded = []
    retrieval, retrieval_source = read_first_json(source_workspace, RETRIEVAL_METRIC_CANDIDATES)
    answer, answer_source = read_first_json(source_workspace, ANSWER_METRIC_CANDIDATES)
    demo, demo_source = read_first_json(source_workspace, DEMO_METRIC_CANDIDATES)
    if not retrieval_source:
        excluded.append("metrics/retrieval_metrics.json: source metrics not found")
    if not answer_source:
        excluded.append("metrics/answer_citation_metrics.json: source metrics not found")
    if not demo_source:
        excluded.append("metrics/demo_safety_metrics.json: source metrics not found")
    return (
        {
            "retrieval_metrics.json": retrieval or {"available": False},
            "answer_citation_metrics.json": answer or {"available": False},
            "demo_safety_metrics.json": demo or {"available": False},
            "_sources": {
                "retrieval_metrics.json": retrieval_source,
                "answer_citation_metrics.json": answer_source,
                "demo_safety_metrics.json": demo_source,
            },
        },
        excluded,
    )


def read_first_json(source_workspace: Path, candidates: list[str]) -> tuple[dict[str, Any] | None, str | None]:
    for relative in candidates:
        path = workspace_join(source_workspace, relative)
        if path.exists():
            return read_json(path, default={}) or {}, relative
    return None, None


def render_package_files(
    *,
    source_workspace: Path,
    output_dir: Path,
    mode: str,
    redactor: Redactor,
    safe_answers: list[dict[str, Any]],
    demo_questions: list[dict[str, Any]],
    metrics_bundle: dict[str, Any],
    safety_metrics: dict[str, Any],
) -> tuple[dict[str, str], list[str]]:
    rendered: dict[str, str] = {}
    excluded: list[str] = []
    rendered["README.md"] = render_readme(mode, safety_metrics)
    rendered["demo_summary.md"] = render_demo_summary(mode, safe_answers, demo_questions, safety_metrics, metrics_bundle)
    rendered["demo_script.md"] = render_demo_script(demo_questions, safety_metrics)
    for target, source in REPORT_SOURCES.items():
        source_path = workspace_join(source_workspace, source)
        if source_path.exists():
            text = source_path.read_text(encoding="utf-8", errors="replace")
            rendered[target] = redactor.redact_text(text)
        else:
            rendered[target] = f"# {Path(target).name}\n\nSource report was not available in the validated workspace.\n"
            excluded.append(f"{target}: missing source {source}")
    rendered["manifest.json"] = "{}\n"
    return rendered, excluded


def build_manifest(
    *,
    output_dir: Path,
    source_workspace: Path,
    mode: str,
    redaction_enabled: bool,
    rendered_files: dict[str, str],
    excluded_files: list[str],
    safe_answers: list[dict[str, Any]],
    demo_questions: list[dict[str, Any]],
    metrics_bundle: dict[str, Any],
    safety_metrics: dict[str, Any],
    redactor: Redactor,
) -> dict[str, Any]:
    status_counts = Counter(row.get("status") for row in safe_answers)
    return {
        "schema_version": PACKAGE_SCHEMA_VERSION,
        "package_id": output_dir.name,
        "created_at": utc_now(),
        "source_workspace": redactor.redact_text(str(source_workspace)),
        "source_milestone": SOURCE_MILESTONE,
        "mode": mode,
        "redaction_enabled": redaction_enabled,
        "included_files": sorted(list(rendered_files.keys()) + ["demo_questions.jsonl", "demo_safe_answers.jsonl", "metrics/retrieval_metrics.json", "metrics/answer_citation_metrics.json", "metrics/demo_safety_metrics.json"]),
        "excluded_files": sorted(excluded_files + default_excluded_files()),
        "metrics_summary": {
            "demo_questions": len(demo_questions),
            "demo_safe_answers": len(safe_answers),
            "approved_answers": status_counts.get("approved", 0),
            "refused_answers": status_counts.get("refused", 0),
            "blocked_answers": status_counts.get("blocked_for_demo", 0),
            "retrieval_metrics_source": metrics_bundle.get("_sources", {}).get("retrieval_metrics.json"),
            "answer_metrics_source": metrics_bundle.get("_sources", {}).get("answer_citation_metrics.json"),
        },
        "safety_summary": {
            "demo_safe_candidate": bool(safety_metrics.get("demo_safe_candidate")),
            "internal_demo_safe": bool(safety_metrics.get("internal_demo_safe")),
            "external_demo_safe": bool(safety_metrics.get("external_demo_safe")),
            "citation_coverage_rate": safety_metrics.get("citation_coverage_rate"),
            "refusal_accuracy": safety_metrics.get("refusal_accuracy"),
            "unsupported_claim_count": safety_metrics.get("unsupported_claim_count"),
            "missing_citation_count": safety_metrics.get("missing_citation_count"),
            "hallucination_risk_count": safety_metrics.get("hallucination_risk_count"),
        },
        "limitations": [
            "Internal demo package only.",
            "External demo still requires manual redaction review.",
            "Raw source documents, chunks, vector indexes, logs, caches, and local configs are excluded.",
            "Agentic Retrieval is not enabled.",
        ],
        "next_steps": [
            "Manual redaction review for external sharing.",
            "Curate final external demo questions.",
            "Package a separate external demo workspace after review.",
        ],
        "redaction_map_summary": {
            "document_name_count": len(redactor.document_map),
            "document_labels": sorted(redactor.document_map.values()),
        },
    }


def write_package(
    output_dir: Path,
    rendered_files: dict[str, str],
    safe_answers: list[dict[str, Any]],
    demo_questions: list[dict[str, Any]],
    metrics_bundle: dict[str, Any],
) -> None:
    if output_dir.exists():
        shutil.rmtree(output_dir)
    output_dir.mkdir(parents=True)
    for relative, text in rendered_files.items():
        path = output_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    write_jsonl(output_dir / "demo_questions.jsonl", demo_questions)
    write_jsonl(output_dir / "demo_safe_answers.jsonl", safe_answers)
    metrics_dir = output_dir / "metrics"
    write_json(metrics_dir / "retrieval_metrics.json", strip_internal_metric_sources(metrics_bundle["retrieval_metrics.json"]))
    write_json(metrics_dir / "answer_citation_metrics.json", strip_internal_metric_sources(metrics_bundle["answer_citation_metrics.json"]))
    write_json(metrics_dir / "demo_safety_metrics.json", strip_internal_metric_sources(metrics_bundle["demo_safety_metrics.json"]))


def strip_internal_metric_sources(metrics: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(metrics, dict):
        return {"available": False}
    sanitized = dict(metrics)
    for key in ("source_workspace", "workspace", "source_path", "target_workspace"):
        sanitized.pop(key, None)
    return sanitized


def render_readme(mode: str, safety_metrics: dict[str, Any]) -> str:
    return "\n".join(
        [
            "# AI KB Factory v0.5b Demo Package",
            "",
            f"- Mode: {mode}",
            "- Redaction: enabled",
            f"- Internal demo safe: {str(bool(safety_metrics.get('internal_demo_safe'))).lower()}",
            f"- External demo safe: {str(bool(safety_metrics.get('external_demo_safe'))).lower()}",
            "",
            "This package contains only redacted demo-facing reports, selected demo questions, demo-safe answers, and summary metrics.",
            "",
            "Excluded by design: raw source documents, chunk text exports, local configs, logs, caches, vector indexes, and provider secrets.",
            "",
        ]
    )


def render_demo_summary(
    mode: str,
    safe_answers: list[dict[str, Any]],
    demo_questions: list[dict[str, Any]],
    safety_metrics: dict[str, Any],
    metrics_bundle: dict[str, Any],
) -> str:
    status_counts = Counter(row.get("status") for row in safe_answers)
    retrieval = metrics_bundle.get("retrieval_metrics.json", {})
    return "\n".join(
        [
            "# Demo Summary",
            "",
            "## Scope",
            "",
            "- Clean package for internal demonstration.",
            "- External sharing still requires manual redaction review.",
            "- Agentic Retrieval is not enabled.",
            "",
            "## Package Metrics",
            "",
            f"- Demo mode: {mode}",
            f"- Demo questions: {len(demo_questions)}",
            f"- Demo-safe answers: {len(safe_answers)}",
            f"- Approved/refused/blocked: {status_counts.get('approved', 0)}/{status_counts.get('refused', 0)}/{status_counts.get('blocked_for_demo', 0)}",
            f"- demo_safe_candidate: {str(bool(safety_metrics.get('demo_safe_candidate'))).lower()}",
            f"- Citation coverage: {safety_metrics.get('citation_coverage_rate')}",
            f"- Refusal accuracy: {safety_metrics.get('refusal_accuracy')}",
            "",
            "## Retrieval Snapshot",
            "",
            f"- Retriever metrics available: {str(bool(retrieval and retrieval.get('available', True))).lower()}",
            f"- Recall@5: {metric_value(retrieval, 'recall_at_5')}",
            f"- MRR: {metric_value(retrieval, 'mrr')}",
            "",
        ]
    )


def render_demo_script(demo_questions: list[dict[str, Any]], safety_metrics: dict[str, Any]) -> str:
    question_lines = [f"- {item['question_id']}: {item['question']}" for item in demo_questions]
    if not question_lines:
        question_lines = ["- No demo question was selected."]
    return "\n".join(
        [
            "# Demo Script",
            "",
            "## 1. Demo Goal",
            "",
            "Show a controlled knowledge-base build and answer workflow using a redacted, demo-safe package.",
            "",
            "## 2. One-Line Positioning",
            "",
            "AI KB Factory turns a small validated document set into governed metadata, routed retrieval, cited answers, and safety-gated demo outputs.",
            "",
            "## 3. Version Boundaries",
            "",
            "- Technical MVP, not a production system.",
            "- Internal demo package only.",
            "- External demo requires manual redaction review.",
            "- Agentic Retrieval is not enabled.",
            "",
            "## 4. Flow",
            "",
            "1. Inventory: show sanitized build and quality summaries.",
            "2. Governance: explain classification, summaries, tags, entities, and review queue.",
            "3. Wiki Seed: show redacted navigation index.",
            "4. Routed Retrieval: explain deterministic routing over FTS, vector, and hybrid retrieval.",
            "5. Answer + Citation: show concise answers with citation previews.",
            "6. Safety Gate: show approved, refused, and blocked-for-demo controls.",
            "",
            "## 5. Recommended Questions",
            "",
            *question_lines,
            "",
            "## 6. Do Not Show",
            "",
            "- Raw source files.",
            "- Raw chunks, logs, caches, vector indexes, or local configs.",
            "- Provider secrets or local paths.",
            "- Any unreviewed external-facing screenshots.",
            "",
            "## 7. Talk Track",
            "",
            "- Start with the pipeline outputs, then move to retrieval and cited answers.",
            "- Show one refusal question to make the boundary visible.",
            "- Emphasize that the answer gate is conservative by design.",
            "",
            "## 8. Risk Statement",
            "",
            f"- demo_safe_candidate: {str(bool(safety_metrics.get('demo_safe_candidate'))).lower()}",
            "- This package is suitable for internal demo only.",
            "- External demo requires manual redaction and final script review.",
            "- Production readiness has not been validated.",
            "",
        ]
    )


def metric_value(metrics: dict[str, Any], key: str) -> Any:
    if not isinstance(metrics, dict):
        return "n/a"
    return metrics.get(key, metrics.get("overall", {}).get(key, "n/a"))


def default_excluded_files() -> list[str]:
    return [
        "raw source documents",
        "chunks/chunks.jsonl",
        "indexes/",
        "logs/",
        "cache/",
        "configs/llm_config.json",
        "configs/embedding_config.json",
        ".env",
        "failed or raw workspace outputs",
    ]


def demo_selection_warnings(demo_questions: list[dict[str, Any]]) -> list[str]:
    counts = Counter(str(item.get("question_type") or "") for item in demo_questions)
    refused = sum(1 for item in demo_questions if item.get("expected_behavior") == "refuse with insufficient-evidence message")
    warnings = []
    if len(demo_questions) < 9:
        warnings.append("fewer than 9 demo questions selected")
    if sum(counts.get(item, 0) for item in ("exact_lookup", "entity_lookup", "semantic_lookup", "setup_usage", "risk_trace")) < 3:
        warnings.append("knowledge query demo coverage below target")
    if counts.get("document_lookup", 0) < 2:
        warnings.append("document lookup demo coverage below target")
    if counts.get("cross_doc_summary", 0) + counts.get("comparison", 0) < 2:
        warnings.append("cross-document demo coverage below target")
    if refused < 2:
        warnings.append("rejection demo coverage below target")
    return warnings


if __name__ == "__main__":
    raise SystemExit(main())
