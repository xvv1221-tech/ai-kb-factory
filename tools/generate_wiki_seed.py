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
    """Generate a topic-clustered Wiki Seed, not a flat file list."""
    inventory = load_inventory(workspace)
    files = inventory.get("files", [])
    metadata = read_jsonl(workspace_join(workspace, "metadata/file_metadata.jsonl"))
    duplicates = read_jsonl(workspace_join(workspace, "review/duplicate_report.jsonl"))
    review_items = read_jsonl(workspace_join(workspace, "review/review_items.jsonl"))
    prescan_hits = read_jsonl(workspace_join(workspace, "review/sensitive_prescan_hits.jsonl"))
    text_hits = read_jsonl(workspace_join(workspace, "review/sensitive_text_hits.jsonl"))
    
    warnings = []
    if not metadata:
        warnings.append("metadata missing; wiki seed uses inventory only")
    
    # ---- Build topic clusters from metadata ----
    # Group by category, then by keyword clusters within each category
    from collections import defaultdict
    
    category_groups: dict[str, list[dict]] = defaultdict(list)
    for item in metadata:
        cat = item.get("category", "其他资料")
        # Skip entries with no summary (unprocessed files)
        if not item.get("summary", "").strip():
            continue
        category_groups[cat].append(item)
    
    # Build lines
    lines = [
        "# Wiki Seed — 知识导航",
        "",
        "> Wiki Seed 仅用于导航和话题发现，不是最终事实来源。",
        "> 正式事实请回到 source_file 和原始文件核验。",
        "",
        f"*生成时间: {utc_now()}  |  治理文件: {len(metadata)}  |  总文件: {len(files)}*",
        "",
        "---",
        "",
    ]
    
    # Category stats
    category_counter = Counter(item.get("category", "其他资料") for item in metadata if item.get("summary", "").strip())
    lines.append("## 📊 分类概览")
    lines.append("")
    lines.append("| 分类 | 文件数 |")
    lines.append("| --- | ---: |")
    for cat, count in category_counter.most_common():
        lines.append(f"| {cat} | {count} |")
    lines.append("")
    
    # Topic navigation by category
    lines.append("## 📁 按分类导航")
    lines.append("")
    
    # Order categories: non-其他 first, then 其他
    ordered_cats = [c for c, _ in category_counter.most_common() if c != "其他资料"]
    if "其他资料" in category_groups:
        ordered_cats.append("其他资料")
    
    for cat in ordered_cats:
        items = category_groups.get(cat, [])
        if not items:
            continue
        
        # Sub-cluster within category by keyword extraction from summaries
        keyword_clusters = _cluster_by_keywords(items)
        
        lines.append(f"### {cat}（{len(items)} 个文件）")
        lines.append("")
        
        if len(keyword_clusters) > 1 and len(items) > 5:
            # Show sub-clusters
            for cluster_label, cluster_items in keyword_clusters:
                lines.append(f"**{cluster_label}**")
                for item in cluster_items[:8]:
                    fname = Path(item.get("source_file", "")).name
                    summary = item.get("summary", "")[:100]
                    lines.append(f"- [{fname}]({item.get('source_file', '')}) — {summary}")
                if len(cluster_items) > 8:
                    lines.append(f"  *…还有 {len(cluster_items)-8} 个文件*")
                lines.append("")
        else:
            # Flat list for small categories
            for item in items[:20]:
                fname = Path(item.get("source_file", "")).name
                summary = item.get("summary", "")[:100]
                lines.append(f"- [{fname}]({item.get('source_file', '')}) — {summary}")
            if len(items) > 20:
                lines.append(f"*…还有 {len(items)-20} 个文件*")
            lines.append("")
    
    # Entity index
    lines.append("---")
    lines.append("")
    lines.append("## 🏷️ 主要实体索引")
    lines.append("")
    entities: Counter[str] = Counter()
    for item in metadata:
        for entity in item.get("entities", []) if isinstance(item.get("entities"), list) else []:
            entities[str(entity)] += 1
    if entities:
        for entity, count in entities.most_common(30):
            lines.append(f"- **{entity}** ({count})")
    else:
        lines.append("- 暂无实体索引。")
    lines.append("")
    
    # Risk summary
    lines.append("---")
    lines.append("")
    lines.append("## ⚠️ 风险与待确认")
    lines.append("")
    
    # Duplicate levels
    l1_count = sum(1 for d in duplicates if d.get("level") == "L1")
    l2_count = sum(1 for d in duplicates if d.get("level") == "L2")
    l3_count = sum(1 for d in duplicates if d.get("level") == "L3")
    if l1_count or l2_count or l3_count:
        lines.append(f"- 去重: L1确定重复 {l1_count} | L2高置信版本 {l2_count} | L3疑似版本 {l3_count}")
    lines.append(f"- 敏感预扫描命中: {len(prescan_hits)}")
    lines.append(f"- 全文敏感扫描命中: {len(text_hits)}")
    
    pending = [item for item in review_items if item.get("status") in {None, "pending"}]
    blocked = [item for item in review_items if item.get("status") == "blocked"]
    lines.append(f"- Pending review: {len(pending)}  |  Blocked: {len(blocked)}")
    lines.append("")
    
    metrics = {
        "files_total": len(files),
        "metadata_records": len(metadata),
        "duplicate_l1": l1_count,
        "duplicate_l2": l2_count,
        "duplicate_l3": l3_count,
        "sensitive_hits": len(prescan_hits) + len(text_hits),
        "pending_review_items": len(pending),
        "blocked_items": len(blocked),
    }
    return "\n".join(lines), metrics, warnings


def _cluster_by_keywords(items: list[dict], max_clusters: int = 6) -> list[tuple[str, list[dict]]]:
    """Group items by keyword overlap in summaries. Returns [(label, items), ...]."""
    if len(items) <= 3:
        return [("所有文件", items)]
    
    # Extract keywords from summaries
    import re
    keyword_sets = []
    for item in items:
        summary = item.get("summary", "") + " " + " ".join(item.get("tags", []) if isinstance(item.get("tags"), list) else [])
        words = set(re.findall(r'[\u4e00-\u9fffA-Za-z]{2,}', summary.lower()))
        keyword_sets.append(words)
    
    # Simple clustering: find items with shared keywords
    clusters = []
    assigned = set()
    for i, item in enumerate(items):
        if i in assigned:
            continue
        cluster = [item]
        assigned.add(i)
        for j in range(i+1, len(items)):
            if j in assigned:
                continue
            overlap = keyword_sets[i] & keyword_sets[j]
            if len(overlap) >= 3:
                cluster.append(items[j])
                assigned.add(j)
        clusters.append(cluster)
        if len(clusters) >= max_clusters:
            break
    
    # Add remaining unassigned items to "其他"
    remaining = [items[i] for i in range(len(items)) if i not in assigned]
    if remaining:
        if len(clusters) < max_clusters:
            clusters.append(remaining)
        else:
            clusters[-1].extend(remaining)
    
    # Label each cluster by top keywords
    result = []
    for cluster in clusters:
        # Find common keywords
        all_words = Counter()
        for item in cluster:
            summary = item.get("summary", "")
            words = re.findall(r'[\u4e00-\u9fffA-Za-z]{2,}', summary.lower())
            all_words.update(set(words))
        top_words = [w for w, _ in all_words.most_common(3)]
        label = " / ".join(top_words) if top_words else "其他"
        result.append((label, cluster))
    
    return result



if __name__ == "__main__":
    raise SystemExit(main())
