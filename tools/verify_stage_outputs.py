#!/usr/bin/env python3
"""Verify workspace outputs against a Stage Contract."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.log_utils import safe_log_tool_result
from kb_harness.io_utils import read_jsonl
from kb_harness.path_utils import resolve_workspace, workspace_join
from kb_harness.stage_contract import (
    ContractEntry,
    StageContractError,
    expand_entry_paths,
    find_stage_contract,
    load_stage_contracts,
    normalize_entries,
    validate_json_file,
    validate_jsonl_file,
)
from kb_harness.tool_result import build_tool_result, utc_now

TOOL_NAME = "verify_stage_outputs.py"
STAGE_ALIASES = {
    "stage_1_cost_sensitive_prescan": "stage_1_prescan",
    "stage_3_5_sensitive_text_scan": "stage_3_5_sensitive_text",
    "stage_4_governance": "stage_4_govern",
    "stage_5_duplicate": "stage_5_dedupe",
    "stage_6_review_queue": "stage_6_review",
}


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify one stage's declared inputs and outputs.")
    parser.add_argument("--workspace", required=True, help="Workspace directory.")
    parser.add_argument("--stage-id", required=True, help="Stage id from stage_contracts.json.")
    parser.add_argument("--strict", action="store_true", help="Treat warnings as verification failure.")
    parser.add_argument(
        "--report-md",
        nargs="?",
        const="",
        default=None,
        help="Write a Markdown verification report. Optionally pass a workspace-relative path.",
    )
    parser.add_argument("--dry-run", action="store_true", help="Verify without writing logs or reports.")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    contract_stage_id = STAGE_ALIASES.get(args.stage_id, args.stage_id)
    verification = _empty_verification(args.stage_id)
    output_paths: list[str] = []

    try:
        if not workspace.exists():
            raise StageContractError(f"Workspace does not exist: {workspace}")
        contracts = load_stage_contracts(workspace)
        stage = find_stage_contract(contracts, contract_stage_id)

        missing_requires: list[dict[str, Any]] = []
        missing_outputs: list[dict[str, Any]] = []
        invalid_files: list[dict[str, Any]] = []
        field_errors: list[dict[str, Any]] = []
        warnings: list[str] = []

        requires = normalize_entries(stage.get("requires", []))
        produces = normalize_entries(stage.get("produces", []))
        _check_entries(workspace, requires, missing_requires, invalid_files, field_errors, missing_kind="require")
        _check_entries(workspace, produces, missing_outputs, invalid_files, field_errors, missing_kind="produce")
        warnings.extend(stage_run_warnings(workspace, contract_stage_id))

        if args.dry_run:
            warnings.append("dry-run: no logs or reports written")

        verification = {
            "stage_id": args.stage_id,
            "contract_stage_id": contract_stage_id,
            "verification_status": _verification_status(
                missing_requires=missing_requires,
                missing_outputs=missing_outputs,
                invalid_files=invalid_files,
                field_errors=field_errors,
                warnings=warnings,
                strict=args.strict,
            ),
            "missing_requires": missing_requires,
            "missing_outputs": missing_outputs,
            "invalid_files": invalid_files,
            "field_errors": field_errors,
            "warnings": warnings,
            "checked_at": utc_now(),
        }

        if args.report_md is not None and not args.dry_run:
            report_path = _report_path(workspace, args.report_md, args.stage_id)
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(_render_report(verification), encoding="utf-8")
            output_paths.append(str(report_path))

        status = "success"
        error_code = None
        errors: list[dict[str, Any]] = []
        if verification["verification_status"] in {"failed", "blocked"}:
            status = "failed"
            error_code = "STAGE_VERIFICATION_FAILED"
            errors = [{"message": "stage verification failed", "verification": verification}]
        elif verification["verification_status"] == "passed_with_warnings":
            status = "success_with_warnings"

        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=args.stage_id,
            started_at=started_at,
            status=status,
            input_paths=[str(workspace_join(workspace, "stage_contracts.json"))],
            output_paths=output_paths,
            metrics={
                "verification_status": verification["verification_status"],
                "missing_requires_count": len(missing_requires),
                "missing_outputs_count": len(missing_outputs),
                "invalid_files_count": len(invalid_files),
                "field_errors_count": len(field_errors),
            },
            warnings=warnings,
            errors=errors,
            error_code=error_code,
            extra={"verification": verification},
        )
        safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if status in {"success", "success_with_warnings"} else 1

    except Exception as exc:
        verification["verification_status"] = "blocked"
        verification["warnings"] = []
        verification["checked_at"] = utc_now()
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=args.stage_id,
            started_at=started_at,
            status="blocked",
            input_paths=[str(workspace)],
            output_paths=[],
            metrics={},
            errors=[{"message": str(exc)}],
            error_code="STAGE_VERIFICATION_BLOCKED",
            extra={"verification": verification},
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2


def _empty_verification(stage_id: str) -> dict[str, Any]:
    return {
        "stage_id": stage_id,
        "verification_status": "blocked",
        "missing_requires": [],
        "missing_outputs": [],
        "invalid_files": [],
        "field_errors": [],
        "warnings": [],
        "checked_at": utc_now(),
    }


def _check_entries(
    workspace: Path,
    entries: list[ContractEntry],
    missing: list[dict[str, Any]],
    invalid_files: list[dict[str, Any]],
    field_errors: list[dict[str, Any]],
    *,
    missing_kind: str,
) -> None:
    for entry in entries:
        paths = expand_entry_paths(workspace, entry)
        if not paths:
            if not entry.optional:
                missing.append({"path": entry.path, "kind": missing_kind, "message": "no files matched"})
            continue
        for path in paths:
            if not _entry_exists(path, entry):
                if not entry.optional:
                    missing.append({"path": entry.path, "kind": missing_kind, "message": "path missing"})
                continue
            if entry.type == "file":
                _validate_file(path, entry, invalid_files, field_errors)


def _entry_exists(path: Path, entry: ContractEntry) -> bool:
    if entry.type == "directory":
        return path.exists() and path.is_dir()
    return path.exists() and path.is_file()


def _validate_file(
    path: Path,
    entry: ContractEntry,
    invalid_files: list[dict[str, Any]],
    field_errors: list[dict[str, Any]],
) -> None:
    if entry.format == "json":
        errors = validate_json_file(path, entry.required_fields)
        for error in errors:
            if "field" in error:
                field_errors.append(_shorten_error_path(path, error))
            else:
                invalid_files.append(_shorten_error_path(path, error))
    elif entry.format == "jsonl":
        invalid, fields = validate_jsonl_file(path, entry.required_fields)
        invalid_files.extend(_shorten_error_path(path, error) for error in invalid)
        field_errors.extend(_shorten_error_path(path, error) for error in fields)


def _shorten_error_path(path: Path, error: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(error)
    normalized["path"] = str(path)
    return normalized


def _verification_status(
    *,
    missing_requires: list[dict[str, Any]],
    missing_outputs: list[dict[str, Any]],
    invalid_files: list[dict[str, Any]],
    field_errors: list[dict[str, Any]],
    warnings: list[str],
    strict: bool,
) -> str:
    if missing_requires:
        return "blocked"
    if missing_outputs or invalid_files or field_errors:
        return "failed"
    if warnings:
        return "failed" if strict else "passed_with_warnings"
    return "passed"


def _report_path(workspace: Path, report_arg: str, stage_id: str) -> Path:
    if report_arg:
        return workspace_join(workspace, report_arg)
    return workspace_join(workspace, f"reports/{stage_id}_verification.md")


def _render_report(verification: dict[str, Any]) -> str:
    lines = [
        f"# Stage Verification: {verification['stage_id']}",
        "",
        f"- Status: {verification['verification_status']}",
        f"- Checked at: {verification['checked_at']}",
        "",
    ]
    for key in ["missing_requires", "missing_outputs", "invalid_files", "field_errors", "warnings"]:
        lines.append(f"## {key}")
        values = verification.get(key, [])
        if not values:
            lines.append("- None")
        else:
            for value in values:
                lines.append(f"- `{json.dumps(value, ensure_ascii=False)}`")
        lines.append("")
    return "\n".join(lines)


def stage_run_warnings(workspace: Path, stage_id: str) -> list[str]:
    warnings = []
    try:
        runs = read_jsonl(workspace_join(workspace, "logs/tool_runs.jsonl"))
    except Exception:
        return warnings
    stage_runs = [run for run in runs if run.get("stage_id") == stage_id and run.get("tool_name") != TOOL_NAME]
    if any(run.get("status") == "success_with_warnings" for run in stage_runs):
        warnings.append("one or more tools for this stage completed with warnings")
    return warnings


if __name__ == "__main__":
    raise SystemExit(main())
