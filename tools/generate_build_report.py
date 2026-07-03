#!/usr/bin/env python3
"""Generate build, cost, and quality reports for the v0.5a loop."""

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

from kb_harness.inventory_utils import files_by_type, load_inventory
from kb_harness.io_utils import read_json, read_jsonl, write_json, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.text_utils import redact_sensitive_text
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "generate_build_report.py"
STAGE_ID = "stage_10_report"


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate v0.5a build, cost, and quality reports.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    output_paths = [
        str(workspace_join(workspace, "reports/build_report.md")),
        str(workspace_join(workspace, "reports/cost_report.md")),
        str(workspace_join(workspace, "reports/quality_report.md")),
        str(workspace_join(workspace, "reports/real_api_validation_report.md")),
        str(workspace_join(workspace, "review/taxonomy_accuracy.json")),
        str(workspace_join(workspace, "evals/golden_questions.jsonl")),
    ]
    try:
        if not workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {workspace}")
        bundle = collect(workspace)
        reports = render_reports(bundle)
        warnings = bundle["warnings"]

        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=bundle["input_paths"],
                output_paths=[],
                metrics=bundle["metrics"] | {"dry_run": True},
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        for relative_path, content in reports.items():
            path = workspace_join(workspace, relative_path)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        write_json(workspace_join(workspace, "review/taxonomy_accuracy.json"), render_taxonomy_accuracy(bundle))
        write_jsonl(workspace_join(workspace, "evals/golden_questions.jsonl"), render_golden_questions(bundle))
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=bundle["input_paths"],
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
            input_paths=[str(workspace)],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="GENERATE_BUILD_REPORT_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def collect(workspace: Path) -> dict[str, Any]:
    inventory = load_inventory(workspace)
    cost = read_json(workspace_join(workspace, "cost_estimate.json"), default={}) or {}
    metadata = read_jsonl(workspace_join(workspace, "metadata/file_metadata.jsonl"))
    review_items = read_jsonl(workspace_join(workspace, "review/review_items.jsonl"))
    vision_review_items = read_jsonl(workspace_join(workspace, "review/vision_review_items.jsonl"))
    duplicates = read_jsonl(workspace_join(workspace, "review/duplicate_report.jsonl"))
    prescan_hits = read_jsonl(workspace_join(workspace, "review/sensitive_prescan_hits.jsonl"))
    text_hits = read_jsonl(workspace_join(workspace, "review/sensitive_text_hits.jsonl"))
    baseline = read_jsonl(workspace_join(workspace, "retrieval/baseline_smoke_results.jsonl"))
    baseline_metrics = read_json(workspace_join(workspace, "evals/baseline_metrics.json"), default={}) or {}
    chunks = read_jsonl(workspace_join(workspace, "chunks/chunks.jsonl"))
    vector_manifest = read_json(workspace_join(workspace, "indexes/vector_manifest.json"), default={}) or {}
    llm_calls = read_jsonl(workspace_join(workspace, "logs/llm_calls.jsonl"))
    tool_runs = read_jsonl(workspace_join(workspace, "logs/tool_runs.jsonl"))
    facts = read_jsonl(workspace_join(workspace, "metadata/extracted_facts.jsonl"))
    workspace_meta = read_json(workspace_join(workspace, "workspace_meta.json"), default={}) or {}
    structures = [read_json(path, default={}) for path in sorted(workspace_join(workspace, "parsed/structures").glob("*.json"))]
    files = inventory.get("files", [])
    parsed_count = sum(1 for item in structures if item.get("parse_status") == "parsed")
    requires_vision_count = sum(1 for item in structures if item.get("requires_vision"))
    category_counter = Counter(item.get("category", "unknown") for item in metadata)
    pending_review = [item for item in review_items if item.get("status") in {None, "pending"}]
    blocked_review = [item for item in review_items if item.get("status") == "blocked"]
    sensitive_hits = prescan_hits + text_hits
    raw_sensitive_hits = raw_sensitive_hit_count(sensitive_hits)
    deduped_sensitive_hits = len(sensitive_hits)
    dedupe_reduction_rate = round((raw_sensitive_hits - deduped_sensitive_hits) / raw_sensitive_hits, 4) if raw_sensitive_hits else 0.0
    sensitive_buckets = bucket_sensitive_hits(sensitive_hits)
    blocked_sensitive = sensitive_buckets["true_secret_like_hits"]
    warnings = []
    if blocked_sensitive:
        warnings.append(f"{len(blocked_sensitive)} blocked sensitive hits exist")
    if not baseline_metrics.get("passed"):
        warnings.append("baseline smoke test did not pass or has not run")
    return {
        "workspace": workspace,
        "inventory": inventory,
        "files": files,
        "cost": cost,
        "metadata": metadata,
        "review_items": review_items,
        "vision_review_items": vision_review_items,
        "duplicates": duplicates,
        "sensitive_hits": sensitive_hits,
        "raw_sensitive_hits": raw_sensitive_hits,
        "deduped_sensitive_hits": deduped_sensitive_hits,
        "dedupe_reduction_rate": dedupe_reduction_rate,
        "true_secret_like_hits": sensitive_buckets["true_secret_like_hits"],
        "business_sensitive_hits": sensitive_buckets["business_sensitive_hits"],
        "low_risk_keyword_hits": sensitive_buckets["low_risk_keyword_hits"],
        "baseline": baseline,
        "baseline_metrics": baseline_metrics,
        "chunks": chunks,
        "vector_manifest": vector_manifest,
        "llm_calls": llm_calls,
        "tool_runs": tool_runs,
        "facts": facts,
        "workspace_meta": workspace_meta,
        "structures": structures,
        "requires_vision_count": requires_vision_count,
        "category_counter": category_counter,
        "pending_review": pending_review,
        "blocked_review": blocked_review,
        "blocked_sensitive": blocked_sensitive,
        "warnings": warnings,
        "input_paths": [
            str(workspace_join(workspace, "file_inventory.json")),
            str(workspace_join(workspace, "cost_estimate.json")),
            str(workspace_join(workspace, "metadata/file_metadata.jsonl")),
            str(workspace_join(workspace, "review/review_items.jsonl")),
            str(workspace_join(workspace, "review/duplicate_report.jsonl")),
            str(workspace_join(workspace, "retrieval/baseline_smoke_results.jsonl")),
            str(workspace_join(workspace, "wiki/index.md")),
        ],
        "metrics": {
            "files_total": len(files),
            "files_by_type_count": len(files_by_type(files)),
            "parsed_files": parsed_count,
            "metadata_records": len(metadata),
            "duplicate_records": len(duplicates),
            "sensitive_hits": len(sensitive_hits),
            "raw_sensitive_hits": raw_sensitive_hits,
            "deduped_sensitive_hits": deduped_sensitive_hits,
            "dedupe_reduction_rate": dedupe_reduction_rate,
            "true_secret_like_hits": len(sensitive_buckets["true_secret_like_hits"]),
            "business_sensitive_hits": len(sensitive_buckets["business_sensitive_hits"]),
            "low_risk_keyword_hits": len(sensitive_buckets["low_risk_keyword_hits"]),
            "pending_review_items": len(pending_review),
            "blocked_review_items": len(blocked_review),
            "vision_review_items": len(vision_review_items),
            "requires_vision_files": requires_vision_count,
            "chunks": len(chunks),
            "baseline_queries": len(baseline),
            "llm_calls": len(llm_calls),
        },
    }


def render_reports(bundle: dict[str, Any]) -> dict[str, str]:
    build_report = render_build_report(bundle)
    cost_report = render_cost_report(bundle)
    quality_report = render_quality_report(bundle)
    real_api_validation_report = render_real_api_validation_report(bundle)
    return {
        "reports/build_report.md": build_report,
        "reports/cost_report.md": cost_report,
        "reports/quality_report.md": quality_report,
        "reports/real_api_validation_report.md": real_api_validation_report,
    }


def render_taxonomy_accuracy(bundle: dict[str, Any]) -> dict[str, Any]:
    total = len(bundle["metadata"])
    low_confidence = sum(1 for item in bundle["metadata"] if float(item.get("confidence", 0) or 0) < 0.7)
    return {
        "generated_at": utc_now(),
        "mode": "self_reported_mvp",
        "formal_evaluation": False,
        "metadata_records": total,
        "low_confidence_records": low_confidence,
        "category_counts": dict(bundle["category_counter"]),
    }


def render_golden_questions(bundle: dict[str, Any]) -> list[dict[str, Any]]:
    questions = []
    for item in bundle["metadata"][:5]:
        questions.append(
            {
                "question_id": f"golden_{item.get('file_id')}",
                "question": f"{item.get('category_level1', item.get('category', '资料'))} 中有哪些关键内容？",
                "expected_source_file": item.get("source_file"),
                "status": "draft",
            }
        )
    return questions


def render_build_report(bundle: dict[str, Any]) -> str:
    metrics = bundle["metrics"]
    baseline = bundle["baseline_metrics"]
    llm_calls = bundle["llm_calls"]
    llm_status_counter = Counter(item.get("status", "unknown") for item in llm_calls)
    governance_modes = Counter(item.get("governance_mode", "unknown") for item in bundle["metadata"])
    lines = [
        "# Build Report",
        "",
        f"- Generated at: {utc_now()}",
        f"- Workspace: `{bundle['workspace']}`",
        "",
        "## 项目概况",
        "",
        f"- 文件总数: {metrics['files_total']}",
        f"- 已解析文件: {metrics['parsed_files']}",
        f"- Metadata records: {metrics['metadata_records']}",
        "",
        "## 文件统计",
        "",
        "| Extension | Count |",
        "| --- | ---: |",
    ]
    for extension, count in files_by_type(bundle["files"]).items():
        lines.append(f"| {extension} | {count} |")
    lines.extend(["", "## 分类治理结果", ""])
    lines.append(f"- Governance modes: {dict(governance_modes)}")
    if bundle["category_counter"]:
        for category, count in bundle["category_counter"].most_common():
            lines.append(f"- {category}: {count}")
    else:
        lines.append("- 暂无分类治理结果。")
    lines.extend(
        [
            "",
            "## 重复和版本问题",
            "",
            f"- duplicate / possible_version / low_quality records: {len(bundle['duplicates'])}",
            "",
            "## 敏感风险",
            "",
            f"- Raw sensitive hits: {bundle['raw_sensitive_hits']}",
            f"- Deduped sensitive hits: {bundle['deduped_sensitive_hits']}",
            f"- Dedupe reduction rate: {bundle['dedupe_reduction_rate']}",
            f"- Sensitive hits: {len(bundle['sensitive_hits'])}",
            f"- True secret-like hits: {len(bundle['true_secret_like_hits'])}",
            f"- Business sensitive hits: {len(bundle['business_sensitive_hits'])}",
            f"- Low-risk keyword hits: {len(bundle['low_risk_keyword_hits'])}",
            f"- Blocked sensitive hits: {len(bundle['blocked_sensitive'])}",
            f"- Requires vision review: {bundle['requires_vision_count']}",
            "",
            "## Pending Review",
            "",
            f"- Pending review items: {len(bundle['pending_review'])}",
            f"- Blocked review items: {len(bundle['blocked_review'])}",
            f"- Vision review items: {len(bundle['vision_review_items'])}",
            "",
            "## Chunk 和索引情况",
            "",
            f"- Chunks: {len(bundle['chunks'])}",
            f"- Vector chunks indexed: {bundle['vector_manifest'].get('chunks_indexed', bundle['vector_manifest'].get('vector_count', 0))}",
            f"- Embedding mode: {bundle['vector_manifest'].get('embedding_mode', 'unknown')}",
            f"- Embedding provider: {bundle['vector_manifest'].get('provider', 'unknown')}",
            f"- Embedding model: {bundle['vector_manifest'].get('model', 'unknown')}",
            "",
            "## Shadow Baseline Smoke Test",
            "",
            f"- Formal evaluation: false",
            f"- Passed: {baseline.get('passed', False)}",
            f"- Queries: {baseline.get('queries', 0)}",
            f"- Avg top score: {baseline.get('avg_top_score', 0)}",
            "",
            "## API/成本估算",
            "",
            f"- Estimated tokens: {bundle['cost'].get('summary', {}).get('estimated_tokens', 0)}",
            f"- Estimated calls: {bundle['cost'].get('summary', {}).get('estimated_llm_calls', 0)}",
            f"- LLM/embedding calls logged: {len(llm_calls)}",
            f"- LLM call status: {dict(llm_status_counter)}",
            "",
            "## 下一步建议",
            "",
        ]
    )
    if bundle["blocked_sensitive"]:
        lines.append("- 先处理 blocked 敏感命中，再进入真实 LLM Gateway 治理。")
    if not bundle["metadata"]:
        lines.append("- 运行 `govern_documents.py --mode mock` 或后续 Gateway 模式生成 metadata。")
    lines.append("- v0.5a baseline 仅为 smoke test，正式 Recall/Precision 评测放到后续版本。")
    lines.append("")
    return "\n".join(lines)


def render_cost_report(bundle: dict[str, Any]) -> str:
    cost = bundle["cost"]
    lines = ["# Cost Report", "", f"- Generated at: {utc_now()}", ""]
    if not cost:
        lines.append("No `cost_estimate.json` found.")
        return "\n".join(lines) + "\n"
    summary = cost.get("summary", {})
    lines.extend(
        [
            "## Summary",
            "",
            f"- Files supported: {summary.get('files_supported', 0)}",
            f"- Total size bytes: {summary.get('total_size_bytes', 0)}",
            f"- Estimated pages: {summary.get('estimated_pages', 0)}",
            f"- Estimated tokens: {summary.get('estimated_tokens', 0)}",
            f"- Estimated LLM calls: {summary.get('estimated_llm_calls', 0)}",
            "",
            "## Cost Tiers USD",
            "",
            "| Tier | Total |",
            "| --- | ---: |",
        ]
    )
    for tier, values in cost.get("cost_tiers_usd", {}).items():
        lines.append(f"| {tier} | {values.get('total', 0)} |")
    lines.extend(["", "## Warnings", ""])
    warnings = cost.get("warnings", [])
    lines.extend([f"- {warning}" for warning in warnings] if warnings else ["- None"])
    lines.append("")
    return "\n".join(lines)


def render_quality_report(bundle: dict[str, Any]) -> str:
    lines = [
        "# Quality Report",
        "",
        f"- Generated at: {utc_now()}",
        "",
        "## 解析质量",
        "",
        f"- Parsed structures: {len(bundle['structures'])}",
        f"- Parsed files: {bundle['metrics']['parsed_files']}",
        "",
        "## 重复和低质量",
        "",
        f"- Duplicate/version/low-quality records: {len(bundle['duplicates'])}",
        "",
        "## 敏感风险",
        "",
        f"- Raw sensitive hits: {bundle['raw_sensitive_hits']}",
        f"- Deduped sensitive hits: {bundle['deduped_sensitive_hits']}",
        f"- Dedupe reduction rate: {bundle['dedupe_reduction_rate']}",
        f"- Sensitive hits: {len(bundle['sensitive_hits'])}",
        f"- True secret-like hits: {len(bundle['true_secret_like_hits'])}",
        f"- Business sensitive hits: {len(bundle['business_sensitive_hits'])}",
        f"- Low-risk keyword hits: {len(bundle['low_risk_keyword_hits'])}",
        f"- Blocked sensitive hits: {len(bundle['blocked_sensitive'])}",
        f"- Requires vision review: {bundle['requires_vision_count']}",
        "",
        "## Review 状态",
        "",
        f"- Pending: {len(bundle['pending_review'])}",
        f"- Blocked: {len(bundle['blocked_review'])}",
        f"- Vision review: {len(bundle['vision_review_items'])}",
        "",
        "## Baseline",
        "",
        f"- Smoke passed: {bundle['baseline_metrics'].get('passed', False)}",
        f"- Queries: {bundle['baseline_metrics'].get('queries', 0)}",
        "",
    ]
    return "\n".join(lines)


def render_real_api_validation_report(bundle: dict[str, Any]) -> str:
    metrics = bundle["metrics"]
    metadata = bundle["metadata"]
    llm_calls = bundle["llm_calls"]
    files = bundle["files"]
    tool_runs = bundle["tool_runs"]
    structures = bundle["structures"]
    facts = bundle["facts"]
    fact_type_counter = Counter(item.get("fact_type", "unknown") for item in facts)
    governed = [item for item in metadata if item.get("governance_status") == "governed"]
    skipped_sensitive = [item for item in metadata if item.get("governance_status") == "skipped_sensitive"]
    llm_failed = [item for item in metadata if item.get("governance_status") == "llm_failed"]
    parse_success_rate = round(metrics["parsed_files"] / len(files), 4) if files else 0
    governance_modes = Counter(item.get("governance_mode", "unknown") for item in metadata)
    token_estimate = sum(int(item.get("input_token_estimate", 0) or 0) + int(item.get("output_token_estimate", 0) or 0) for item in llm_calls)
    cost_estimate = round(sum(float(item.get("cost_estimate", 0) or 0) for item in llm_calls), 6)
    verification_summary = stage_verification_summary(tool_runs)
    failure_reasons = main_failure_reasons(bundle)
    hermes_ready = can_handoff_to_hermes(bundle, verification_summary)
    started_at = tool_runs[0].get("started_at") if tool_runs else ""
    ended_at = tool_runs[-1].get("ended_at") if tool_runs else utc_now()
    run_id = tool_runs[-1].get("run_id") if tool_runs else bundle["workspace_meta"].get("workspace_id", "unknown")
    source_path = bundle["inventory"].get("source_path") or bundle["workspace_meta"].get("source_path", "")

    lines = [
        "# Real API Validation Report",
        "",
        f"- run_id: `{run_id}`",
        f"- source_path: `{source_path}`",
        f"- workspace: `{bundle['workspace']}`",
        f"- started_at: {started_at}",
        f"- ended_at: {ended_at}",
        "",
        "## 文件与解析",
        "",
        f"- 文件数量: {len(files)}",
        f"- 文件类型分布: `{json.dumps(files_by_type(files), ensure_ascii=False)}`",
        f"- 解析成功率: {parse_success_rate}",
        f"- requires_vision 数量: {bundle['requires_vision_count']}",
        "",
        "## LLM 治理",
        "",
        f"- LLM 治理成功数: {len(governed)}",
        f"- skipped_sensitive 数量: {len(skipped_sensitive)}",
        f"- blocked sensitive 数量: {len(bundle['blocked_sensitive'])}",
        f"- llm_failed 数量: {len(llm_failed)}",
        f"- pending review 数量: {len(bundle['pending_review'])}",
        f"- 分类分布: `{json.dumps(dict(bundle['category_counter']), ensure_ascii=False)}`",
        f"- Governance modes: `{json.dumps(dict(governance_modes), ensure_ascii=False)}`",
        f"- true_secret_like_hits: {len(bundle['true_secret_like_hits'])}",
        f"- business_sensitive_hits: {len(bundle['business_sensitive_hits'])}",
        f"- low_risk_keyword_hits: {len(bundle['low_risk_keyword_hits'])}",
        f"- raw_sensitive_hits: {bundle['raw_sensitive_hits']}",
        f"- deduped_sensitive_hits: {bundle['deduped_sensitive_hits']}",
        f"- dedupe_reduction_rate: {bundle['dedupe_reduction_rate']}",
        f"- extracted_facts 类型分布: `{json.dumps(dict(fact_type_counter), ensure_ascii=False)}`",
        "",
        "## 脱敏样例",
        "",
        "### 摘要样例",
        *sample_lines([item.get("summary", "") for item in governed], max_items=3),
        "",
        "### 标签样例",
        *sample_lines([", ".join(str(tag) for tag in item.get("tags", [])[:5]) for item in governed], max_items=3),
        "",
        "### 实体抽取样例",
        *sample_lines([", ".join(str(entity) for entity in item.get("entities", [])[:5]) for item in governed], max_items=3),
        "",
        "### Extracted facts 样例",
        *sample_lines([item.get("fact") or item.get("statement", "") for item in facts], max_items=3),
        "",
        "## API 与成本",
        "",
        f"- LLM 调用次数: {len(llm_calls)}",
        f"- token 估算: {token_estimate}",
        f"- cost 估算: {cost_estimate}",
        f"- embedding 模式: {bundle['vector_manifest'].get('embedding_mode', 'unknown')}",
        f"- embedding fallback_used: {bundle['vector_manifest'].get('fallback_used', False)}",
        "",
        "## Stage Verification 汇总",
        "",
        *stage_lines(verification_summary),
        "",
        "## Hermes 接管判断",
        "",
        f"- 当前是否可以让 Hermes Agent 接管: {'是，适合接管编排/复核' if hermes_ready else '否，需先处理阻断项或真实 API 配置'}",
        "",
        "## 主要失败原因",
        "",
        *(failure_reasons or ["- None"]),
        "",
        "## 下一步建议",
        "",
        "- 用 10-20 个非敏感真实文件先跑一次 real API smoke。",
        "- 若 blocked sensitive、requires_vision 或 llm_failed 非零，先清理 review queue。",
        "- embedding fallback_used=true 时，说明向量侧仍未验证真实 embedding。",
        "- Hermes 适合作为编排和复核层接管，不应替代 deterministic CLI 批处理边界。",
        "",
    ]
    return "\n".join(lines)


def sample_lines(values: list[Any], *, max_items: int) -> list[str]:
    samples = [redact_sensitive_text(str(value), max_chars=180) for value in values if str(value).strip()]
    return [f"- {sample}" for sample in samples[:max_items]] or ["- None"]


def bucket_sensitive_hits(hits: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    buckets = {
        "true_secret_like_hits": [],
        "business_sensitive_hits": [],
        "low_risk_keyword_hits": [],
    }
    for hit in hits:
        group = str(hit.get("rule_group", ""))
        severity = str(hit.get("severity", ""))
        action = str(hit.get("action", ""))
        if group == "true_secret" or severity == "blocked" or action == "block":
            buckets["true_secret_like_hits"].append(hit)
        elif group == "low_risk_keyword" or severity == "low" or action == "record":
            buckets["low_risk_keyword_hits"].append(hit)
        else:
            buckets["business_sensitive_hits"].append(hit)
    return buckets


def raw_sensitive_hit_count(hits: list[dict[str, Any]]) -> int:
    total = 0
    for hit in hits:
        try:
            total += int(hit.get("duplicate_count", 1) or 1)
        except (TypeError, ValueError):
            total += 1
    return total


def stage_verification_summary(tool_runs: list[dict[str, Any]]) -> dict[str, str]:
    summary: dict[str, str] = {}
    for run in tool_runs:
        if run.get("tool_name") != "verify_stage_outputs.py":
            continue
        stage_id = str(run.get("stage_id"))
        verification = run.get("verification") or run.get("extra", {}).get("verification", {})
        status = verification.get("verification_status") or run.get("status")
        summary[stage_id] = str(status)
    return summary


def stage_lines(summary: dict[str, str]) -> list[str]:
    if not summary:
        return ["- 尚未记录 stage verification。"]
    return [f"- {stage_id}: {status}" for stage_id, status in sorted(summary.items())]


def main_failure_reasons(bundle: dict[str, Any]) -> list[str]:
    reasons = []
    for item in bundle["metadata"]:
        status = item.get("governance_status")
        if status in {"llm_failed", "parse_missing", "skipped_requires_vision", "skipped_sensitive"}:
            reasons.append(f"- {item.get('file_id')}: {status} {redact_sensitive_text(str(item.get('skip_reason', '')), max_chars=120)}")
    return reasons[:10]


def can_handoff_to_hermes(bundle: dict[str, Any], verification_summary: dict[str, str]) -> bool:
    if bundle["blocked_sensitive"] or bundle["requires_vision_count"]:
        return False
    if any(item.get("governance_status") == "llm_failed" for item in bundle["metadata"]):
        return False
    if verification_summary and any(status not in {"passed", "passed_with_warnings"} for status in verification_summary.values()):
        return False
    return bool(bundle["metadata"])


if __name__ == "__main__":
    raise SystemExit(main())
