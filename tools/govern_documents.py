#!/usr/bin/env python3
"""Govern parsed documents through local mock logic or the LLM Gateway."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.config_loader import load_config
from kb_harness.inventory_utils import inventory_by_file_id, inventory_files
from kb_harness.io_utils import read_json, read_jsonl, write_jsonl
from kb_harness.llm_gateway import LLMGateway, LLMGatewayError
from kb_harness.log_utils import log_error_record, safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.text_utils import simple_summary, top_terms
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "govern_documents.py"
STAGE_ID = "stage_4_govern"
PROMPT_VERSION = "v0.5a-governance"
REQUIRED_LLM_FIELDS = ["category_level1", "category_level2", "summary", "tags", "entities", "confidence", "evidence"]
HIGH_VALUE_CATEGORIES = {"质量资料", "会议纪要", "研发项目资料", "工艺资料", "质量问题", "工艺资料"}
GOVERNANCE_LLM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": REQUIRED_LLM_FIELDS,
    "properties": {
        "category_level1": {"type": "string"},
        "category_level2": {"type": "string"},
        "summary": {"type": "string"},
        "tags": {"type": "array", "items": {"type": "string"}},
        "entities": {"type": "array", "items": {"type": "string"}},
        "confidence": {"type": "number"},
        "evidence": {"type": "array", "items": {"type": "object"}},
        "facts": {"type": "array"},
        "relations": {"type": "array"},
        "industry_glossary": {"type": "array"},
        "high_value_extractions": {"type": "array"},
    },
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate governance metadata from parsed pages.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--mode", choices=["mock", "real"], default="mock")
    parser.add_argument("--provider", help="Provider override, e.g. fake or openai_compatible.")
    parser.add_argument("--model", help="Model override.")
    parser.add_argument("--task", choices=["classify", "summarize", "extract", "extract-facts", "all"], default="all")
    parser.add_argument("--max-llm-calls", type=int)
    parser.add_argument("--max-token-budget", type=int)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    output_paths = [
        str(workspace_join(workspace, "metadata/file_metadata.jsonl")),
        str(workspace_join(workspace, "metadata/extracted_facts.jsonl")),
        str(workspace_join(workspace, "metadata/relations.jsonl")),
        str(workspace_join(workspace, "metadata/industry_glossary.jsonl")),
        str(workspace_join(workspace, "review/review_items.jsonl")),
        str(workspace_join(workspace, "review/correction_rules.jsonl")),
    ]
    try:
        if not workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {workspace}")
        threshold = load_threshold(workspace)
        taxonomy = load_taxonomy(workspace)
        gateway = None
        if args.mode == "real":
            gateway = LLMGateway.from_workspace(
                workspace,
                mode="real",
                provider=args.provider,
                model=args.model,
                max_calls=args.max_llm_calls,
                max_tokens=args.max_token_budget,
            )
        bundle = govern_workspace(workspace, mode=args.mode, gateway=gateway, task=args.task, threshold=threshold, taxonomy=taxonomy)
        warnings = list(bundle["warnings"])

        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=input_paths(workspace),
                output_paths=[],
                metrics=bundle["metrics"] | {"dry_run": True},
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_outputs(workspace, bundle)
        for error in bundle["errors"]:
            log_error_record(workspace, {"tool_name": TOOL_NAME, "stage_id": STAGE_ID, **error})
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=input_paths(workspace),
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
            input_paths=input_paths(workspace),
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="GOVERN_DOCUMENTS_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def govern_workspace(
    workspace: Path,
    *,
    mode: str,
    gateway: LLMGateway | None,
    task: str,
    threshold: float,
    taxonomy: dict[str, Any],
) -> dict[str, Any]:
    inventory = inventory_by_file_id(workspace)
    supported_files = inventory_files(workspace, supported_only=True)
    pages_by_file = load_pages_by_file(workspace)
    blocked_file_ids = load_blocked_file_ids(workspace)
    metadata: list[dict[str, Any]] = []
    facts: list[dict[str, Any]] = []
    relations: list[dict[str, Any]] = []
    glossary_terms: dict[str, dict[str, Any]] = {}
    review_items: list[dict[str, Any]] = []
    correction_rules = read_jsonl(workspace_join(workspace, "review/correction_rules.jsonl"))
    warnings: list[str] = []
    errors: list[dict[str, Any]] = []
    llm_attempted = 0
    llm_skipped_sensitive = 0
    llm_failed = 0

    for item in supported_files:
        file_id = str(item.get("file_id"))
        pages = pages_by_file.get(file_id, [])
        if file_id in blocked_file_ids:
            llm_skipped_sensitive += 1
            record = skipped_record(item, "skipped_sensitive", "blocked sensitive hit")
            metadata.append(record)
            review_items.append(review_item(file_id=file_id, source_file=item.get("source_path"), reason="blocked sensitive hit", status="blocked", confidence=0.0))
            continue
        if not pages:
            record = skipped_record(item, "parse_missing", "no parsed pages found")
            metadata.append(record)
            review_items.append(review_item(file_id=file_id, source_file=item.get("source_path"), reason="parse missing", status="pending", confidence=0.0))
            continue
        joined = "\n".join(str(page.get("text", "")) for page in pages).strip()
        payload = build_payload(item, pages, joined, taxonomy=taxonomy)
        try:
            if mode == "real":
                if gateway is None:
                    raise LLMGatewayError("real mode requires LLMGateway")
                llm_attempted += 1
                llm_data = gateway.call_json(
                    task_type=f"govern_documents:{task}",
                    prompt_version=PROMPT_VERSION,
                    messages=build_messages(payload, task=task),
                    required_fields=REQUIRED_LLM_FIELDS,
                    file_hash=str(item.get("sha256", "")),
                    input_payload=payload,
                    schema=GOVERNANCE_LLM_SCHEMA,
                )
                governed = governance_record_from_llm(item, pages, llm_data, mode="real_gateway")
            else:
                governed = governance_record_from_llm(item, pages, local_governance(payload), mode="mock")
            governed["governance_status"] = "governed"
            governed["need_human_review"] = bool(
                float(governed.get("confidence", 0) or 0) < threshold or governed.get("category_level1") == "其他资料"
            )
            metadata.append(governed)
            facts.extend(make_facts(file_id, governed))
            relations.extend(make_relations(file_id, governed))
            update_glossary(glossary_terms, file_id, governed)
            if governed["need_human_review"]:
                review_items.append(
                    review_item(
                        file_id=file_id,
                        source_file=governed.get("source_file"),
                        reason="low confidence or other category",
                        status="pending",
                        confidence=float(governed.get("confidence", 0) or 0),
                    )
                )
            for item_extract in governed.get("high_value_extractions", []):
                if isinstance(item_extract, dict):
                    facts.append(
                        {
                            "fact_id": f"fact_{file_id}_hv_{len(facts)+1:04d}",
                            "file_id": file_id,
                            "source_ref": item_extract.get("source_ref", f"{file_id}:page:1"),
                            "statement": item_extract.get("problem") or item_extract.get("statement") or "",
                            "confidence": item_extract.get("confidence", 0.5),
                            "mode": mode,
                            "fact_type": item_extract.get("item_type", "high_value_extraction"),
                        }
                    )
        except Exception as exc:
            llm_failed += 1
            errors.append({"error_code": "FILE_GOVERNANCE_FAILED", "file_id": file_id, "source_file": item.get("source_path"), "message": str(exc)})
            metadata.append(skipped_record(item, "llm_failed", str(exc)))
            review_items.append(review_item(file_id=file_id, source_file=item.get("source_path"), reason=f"llm failed: {exc}", status="pending", confidence=0.0))

    if mode == "mock":
        warnings.append("mock governance mode: no LLM Gateway call was made")
    if llm_skipped_sensitive:
        warnings.append(f"{llm_skipped_sensitive} files skipped because of blocked sensitive hits")
    if llm_failed:
        warnings.append(f"{llm_failed} files failed governance and were queued for review")
    if not supported_files:
        warnings.append("no supported files found in inventory")

    return {
        "metadata": metadata,
        "facts": facts,
        "relations": relations,
        "glossary": list(glossary_terms.values()),
        "review_items": merge_review_items(read_jsonl(workspace_join(workspace, "review/review_items.jsonl")), review_items),
        "correction_rules": correction_rules,
        "warnings": warnings,
        "errors": errors,
        "metrics": {
            "files_seen": len(supported_files),
            "files_governed": sum(1 for item in metadata if item.get("governance_status") == "governed"),
            "files_skipped_sensitive": llm_skipped_sensitive,
            "files_llm_failed": llm_failed,
            "llm_attempted": llm_attempted,
            "review_items": len(review_items),
            "mode": mode,
        },
    }


def load_pages_by_file(workspace: Path) -> dict[str, list[dict[str, Any]]]:
    pages_by_file: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for path in sorted(workspace_join(workspace, "parsed/pages").glob("*.jsonl")):
        for record in read_jsonl(path):
            pages_by_file[str(record.get("file_id"))].append(record)
    return pages_by_file


def load_blocked_file_ids(workspace: Path) -> set[str]:
    blocked = set()
    for relative_path in ["review/sensitive_prescan_hits.jsonl", "review/sensitive_text_hits.jsonl"]:
        for hit in read_jsonl(workspace_join(workspace, relative_path)):
            if hit.get("severity") == "blocked" or hit.get("action") == "block":
                blocked.add(str(hit.get("file_id")))
    return blocked


def build_payload(item: dict[str, Any], pages: list[dict[str, Any]], text: str, *, taxonomy: dict[str, Any]) -> dict[str, Any]:
    return {
        "file_id": item.get("file_id"),
        "file_name": item.get("file_name"),
        "source_file": item.get("source_path"),
        "relative_path": item.get("relative_path"),
        "sha256": item.get("sha256"),
        "first_page_no": pages[0].get("page_no", 1),
        "taxonomy": taxonomy,
        "text": text[:12000],
    }


def build_messages(payload: dict[str, Any], *, task: str) -> list[dict[str, str]]:
    system = (
        "你是数字知识工程师的资料治理工具。只输出 JSON 对象，不输出 Markdown。"
        "字段必须包含 category_level1/category_level2/summary/tags/entities/confidence/evidence。"
    )
    user = (
        f"任务: {task}\n"
        "请分类、摘要、抽取实体和证据；对质量资料、会议纪要、研发项目资料、工艺资料做轻量问题抽取。\n"
        "FILE_CONTEXT_JSON:\n"
        f"{json.dumps(payload, ensure_ascii=False)}\n"
        "END_FILE_CONTEXT_JSON"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def local_governance(payload: dict[str, Any]) -> dict[str, Any]:
    text = str(payload.get("text", ""))
    category_level1, category_level2 = guess_category(str(payload.get("file_name", "")), text)
    terms = top_terms([text], limit=8)
    confidence = 0.78 if category_level1 != "其他资料" else 0.48
    result = {
        "category_level1": category_level1,
        "category_level2": category_level2,
        "summary": simple_summary(text, max_chars=180),
        "tags": terms[:5],
        "entities": terms[:8],
        "confidence": confidence,
        "evidence": [{"page_no": payload.get("first_page_no", 1), "snippet": simple_summary(text, max_chars=120)}],
        "facts": [{"statement": simple_summary(text, max_chars=120), "confidence": confidence, "source_ref": f"{payload.get('file_id')}:page:{payload.get('first_page_no', 1)}"}],
        "relations": [{"target": category_level1, "relation_type": "classified_as", "confidence": confidence}],
        "glossary": [{"term": term, "definition": "Mock glossary candidate extracted from parsed text.", "confidence": 0.4} for term in terms[:4]],
        "high_value_extractions": [],
    }
    if category_level1 in HIGH_VALUE_CATEGORIES:
        result["high_value_extractions"] = [
            {
                "item_type": "problem_solution",
                "source_ref": f"{payload.get('file_id')}:page:{payload.get('first_page_no', 1)}",
                "problem": simple_summary(text, max_chars=80),
                "cause": "mock candidate; requires review",
                "action": "manual_review",
                "confidence": 0.5,
            }
        ]
    return result


def governance_record_from_llm(item: dict[str, Any], pages: list[dict[str, Any]], data: dict[str, Any], *, mode: str) -> dict[str, Any]:
    category_level1 = data.get("category_level1") or data.get("category") or "其他资料"
    category_level2 = data.get("category_level2") or "未分类"
    return {
        "file_id": item.get("file_id"),
        "source_file": item.get("source_path") or pages[0].get("source_file"),
        "relative_path": item.get("relative_path"),
        "category": category_level1,
        "category_level1": category_level1,
        "category_level2": category_level2,
        "summary": data.get("summary", ""),
        "tags": data.get("tags", []) if isinstance(data.get("tags"), list) else [],
        "entities": data.get("entities", []) if isinstance(data.get("entities"), list) else [],
        "confidence": float(data.get("confidence", 0) or 0),
        "evidence": data.get("evidence", []) if isinstance(data.get("evidence"), list) else [],
        "need_human_review": False,
        "governance_mode": mode,
        "governance_status": "governed",
        "facts": data.get("facts", []) if isinstance(data.get("facts"), list) else [],
        "relations": data.get("relations", []) if isinstance(data.get("relations"), list) else [],
        "glossary": data.get("glossary", []) if isinstance(data.get("glossary"), list) else [],
        "high_value_extractions": data.get("high_value_extractions", []) if isinstance(data.get("high_value_extractions"), list) else [],
        "generated_at": utc_now(),
    }


def skipped_record(item: dict[str, Any], status: str, reason: str) -> dict[str, Any]:
    return {
        "file_id": item.get("file_id"),
        "source_file": item.get("source_path"),
        "relative_path": item.get("relative_path"),
        "category": "其他资料",
        "category_level1": "其他资料",
        "category_level2": "未治理",
        "summary": "",
        "tags": [],
        "entities": [],
        "confidence": 0.0,
        "evidence": [],
        "need_human_review": True,
        "governance_mode": "none",
        "governance_status": status,
        "skip_reason": reason,
        "generated_at": utc_now(),
    }


def make_facts(file_id: str, governed: dict[str, Any]) -> list[dict[str, Any]]:
    records = []
    for index, fact in enumerate(governed.get("facts", []) if isinstance(governed.get("facts"), list) else [], start=1):
        if not isinstance(fact, dict):
            continue
        records.append(
            {
                "fact_id": f"fact_{file_id}_{index:04d}",
                "file_id": file_id,
                "source_ref": fact.get("source_ref", f"{file_id}:page:1"),
                "statement": fact.get("statement", ""),
                "confidence": fact.get("confidence", governed.get("confidence", 0)),
                "mode": governed.get("governance_mode"),
            }
        )
    return records


def make_relations(file_id: str, governed: dict[str, Any]) -> list[dict[str, Any]]:
    records = []
    relations = governed.get("relations", []) if isinstance(governed.get("relations"), list) else []
    if not relations:
        relations = [{"target": governed.get("category_level1"), "relation_type": "classified_as", "confidence": governed.get("confidence", 0)}]
    for index, relation in enumerate(relations, start=1):
        if not isinstance(relation, dict):
            continue
        records.append(
            {
                "relation_id": f"rel_{file_id}_{index:04d}",
                "source_id": file_id,
                "target": relation.get("target"),
                "relation_type": relation.get("relation_type", "related_to"),
                "confidence": relation.get("confidence", governed.get("confidence", 0)),
                "mode": governed.get("governance_mode"),
            }
        )
    return records


def update_glossary(glossary_terms: dict[str, dict[str, Any]], file_id: str, governed: dict[str, Any]) -> None:
    source_terms = governed.get("glossary", []) if isinstance(governed.get("glossary"), list) else []
    if not source_terms:
        source_terms = [{"term": term, "definition": "Term candidate from tags/entities.", "confidence": 0.4} for term in (governed.get("tags", []) + governed.get("entities", []))[:5]]
    for item in source_terms:
        if not isinstance(item, dict) or not item.get("term"):
            continue
        term = str(item["term"])
        glossary_terms.setdefault(
            term,
            {
                "term": term,
                "source_file_ids": [],
                "definition": item.get("definition", "Glossary candidate."),
                "confidence": item.get("confidence", 0.4),
            },
        )
        glossary_terms[term]["source_file_ids"].append(file_id)


def review_item(*, file_id: str, source_file: Any, reason: str, status: str, confidence: float) -> dict[str, Any]:
    return {
        "review_id": f"review_{file_id}_{re.sub(r'[^a-zA-Z0-9]+', '_', reason)[:32]}",
        "file_id": file_id,
        "source_ref": str(source_file),
        "source_file": source_file,
        "reason": reason,
        "status": status,
        "confidence": confidence,
        "created_at": utc_now(),
    }


def merge_review_items(existing: list[dict[str, Any]], new_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged = {item.get("review_id"): item for item in existing if item.get("review_id")}
    for item in new_items:
        merged[item["review_id"]] = item
    return list(merged.values())


def write_outputs(workspace: Path, bundle: dict[str, Any]) -> None:
    write_jsonl(workspace_join(workspace, "metadata/file_metadata.jsonl"), bundle["metadata"])
    write_jsonl(workspace_join(workspace, "metadata/extracted_facts.jsonl"), bundle["facts"])
    write_jsonl(workspace_join(workspace, "metadata/relations.jsonl"), bundle["relations"])
    write_jsonl(workspace_join(workspace, "metadata/industry_glossary.jsonl"), bundle["glossary"])
    write_jsonl(workspace_join(workspace, "review/review_items.jsonl"), bundle["review_items"])
    write_jsonl(workspace_join(workspace, "review/correction_rules.jsonl"), bundle["correction_rules"])


def load_threshold(workspace: Path) -> float:
    config = read_json(workspace_join(workspace, "configs/thresholds.json"), default=None)
    if config is None:
        config = read_json(REPO_ROOT / "configs/thresholds.json", default={}) or {}
    return float(config.get("low_confidence_threshold", 0.7))


def load_taxonomy(workspace: Path) -> dict[str, Any]:
    path = workspace_join(workspace, "configs/taxonomy.yaml")
    if not path.exists():
        path = REPO_ROOT / "configs/taxonomy.yaml"
    try:
        return load_config(path)
    except Exception:
        return {}


def guess_category(file_name: str, text: str) -> tuple[str, str]:
    haystack = f"{file_name}\n{text}".lower()
    rules = [
        ("质量资料", "质量问题记录", ["质量", "缺陷", "返工", "不良", "检验", "问题", "qa", "qc"]),
        ("工艺资料", "作业指导", ["工艺", "流程", "作业指导", "sop", "procedure", "扭矩"]),
        ("研发项目资料", "研发项目记录", ["研发", "项目", "试制", "实验", "样机"]),
        ("会议纪要", "会议记录", ["会议", "纪要", "参会", "议题"]),
        ("产品资料", "产品说明", ["产品", "规格", "型号", "参数", "说明书"]),
        ("客户资料", "客户需求", ["客户", "合同", "报价", "需求"]),
        ("标准规范", "标准规范", ["标准", "规范", "gb/t", "iso"]),
    ]
    for level1, level2, keywords in rules:
        if any(keyword in haystack for keyword in keywords):
            return level1, level2
    return "其他资料", "未分类"


def input_paths(workspace: Path) -> list[str]:
    return [
        str(workspace_join(workspace, "parsed/pages")),
        str(workspace_join(workspace, "file_inventory.json")),
        str(workspace_join(workspace, "review/sensitive_text_hits.jsonl")),
        str(workspace_join(workspace, "configs/taxonomy.yaml")),
        str(workspace_join(workspace, "configs/thresholds.json")),
    ]


if __name__ == "__main__":
    raise SystemExit(main())
