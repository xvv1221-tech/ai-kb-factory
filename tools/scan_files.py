#!/usr/bin/env python3
"""Scan source files into a deterministic inventory without modifying them."""

from __future__ import annotations

import argparse
import fnmatch
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.inventory_utils import (
    SUPPORTED_EXTENSIONS,
    files_by_type,
    normalize_extension,
    parse_extension_filter,
    sha256_file,
    stable_file_id,
)
from kb_harness.io_utils import write_json
from kb_harness.log_utils import log_error_record, safe_log_tool_result
from kb_harness.path_utils import resolve_path, resolve_workspace, workspace_join
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "scan_files.py"
STAGE_ID = "stage_2_scan"


def main() -> int:
    parser = argparse.ArgumentParser(description="Recursively scan source files into file_inventory.json.")
    parser.add_argument("--workspace", required=True)
    parser.add_argument("--source-path", required=True)
    parser.add_argument("--include-ext", action="append", help="Comma-separated extension allowlist, e.g. md,txt,pdf.")
    parser.add_argument("--exclude-pattern", action="append", default=[], help="Glob pattern applied to relative paths.")
    parser.add_argument("--max-files", type=int, default=None, help="Limit the number of files scanned for small smoke runs.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    source_path = resolve_path(args.source_path)
    include_ext = parse_extension_filter(args.include_ext)
    output_paths = [
        str(workspace_join(workspace, "file_inventory.json")),
        str(workspace_join(workspace, "raw_files_manifest.json")),
    ]

    try:
        if not workspace.exists():
            raise FileNotFoundError(f"Workspace does not exist: {workspace}")
        if not source_path.exists() or not source_path.is_dir():
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="blocked",
                input_paths=[str(source_path)],
                output_paths=[],
                errors=[{"message": "source path does not exist or is not a directory", "path": str(source_path)}],
                error_code="SOURCE_PATH_UNAVAILABLE",
            )
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 2

        files, errors = scan_source(source_path, include_ext=include_ext, exclude_patterns=args.exclude_pattern, max_files=args.max_files)
        warnings = [f"{len(errors)} files could not be hashed or stat'ed"] if errors else []
        unsupported_count = sum(1 for item in files if item["status"] == "unsupported")
        if unsupported_count:
            warnings.append(f"{unsupported_count} unsupported files were marked and kept in inventory")

        inventory = {
            "schema_version": "0.1.0",
            "generated_at": utc_now(),
            "source_path": str(source_path),
            "supported_extensions": sorted(SUPPORTED_EXTENSIONS),
            "files_total": len(files),
            "files_supported": sum(1 for item in files if item["status"] == "supported"),
            "files_unsupported": unsupported_count,
            "files_by_type": files_by_type(files),
            "files": files,
            "items": files,
        }
        manifest = {
            "schema_version": "0.1.0",
            "generated_at": inventory["generated_at"],
            "source_path": str(source_path),
            "files": [
                {
                    "file_id": item["file_id"],
                    "source_path": item["source_path"],
                    "relative_path": item["relative_path"],
                    "sha256": item["sha256"],
                    "status": item["status"],
                }
                for item in files
            ],
        }

        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings" if warnings else "success",
                input_paths=[str(source_path)],
                output_paths=[],
                metrics={"files_total": len(files), "dry_run": True, "errors": len(errors)},
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        write_json(workspace_join(workspace, "file_inventory.json"), inventory)
        write_json(workspace_join(workspace, "raw_files_manifest.json"), manifest)
        for error in errors:
            log_error_record(workspace, {"tool_name": TOOL_NAME, "stage_id": STAGE_ID, **error})

        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[str(source_path)],
            output_paths=output_paths,
            metrics={
                "files_total": len(files),
                "files_supported": inventory["files_supported"],
                "files_unsupported": unsupported_count,
                "max_files": args.max_files,
                "scan_errors": len(errors),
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
            input_paths=[str(source_path)],
            output_paths=[],
            errors=[{"message": str(exc)}],
            error_code="SCAN_FILES_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def scan_source(
    source_path: Path,
    *,
    include_ext: set[str] | None,
    exclude_patterns: list[str],
    max_files: int | None = None,
) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    files: list[dict[str, object]] = []
    errors: list[dict[str, object]] = []
    for path in sorted(source_path.rglob("*")):
        if not path.is_file():
            continue
        relative_path = path.relative_to(source_path).as_posix()
        if _is_excluded(relative_path, exclude_patterns):
            continue
        extension = normalize_extension(path.suffix)
        if include_ext is not None and extension not in include_ext:
            continue
        if max_files is not None and len(files) >= max_files:
            break
        warnings: list[str] = []
        status = "supported" if extension in SUPPORTED_EXTENSIONS else "unsupported"
        if status == "unsupported":
            warnings.append(f"unsupported extension: {extension or '(none)'}")
        try:
            stat = path.stat()
            digest = sha256_file(path)
            item = {
                "file_id": stable_file_id(relative_path, digest),
                "source_path": str(path.resolve(strict=False)),
                "relative_path": relative_path,
                "file_name": path.name,
                "extension": extension,
                "file_size": stat.st_size,
                "size": stat.st_size,
                "modified_at": utc_now_from_timestamp(stat.st_mtime),
                "mtime": utc_now_from_timestamp(stat.st_mtime),
                "sha256": digest,
                "status": status,
                "warnings": warnings,
            }
            files.append(item)
        except Exception as exc:
            errors.append(
                {
                    "error_code": "FILE_SCAN_FAILED",
                    "source_path": str(path),
                    "relative_path": relative_path,
                    "message": str(exc),
                }
            )
    return files, errors


def utc_now_from_timestamp(timestamp: float) -> str:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(timestamp, tz=timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _is_excluded(relative_path: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(relative_path, pattern) or fnmatch.fnmatch(Path(relative_path).name, pattern) for pattern in patterns)


if __name__ == "__main__":
    raise SystemExit(main())
