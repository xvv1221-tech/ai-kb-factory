from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def run_workspace_init(workspace: Path, source: Path, *extra: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools/workspace_init.py"),
            "--workspace",
            str(workspace),
            "--project-name",
            "demo_project",
            "--source-path",
            str(source),
            "--agent-profile-id",
            "kb_engineer",
            *extra,
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


class WorkspaceInitTest(unittest.TestCase):
    def test_workspace_init_creates_complete_workspace(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            source = tmp_path / "source_docs"
            source.mkdir()
            workspace = tmp_path / "kb_workspace" / "demo_project"

            completed = run_workspace_init(workspace, source)
            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            result = json.loads(completed.stdout)

            self.assertEqual(result["status"], "success")
            self.assertTrue((workspace / "AGENT.md").is_file())
            self.assertTrue((workspace / "stage_contracts.json").is_file())
            self.assertTrue((workspace / "workspace_meta.json").is_file())
            self.assertTrue((workspace / "logs/tool_runs.jsonl").is_file())
            self.assertTrue((workspace / "parsed/pages").is_dir())
            self.assertTrue((workspace / "indexes/vector").is_dir())

            meta = json.loads((workspace / "workspace_meta.json").read_text(encoding="utf-8"))
            self.assertEqual(meta["project_name"], "demo_project")
            self.assertEqual(meta["agent_profile_id"], "kb_engineer")
            self.assertEqual(meta["source_path"], str(source.resolve(strict=False)))
            self.assertEqual(meta["status"], "initialized")

            tool_runs = [
                json.loads(line)
                for line in (workspace / "logs/tool_runs.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertEqual(len(tool_runs), 1)
            self.assertEqual(tool_runs[0]["tool_name"], "workspace_init.py")
            self.assertEqual(tool_runs[0]["status"], "success")

    def test_workspace_init_blocks_existing_workspace_without_force(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            source = tmp_path / "source_docs"
            source.mkdir()
            workspace = tmp_path / "kb_workspace" / "demo_project"

            first = run_workspace_init(workspace, source)
            self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
            second = run_workspace_init(workspace, source)
            result = json.loads(second.stdout)

            self.assertEqual(second.returncode, 2)
            self.assertEqual(result["status"], "blocked")
            self.assertEqual(result["error_code"], "WORKSPACE_EXISTS")


if __name__ == "__main__":
    unittest.main()
