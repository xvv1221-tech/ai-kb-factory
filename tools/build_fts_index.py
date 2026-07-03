#!/usr/bin/env python3
"""Build a SQLite FTS5 index from chunks/chunks.jsonl."""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.io_utils import read_jsonl, write_json
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.retrieval_utils import as_list, build_fts_search_text, chunk_text
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "build_fts_index.py"
STAGE_ID = "stage_8_baseline"


def main() -> int:
    parser = argparse.ArgumentParser(description="Build SQLite FTS5 index from chunks/chunks.jsonl.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    db_path = workspace_join(workspace, "indexes/fts/fts.sqlite")
    manifest_path = workspace_join(workspace, "indexes/fts_manifest.json")
    chunks_path = workspace_join(workspace, "chunks/chunks.jsonl")

    try:
        if not workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {workspace}")
        chunks = read_jsonl(chunks_path)
        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if not chunks else "success",
                input_paths=[str(chunks_path)],
                output_paths=[],
                metrics={"chunk_count": len(chunks), "indexed_count": len(chunks), "failed_count": 0, "dry_run": True},
                warnings=["no chunks available for indexing"] if not chunks else ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        manifest = build_index(db_path, chunks)
        write_json(manifest_path, manifest)
        warnings = []
        if manifest["indexed_count"] == 0:
            warnings.append("no chunks indexed")
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[str(chunks_path)],
            output_paths=[str(db_path), str(manifest_path)],
            metrics={
                "chunk_count": manifest["chunk_count"],
                "indexed_count": manifest["indexed_count"],
                "failed_count": manifest["failed_count"],
                "tokenizer": manifest["tokenizer"],
            },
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
            input_paths=[str(chunks_path)],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="BUILD_FTS_INDEX_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def build_index(db_path: Path, chunks: list[dict[str, Any]]) -> dict[str, Any]:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    if db_path.exists():
        db_path.unlink()
    tokenizer = "unicode61"
    failed = 0
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute(
            """
            CREATE VIRTUAL TABLE chunks_fts USING fts5(
              chunk_id UNINDEXED,
              content,
              context_header,
              source_file,
              file_id UNINDEXED,
              source_ref UNINDEXED,
              page_no UNINDEXED,
              category,
              tags,
              entities,
              search_text,
              tokenize='unicode61'
            )
            """
        )
        indexed = 0
        for chunk in chunks:
            try:
                conn.execute(
                    """
                    INSERT INTO chunks_fts (
                      chunk_id, content, context_header, source_file, file_id, source_ref,
                      page_no, category, tags, entities, search_text
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        chunk.get("chunk_id"),
                        chunk_text(chunk),
                        str(chunk.get("context_header") or ""),
                        str(chunk.get("source_file") or ""),
                        str(chunk.get("file_id") or ""),
                        str(chunk.get("source_ref") or ""),
                        chunk.get("page_no"),
                        str(chunk.get("category") or ""),
                        " ".join(str(item) for item in as_list(chunk.get("tags"))),
                        " ".join(str(item) for item in as_list(chunk.get("entities"))),
                        build_fts_search_text(chunk),
                    ),
                )
                indexed += 1
            except Exception:
                failed += 1
        conn.commit()
    return {
        "schema_version": "0.1.0",
        "created_at": utc_now(),
        "index_path": "indexes/fts/fts.sqlite",
        "chunk_count": len(chunks),
        "indexed_count": indexed,
        "failed_count": failed,
        "tokenizer": tokenizer,
        "fields": [
            "chunk_id",
            "content",
            "context_header",
            "source_file",
            "category",
            "tags",
            "entities",
            "search_text",
        ],
    }


if __name__ == "__main__":
    raise SystemExit(main())
