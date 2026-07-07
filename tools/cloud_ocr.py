#!/usr/bin/env python3
"""Cloud OCR: extract text from scanned pages using SiliconFlow PaddleOCR-VL-1.5.

Uses your existing SiliconFlow API key. No additional account needed.
Cost: ~1300 tokens/page. Within free tier for typical use.

Usage:
    python3 tools/cloud_ocr.py --workspace <ws>
"""

from __future__ import annotations

import argparse
import base64
import json
import os as _os
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.io_utils import read_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "cloud_ocr.py"
STAGE_ID = "stage_3_ocr"
OCR_MODEL = "PaddlePaddle/PaddleOCR-VL-1.5"
SILICONFLOW_URL = "https://api.siliconflow.cn/v1/chat/completions"


def get_api_key() -> str:
    """Get SiliconFlow API key from env or workspace .env."""
    key = _os.environ.get("SILICONFLOW_API_KEY", "")
    if key:
        return key
    # Try loading from profile .env
    env_path = Path.home() / ".hermes" / "profiles" / "kb_engineer" / ".env"
    if env_path.exists():
        for line in env_path.read_text().splitlines():
            if line.startswith("SILICONFLOW_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    # Try workspace .env
    cwd_env = Path.cwd() / ".env"
    if cwd_env.exists():
        for line in cwd_env.read_text().splitlines():
            if line.startswith("SILICONFLOW_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def ocr_page(image_path: str, api_key: str) -> str:
    """OCR a single image using SiliconFlow PaddleOCR-VL."""
    with open(image_path, "rb") as f:
        img_b64 = base64.b64encode(f.read()).decode()

    body = json.dumps({
        "model": OCR_MODEL,
        "messages": [{
            "role": "user",
            "content": [
                {"type": "text", "text": "OCR this image. Output ALL text exactly as it appears, preserve formatting and line breaks."},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{img_b64}"}}
            ]
        }],
        "max_tokens": 2000,
    }).encode()

    req = urllib.request.Request(
        SILICONFLOW_URL,
        data=body,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read())

    if "choices" not in data:
        raise RuntimeError(f"API error: {data}")

    return data["choices"][0]["message"]["content"].strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="OCR scanned pages using SiliconFlow PaddleOCR-VL.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--api-key", help="SiliconFlow API key (or set SILICONFLOW_API_KEY env)")
    parser.add_argument("--max-pages", type=int, help="Limit for testing")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    api_key = args.api_key or get_api_key()
    if not api_key:
        print("❌ SiliconFlow API key not found.", file=sys.stderr)
        print("   Set --api-key or SILICONFLOW_API_KEY env.", file=sys.stderr)
        return 1

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)

    try:
        result = run_ocr(workspace, api_key, max_pages=args.max_pages, dry_run=args.dry_run)
        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="success_with_warnings" if result.get("warnings") else "success",
            input_paths=[str(workspace_join(workspace, "parsed/pages"))],
            output_paths=[str(workspace_join(workspace, "parsed/pages"))],
            metrics=result.get("metrics", {}),
            warnings=result.get("warnings", []),
            errors=result.get("errors", []),
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        output = build_tool_result(
            tool_name=TOOL_NAME, stage_id=STAGE_ID, started_at=started_at,
            status="failed", errors=[{"message": str(exc)}], error_code="CLOUD_OCR_FAILED",
        )
        safe_log_tool_result(workspace, output)
        print(json.dumps(output, ensure_ascii=False, indent=2))
        return 1


def run_ocr(workspace: Path, api_key: str, *, max_pages: int | None = None, dry_run: bool = False) -> dict:
    """OCR all vision-required pages."""
    pages_dir = workspace_join(workspace, "parsed/pages")

    if not pages_dir.exists():
        return {"metrics": {"total_pages": 0}, "warnings": ["No pages directory"]}

    # Collect pages that need OCR
    to_process = []
    for pf in sorted(pages_dir.iterdir()):
        if not pf.suffix == ".jsonl":
            continue
        try:
            data = json.loads(pf.read_text(encoding="utf-8"))
        except Exception:
            continue
        if not data.get("requires_vision"):
            continue
        # Skip if already has text
        if data.get("text", "").strip() and len(data.get("text", "").strip()) > 50:
            continue
        img = data.get("image_path", "")
        if not img or not _os.path.exists(img):
            continue
        # Skip tiny images (likely icons, not text)
        if _os.path.getsize(img) < 10000:
            continue
        to_process.append((pf, data, img))

    if max_pages:
        to_process = to_process[:max_pages]

    total = len(to_process)
    print(f"Pages to OCR: {total}  |  Model: {OCR_MODEL}", flush=True)
    if total == 0:
        return {"metrics": {"total_pages": 0, "ocr_success": 0}, "warnings": ["No pages to OCR"]}

    ocr_success = 0
    ocr_failed = 0
    total_tokens = 0
    warnings = []
    errors = []
    t0 = time.time()

    for idx, (page_file, data, image_path) in enumerate(to_process):
        try:
            text = ocr_page(image_path, api_key)
            if text and len(text) > 5:
                if not dry_run:
                    data["text"] = text
                    data["parse_status"] = "ocr_completed"
                    data["parser"] = "paddleocr-vl-siliconflow"
                    data["parse_quality_score"] = min(1.0, len(text) / 1000)
                    page_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                ocr_success += 1
                total_tokens += len(text) // 2 + 1283  # rough estimate
            else:
                ocr_failed += 1
        except Exception as e:
            ocr_failed += 1
            errors.append({"file": str(page_file), "error": str(e)[:200]})

        done = idx + 1
        if done % 20 == 0 or done == total:
            elapsed = time.time() - t0
            rate = done / elapsed if elapsed > 0 else 0
            eta = (total - done) / rate if rate > 0 else 0
            print(f"  [{done}/{total}] {done/total*100:.0f}% | ok={ocr_success} fail={ocr_failed} | {rate:.1f}/s | ETA {eta/60:.0f}min", flush=True)

    metrics = {
        "total_pages": total,
        "ocr_success": ocr_success,
        "ocr_failed": ocr_failed,
        "estimated_tokens": total_tokens,
        "duration_s": round(time.time() - t0, 1),
    }

    return {"metrics": metrics, "warnings": warnings, "errors": errors}


if __name__ == "__main__":
    raise SystemExit(main())
