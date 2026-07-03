#!/usr/bin/env python3
"""Initialize an AI knowledge-base factory workspace."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from kb_harness.log_utils import ensure_workspace_logs, safe_log_tool_result
from kb_harness.path_utils import resolve_path, resolve_workspace, workspace_join
from kb_harness.tool_result import TOOL_VERSION, build_tool_result, utc_now

TOOL_NAME = "workspace_init.py"
STAGE_ID = "stage_0_init"
TEMPLATE_DIR = REPO_ROOT / "kb_workspace_template"

TEMPLATE_DIRECTORIES = [
    "parsed/pages",
    "parsed/tables",
    "parsed/structures",
    "metadata",
    "review",
    "chunks",
    "indexes/fts",
    "indexes/vector",
    "indexes/metadata",
    "wiki",
    "retrieval",
    "evals",
    "reports",
    "logs",
    "configs",
    "schemas",
    "handoff",
    "memory",
]


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize a standard knowledge-base workspace.")
    parser.add_argument("--workspace", required=True, help="Workspace directory to create.")
    parser.add_argument("--project-name", required=True, help="Project display name.")
    parser.add_argument("--source-path", required=True, help="Read-only source material path. Not scanned in this tool.")
    parser.add_argument("--agent-profile-id", required=True, help="Agent profile identifier, e.g. kb_engineer.")
    parser.add_argument("--force", action="store_true", help="Overwrite template-managed files in an existing workspace.")
    parser.add_argument("--dry-run", action="store_true", help="Plan actions without writing files.")
    args = parser.parse_args()

    started_at = utc_now()
    workspace = resolve_workspace(args.workspace)
    source_path = resolve_path(args.source_path)
    warnings: list[str] = []
    output_paths: list[str] = []

    try:
        if not TEMPLATE_DIR.exists():
            raise RuntimeError(f"Template directory missing: {TEMPLATE_DIR}")

        planned_files = _template_file_count()
        existing_workspace = workspace.exists() and any(workspace.iterdir()) if workspace.exists() else False
        if existing_workspace and not args.force:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="blocked",
                input_paths=[str(source_path)],
                output_paths=[],
                metrics={
                    "workspace": str(workspace),
                    "existing_workspace": True,
                    "planned_template_files": planned_files,
                },
                warnings=["Workspace already exists. Re-run with --force to overwrite template-managed files."],
                errors=[{"message": "workspace already exists", "path": str(workspace)}],
                error_code="WORKSPACE_EXISTS",
            )
            if workspace.exists():
                safe_log_tool_result(workspace, result, dry_run=args.dry_run)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 2

        if not source_path.exists():
            warnings.append("source_path does not exist; workspace initialized without scanning source files")

        if args.dry_run:
            result = build_tool_result(
                tool_name=TOOL_NAME,
                stage_id=STAGE_ID,
                started_at=started_at,
                status="success_with_warnings",
                input_paths=[str(source_path)],
                output_paths=[],
                metrics={
                    "workspace": str(workspace),
                    "dry_run": True,
                    "would_create_directories": len(TEMPLATE_DIRECTORIES),
                    "would_copy_template_files": planned_files,
                    "force": args.force,
                },
                warnings=warnings + ["dry-run: no files written and no logs appended"],
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0

        workspace.mkdir(parents=True, exist_ok=True)
        _copy_template(workspace, force=args.force)
        _copy_shared_assets(workspace, force=args.force)
        _ensure_template_directories(workspace)

        created_at = utc_now()
        meta = _build_workspace_meta(
            workspace=workspace,
            project_name=args.project_name,
            source_path=source_path,
            agent_profile_id=args.agent_profile_id,
            created_at=created_at,
        )
        _write_json(workspace_join(workspace, "workspace_meta.json"), meta)
        _write_task_md(
            workspace_join(workspace, "task.md"),
            project_name=args.project_name,
            agent_profile_id=args.agent_profile_id,
            source_path=source_path,
            created_at=created_at,
        )
        _write_json(
            workspace_join(workspace, "raw_files_manifest.json"),
            {"source_path": str(source_path), "files": []},
        )
        _write_json(workspace_join(workspace, "file_inventory.json"), {"files": []})
        ensure_workspace_logs(workspace)

        output_paths = [
            str(workspace_join(workspace, "AGENT.md")),
            str(workspace_join(workspace, "task.md")),
            str(workspace_join(workspace, "stage_contracts.json")),
            str(workspace_join(workspace, "workspace_meta.json")),
            str(workspace_join(workspace, "logs/tool_runs.jsonl")),
        ]
        result = build_tool_result(
            tool_name=TOOL_NAME,
            stage_id=STAGE_ID,
            started_at=started_at,
            status="success_with_warnings" if warnings else "success",
            input_paths=[str(source_path)],
            output_paths=output_paths,
            metrics={
                "workspace": str(workspace),
                "project_name": args.project_name,
                "source_path_exists": source_path.exists(),
                "template_files_copied": planned_files,
                "force": args.force,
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
            output_paths=output_paths,
            metrics={"workspace": str(workspace)},
            errors=[{"message": str(exc)}],
            error_code="WORKSPACE_INIT_FAILED",
        )
        if workspace.exists():
            safe_log_tool_result(workspace, result, dry_run=args.dry_run)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 1


def _copy_template(workspace: Path, *, force: bool) -> None:
    for source in TEMPLATE_DIR.rglob("*"):
        relative = source.relative_to(TEMPLATE_DIR)
        target = workspace_join(workspace, relative)
        if source.is_dir():
            target.mkdir(parents=True, exist_ok=True)
            continue
        if target.exists() and not force:
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)


def _ensure_template_directories(workspace: Path) -> None:
    for directory in TEMPLATE_DIRECTORIES:
        workspace_join(workspace, directory).mkdir(parents=True, exist_ok=True)


def _copy_shared_assets(workspace: Path, *, force: bool) -> None:
    for directory_name in ["configs", "schemas"]:
        source_dir = REPO_ROOT / directory_name
        if not source_dir.exists():
            continue
        for source in source_dir.rglob("*"):
            relative = source.relative_to(source_dir)
            target = workspace_join(workspace, Path(directory_name) / relative)
            if source.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            if target.exists() and not force:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)


def _template_file_count() -> int:
    template_files = sum(1 for path in TEMPLATE_DIR.rglob("*") if path.is_file())
    shared_files = sum(1 for name in ["configs", "schemas"] for path in (REPO_ROOT / name).rglob("*") if path.is_file())
    return template_files + shared_files


def _build_workspace_meta(
    *,
    workspace: Path,
    project_name: str,
    source_path: Path,
    agent_profile_id: str,
    created_at: str,
) -> dict[str, Any]:
    return {
        "workspace_id": f"kb_{project_name}_{created_at.replace('-', '').replace(':', '').replace('Z', '')}",
        "project_name": project_name,
        "created_at": created_at,
        "agent_runtime": "hermes",
        "agent_profile_id": agent_profile_id,
        "agent_version": "v0.5a-rc1",
        "skill_pack_version": "v0.5a-rc1",
        "tool_versions": {
            "workspace_init.py": TOOL_VERSION,
            "verify_stage_outputs.py": TOOL_VERSION,
            "scan_files.py": TOOL_VERSION,
            "estimate_cost.py": TOOL_VERSION,
            "sensitive_content_scan.py": TOOL_VERSION,
            "parse_documents.py": TOOL_VERSION,
            "govern_documents.py": TOOL_VERSION,
            "detect_duplicates.py": TOOL_VERSION,
            "build_contextual_chunks.py": TOOL_VERSION,
            "build_vector_index.py": TOOL_VERSION,
            "search_baseline.py": TOOL_VERSION,
            "generate_wiki_seed.py": TOOL_VERSION,
            "generate_build_report.py": TOOL_VERSION,
        },
        "source_path": str(source_path),
        "source_path_exists": source_path.exists(),
        "workspace_path": str(workspace),
        "file_count": 0,
        "status": "initialized",
    }


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _write_task_md(path: Path, *, project_name: str, agent_profile_id: str, source_path: Path, created_at: str) -> None:
    content = f"""# Knowledge Base Build Task

- Project: {project_name}
- Agent profile: {agent_profile_id}
- Source path: {source_path}
- Created at: {created_at}

## Objective

Build a searchable, answerable, sourceable, and evaluable knowledge base from the provided source materials.

## Current Scope

This workspace has been initialized only. Source files have not been scanned or modified.
"""
    path.write_text(content, encoding="utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
