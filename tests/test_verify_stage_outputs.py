from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def init_workspace(tmp_path: Path) -> Path:
    source = tmp_path / "source_docs"
    source.mkdir()
    workspace = tmp_path / "kb_workspace" / "demo_project"
    completed = subprocess.run(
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
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    assert completed.returncode == 0, completed.stdout + completed.stderr
    return workspace


def verify(workspace: Path, *extra: str) -> tuple[subprocess.CompletedProcess[str], dict]:
    completed = subprocess.run(
        [
            sys.executable,
            str(REPO_ROOT / "tools/verify_stage_outputs.py"),
            "--workspace",
            str(workspace),
            "--stage-id",
            "stage_0_init",
            *extra,
        ],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    return completed, json.loads(completed.stdout)


class VerifyStageOutputsTest(unittest.TestCase):
    def test_verify_stage_zero_passes(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = init_workspace(Path(temp_dir))

            completed, result = verify(workspace)

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertEqual(result["status"], "success")
            self.assertEqual(result["verification"]["verification_status"], "passed")

    def test_verify_reports_missing_output(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = init_workspace(Path(temp_dir))
            (workspace / "AGENT.md").unlink()

            completed, result = verify(workspace)

            self.assertEqual(completed.returncode, 1)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["verification"]["verification_status"], "failed")
            self.assertEqual(result["verification"]["missing_outputs"][0]["path"], "AGENT.md")

    def test_verify_reports_invalid_jsonl(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = init_workspace(Path(temp_dir))
            with (workspace / "logs/tool_runs.jsonl").open("a", encoding="utf-8") as handle:
                handle.write("{bad json\n")

            completed, result = verify(workspace)

            self.assertEqual(completed.returncode, 1)
            self.assertEqual(result["verification"]["verification_status"], "failed")
            self.assertTrue(result["verification"]["invalid_files"])
            self.assertIn("tool_runs.jsonl", result["verification"]["invalid_files"][0]["path"])

    def test_verify_reports_required_field_errors(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = init_workspace(Path(temp_dir))
            meta_path = workspace / "workspace_meta.json"
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            del meta["project_name"]
            meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

            completed, result = verify(workspace)

            self.assertEqual(completed.returncode, 1)
            self.assertEqual(result["verification"]["verification_status"], "failed")
            self.assertTrue(result["verification"]["field_errors"])
            self.assertEqual(result["verification"]["field_errors"][0]["field"], "project_name")


if __name__ == "__main__":
    unittest.main()
