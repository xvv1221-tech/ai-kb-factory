from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class VisionReviewQueueTest(unittest.TestCase):
    def test_requires_vision_file_is_skipped_and_queued(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            source = tmp_path / "source_docs"
            source.mkdir()
            (source / "设备图纸.png").write_bytes(b"synthetic image placeholder")
            workspace = tmp_path / "kb_workspace" / "vision"

            for command in [
                ["workspace_init.py", "--workspace", str(workspace), "--project-name", "vision", "--source-path", str(source), "--agent-profile-id", "kb_engineer"],
                ["scan_files.py", "--workspace", str(workspace), "--source-path", str(source)],
                ["estimate_cost.py", "--workspace", str(workspace)],
                ["sensitive_content_scan.py", "--workspace", str(workspace), "--mode", "prescan"],
                ["parse_documents.py", "--workspace", str(workspace)],
                ["sensitive_content_scan.py", "--workspace", str(workspace), "--mode", "parsed_text"],
                ["govern_documents.py", "--workspace", str(workspace), "--mode", "real", "--provider", "fake", "--task", "all"],
            ]:
                completed, result = run_tool(command)
                self.assertEqual(completed.returncode, 0, f"{command}: {completed.stdout}\n{completed.stderr}")
                self.assertIn(result["status"], {"success", "success_with_warnings"})

            structures = list((workspace / "parsed/structures").glob("*.json"))
            self.assertEqual(len(structures), 1)
            structure = json.loads(structures[0].read_text(encoding="utf-8"))
            self.assertTrue(structure["requires_vision"])
            self.assertEqual(structure["parse_status"], "requires_vision")

            metadata = read_jsonl(workspace / "metadata/file_metadata.jsonl")
            self.assertEqual(metadata[0]["governance_status"], "skipped_requires_vision")
            vision_items = read_jsonl(workspace / "review/vision_review_items.jsonl")
            self.assertEqual(len(vision_items), 1)
            self.assertEqual(vision_items[0]["status"], "skipped_requires_vision")

            llm_calls = read_jsonl(workspace / "logs/llm_calls.jsonl")
            governance_calls = [item for item in llm_calls if str(item.get("task_type", "")).startswith("govern_documents")]
            self.assertFalse(governance_calls)

    def test_real_governance_requires_sensitive_scan_outputs(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            source = tmp_path / "source_docs"
            source.mkdir()
            (source / "quality.md").write_text("质量资料\n产品 A 异响，需要复核。", encoding="utf-8")
            workspace = tmp_path / "kb_workspace" / "missing_sensitive"

            for command in [
                ["workspace_init.py", "--workspace", str(workspace), "--project-name", "missing", "--source-path", str(source), "--agent-profile-id", "kb_engineer"],
                ["scan_files.py", "--workspace", str(workspace), "--source-path", str(source)],
                ["parse_documents.py", "--workspace", str(workspace)],
            ]:
                completed, result = run_tool(command)
                self.assertEqual(completed.returncode, 0, f"{command}: {completed.stdout}\n{completed.stderr}")
                self.assertIn(result["status"], {"success", "success_with_warnings"})

            completed, result = run_tool(["govern_documents.py", "--workspace", str(workspace), "--mode", "real", "--provider", "fake"])
            self.assertNotEqual(completed.returncode, 0)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["error_code"], "GOVERN_DOCUMENTS_FAILED")
            self.assertIn("requires sensitive scan outputs", result["errors"][0]["message"])


def run_tool(command: list[str]) -> tuple[subprocess.CompletedProcess[str], dict]:
    completed = subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / command[0]), *command[1:]],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    return completed, json.loads(completed.stdout)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


if __name__ == "__main__":
    unittest.main()
