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
from kb_harness.io_utils import read_json
import yaml
from kb_harness.inventory_utils import inventory_by_file_id, inventory_files
from kb_harness.io_utils import read_json, read_jsonl, write_jsonl
from kb_harness.llm_gateway import LLMGateway, LLMGatewayError
from kb_harness.log_utils import log_error_record, safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.text_utils import simple_summary, top_terms
from kb_harness.tool_result import build_tool_result, utc_now
from concurrent.futures import ThreadPoolExecutor, as_completed
import threading

TOOL_NAME = "govern_documents.py"
STAGE_ID = "stage_4_govern"
PROMPT_VERSION = "v0.5a-governance"
REQUIRED_LLM_FIELDS = ["category_level1", "category_level2", "summary", "tags", "entities", "confidence", "evidence"]
HIGH_VALUE_CATEGORIES = {"质量资料", "会议纪要", "研发项目资料", "工艺资料", "质量问题", "工艺资料"}
FACT_TYPES = {"problem_solution", "capability", "limitation", "setup_step", "usage_note", "risk", "summary_fact"}
GOVERNANCE_LLM_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": REQUIRED_LLM_FIELDS,
    "properties": {
        "category_level1": {"type": "string"},
        "category_level2": {"type": "string"},
        "summary": {"type": "string"},
        "tags": {},
        "entities": {},
        "confidence": {},
        "evidence": {},
        "facts": {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {
            "statement": {"type": "string"},
            "fact_type": {"type": "string", "enum": ["problem_solution", "capability", "risk", "compliance", "performance"]},
    "epistemic_type": {"type": "string", "enum": ["fact", "judgment", "opinion"]},
            "confidence": {"type": "number"}
        }
    }
},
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
        str(workspace_join(workspace, "review/vision_review_items.jsonl")),
        str(workspace_join(workspace, "review/correction_rules.jsonl")),
    ]
    try:
        if not workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {workspace}")
        threshold = load_threshold(workspace)
        taxonomy = load_taxonomy(workspace)
        gateway = None
        if args.mode == "real":
            ensure_sensitive_scans_completed(workspace)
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
        import traceback as _tb
        _tb.print_exc(file=sys.stderr)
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
    structures_by_file = load_structures_by_file(workspace)
    blocked_file_ids = load_blocked_file_ids(workspace)
    l1_dedupe_skip, l2_dedupe_skip = load_dedupe_skip_ids(workspace)
    metadata: list[dict[str, Any]] = []
    facts: list[dict[str, Any]] = []
    relations: list[dict[str, Any]] = []
    glossary_terms: dict[str, dict[str, Any]] = {}
    review_items: list[dict[str, Any]] = []
    vision_review_items: list[dict[str, Any]] = []
    correction_rules = read_jsonl(workspace_join(workspace, "review/correction_rules.jsonl"))
    warnings: list[str] = []
    errors: list[dict[str, Any]] = []
    llm_attempted = 0
    llm_skipped_sensitive = 0
    llm_skipped_dedupe = 0
    llm_skipped_vision = 0
    llm_failed = 0

    # Pre-filter: handle skips without LLM
    to_process = []
    for item in supported_files:
        file_id = str(item.get("file_id"))
        pages = pages_by_file.get(file_id, [])
        structure = structures_by_file.get(file_id, {})
        if file_id in blocked_file_ids:
            llm_skipped_sensitive += 1
            metadata.append(skipped_record(item, "skipped_sensitive", "blocked sensitive hit"))
            review_items.append(review_item(file_id=file_id, source_file=item.get("source_path"), reason="blocked sensitive hit", status="blocked", confidence=0.0))
            continue
        if file_id in l1_dedupe_skip:
            llm_skipped_dedupe += 1
            metadata.append(skipped_record(item, "skipped_duplicate", "L1 confirmed duplicate (same sha256)"))
            continue
        if file_id in l2_dedupe_skip:
            llm_skipped_dedupe += 1
            metadata.append(skipped_record(item, "skipped_older_version", "L2 older version of same file"))
            continue
        if structure.get("requires_vision"):
            llm_skipped_vision += 1
            reason = str(structure.get("vision_reason") or "requires vision review")
            record = skipped_record(item, "skipped_requires_vision", reason)
            record["requires_vision"] = True
            meta.append(record) if False else metadata.append(record)
            review_items.append(review_item(file_id=file_id, source_file=item.get("source_path"), reason=reason, status="skipped_requires_vision", confidence=0.0))
            vision_review_items.append(vision_review_item(item, structure, reason=reason))
            continue
        if not pages:
            metadata.append(skipped_record(item, "parse_missing", "no parsed pages found"))
            review_items.append(review_item(file_id=file_id, source_file=item.get("source_path"), reason="parse missing", status="pending", confidence=0.0))
            continue
        to_process.append((item, file_id, pages))

    # Concurrent governance: 3 workers, each processes 1 file at a time
    _lock = threading.Lock()
    
    def _govern_one(item, file_id, pages):
        joined = "\n".join(str(page.get("text", "")) for page in pages).strip()
        payload = build_payload(item, pages, joined, taxonomy=taxonomy)
        try:
            if mode == "real":
                if gateway is None:
                    raise LLMGatewayError("real mode requires LLMGateway")
                llm_data = gateway.call_json(
                    task_type=f"govern_documents:{task}",
                    prompt_version=PROMPT_VERSION,
                    messages=build_messages(payload, task=task),
                    required_fields=REQUIRED_LLM_FIELDS,
                    file_hash=str(item.get("sha256", "")),
                    input_payload=payload,
                    schema=GOVERNANCE_LLM_SCHEMA,
                    extra_body={"reasoning_effort": "max"},
                )
                return ("success", item, pages, llm_data, None)
            else:
                return ("success", item, pages, local_governance(payload), None)
        except Exception as exc:
            return ("failed", item, None, None, str(exc))
    
    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [executor.submit(_govern_one, item, fid, pages) for item, fid, pages in to_process]
        for future in as_completed(futures):
            status, item, pages, llm_data, error = future.result()
            file_id = str(item.get("file_id"))
            with _lock:
                if status == "failed":
                    llm_failed += 1
                    errors.append({"error_code": "FILE_GOVERNANCE_FAILED", "file_id": file_id, "source_file": item.get("source_path"), "message": error})
                    metadata.append(skipped_record(item, "llm_failed", error))
                    review_items.append(review_item(file_id=file_id, source_file=item.get("source_path"), reason=f"llm failed: {error}", status="pending", confidence=0.0))
                else:
                    llm_attempted += 1
                    governed = governance_record_from_llm(item, pages, llm_data, mode="real_gateway" if mode=="real" else "mock")
                    governed["governance_status"] = "governed"
                    governed["need_human_review"] = bool(
                        float(governed.get("confidence", 0) or 0) < threshold or governed.get("category_level1") == "其他资料"
                    )
                    metadata.append(governed)
                    fact_records = make_facts(file_id, governed)
                    facts.extend(fact_records)
                    relations.extend(make_relations(file_id, governed))
                    update_glossary(glossary_terms, file_id, governed)
                    if governed_has_fact_candidates(governed) and not fact_records:
                        review_items.append(review_item(file_id=file_id, source_file=governed.get("source_file"), reason="extracted fact missing evidence", status="pending", confidence=float(governed.get("confidence", 0) or 0)))
                    if governed["need_human_review"]:
                        review_items.append(review_item(file_id=file_id, source_file=governed.get("source_file"), reason="low confidence or other category", status="pending", confidence=float(governed.get("confidence", 0) or 0)))

    if mode == "mock":
        warnings.append("mock governance mode: no LLM Gateway call was made")
    if llm_skipped_sensitive:
        warnings.append(f"{llm_skipped_sensitive} files skipped because of blocked sensitive hits")
    if llm_skipped_vision:
        warnings.append(f"{llm_skipped_vision} files skipped because they require vision/OCR review")
    if llm_failed:
        warnings.append(f"{llm_failed} files failed governance and were queued for review")
    if not supported_files:
        warnings.append("no supported files found in inventory")

    sensitive_review_items = build_sensitive_review_items(workspace)
    if sensitive_review_items:
        warnings.append(f"{len(sensitive_review_items)} sensitive hits queued for review")
    all_review_items = review_items + sensitive_review_items

    return {
        "metadata": metadata,
        "facts": facts,
        "relations": relations,
        "glossary": list(glossary_terms.values()),
        "review_items": merge_review_items(read_jsonl(workspace_join(workspace, "review/review_items.jsonl")), all_review_items),
        "vision_review_items": merge_review_items(read_jsonl(workspace_join(workspace, "review/vision_review_items.jsonl")), vision_review_items),
        "correction_rules": correction_rules,
        "warnings": warnings,
        "errors": errors,
        "metrics": {
            "files_seen": len(supported_files),
            "files_governed": sum(1 for item in metadata if item.get("governance_status") == "governed"),
            "files_skipped_sensitive": llm_skipped_sensitive,
        "files_skipped_dedupe": llm_skipped_dedupe,
            "files_skipped_requires_vision": llm_skipped_vision,
            "files_llm_failed": llm_failed,
            "llm_attempted": llm_attempted,
            "review_items": len(all_review_items),
            "mode": mode,
        },
    }


def load_pages_by_file(workspace: Path) -> dict[str, list[dict[str, Any]]]:
    pages_by_file: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for path in sorted(workspace_join(workspace, "parsed/pages").glob("*.jsonl")):
        for record in read_jsonl(path):
            pages_by_file[str(record.get("file_id"))].append(record)
    return pages_by_file


def load_structures_by_file(workspace: Path) -> dict[str, dict[str, Any]]:
    structures: dict[str, dict[str, Any]] = {}
    for path in sorted(workspace_join(workspace, "parsed/structures").glob("*.json")):
        data = read_json(path, default={}) or {}
        if isinstance(data, dict) and data.get("file_id"):
            structures[str(data["file_id"])] = data
    return structures


def load_blocked_file_ids(workspace: Path) -> set[str]:
    blocked = set()
    for relative_path in ["review/sensitive_prescan_hits.jsonl", "review/sensitive_text_hits.jsonl"]:
        for hit in read_jsonl(workspace_join(workspace, relative_path)):
            if hit.get("severity") == "blocked" or hit.get("action") == "block":
                blocked.add(str(hit.get("file_id")))
    return blocked


def load_dedupe_skip_ids(workspace: Path) -> tuple[set[str], set[str]]:
    """Read duplicate_report.jsonl. Returns (l1_skip_ids, l2_skip_ids).
    L1: confirmed duplicates (same sha256) -> skip entirely.
    L2: high-confidence versions -> skip older, keep newest.
    """
    l1_skip: set[str] = set()
    l2_skip: set[str] = set()
    dup_path = workspace_join(workspace, "review/duplicate_report.jsonl")
    for rec in read_jsonl(dup_path):
        level = str(rec.get("level", ""))
        fid = str(rec.get("file_id", ""))
        if not fid:
            continue
        if level == "L1" or rec.get("action") == "skip":
            l1_skip.add(fid)
        elif level == "L2" or rec.get("action") == "skip_older":
            l2_skip.add(fid)
    return l1_skip, l2_skip


def ensure_sensitive_scans_completed(workspace: Path) -> None:
    missing = []
    for relative_path in ["review/sensitive_prescan_hits.jsonl", "review/sensitive_text_hits.jsonl"]:
        path = workspace_join(workspace, relative_path)
        if not path.exists():
            missing.append(relative_path)
    runs = read_jsonl(workspace_join(workspace, "logs/tool_runs.jsonl"))
    sensitive_modes = {
        run.get("metrics", {}).get("mode")
        for run in runs
        if run.get("tool_name") == "sensitive_content_scan.py" and run.get("status") in {"success", "success_with_warnings"}
    }
    if "prescan" not in sensitive_modes:
        missing.append("sensitive_content_scan.py --mode prescan")
    if "parsed_text" not in sensitive_modes:
        missing.append("sensitive_content_scan.py --mode parsed_text")
    if missing:
        raise LLMGatewayError(f"real governance requires sensitive scan outputs before LLM calls: {', '.join(missing)}")


def build_sensitive_review_items(workspace: Path) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for relative_path in ["review/sensitive_prescan_hits.jsonl", "review/sensitive_text_hits.jsonl"]:
        for hit in read_jsonl(workspace_join(workspace, relative_path)):
            file_id = str(hit.get("file_id"))
            if not file_id or file_id == "None":
                continue
            if hit.get("action") not in {"review", "block"} and hit.get("severity") not in {"high", "blocked"}:
                continue
            is_blocked = hit.get("severity") == "blocked" or hit.get("action") == "block"
            items.append(
                review_item(
                    file_id=file_id,
                    source_file=hit.get("source_file"),
                    reason=f"sensitive:{hit.get('location', 'unknown')}:{hit.get('rule_id', hit.get('hit_type', hit.get('pattern_id', 'unknown')))}",
                    status="blocked" if is_blocked else "pending",
                    confidence=0.0,
                )
            )
    return items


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


def load_ontology(workspace: Path) -> dict[str, Any]:
    """Load seed ontology, returns empty dict if not found."""
    for p in [workspace_join(workspace, "configs/seed_ontology.yaml"),
              REPO_ROOT / "configs/seed_ontology.yaml"]:
        if p.exists():
            try:
                with open(p) as f:
                    return yaml.safe_load(f) or {}
            except Exception:
                pass
    return {}

def build_messages(payload: dict[str, Any], *, task: str) -> list[dict[str, str]]:
    system = (
        "你是数字知识工程师的资料治理工具。只输出 JSON 对象，不输出 Markdown。"
        "字段必须包含 category_level1/category_level2/summary/tags/entities/confidence/evidence。"
        "\n=== 实体类型 ===\n"
        "ENT_COMPANY:企业 ENT_STANDARD:标准 ENT_PRODUCT:产品 ENT_MATERIAL:材料 "
        "ENT_PROCESS:工艺 ENT_EQUIPMENT:设备 ENT_PERSON:人员 ENT_PATENT:专利 "
        "ENT_CERTIFICATION:认证 ENT_AWARD:奖项 ENT_LOCATION:地点 ENT_TIME:时间\n"
        "=== 关系类型 ===\n"
        "REL_MANUFACTURES | REL_USES_MATERIAL | REL_HAS_SPEC | REL_COMPLIES_WITH | "
        "REL_HOLDS_PATENT | REL_HAS_CERTIFICATION | REL_APPLIES_FOR | REL_DEVELOPS | "
        "REL_HAS_CUSTOMER | REL_LOCATED_IN | REL_PART_OF | REL_TESTED_WITH\n"
        "=== 规则 ===\n"
        "标准号→ENT_STANDARD 专利号→ENT_PATENT 技术参数→REL_HAS_SPEC "
        "日期→ENT_TIME entities须含type字段 relations须含predicate字段\n"
    )
    user = (
        f"任务: {task}\n"
        "请分类、摘要、抽取实体和证据；对质量资料、会议纪要、研发项目资料、工艺资料做轻量问题抽取。\n"
        "事实类型必须保守：产品/工具能力优先 capability，安装配置步骤优先 setup_step，用法说明优先 usage_note；"
        "只有明确风险、限制、失败、泄露、合规问题、禁止、不可用等表达时才输出 risk；"
        "没有明确问题/原因/措施时不要强行输出 problem_solution。\n"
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
    confidence = normalize_confidence(data.get("confidence"))
    summary = str(data.get("summary") or "")
    facts = normalize_record_list(data.get("facts"))
    if not facts and summary:
        facts = [
            {
                "statement": summary,
                "confidence": confidence,
                "source_ref": f"{item.get('file_id')}:page:{pages[0].get('page_no', 1)}",
            }
        ]
    return {
        "file_id": item.get("file_id"),
        "source_file": item.get("source_path") or pages[0].get("source_file"),
        "relative_path": item.get("relative_path"),
        "category": category_level1,
        "category_level1": category_level1,
        "category_level2": category_level2,
        "summary": summary,
        "tags": normalize_string_list(data.get("tags")),
        "entities": normalize_typed_entities(data.get("entities")),
        "confidence": confidence,
        "evidence": normalize_evidence(data.get("evidence"), default_page=pages[0].get("page_no", 1)),
        "need_human_review": False,
        "governance_mode": mode,
        "governance_status": "governed",
        "facts": facts,
        "relations": normalize_record_list(data.get("relations")),
        "glossary": normalize_record_list(data.get("glossary") or data.get("industry_glossary")),
        "high_value_extractions": normalize_record_list(data.get("high_value_extractions") or data.get("issues")),
        "generated_at": utc_now(),
    }


def normalize_typed_entities(value: Any) -> list[dict[str, Any]]:
    """Preserve typed entity objects, normalize strings to {name, type:unknown}."""
    result = []
    if isinstance(value, list):
        for item in value:
            if isinstance(item, dict):
                ent = {"name": str(item.get("name", item.get("entity", ""))).strip(),
                       "type": str(item.get("type", item.get("entity_type", "unknown"))).strip()}
                if ent["name"]:
                    result.append(ent)
            elif isinstance(item, str):
                result.append({"name": item.strip(), "type": "unknown"})
    elif isinstance(value, dict):
        ent = {"name": str(value.get("name", value.get("entity", ""))).strip(),
               "type": str(value.get("type", value.get("entity_type", "unknown"))).strip()}
        if ent["name"]:
            result.append(ent)
    return result

def normalize_string_list(value: Any) -> list[str]:
    items: list[Any]
    if isinstance(value, list):
        items = value
    elif isinstance(value, str):
        items = re.split(r"[,，;；、\n]+", value)
    elif isinstance(value, dict):
        items = list(value.values())
    else:
        items = []

    normalized: list[str] = []
    for item in items:
        if isinstance(item, str):
            text = item.strip()
        elif isinstance(item, dict):
            text = str(item.get("name") or item.get("entity") or item.get("term") or item.get("value") or item.get("text") or "").strip()
        else:
            text = str(item).strip() if item is not None else ""
        if text and text not in normalized:
            normalized.append(text[:120])
    return normalized


def normalize_evidence(value: Any, *, default_page: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        source_items = value
    elif value:
        source_items = [value]
    else:
        source_items = []

    evidence: list[dict[str, Any]] = []
    for item in source_items:
        if isinstance(item, dict):
            snippet = str(item.get("snippet") or item.get("evidence") or item.get("text") or item.get("quote") or "").strip()
            page_no = item.get("page_no") or item.get("page") or default_page
            record = dict(item)
            record["page_no"] = page_no
            record["snippet"] = snippet or json.dumps(item, ensure_ascii=False)[:300]
        else:
            record = {"page_no": default_page, "snippet": str(item).strip()[:300]}
        if record.get("snippet"):
            evidence.append(record)
    return evidence


def normalize_confidence(value: Any) -> float:
    if isinstance(value, bool) or value is None:
        return 0.0
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip()
        if text.endswith("%"):
            text = text[:-1].strip()
            scale = 100.0
        else:
            scale = 1.0
        match = re.search(r"\d+(?:\.\d+)?", text)
        if match:
            number = float(match.group(0)) / scale
        elif text in {"高", "high"}:
            number = 0.85
        elif text in {"中", "medium"}:
            number = 0.6
        elif text in {"低", "low"}:
            number = 0.3
        else:
            return 0.0
    if number > 1 and number <= 100:
        number = number / 100.0
    return max(0.0, min(1.0, number))


def normalize_record_list(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        return [value]
    return []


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
        "requires_vision": False,
        "vision_reason": "",
        "parse_quality_score": 0.0,
        "governance_mode": "none",
        "governance_status": status,
        "skip_reason": reason,
        "generated_at": utc_now(),
    }


def make_facts(file_id: str, governed: dict[str, Any]) -> list[dict[str, Any]]:
    records = []
    candidates = fact_candidates(governed)
    for index, fact in enumerate(candidates, start=1):
        evidence = fact_evidence(fact, governed)
        if not evidence:
            continue
        fact_text = fact_statement(fact)
        if not fact_text:
            continue
        fact_type = classify_fact_type(fact, governed, fact_text)
        source_ref = fact.get("source_ref") or f"{file_id}:page:{evidence[0].get('page_no', 1)}"
        records.append(
            {
                "fact_id": f"fact_{file_id}_{index:04d}",
                "file_id": file_id,
                "source_file": governed.get("source_file"),
                "source_ref": source_ref,
                "fact_type": fact_type,
                "subject": str(fact.get("subject") or fact.get("topic") or governed.get("category_level2") or governed.get("category_level1") or "").strip()[:120],
                "fact": fact_text,
                "evidence": evidence,
                "confidence": normalize_confidence(fact.get("confidence", governed.get("confidence", 0))),
                "not_problem_solution": fact_type != "problem_solution",
                "mode": governed.get("governance_mode"),
            }
        )
    return records


def governed_has_fact_candidates(governed: dict[str, Any]) -> bool:
    return bool(fact_candidates(governed))


def fact_candidates(governed: dict[str, Any]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for key in ("facts", "high_value_extractions"):
        value = governed.get(key)
        if isinstance(value, list):
            candidates.extend(item for item in value if isinstance(item, dict))
    return candidates


def fact_statement(fact: dict[str, Any]) -> str:
    explicit = fact.get("fact") or fact.get("statement") or fact.get("summary") or fact.get("description")
    if explicit:
        return str(explicit).strip()[:500]
    problem = str(fact.get("problem") or fact.get("issue") or "").strip()
    cause = str(fact.get("cause") or fact.get("root_cause") or "").strip()
    action = str(fact.get("action") or fact.get("measure") or fact.get("solution") or fact.get("countermeasure") or "").strip()
    parts = []
    if problem:
        parts.append(f"问题：{problem}")
    if cause:
        parts.append(f"原因：{cause}")
    if action:
        parts.append(f"措施：{action}")
    return "；".join(parts)[:500]


def fact_evidence(fact: dict[str, Any], governed: dict[str, Any]) -> list[dict[str, Any]]:
    raw = fact.get("evidence") or fact.get("evidences") or fact.get("source_evidence") or governed.get("evidence")
    evidence = normalize_evidence(raw, default_page=1)
    return evidence[:5]


def classify_fact_type(fact: dict[str, Any], governed: dict[str, Any], fact_text: str) -> str:
    explicit = normalize_fact_type(fact.get("fact_type") or fact.get("item_type") or fact.get("type"))
    if explicit:
        return explicit
    category_text = " ".join(
        str(value)
        for value in [
            governed.get("category"),
            governed.get("category_level1"),
            governed.get("category_level2"),
            governed.get("source_file"),
        ]
        if value
    )
    haystack = f"{category_text}\n{fact_text}".lower()
    if has_problem_solution_shape(fact, haystack):
        return "problem_solution"
    if is_risk_fact(haystack):
        return "risk"
    if re.search(r"限制|局限|不支持|不足|缺少|无法", haystack):
        return "limitation"
    if re.search(r"安装|配置|部署|集成|接入|设置|步骤|命令|环境", haystack):
        return "setup_step"
    if re.search(r"功能|能力|支持|模块|可用于|可以|适用于|提供", haystack):
        return "capability"
    if re.search(r"注意|建议|用法|使用|操作|说明", haystack):
        return "usage_note"
    return "summary_fact"


def normalize_fact_type(value: Any) -> str:
    text = str(value or "").strip().lower().replace("-", "_").replace(" ", "_")
    aliases = {
        "issue": "problem_solution",
        "problem": "problem_solution",
        "problem_solution": "problem_solution",
        "high_value_extraction": "problem_solution",
        "capabilities": "capability",
        "setup": "setup_step",
        "step": "setup_step",
        "note": "usage_note",
        "summary": "summary_fact",
    }
    normalized = aliases.get(text, text)
    return normalized if normalized in FACT_TYPES else ""


def has_problem_solution_shape(fact: dict[str, Any], haystack: str) -> bool:
    if any(fact.get(key) for key in ("problem", "issue", "cause", "root_cause", "action", "measure", "solution", "countermeasure")):
        return bool(fact.get("problem") or fact.get("issue") or re.search(r"问题|异常|故障|缺陷|不良|风险|出现", haystack)) and bool(
            fact.get("action") or fact.get("measure") or fact.get("solution") or fact.get("countermeasure") or re.search(r"措施|解决|改进|修复|处理|增加|调整", haystack)
        )
    return bool(re.search(r"问题|异常|故障|缺陷|不良|出现|原因", haystack) and re.search(r"措施|解决|改进|修复|处理|增加|调整", haystack))


def is_risk_fact(haystack: str) -> bool:
    risk_terms = r"风险|失败|错误|泄露|泄漏|暴露|合规问题|违规|禁止|不可用|安全风险|数据风险|部署风险|业务风险"
    if re.search(risk_terms, haystack):
        return True
    return bool(re.search(r"可能|容易|导致|造成|引发", haystack) and re.search(r"泄露|泄漏|失败|错误|不可用|违规|损失|风险", haystack))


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


def vision_review_item(item: dict[str, Any], structure: dict[str, Any], *, reason: str) -> dict[str, Any]:
    return {
        "review_id": f"vision_{item.get('file_id')}",
        "file_id": item.get("file_id"),
        "source_ref": item.get("source_path"),
        "source_file": item.get("source_path"),
        "reason": reason,
        "status": "skipped_requires_vision",
        "requires_vision": True,
        "vision_reason": reason,
        "parse_quality_score": structure.get("parse_quality_score", 0.0),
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
    write_jsonl(workspace_join(workspace, "review/vision_review_items.jsonl"), bundle["vision_review_items"])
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
