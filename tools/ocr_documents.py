#!/usr/bin/env python3
"""OCR tool: extract text from scanned/image pages using PaddleOCR.

Reads parsed/pages/ for files marked 'requires_vision', runs OCR,
writes extracted text back. Skips already-processed pages.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "ocr_documents.py"
STAGE_ID = "stage_3_ocr"


def main() -> int:
    parser = argparse.ArgumentParser(description="OCR scanned/image pages using PaddleOCR.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--max-pages", type=int, default=None, help="Limit pages for testing")
    parser.add_argument("--lang", default="ch", help="OCR language (ch/en)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    pages_dir = workspace_join(workspace, "parsed/pages")

    try:
        if not pages_dir.exists():
            raise FileNotFoundError(f"Pages directory not found: {pages_dir}")

        result = run_ocr(workspace, pages_dir, max_pages=args.max_pages, lang=args.lang, dry_run=args.dry_run)

        if args.dry_run:
            output = build_tool_result(
                tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
                status="success_with_warnings" if result["warnings"] else "success",
                input_paths=[str(pages_dir)],
                output_paths=[str(pages_dir)],
                metrics={**result["metrics"], "dry_run": True},
                warnings=result["warnings"] + ["dry-run: no files written"],
            )
            print(json.dumps(output, ensure_ascii=False, indent=2))
            return 0

        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="success_with_warnings" if result["warnings"] else "success",
            input_paths=[str(pages_dir)],
            output_paths=[str(pages_dir)],
            metrics=result["metrics"],
            warnings=result["warnings"],
            errors=result["errors"],
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0 if output["status"] == "success" else 1

    except Exception as exc:
        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="failed", input_paths=[str(pages_dir)], output_paths=[],
            errors=[{"message": str(exc)}], error_code="OCR_FAILED",
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 1


def run_ocr(workspace: Path, pages_dir: Path, *, max_pages: int | None = None, lang: str = "ch", dry_run: bool = False) -> dict:
    """OCR all pages marked as requires_vision. Returns {metrics, warnings, errors}."""
    
    # Lazy import PaddleOCR (slow first load)
    from paddleocr import PaddleOCR
    ocr = PaddleOCR(lang=lang, use_textline_orientation=True)

    # Find pages to process
    to_process = []
    for f in sorted(pages_dir.iterdir()):
        if not f.suffix == ".jsonl":
            continue
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        
        if data.get("parse_status") != "requires_vision":
            continue
        if data.get("text", "").strip() and len(data.get("text", "").strip()) > 10:
            continue  # already has text
        
        image_path = data.get("image_path", "")
        if not image_path or not Path(image_path).exists():
            continue
        
        to_process.append((f, data, image_path))

    if max_pages:
        to_process = to_process[:max_pages]

    total = len(to_process)
    print(f"Pages to OCR: {total}", flush=True)
    if total == 0:
        return {
            "metrics": {"total_pages": 0, "ocr_success": 0, "ocr_failed": 0, "ocr_skipped_missing_image": 0},
            "warnings": ["No pages require OCR"],
            "errors": [],
        }

    ocr_success = 0
    ocr_failed = 0
    ocr_skipped = 0
    warnings = []
    errors = []
    t0 = time.time()

    for idx, (page_file, data, image_path) in enumerate(to_process):
        try:
            result = ocr.ocr(image_path)
            
            # Extract all recognized text
            texts = []
            if result and result[0]:
                for line in result[0]:
                    if line and len(line) >= 2:
                        text = line[1][0] if isinstance(line[1], (list, tuple)) else str(line[1])
                        texts.append(text)
            
            extracted = "\n".join(texts).strip()
            
            if extracted:
                if not dry_run:
                    data["text"] = extracted
                    data["parse_status"] = "ocr_completed"
                    data["parser"] = "paddleocr"
                    data["parse_quality_score"] = min(1.0, len(extracted) / 500)  # rough quality score
                    page_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                ocr_success += 1
            else:
                ocr_failed += 1
                warnings.append(f"No text extracted: {Path(image_path).name}")

        except Exception as e:
            ocr_failed += 1
            errors.append({"file": str(page_file), "error": str(e)[:200]})

        # Progress
        done = idx + 1
        if done % 50 == 0 or done == total:
            elapsed = time.time() - t0
            rate = done / elapsed if elapsed > 0 else 0
            eta = (total - done) / rate if rate > 0 else 0
            print(f"  [{done}/{total}] {done/total*100:.0f}% | ok={ocr_success} fail={ocr_failed} | {rate:.1f}/s | ETA {eta/60:.0f}min", flush=True)

    metrics = {
        "total_pages": total,
        "ocr_success": ocr_success,
        "ocr_failed": ocr_failed,
        "ocr_skipped_missing_image": ocr_skipped,
        "duration_s": round(time.time() - t0, 1),
    }

    return {"metrics": metrics, "warnings": warnings, "errors": errors}


if __name__ == "__main__":
    raise SystemExit(main())
