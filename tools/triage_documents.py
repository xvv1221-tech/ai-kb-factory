#!/usr/bin/env python3
"""Pre-governance triage: comprehensive file inventory for human review.

Analyzes all scanned files and produces a triage report covering:
1. File type distribution (docx/pdf/xlsx/png/dwg/...)
2. Quality assessment (parseable, OCR-needed, corrupted, empty, garbage)
3. Duplicate groups with L1-L4 grading and recommended actions
4. Unreadable/binary/corrupt files
5. Image breakdown (screenshots vs photos vs scanned documents)
6. Estimated governance cost
7. Human action items (what to delete/skip/OCR/review)

Output:
    review/triage_report.md  -- human-readable Markdown
    review/triage_data.json  -- machine-readable for tools
"""

from __future__ import annotations

import argparse, hashlib, json, os, re, sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.io_utils import read_jsonl, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "triage_documents.py"
STAGE_ID = "stage_triage"

# File categories
TEXT_FORMATS = {".txt", ".md", ".csv", ".log", ".json", ".xml", ".html", ".yaml", ".yml", ".py", ".js", ".ts", ".sh", ".bat", ".ini", ".cfg", ".toml"}
DOC_FORMATS = {".docx", ".doc", ".pdf", ".pptx", ".ppt", ".xlsx", ".xls", ".odt", ".ods", ".odp"}
IMAGE_FORMATS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".tiff", ".tif", ".webp", ".svg", ".ico"}
CAD_FORMATS = {".dwg", ".dxf", ".step", ".stp", ".iges", ".igs", ".stl", ".obj", ".3mf", ".prt", ".asm", ".sldprt", ".sldasm", ".catpart", ".catproduct"}
UNREADABLE_FORMATS = {".exe", ".dll", ".bin", ".dat", ".db", ".sqlite", ".mp3", ".mp4", ".wav", ".avi", ".mov", ".zip", ".rar", ".7z", ".tar", ".gz", ".iso", ".msi", ".pdb", ".pak"}

# Text quality patterns
GARBAGE_PATTERNS = [
    re.compile(rb'[\x00-\x08\x0b\x0c\x0e-\x1f]{100,}'),  # binary control chars
    re.compile(rb'(?:\?{10,}|\xEF\xBF\xBD{10,})'),  # long runs of ? or replacement chars
    re.compile(rb'[\x80-\xFF]{200,}'),  # non-UTF8 dominant
]
EMPTY_THRESHOLD = 50  # bytes


def _hash_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(8192), b''):
            h.update(chunk)
    return h.hexdigest()


def _check_text_quality(path: str) -> dict:
    """Quick quality assessment without full parsing."""
    try:
        size = os.path.getsize(path)
        if size < EMPTY_THRESHOLD:
            return {"quality": "empty", "size": size}
        
        with open(path, 'rb') as f:
            head = f.read(4096)
        
        # Check for binary/garbage
        for pat in GARBAGE_PATTERNS:
            if pat.search(head):
                return {"quality": "binary_garbage", "size": size}
        
        # Check if valid UTF-8
        try:
            head.decode('utf-8')
            return {"quality": "text_readable", "size": size}
        except UnicodeDecodeError:
            return {"quality": "binary", "size": size}
    except Exception:
        return {"quality": "error", "size": 0}


def _is_image_file(path: str) -> dict | None:
    """Classify image type without full OCR."""
    ext = Path(path).suffix.lower()
    if ext not in IMAGE_FORMATS:
        return None
    
    size = os.path.getsize(path)
    name = Path(path).name.lower()
    
    # Heuristic classification
    if any(kw in name for kw in ["扫描", "scan", "scanned", "ocr", "page-"]):
        img_type = "scanned_document"
    elif any(kw in name for kw in ["截图", "screenshot", "screen", "snip", "capture"]):
        img_type = "screenshot"
    elif size < 50_000:
        img_type = "small_image"
    else:
        img_type = "image"
    
    return {"type": img_type, "size": size, "ext": ext}


def triage(workspace: Path) -> dict:
    inventory_path = workspace_join(workspace, "file_inventory.json")
    dup_report_path = workspace_join(workspace, "review/duplicate_report.jsonl")
    
    if not inventory_path.exists():
        return {"metrics": {}, "warnings": ["No file_inventory.json"], "errors": ["STAGE_2_REQUIRED"]}
    
    inventory = json.loads(inventory_path.read_text())
    files = inventory.get("files", [])
    if not files:
        return {"metrics": {}, "warnings": ["No files in inventory"]}
    
    # Stats containers
    by_ext: dict[str, list] = defaultdict(list)
    by_quality: dict[str, list] = defaultdict(list)
    images: list[dict] = []
    cad_files: list[str] = []
    unreadable: list[str] = []
    duplicates: list[dict] = []
    
    total_size = 0
    
    for f in files:
        path = f.get("path", f.get("relative_path", ""))
        if not path:
            continue
        
        ext = Path(path).suffix.lower()
        abs_path = os.path.join(inventory.get("source_path", ""), path) if not os.path.isabs(path) else path
        
        if os.path.exists(abs_path):
            size = os.path.getsize(abs_path)
            total_size += size
        else:
            size = f.get("size", 0)
            total_size += size
        
        by_ext[ext].append({"path": path, "size": size})
        
        # Quality check
        if ext in CAD_FORMATS:
            cad_files.append(path)
        elif ext in UNREADABLE_FORMATS:
            unreadable.append(path)
        elif ext in IMAGE_FORMATS:
            img_info = _is_image_file(abs_path) if os.path.exists(abs_path) else None
            if img_info:
                images.append({"path": path, **img_info})
            by_quality[ext].append({"path": path, "quality": "image"})
        elif os.path.exists(abs_path) and ext not in {".pdf"}:
            q = _check_text_quality(abs_path)
            by_quality[q["quality"]].append({"path": path, **q})
        else:
            by_quality["pending_parse"].append({"path": path})
    
    # Duplicate summary
    if dup_report_path.exists():
        dup_records = read_jsonl(dup_report_path)
        for r in dup_records:
            level = r.get("level", "L4")
            duplicates.append({
                "file": r.get("file", ""),
                "duplicate_of": r.get("duplicate_of", ""),
                "level": level,
                "action": r.get("action", ""),
            })
    
    # Image breakdown
    img_types = Counter(i["type"] for i in images)
    img_by_ext = Counter(Path(i["path"]).suffix.lower() for i in images)
    
    # Duplicate summary
    dup_levels = Counter(d["level"] for d in duplicates)
    
    # Estimate cost
    governable = [f for f in files if Path(f.get("path","")).suffix.lower() not in (CAD_FORMATS | UNREADABLE_FORMATS)]
    est_govern = len(governable) - dup_levels.get("L1", 0) - dup_levels.get("L2", 0)
    est_cost = est_govern * 0.00015
    
    return {
        "metrics": {
            "total_files": len(files),
            "total_size_mb": round(total_size / (1024*1024), 1),
            "unique_extensions": len(by_ext),
            "text_files": sum(len(v) for k,v in by_ext.items() if k in TEXT_FORMATS),
            "doc_files": sum(len(v) for k,v in by_ext.items() if k in DOC_FORMATS),
            "image_files": len(images),
            "cad_files": len(cad_files),
            "unreadable_files": len(unreadable),
            "empty_files": len(by_quality.get("empty", [])),
            "binary_garbage_files": len(by_quality.get("binary_garbage", [])),
            "binary_files": len(by_quality.get("binary", [])),
            "duplicates_L1_sha256": dup_levels.get("L1", 0),
            "duplicates_L2_version": dup_levels.get("L2", 0),
            "duplicates_L3_suspected": dup_levels.get("L3", 0),
            "governable_estimate": est_govern,
            "estimated_cost_usd": round(est_cost, 2),
            "image_breakdown": dict(img_types),
            "image_formats": dict(img_by_ext),
        },
        "warnings": [],
        "errors": [],
    }


def _gen_report(result: dict, workspace: Path) -> str:
    m = result["metrics"]
    
    lines = []
    lines.append("# 资料盘点报告\n")
    lines.append(f"**{m['total_files']} 个文件** | {m['total_size_mb']} MB | {m['unique_extensions']} 种格式\n")
    
    # 1. File type breakdown
    lines.append("## 一、文件类型分布\n")
    lines.append(f"| 类别 | 数量 | 占比 |")
    lines.append(f"|------|------|------|")
    lines.append(f"| 📝 文本文档 (.txt/.md/.json...) | {m['text_files']} | {m['text_files']/m['total_files']*100:.0f}% |")
    lines.append(f"| 📄 Office/PDF (.docx/.pdf/.xlsx...) | {m['doc_files']} | {m['doc_files']/m['total_files']*100:.0f}% |")
    lines.append(f"| 🖼️ 图片 (.png/.jpg/...) | {m['image_files']} | {m['image_files']/m['total_files']*100:.0f}% |")
    lines.append(f"| 📐 CAD 图纸 (.dwg/.dxf/.step...) | {m['cad_files']} | {m['cad_files']/m['total_files']*100:.0f}% |")
    lines.append(f"| ❌ 不可读 (.exe/.zip/.mp4...) | {m['unreadable_files']} | {m['unreadable_files']/m['total_files']*100:.0f}% |")
    
    # 2. Quality issues
    lines.append("\n## 二、质量问题\n")
    lines.append(f"| 问题 | 数量 | 处理建议 |")
    lines.append(f"|------|------|----------|")
    lines.append(f"| 空文件 (<50B) | {m['empty_files']} | 🔴 建议删除 |")
    lines.append(f"| 乱码/二进制垃圾 | {m['binary_garbage_files']} | 🔴 建议删除 |")
    lines.append(f"| 二进制非文本 | {m['binary_files']} | ⚠️ 人工判断 |")
    
    # 3. Duplicates
    lines.append("\n## 三、重复文件\n")
    lines.append(f"| 级别 | 判定 | 数量 | 建议动作 |")
    lines.append(f"|------|------|------|----------|")
    lines.append(f"| L1 确定重复 (sha256) | 内容完全相同 | {m['duplicates_L1_sha256']} | 🔴 可直接删除 |")
    lines.append(f"| L2 高置信版本 | 同名+大小相近 | {m['duplicates_L2_version']} | 🟡 保留最新，删旧版 |")
    lines.append(f"| L3 疑似版本 | 文件名相似 | {m['duplicates_L3_suspected']} | ⚠️ 需人工确认 |")
    
    # 4. Images
    lines.append("\n## 四、图片详情\n")
    ib = m.get("image_breakdown", {})
    for t, c in sorted(ib.items(), key=lambda x: x[1], reverse=True):
        lines.append(f"- **{t}**: {c} 张")
    if m.get("image_formats"):
        lines.append(f"\n格式: {', '.join(f'{k}({v})' for k,v in sorted(m['image_formats'].items(),key=lambda x:x[1],reverse=True)[:5])}")
    
    # 5. Cost estimate
    lines.append("\n## 五、治理成本预估\n")
    lines.append(f"- 可治理文件: **{m['governable_estimate']}** 个（去除 CAD/不可读/L1 L2 重复）")
    lines.append(f"- 预估 API 费用: **${m['estimated_cost_usd']:.2f}** (DeepSeek 约 {m['governable_estimate']} 次调用)")
    lines.append(f"- 预估耗时: **{max(1, m['governable_estimate']//9)} 分钟** (DeepSeek 限速 ~9/min)")
    
    # 6. Action items
    lines.append("\n## 六、人工审核清单\n")
    items = []
    if m['empty_files'] > 0:
        items.append(f"- [ ] 删除 {m['empty_files']} 个空文件")
    if m['binary_garbage_files'] > 0:
        items.append(f"- [ ] 删除 {m['binary_garbage_files']} 个乱码文件")
    if m['duplicates_L1_sha256'] > 0:
        items.append(f"- [ ] 确认删除 {m['duplicates_L1_sha256']} 个 L1 重复文件")
    if m['duplicates_L2_version'] > 0:
        items.append(f"- [ ] 确认保留最新版，删除 {m['duplicates_L2_version']} 个旧版本")
    if m['duplicates_L3_suspected'] > 0:
        items.append(f"- [ ] 人工判断 {m['duplicates_L3_suspected']} 个疑似重复")
    if m['cad_files'] > 0:
        items.append(f"- [ ] 决定 {m['cad_files']} 个 CAD 图纸：跳过 / 解析元数据 / 手动标注")
    if m['image_files'] > 0:
        items.append(f"- [ ] 决定 {m['image_files']} 张图片：全部 OCR / 跳过 / 抽样 OCR")
    if m['unreadable_files'] > 0:
        items.append(f"- [ ] 确认 {m['unreadable_files']} 个不可读文件应跳过")
    
    for item in items:
        lines.append(item)
    
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Pre-governance triage report.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--output-md", default="review/triage_report.md")
    parser.add_argument("--output-json", default="review/triage_data.json")
    args = parser.parse_args()
    
    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    
    try:
        result = triage(workspace)
        
        # Generate report
        md_text = _gen_report(result, workspace)
        md_path = workspace_join(workspace, args.output_md)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(md_text)
        
        json_path = workspace_join(workspace, args.output_json)
        json_path.write_text(json.dumps(result, ensure_ascii=False, indent=2))
        
        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="success",
            input_paths=[str(workspace_join(workspace, "file_inventory.json"))],
            output_paths=[str(md_path), str(json_path)],
            metrics=result["metrics"],
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        print(f"\n✅ 报告: {md_path}")
        return 0
    except Exception as exc:
        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="failed", errors=[{"message": str(exc)}], error_code="TRIAGE_FAILED",
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
