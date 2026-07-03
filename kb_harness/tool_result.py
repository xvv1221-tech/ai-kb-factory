"""Shared Tool Result protocol helpers."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

TOOL_VERSION = "0.1.0"
ALLOWED_STATUSES = {
    "success",
    "success_with_warnings",
    "failed",
    "blocked",
    "skipped",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def new_run_id() -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return f"run_{stamp}_{uuid4().hex[:8]}"


def build_tool_result(
    *,
    tool_name: str,
    stage_id: str,
    started_at: str,
    status: str,
    input_paths: list[str] | None = None,
    output_paths: list[str] | None = None,
    metrics: dict[str, Any] | None = None,
    warnings: list[str] | None = None,
    errors: list[dict[str, Any] | str] | None = None,
    error_code: str | None = None,
    tool_version: str = TOOL_VERSION,
    run_id: str | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a JSON-serializable Tool Result.

    Failed and blocked results must carry an error_code so the Agent can branch
    deterministically instead of reading natural-language summaries.
    """
    if status not in ALLOWED_STATUSES:
        raise ValueError(f"Unsupported tool status: {status}")
    if status in {"failed", "blocked"} and not error_code:
        raise ValueError("failed/blocked Tool Result requires error_code")

    ended_at = utc_now()
    duration = _duration_seconds(started_at, ended_at)
    result: dict[str, Any] = {
        "tool_name": tool_name,
        "tool_version": tool_version,
        "run_id": run_id or new_run_id(),
        "stage_id": stage_id,
        "status": status,
        "started_at": started_at,
        "ended_at": ended_at,
        "duration_seconds": duration,
        "input_paths": input_paths or [],
        "output_paths": output_paths or [],
        "metrics": metrics or {},
        "warnings": warnings or [],
        "errors": errors or [],
        "error_code": error_code,
    }
    if extra:
        result.update(extra)
    return result


def _duration_seconds(started_at: str, ended_at: str) -> float:
    start = _parse_iso8601(started_at)
    end = _parse_iso8601(ended_at)
    return round((end - start).total_seconds(), 6)


def _parse_iso8601(value: str) -> datetime:
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    return datetime.fromisoformat(value)
