#!/usr/bin/env python3
"""Build contextual chunks from parsed pages."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.inventory_utils import inventory_by_file_id
from kb_harness.io_utils import read_jsonl, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.text_utils import split_text
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "build_contextual_chunks.py"
STAGE_ID = "stage_7_chunk"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build 500-character contextual chunks with 50-character overlap.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--chunk-size", type=int, default=500)
    parser.add_argument("--overlap", type=int, default=50)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    output_path = workspace_join(workspace, "chunks/chunks.jsonl")
    try:
        if not workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {workspace}")
        chunks = build_chunks(workspace, chunk_size=args.chunk_size, overlap=args.overlap)
        warnings = []
        if not chunks:
            warnings.append("no chunks generated from parsed pages")

        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=[str(workspace_join(workspace, "parsed/pages"))],
                output_paths=[],
                metrics={"chunks": len(chunks), "dry_run": True},
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_jsonl(output_path, chunks)
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[str(workspace_join(workspace, "parsed/pages")), str(workspace_join(workspace, "metadata/file_metadata.jsonl"))],
            output_paths=[str(output_path)],
            metrics={"chunks": len(chunks), "chunk_size": args.chunk_size, "overlap": args.overlap},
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
            input_paths=[str(workspace_join(workspace, "parsed/pages"))],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="BUILD_CHUNKS_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def build_chunks(workspace: Path, *, chunk_size: int, overlap: int) -> list[dict[str, Any]]:
    metadata_by_file = {item.get("file_id"): item for item in read_jsonl(workspace_join(workspace, "metadata/file_metadata.jsonl"))}
    inventory = inventory_by_file_id(workspace)
    chunks: list[dict[str, Any]] = []
    for page_file in sorted(workspace_join(workspace, "parsed/pages").glob("*.jsonl")):
        for page in read_jsonl(page_file):
            text = str(page.get("text", ""))
            if not text.strip():
                continue
            file_id = str(page.get("file_id"))
            metadata = metadata_by_file.get(file_id, {})
            inventory_item = inventory.get(file_id, {})
            category = metadata.get("category") or "unknown"
            tags = metadata.get("tags") if isinstance(metadata.get("tags"), list) else []
            source_file = page.get("source_file") or inventory_item.get("source_path")
            page_no = page.get("page_no", page.get("sheet_name", 1))
            for index, part in enumerate(split_text(text, chunk_size=chunk_size, overlap=overlap), start=1):
                context_header = f"{category} | {inventory_item.get('relative_path') or Path(str(source_file)).name} | page {page_no}"
                chunk_text = str(part["text"])
                source_ref = f"{file_id}:page:{page_no}:chunk:{index}"
                chunks.append(
                    {
                        "chunk_id": stable_chunk_id(file_id, page_no, index, chunk_text),
                        "file_id": file_id,
                        "source_file": source_file,
                        "source_ref": source_ref,
                        "page_no": page_no,
                        "category": category,
                        "tags": tags,
                        "context_header": context_header,
                        "text": f"{context_header}\n{chunk_text}",
                        "chunk_text": chunk_text,
                        "char_start": part["char_start"],
                        "char_end": part["char_end"],
                        "created_at": utc_now(),
                    }
                )
    return chunks


def stable_chunk_id(file_id: str, page_no: Any, index: int, text: str) -> str:
    digest = hashlib.sha256(f"{file_id}|{page_no}|{index}|{text[:80]}".encode("utf-8")).hexdigest()[:16]
    return f"chunk_{digest}"


if __name__ == "__main__":
    raise SystemExit(main())
