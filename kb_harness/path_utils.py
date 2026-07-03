"""Path safety helpers for workspace-scoped tools."""

from __future__ import annotations

from pathlib import Path


class PathSafetyError(ValueError):
    """Raised when a tool attempts to access a path outside the workspace."""


def resolve_path(path: str | Path) -> Path:
    return Path(path).expanduser().resolve(strict=False)


def resolve_workspace(path: str | Path) -> Path:
    return resolve_path(path)


def ensure_within_workspace(workspace: str | Path, target: str | Path) -> Path:
    workspace_path = resolve_workspace(workspace)
    target_path = resolve_path(target)
    try:
        target_path.relative_to(workspace_path)
    except ValueError as exc:
        raise PathSafetyError(f"Path is outside workspace: {target_path}") from exc
    return target_path


def workspace_join(workspace: str | Path, relative_path: str | Path) -> Path:
    rel = Path(relative_path)
    if rel.is_absolute():
        return ensure_within_workspace(workspace, rel)
    return ensure_within_workspace(workspace, resolve_workspace(workspace) / rel)


def to_workspace_relative(workspace: str | Path, target: str | Path) -> str:
    return str(ensure_within_workspace(workspace, target).relative_to(resolve_workspace(workspace)))
