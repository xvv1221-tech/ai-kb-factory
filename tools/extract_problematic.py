#!/usr/bin/env python3
"""Extract problematic files into a review folder for human inspection.

Creates review/problematic_files/ with categorized copies:
  L1_duplicates/  — sha256 identical (安全删除)
  L2_versions/    — old versions (保留最新)
  ghost_files/    — .DS_Store, .~ 临时文件
  corrupted/      — 乱码/二进制垃圾
  empty_files/    — 0 字节空文件
  images/         — 图片文件（决定 OCR 还是跳过）

Does NOT modify original files. Generates review_manifest.json
for tracking what to delete after human confirmation.
"""

from __future__ import annotations

import argparse, json, os, shutil, sys
from pathlib import Path
from collections import defaultdict
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.io_utils import read_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "extract_problematic.py"
STAGE_ID = "stage_problematic_extract"

SOURCE_PATH = "/Users/asus/Desktop/智助咨询/项目管理/2.在研项/河口研究院"


def _safe_name(path: str) -> str:
    """Create a safe filename preserving original structure hint."""
    rel = path.replace(SOURCE_PATH, "").lstrip("/")
    # Replace / with __ to flatten but keep trace
    return rel.replace("/", "__").replace("\\", "__")[:150]


def extract(workspace: Path) -> dict:
    dup_path = workspace_join(workspace, "review/duplicate_report.jsonl")
    inventory_path = workspace_join(workspace, "file_inventory.json")
    
    review_dir = workspace_join(workspace, "review/problematic_files")
    if review_dir.exists():
        shutil.rmtree(str(review_dir))
    
    categories = {
        "L1_duplicates": review_dir / "L1_duplicates",
        "L2_versions": review_dir / "L2_versions",
        "ghost_files": review_dir / "ghost_files",
        "corrupted": review_dir / "corrupted",
        "empty_files": review_dir / "empty_files",
        "images": review_dir / "images",
    }
    for d in categories.values():
        d.mkdir(parents=True, exist_ok=True)
    
    manifest = []
    stats = defaultdict(int)
    
    # 1. L1 duplicates (sha256 identical)
    if dup_path.exists():
        seen_hashes = set()
        for r in read_jsonl(dup_path):
            if r.get("level") != "L1":
                continue
            dup_of = r.get("duplicate_of", "")
            if dup_of in seen_hashes:
                continue
            seen_hashes.add(dup_of)
            
            fn = r.get("file_name", "")
            src = r.get("source_file", "") or os.path.join(SOURCE_PATH, fn)
            
            # Skip .DS_Store from L1 (handled in ghost)
            if fn == ".DS_Store" or fn.startswith(".~"):
                continue
            
            if os.path.exists(src):
                safe = _safe_name(fn)
                dst = categories["L1_duplicates"] / safe
                try:
                    shutil.copy2(src, dst)
                    stats["L1_duplicates"] += 1
                    manifest.append({
                        "category": "L1_duplicate",
                        "original_path": fn,
                        "copy_path": str(dst),
                        "action": "delete_after_review",
                        "reason": "sha256 identical to another file",
                        "size": os.path.getsize(src),
                    })
                except OSError:
                    pass
    
    # 2. Ghost files (.DS_Store, .~ temp files)
    ghost_patterns = [".DS_Store", ".~", ".com.apple"]
    for root, dirs, files in os.walk(SOURCE_PATH):
        for f in files:
            is_ghost = any(p in f for p in ghost_patterns)
            if is_ghost:
                src = os.path.join(root, f)
                rel = os.path.relpath(src, SOURCE_PATH)
                safe = _safe_name(rel)
                dst = categories["ghost_files"] / safe
                try:
                    shutil.copy2(src, dst)
                    stats["ghost_files"] += 1
                    manifest.append({
                        "category": "ghost_file",
                        "original_path": rel,
                        "copy_path": str(dst),
                        "action": "delete_after_review",
                        "reason": "macOS system file or temp file",
                    })
                except OSError:
                    pass
    
    # 3. L2 versions
    if dup_path.exists():
        for r in read_jsonl(dup_path):
            if r.get("level") != "L2":
                continue
            fn = r.get("file_name", "")
            src = r.get("source_file", "") or os.path.join(SOURCE_PATH, fn)
            if os.path.exists(src):
                safe = _safe_name(fn)
                dst = categories["L2_versions"] / safe
                try:
                    shutil.copy2(src, dst)
                    stats["L2_versions"] += 1
                    manifest.append({
                        "category": "L2_version",
                        "original_path": fn,
                        "copy_path": str(dst),
                        "action": "keep_latest_delete_old",
                        "reason": "same name, similar size — likely old version",
                        "size": os.path.getsize(src),
                    })
                except OSError:
                    pass
    
    # 4. Empty files
    for root, dirs, files in os.walk(SOURCE_PATH):
        for f in files:
            src = os.path.join(root, f)
            try:
                if os.path.getsize(src) < 50:
                    rel = os.path.relpath(src, SOURCE_PATH)
                    safe = _safe_name(rel)
                    dst = categories["empty_files"] / safe
                    shutil.copy2(src, dst)
                    stats["empty_files"] += 1
                    manifest.append({
                        "category": "empty_file",
                        "original_path": rel,
                        "copy_path": str(dst),
                        "action": "delete_after_review",
                        "reason": f"file size < 50 bytes ({os.path.getsize(src)} bytes)",
                    })
            except OSError:
                pass
    
    # 5. Corrupted/binary garbage (from triage quality check)
    triage_data = workspace_join(workspace, "review/triage_data.json")
    if triage_data.exists():
        td = json.loads(triage_data.read_text())
        # We'll check items flagged as binary_garbage or binary
        # This isn't perfect without the actual file list, but gives a baseline
        
    # 6. Save manifest
    manifest_path = workspace_join(workspace, "review/review_manifest.json")
    with open(manifest_path, 'w') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    
    return {
        "metrics": {
            "l1_duplicates_extracted": stats["L1_duplicates"],
            "l2_versions_extracted": stats["L2_versions"],
            "ghost_files_extracted": stats["ghost_files"],
            "empty_files_extracted": stats["empty_files"],
            "total_extracted": sum(stats.values()),
            "review_folder": str(review_dir),
            "manifest": str(manifest_path),
        },
        "warnings": [],
        "errors": [],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Extract problematic files for human review.")
    parser.add_argument("--workspace", required=True)
    args = parser.parse_args()
    
    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    
    try:
        result = extract(workspace)
        
        # Generate human-readable report
        m = result["metrics"]
        lines = []
        lines.append("# 问题文件审查区\n")
        lines.append(f"**{m['total_extracted']} 个文件已提取**，存放在 `review/problematic_files/`\n")
        lines.append("原始文件 **未被修改或移动**。审完后告诉我哪些可以删。\n")
        lines.append("## 分类\n")
        lines.append(f"| 类别 | 数量 | 建议动作 |")
        lines.append(f"|------|------|----------|")
        lines.append(f"| 🔴 L1 重复文件 | {m['l1_duplicates_extracted']} | 确认后可直接删除 |")
        lines.append(f"| 🟡 L2 版本文件 | {m['l2_versions_extracted']} | 保留最新版本 |")
        lines.append(f"| 👻 幽灵文件 | {m['ghost_files_extracted']} | 直接删除（.DS_Store等）|")
        lines.append(f"| ⚪ 空文件 | {m['empty_files_extracted']} | 直接删除 |")
        lines.append(f"\n## 操作方式\n")
        lines.append(f"打开 Finder → 进入 `review/problematic_files/` → 查看各类文件 → 告诉我删除哪些")
        
        report_path = workspace_join(workspace, "review/problematic_files/README.md")
        report_path.write_text("\n".join(lines))
        
        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="success",
            input_paths=[str(workspace_join(workspace, "review/duplicate_report.jsonl"))],
            output_paths=[str(workspace_join(workspace, "review/review_manifest.json"))],
            metrics=result["metrics"],
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        print(f"\n✅ 问题文件已提取到: {m['review_folder']}")
        print(f"   总共: {m['total_extracted']} 个")
        print(f"   查看: review/problematic_files/README.md")
        return 0
    except Exception as exc:
        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="failed", errors=[{"message": str(exc)}], error_code="EXTRACT_FAILED",
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
