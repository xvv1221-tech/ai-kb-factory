"""Workspace logging helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from kb_harness.path_utils import ensure_within_workspace, resolve_workspace, workspace_join
from kb_harness.tool_result import utc_now

LOG_FILENAMES = (
    "tool_runs.jsonl",
    "llm_calls.jsonl",
    "errors.jsonl",
    "agent_decisions.jsonl",
)


def ensure_workspace_logs(workspace: str | Path) -> Path:
    workspace_path = resolve_workspace(workspace)
    logs_dir = workspace_join(workspace_path, "logs")
    logs_dir.mkdir(parents=True, exist_ok=True)
    for filename in LOG_FILENAMES:
        path = workspace_join(workspace_path, Path("logs") / filename)
        path.touch(exist_ok=True)
    return logs_dir


def append_jsonl(path: str | Path, record: dict[str, Any]) -> None:
    path_obj = Path(path)
    path_obj.parent.mkdir(parents=True, exist_ok=True)
    with path_obj.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True))
        handle.write("\n")


def log_tool_result(workspace: str | Path, result: dict[str, Any], *, dry_run: bool = False) -> None:
    if dry_run:
        return
    workspace_path = resolve_workspace(workspace)
    ensure_workspace_logs(workspace_path)
    tool_runs_path = workspace_join(workspace_path, "logs/tool_runs.jsonl")
    append_jsonl(tool_runs_path, result)
    _append_execution_log(workspace_path, result)

    if result.get("status") in {"failed", "blocked"}:
        errors_path = workspace_join(workspace_path, "logs/errors.jsonl")
        append_jsonl(
            errors_path,
            {
                "logged_at": utc_now(),
                "run_id": result.get("run_id"),
                "tool_name": result.get("tool_name"),
                "stage_id": result.get("stage_id"),
                "status": result.get("status"),
                "error_code": result.get("error_code"),
                "errors": result.get("errors", []),
            },
        )


def log_error_record(workspace: str | Path, record: dict[str, Any], *, dry_run: bool = False) -> None:
    if dry_run:
        return
    workspace_path = resolve_workspace(workspace)
    ensure_workspace_logs(workspace_path)
    errors_path = workspace_join(workspace_path, "logs/errors.jsonl")
    payload = {"logged_at": utc_now(), **record}
    append_jsonl(errors_path, payload)


def _append_execution_log(workspace: Path, result: dict[str, Any]) -> None:
    execution_log = workspace_join(workspace, "execution_log.md")
    if not execution_log.exists():
        return
    line = (
        f"- {result.get('ended_at')} | {result.get('stage_id')} | "
        f"{result.get('tool_name')} | {result.get('status')} | "
        f"{result.get('error_code') or '-'} | {result.get('run_id')}\n"
    )
    with execution_log.open("a", encoding="utf-8") as handle:
        handle.write(line)


def safe_log_tool_result(workspace: str | Path, result: dict[str, Any], *, dry_run: bool = False) -> None:
    try:
        log_tool_result(workspace, result, dry_run=dry_run)
    except Exception as exc:  # pragma: no cover - defensive logging fallback
        result.setdefault("warnings", []).append(f"Unable to write tool log: {exc}")


def validate_log_path(workspace: str | Path, path: str | Path) -> Path:
    return ensure_within_workspace(resolve_workspace(workspace), path)
