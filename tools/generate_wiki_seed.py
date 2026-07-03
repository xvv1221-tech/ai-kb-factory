#!/usr/bin/env python3
"""Generate a navigation-only Wiki Seed."""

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

from kb_harness.inventory_utils import load_inventory
from kb_harness.io_utils import read_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "generate_wiki_seed.py"
STAGE_ID = "stage_9_wiki"


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate wiki/index.md from inventory, metadata, and review outputs.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    output_path = workspace_join(workspace, "wiki/index.md")
    try:
        if not workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {workspace}")
        content, metrics, warnings = render_wiki(workspace)
        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=[str(workspace_join(workspace, "file_inventory.json")), str(workspace_join(workspace, "metadata/file_metadata.jsonl"))],
                output_paths=[],
                metrics={**metrics, "dry_run": True},
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(content, encoding="utf-8")
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[str(workspace_join(workspace, "file_inventory.json")), str(workspace_join(workspace, "metadata/file_metadata.jsonl"))],
            output_paths=[str(output_path)],
            metrics=metrics,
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
            input_paths=[str(workspace_join(workspace, "file_inventory.json"))],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="GENERATE_WIKI_SEED_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def render_wiki(workspace: Path) -> tuple[str, dict[str, Any], list[str]]:
    inventory = load_inventory(workspace)
    files = inventory.get("files", [])
    metadata = read_jsonl(workspace_join(workspace, "metadata/file_metadata.jsonl"))
    duplicates = read_jsonl(workspace_join(workspace, "review/duplicate_report.jsonl"))
    review_items = read_jsonl(workspace_join(workspace, "review/review_items.jsonl"))
    prescan_hits = read_jsonl(workspace_join(workspace, "review/sensitive_prescan_hits.jsonl"))
    text_hits = read_jsonl(workspace_join(workspace, "review/sensitive_text_hits.jsonl"))
    category_counter = Counter(item.get("category", "unknown") for item in metadata)
    if not category_counter:
        category_counter["unknown"] = len(files)
    entities: Counter[str] = Counter()
    for item in metadata:
        for entity in item.get("entities", []) if isinstance(item.get("entities"), list) else []:
            entities[str(entity)] += 1

    warnings = []
    if not metadata:
        warnings.append("metadata missing; wiki seed uses inventory only")
    lines = [
        "# Wiki Seed",
        "",
        "> Wiki Seed 仅用于导航，不是最终事实来源；正式事实仍需回到 source_file、page_no 和原始文件核验。",
        "",
        f"- Generated at: {utc_now()}",
        f"- Files total: {len(files)}",
        f"- Metadata records: {len(metadata)}",
        "",
        "## 分类统计",
        "",
        "| Category | Count |",
        "| --- | ---: |",
    ]
    for category, count in category_counter.most_common():
        lines.append(f"| {category} | {count} |")
    lines.extend(["", "## 文件导航", ""])
    for item in metadata or [{"file_id": file.get("file_id"), "source_file": file.get("source_path"), "category": "unknown", "summary": file.get("relative_path")} for file in files]:
        lines.append(f"- `{item.get('file_id')}` [{item.get('category', 'unknown')}] {item.get('summary', '')}")
        lines.append(f"  - Source: `{item.get('source_file')}`")
    lines.extend(["", "## 主要实体索引", ""])
    if entities:
        for entity, count in entities.most_common(20):
            lines.append(f"- {entity}: {count}")
    else:
        lines.append("- 暂无实体索引。")
    lines.extend(["", "## 主要风险", ""])
    lines.append(f"- 重复/版本/低质量记录: {len(duplicates)}")
    lines.append(f"- 敏感预扫描命中: {len(prescan_hits)}")
    lines.append(f"- 全文敏感扫描命中: {len(text_hits)}")
    lines.extend(["", "## 待人工确认项", ""])
    pending = [item for item in review_items if item.get("status") in {None, "pending"}]
    if pending:
        for item in pending[:50]:
            lines.append(f"- `{item.get('review_id', item.get('file_id'))}` {item.get('reason', '')}")
    else:
        lines.append("- 暂无 pending review 项。")
    lines.append("")
    metrics = {
        "files_total": len(files),
        "metadata_records": len(metadata),
        "duplicate_records": len(duplicates),
        "sensitive_hits": len(prescan_hits) + len(text_hits),
        "pending_review_items": len(pending),
    }
    return "\n".join(lines), metrics, warnings


if __name__ == "__main__":
    raise SystemExit(main())
