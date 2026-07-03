#!/usr/bin/env python3
"""Build vector index from chunks using mock or OpenAI-compatible embeddings."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.embedding_gateway import EmbeddingGateway, RealEmbeddingRequiredError
from kb_harness.io_utils import read_jsonl, write_json, write_jsonl
from kb_harness.log_utils import safe_log_tool_result
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "build_vector_index.py"
STAGE_ID = "stage_8_baseline"


def parse_bool(value: str | bool | None) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "y", "on"}:
        return True
    if normalized in {"0", "false", "no", "n", "off"}:
        return False
    raise argparse.ArgumentTypeError(f"Expected true/false, got: {value}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Build vector index from chunks/chunks.jsonl.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--mode", choices=["mock", "real"], default=None, help="Embedding mode.")
    parser.add_argument("--embedding-mode", choices=["mock", "real", "gateway"], default=None, help="Backward-compatible alias.")
    parser.add_argument("--provider")
    parser.add_argument("--model")
    parser.add_argument("--dimensions", type=int, default=None)
    parser.add_argument("--require-real", type=parse_bool, default=False, help="Block instead of falling back when real embedding is unavailable.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    mode = args.mode or ("real" if args.embedding_mode == "gateway" else args.embedding_mode) or "mock"
    embeddings_path = workspace_join(workspace, "indexes/vector/embeddings.jsonl")
    manifest_path = workspace_join(workspace, "indexes/vector_manifest.json")

    try:
        if not workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {workspace}")
        chunks = read_jsonl(workspace_join(workspace, "chunks/chunks.jsonl"))
        gateway = EmbeddingGateway(
            workspace,
            mode=mode,
            provider=args.provider,
            model=args.model,
            dimensions=args.dimensions,
            require_real=args.require_real,
        )
        texts = [str(chunk.get("text", "")) for chunk in chunks]
        vectors = gateway.embed(texts, task_type="build_vector_index")
        embeddings = [
            {
                "chunk_id": chunk.get("chunk_id"),
                "file_id": chunk.get("file_id"),
                "source_ref": chunk.get("source_ref"),
                "vector": vector,
            }
            for chunk, vector in zip(chunks, vectors)
        ]
        dimension = len(vectors[0]) if vectors else gateway.dimensions
        manifest = {
            "schema_version": "0.1.0",
            "created_at": utc_now(),
            "index_id": f"{gateway.mode}_vector_v0_5a",
            "embedding_mode": gateway.mode,
            "requested_embedding_mode": gateway.requested_mode,
            "provider": gateway.provider,
            "model": gateway.model,
            "api_key_env": gateway.api_key_env,
            "vector_count": len(embeddings),
            "chunks_indexed": len(embeddings),
            "chunk_count": len(chunks),
            "embedded_chunk_count": len(embeddings),
            "failed_chunk_count": max(len(chunks) - len(embeddings), 0),
            "dimension": dimension,
            "embedding_dimensions": dimension,
            "fallback_used": gateway.fallback_used,
            "fallback_to_mock": gateway.fallback_to_mock,
            "require_real_embedding": gateway.require_real,
            "timeout_seconds": gateway.timeout_seconds,
            "max_retries": gateway.max_retries,
            "embedding_call_count": 1 if chunks else 0,
            "index_path": "indexes/vector/embeddings.jsonl",
        }
        warnings = []
        if not embeddings:
            warnings.append("no chunks available for indexing")
        if gateway.fallback_used:
            warnings.append("real embedding mode requested but config/API key missing or failed; fallback mock embedding used")

        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=[str(workspace_join(workspace, "chunks/chunks.jsonl"))],
                output_paths=[],
                metrics={
                    "chunks_indexed": len(embeddings),
                    "chunk_count": len(chunks),
                    "embedded_chunk_count": len(embeddings),
                    "failed_chunk_count": max(len(chunks) - len(embeddings), 0),
                    "embedding_mode": gateway.mode,
                    "requested_embedding_mode": gateway.requested_mode,
                    "fallback_used": gateway.fallback_used,
                    "dimension": dimension,
                    "dry_run": True,
                },
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_jsonl(embeddings_path, embeddings)
        write_json(manifest_path, manifest)
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[str(workspace_join(workspace, "chunks/chunks.jsonl"))],
            output_paths=[str(embeddings_path), str(manifest_path)],
            metrics={
                "chunks_indexed": len(embeddings),
                "chunk_count": len(chunks),
                "embedded_chunk_count": len(embeddings),
                "failed_chunk_count": max(len(chunks) - len(embeddings), 0),
                "embedding_mode": gateway.mode,
                "requested_embedding_mode": gateway.requested_mode,
                "fallback_used": gateway.fallback_used,
                "dimension": dimension,
            },
            warnings=warnings,
        )
        safe_log_tool_result(workspace, result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except RealEmbeddingRequiredError as exc:
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="blocked",
            input_paths=[str(workspace_join(workspace, "chunks/chunks.jsonl"))],
            output_paths=[],
            metrics={
                "embedding_mode": "blocked",
                "requested_embedding_mode": mode,
                "provider": args.provider,
                "require_real_embedding": args.require_real,
                "fallback_used": False,
            },
            errors=[{"message": str(exc)}],
            error_code="REAL_EMBEDDING_REQUIRED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2
    except Exception as exc:
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="failed",
            input_paths=[str(workspace_join(workspace, "chunks/chunks.jsonl"))],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="BUILD_VECTOR_INDEX_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
