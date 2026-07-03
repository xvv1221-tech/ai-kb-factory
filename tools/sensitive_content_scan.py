#!/usr/bin/env python3
"""Regex-based sensitive content scanner for path prescan and parsed text."""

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

from kb_harness.inventory_utils import load_inventory
from kb_harness.io_utils import read_jsonl, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.text_utils import mask_match
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "sensitive_content_scan.py"
DEFAULT_PATTERN_PATH = REPO_ROOT / "configs/sensitive_patterns.yaml"


def main() -> int:
    parser = argparse.ArgumentParser(description="Scan file paths or parsed text for sensitive patterns.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--mode", choices=["prescan", "parsed_text"], default="prescan")
    parser.add_argument("--patterns-config", default=str(DEFAULT_PATTERN_PATH))
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    stage_id = "stage_1_prescan" if args.mode == "prescan" else "stage_3_5_sensitive_text"
    output_relative = "review/sensitive_prescan_hits.jsonl" if args.mode == "prescan" else "review/sensitive_text_hits.jsonl"
    output_path = workspace_join(workspace, output_relative)

    try:
        if not workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {workspace}")
        patterns = load_patterns(Path(args.patterns_config))
        raw_hits = scan_prescan(workspace, patterns) if args.mode == "prescan" else scan_parsed_text(workspace, patterns)
        hits = dedupe_hits(raw_hits)
        blocked_count = sum(1 for hit in hits if hit["severity"] == "blocked" or hit["action"] == "block")
        raw_count = len(raw_hits)
        dedupe_reduction = raw_count - len(hits)
        warnings = []
        if hits:
            warnings.append(f"{len(hits)} sensitive hits found after dedupe")
        if dedupe_reduction:
            warnings.append(f"{dedupe_reduction} duplicate sensitive hits merged")
        if blocked_count:
            warnings.append(f"{blocked_count} blocked hits require manual handling before LLM governance")

        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=stage_id,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=[str(workspace)],
                output_paths=[],
                metrics={
                    "mode": args.mode,
                    "raw_hits": raw_count,
                    "hits": len(hits),
                    "deduped_hits": len(hits),
                    "dedupe_reduction": dedupe_reduction,
                    "blocked_hits": blocked_count,
                    "dry_run": True,
                },
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_jsonl(output_path, hits)
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=stage_id,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[str(workspace_join(workspace, "file_inventory.json"))],
            output_paths=[str(output_path)],
            metrics={
                "mode": args.mode,
                "raw_hits": raw_count,
                "hits": len(hits),
                "deduped_hits": len(hits),
                "dedupe_reduction": dedupe_reduction,
                "blocked_hits": blocked_count,
            },
            warnings=warnings,
        )
        safe_log_tool_result(workspace, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=stage_id,
            started_at=started_at,
            status="failed",
            input_paths=[str(workspace)],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="SENSITIVE_SCAN_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def scan_prescan(workspace: Path, patterns: list[dict[str, str]]) -> list[dict[str, Any]]:
    inventory = load_inventory(workspace)
    hits: list[dict[str, Any]] = []
    for item in inventory.get("files", []):
        target = " / ".join(
            [
                str(item.get("relative_path", "")),
                str(item.get("file_name", "")),
                str(Path(str(item.get("relative_path", ""))).parent),
            ]
        )
        hits.extend(match_patterns(patterns, target, file_item=item, location="path"))
    return hits


def scan_parsed_text(workspace: Path, patterns: list[dict[str, str]]) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for path in sorted(workspace_join(workspace, "parsed/pages").glob("*.jsonl")):
        for record in read_jsonl(path):
            location = f"page:{record.get('page_no', record.get('sheet_name', 'unknown'))}"
            file_item = {
                "file_id": record.get("file_id"),
                "source_path": record.get("source_file"),
                "relative_path": record.get("source_file"),
                "file_name": Path(str(record.get("source_file", ""))).name,
            }
            hits.extend(match_patterns(patterns, str(record.get("text", "")), file_item=file_item, location=location))
    return hits


def match_patterns(
    patterns: list[dict[str, str]],
    text: str,
    *,
    file_item: dict[str, Any],
    location: str,
) -> list[dict[str, Any]]:
    hits: list[dict[str, Any]] = []
    for pattern in patterns:
        regex = re.compile(pattern["regex"], flags=re.IGNORECASE)
        for match in regex.finditer(text):
            raw = match.group(0)
            severity, action, severity_reason = resolve_hit_severity(pattern, text, match)
            hits.append(
                {
                    "file_id": file_item.get("file_id"),
                    "source_file": file_item.get("source_path"),
                    "hit_type": pattern["hit_type"],
                    "severity": severity,
                    "matched_text_masked": mask_match(raw),
                    "location": location,
                    "action": action,
                    "pattern_id": pattern["id"],
                    "rule_id": pattern["id"],
                    "rule_group": pattern.get("rule_group", "sensitive"),
                    "severity_reason": severity_reason,
                    "duplicate_count": 1,
                    "dedupe_key": "",
                }
            )
    return hits


def dedupe_hits(hits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    representatives: list[dict[str, Any]] = []
    by_key: dict[str, dict[str, Any]] = {}
    secret_index = 0
    for hit in hits:
        record = dict(hit)
        if is_secret_like_hit(record):
            secret_index += 1
            record["duplicate_count"] = 1
            record["dedupe_key"] = f"secret:{secret_index}:{dedupe_key(record)}"
            representatives.append(record)
            continue
        key = dedupe_key(record)
        record["dedupe_key"] = key
        if key in by_key:
            by_key[key]["duplicate_count"] = int(by_key[key].get("duplicate_count", 1) or 1) + 1
            continue
        record["duplicate_count"] = 1
        by_key[key] = record
        representatives.append(record)
    return representatives


def dedupe_key(hit: dict[str, Any]) -> str:
    return "|".join(
        [
            str(hit.get("file_id", "")),
            str(hit.get("rule_id") or hit.get("pattern_id") or hit.get("hit_type", "")),
            normalized_location(str(hit.get("location", ""))),
            str(hit.get("matched_text_masked", "")),
        ]
    )


def normalized_location(location: str) -> str:
    page_match = re.search(r"page:(\d+)", location)
    if page_match:
        return f"page:{page_match.group(1)}"
    return re.sub(r"[:#]\d+$", "", location.strip().lower()) or "unknown"


def is_secret_like_hit(hit: dict[str, Any]) -> bool:
    return (
        hit.get("rule_group") == "true_secret"
        or hit.get("hit_type") in {"api_secret", "token", "secret"}
        or hit.get("severity") == "blocked"
        or hit.get("action") == "block"
    )


def resolve_hit_severity(pattern: dict[str, str], text: str, match: re.Match[str]) -> tuple[str, str, str]:
    severity = str(pattern.get("severity", "medium"))
    action = str(pattern.get("action", "review"))
    reason = str(pattern.get("severity_reason", f"{pattern.get('id', 'pattern')} matched"))
    if pattern.get("hit_type") in {"money", "cost", "price"}:
        context_keywords = pattern.get("context_keywords", "")
        context = text[max(0, match.start() - 80) : min(len(text), match.end() + 80)]
        if context_keywords and re.search(context_keywords, context, flags=re.IGNORECASE):
            severity = str(pattern.get("context_severity", "high"))
            action = str(pattern.get("context_action", "review"))
            reason = str(pattern.get("context_reason", "amount near business-sensitive context"))
        else:
            severity = "low" if severity not in {"blocked"} else severity
            action = "record" if action == "review" else action
    return severity, action, reason


def load_patterns(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return default_patterns()
    try:
        import yaml  # type: ignore

        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        patterns = data.get("patterns", [])
    except Exception:
        patterns = parse_simple_patterns_yaml(path)
    normalized = []
    for item in patterns:
        if not isinstance(item, dict) or "regex" not in item:
            continue
        normalized.append(
            {
                "id": str(item.get("id", item.get("hit_type", "pattern"))),
                "rule_group": str(item.get("rule_group", "sensitive")),
                "hit_type": str(item.get("hit_type", item.get("id", "sensitive"))),
                "regex": str(item["regex"]),
                "severity": str(item.get("severity", "medium")),
                "action": str(item.get("action", "review")),
                "severity_reason": str(item.get("severity_reason", "")),
                "context_keywords": str(item.get("context_keywords", "")),
                "context_severity": str(item.get("context_severity", "")),
                "context_action": str(item.get("context_action", "")),
                "context_reason": str(item.get("context_reason", "")),
            }
        )
    return normalized or default_patterns()


def parse_simple_patterns_yaml(path: Path) -> list[dict[str, str]]:
    patterns: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#") or stripped == "patterns:":
            continue
        if stripped.startswith("- "):
            if current:
                patterns.append(current)
            current = {}
            rest = stripped[2:]
            if ":" in rest:
                key, value = rest.split(":", 1)
                current[key.strip()] = _unquote(value.strip())
            continue
        if current is not None and ":" in stripped:
            key, value = stripped.split(":", 1)
            current[key.strip()] = _unquote(value.strip())
    if current:
        patterns.append(current)
    return patterns


def default_patterns() -> list[dict[str, str]]:
    return [
        {"id": "phone_cn", "rule_group": "personal_sensitive", "hit_type": "phone", "regex": r"(?<!\d)1[3-9]\d{9}(?!\d)", "severity": "high", "action": "review", "severity_reason": "Chinese mobile number"},
        {
            "id": "cn_id",
            "rule_group": "personal_sensitive",
            "hit_type": "id_card",
            "regex": r"(?<!\d)\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)",
            "severity": "blocked",
            "action": "block",
            "severity_reason": "Chinese ID card number",
        },
        {"id": "email", "rule_group": "personal_sensitive", "hit_type": "email", "regex": r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}", "severity": "medium", "action": "review", "severity_reason": "email address"},
        {
            "id": "money",
            "rule_group": "financial_amount",
            "hit_type": "money",
            "regex": r"(?:¥|￥|RMB|CNY)?\s?\d+(?:\.\d+)?\s?(?:万元|元|万|million|M)",
            "severity": "low",
            "action": "record",
            "severity_reason": "amount without business-sensitive context",
            "context_keywords": r"合同|报价|客户|发票|付款|薪资|采购|订单",
            "context_severity": "high",
            "context_action": "review",
            "context_reason": "amount near contract/quote/customer/invoice/payment/payroll/procurement/order context",
        },
        {"id": "cost_keyword", "rule_group": "low_risk_keyword", "hit_type": "keyword", "regex": r"成本|费用|价格|预算", "severity": "low", "action": "record", "severity_reason": "cost keyword without direct sensitive context"},
        {"id": "secret_keyword", "rule_group": "business_sensitive", "hit_type": "keyword", "regex": r"客户机密|商业秘密|保密|薪资", "severity": "high", "action": "review", "severity_reason": "business-sensitive keyword"},
        {"id": "api_secret", "rule_group": "true_secret", "hit_type": "api_secret", "regex": r"(?:Bearer\s+[A-Za-z0-9._~+/=-]{12,}|sk-[A-Za-z0-9_-]{3,}|api[_-]?key\s*[:=：]\s*[A-Za-z0-9._-]{8,}|token\s*[:=：]\s*[A-Za-z0-9._-]{8,}|secret\s*[:=：]\s*[A-Za-z0-9._-]{8,}|密钥\s*[:=：]\s*[^\s]{6,}|密码\s*[:=：]\s*[^\s]{6,})", "severity": "blocked", "action": "block", "severity_reason": "secret-like credential pattern"},
    ]


def _unquote(value: str) -> str:
    if (value.startswith('"') and value.endswith('"')) or (value.startswith("'") and value.endswith("'")):
        return value[1:-1]
    return value


if __name__ == "__main__":
    raise SystemExit(main())
