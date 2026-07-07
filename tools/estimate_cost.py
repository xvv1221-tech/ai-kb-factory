#!/usr/bin/env python3
"""Estimate v0.5a ingestion cost from file inventory without LLM calls."""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.inventory_utils import load_inventory
from kb_harness.io_utils import read_json, write_json
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "estimate_cost.py"
STAGE_ID = "stage_1_prescan"


def main() -> int:
    parser = argparse.ArgumentParser(description="Estimate parsing and LLM governance cost from file_inventory.json.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--strategy", default="stratified", choices=["stratified"])
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    output_paths = [
        str(workspace_join(workspace, "cost_estimate.json")),
        str(workspace_join(workspace, "cost_estimate.md")),
    ]
    try:
        if not workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {workspace}")
        inventory = load_inventory(workspace)
        files = inventory.get("files", [])
        
        # Post-parse adjustment: count actually parsed files for more accurate estimate
        parsed_pages_dir = workspace_join(workspace, "parsed/pages")
        parsed_count = 0
        if parsed_pages_dir.exists():
            parsed_count = len(list(parsed_pages_dir.iterdir()))
            if parsed_count > 0:
                # Count files with actual text content (>100 bytes)
                parsed_with_text = 0
                for pf in parsed_pages_dir.iterdir():
                    if pf.is_file() and pf.stat().st_size > 100:
                        parsed_with_text += 1
                parsed_count = parsed_with_text
        thresholds = read_json(REPO_ROOT / "configs/thresholds.json", default={}) or {}
        estimate = build_estimate(files, thresholds=thresholds, strategy=args.strategy)
        if parsed_count > 0:
            supported_total = estimate["summary"].get("files_supported", len(files))
            ratio = parsed_count / max(supported_total, 1)
            estimate["post_parse_estimate"] = {
                "parsed_files_with_text": parsed_count,
                "original_supported_estimate": supported_total,
                "adjustment_ratio": round(ratio, 3),
                "note": f"Based on actual parsed text files ({parsed_count}/{supported_total} = {ratio:.0%}). Original estimate assumed all supported files would parse."
            }
            # Adjust token/cost estimates proportionally
            for key in ["estimated_tokens", "estimated_llm_calls"]:
                if key in estimate["summary"]:
                    estimate["summary"][f"adjusted_{key}"] = int(estimate["summary"][key] * ratio)
        warnings = list(estimate["warnings"])

        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=[str(workspace_join(workspace, "file_inventory.json"))],
                output_paths=[],
                metrics={**estimate["summary"], "dry_run": True},
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_json(workspace_join(workspace, "cost_estimate.json"), estimate)
        workspace_join(workspace, "cost_estimate.md").write_text(render_markdown(estimate), encoding="utf-8")

        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[str(workspace_join(workspace, "file_inventory.json"))],
            output_paths=output_paths,
            metrics=estimate["summary"],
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
            error_code="ESTIMATE_COST_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def build_estimate(files: list[dict[str, Any]], *, thresholds: dict[str, Any], strategy: str) -> dict[str, Any]:
    supported_files = [item for item in files if item.get("status") == "supported"]
    strata: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in supported_files:
        size = int(item.get("file_size", item.get("size", 0)) or 0)
        if size <= 1_000_000:
            strata["small"].append(item)
        elif size <= 10_000_000:
            strata["medium"].append(item)
        else:
            strata["large"].append(item)

    stratum_stats = {}
    total_size = sum(int(item.get("file_size", item.get("size", 0)) or 0) for item in supported_files)
    total_pages = sum(estimate_pages(item) for item in supported_files)
    total_tokens = sum(estimate_tokens(item) for item in supported_files)
    for name in ["small", "medium", "large"]:
        items = strata.get(name, [])
        sizes = [int(item.get("file_size", item.get("size", 0)) or 0) for item in items]
        samples = items[: min(3, len(items))]
        stratum_stats[name] = {
            "file_count": len(items),
            "total_size_bytes": sum(sizes),
            "avg_size_bytes": int(statistics.mean(sizes)) if sizes else 0,
            "sample_file_ids": [item.get("file_id") for item in samples],
        }

    cost_tiers = {
        "low": estimate_cost(total_tokens, input_per_1k=0.0005, output_per_1k=0.0015),
        "medium": estimate_cost(total_tokens, input_per_1k=0.002, output_per_1k=0.006),
        "high": estimate_cost(total_tokens, input_per_1k=0.01, output_per_1k=0.03),
    }
    warnings: list[str] = []
    max_file_size_mb = float(thresholds.get("max_file_size_mb_without_review", 50))
    max_calls = int(thresholds.get("max_llm_calls_per_workspace", 200))
    large_files = [
        item.get("relative_path")
        for item in supported_files
        if int(item.get("file_size", item.get("size", 0)) or 0) > max_file_size_mb * 1024 * 1024
    ]
    if large_files:
        warnings.append(f"{len(large_files)} files exceed {max_file_size_mb:g}MB and should be reviewed before parsing")
    if len(supported_files) > max_calls:
        warnings.append(f"estimated LLM calls may exceed configured cap: files={len(supported_files)}, cap={max_calls}")
    if total_tokens > int(thresholds.get("max_estimated_tokens_without_review", 1_000_000)):
        warnings.append("estimated tokens exceed review threshold")

    return {
        "schema_version": "0.1.0",
        "generated_at": utc_now(),
        "strategy": strategy,
        "summary": {
            "files_total": len(files),
            "files_supported": len(supported_files),
            "total_size_bytes": total_size,
            "estimated_pages": total_pages,
            "estimated_tokens": total_tokens,
            "estimated_llm_calls": len(supported_files),
        },
        "strata": stratum_stats,
        "cost_tiers_usd": cost_tiers,
        "warnings": warnings,
    }


def estimate_pages(item: dict[str, Any]) -> int:
    size = int(item.get("file_size", item.get("size", 0)) or 0)
    extension = str(item.get("extension", "")).lower()
    if extension == ".pdf":
        return max(1, math.ceil(size / 100_000))
    if extension in {".xlsx", ".pptx"}:
        return max(1, math.ceil(size / 80_000))
    return max(1, math.ceil(size / 2_500))


def estimate_tokens(item: dict[str, Any]) -> int:
    size = int(item.get("file_size", item.get("size", 0)) or 0)
    extension = str(item.get("extension", "")).lower()
    multiplier = 0.35 if extension in {".txt", ".md"} else 0.55
    return max(200, int(size * multiplier))


def estimate_cost(tokens: int, *, input_per_1k: float, output_per_1k: float) -> dict[str, float]:
    input_cost = tokens / 1000 * input_per_1k
    output_cost = tokens * 0.25 / 1000 * output_per_1k
    return {
        "input": round(input_cost, 4),
        "output": round(output_cost, 4),
        "total": round(input_cost + output_cost, 4),
    }


def render_markdown(estimate: dict[str, Any]) -> str:
    summary = estimate["summary"]
    lines = [
        "# Cost Estimate",
        "",
        f"- Generated at: {estimate['generated_at']}",
        f"- Strategy: {estimate['strategy']}",
        f"- Files total: {summary['files_total']}",
        f"- Supported files: {summary['files_supported']}",
        f"- Total size bytes: {summary['total_size_bytes']}",
        f"- Estimated pages: {summary['estimated_pages']}",
        f"- Estimated tokens: {summary['estimated_tokens']}",
        f"- Estimated LLM calls: {summary['estimated_llm_calls']}",
        "",
        "## Cost Tiers (USD)",
        "",
        "| Tier | Input | Output | Total |",
        "| --- | ---: | ---: | ---: |",
    ]
    for tier, values in estimate["cost_tiers_usd"].items():
        lines.append(f"| {tier} | {values['input']} | {values['output']} | {values['total']} |")
    lines.extend(["", "## Warnings"])
    if estimate["warnings"]:
        lines.extend(f"- {warning}" for warning in estimate["warnings"])
    else:
        lines.append("- None")
    lines.append("")
    return "\n".join(lines)


if __name__ == "__main__":
    raise SystemExit(main())
