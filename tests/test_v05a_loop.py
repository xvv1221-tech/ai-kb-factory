from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class V05ALoopTest(unittest.TestCase):
    def test_minimum_v05a_loop_runs(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            tmp_path = Path(temp_dir)
            source = tmp_path / "source_docs"
            source.mkdir()
            (source / "quality_issue.md").write_text(
                "# 质量问题\n\n产品A出现异响，原因是工艺参数不稳定。联系人 qa@example.com。",
                encoding="utf-8",
            )
            (source / "process_sop.txt").write_text(
                "工艺资料\n按标准扭矩装配，报价金额 12000 元，需要人工确认。",
                encoding="utf-8",
            )
            workspace = tmp_path / "kb_workspace" / "demo"

            commands = [
                [
                    "workspace_init.py",
                    "--workspace",
                    str(workspace),
                    "--project-name",
                    "demo",
                    "--source-path",
                    str(source),
                    "--agent-profile-id",
                    "kb_engineer",
                ],
                ["scan_files.py", "--workspace", str(workspace), "--source-path", str(source)],
                ["estimate_cost.py", "--workspace", str(workspace)],
                ["sensitive_content_scan.py", "--workspace", str(workspace), "--mode", "prescan"],
                ["parse_documents.py", "--workspace", str(workspace)],
                ["sensitive_content_scan.py", "--workspace", str(workspace), "--mode", "parsed_text"],
                ["govern_documents.py", "--workspace", str(workspace), "--mode", "mock"],
                ["detect_duplicates.py", "--workspace", str(workspace)],
                ["build_contextual_chunks.py", "--workspace", str(workspace)],
                ["build_vector_index.py", "--workspace", str(workspace)],
                ["search_baseline.py", "--workspace", str(workspace)],
                ["generate_wiki_seed.py", "--workspace", str(workspace)],
                ["generate_build_report.py", "--workspace", str(workspace)],
            ]

            results = [run_tool(command) for command in commands]
            for command, completed, result in results:
                self.assertEqual(completed.returncode, 0, f"{command}: {completed.stdout}\n{completed.stderr}")
                self.assertIn(result["status"], {"success", "success_with_warnings"})

            inventory = json.loads((workspace / "file_inventory.json").read_text(encoding="utf-8"))
            self.assertEqual(inventory["files_supported"], 2)
            self.assertTrue((workspace / "cost_estimate.json").is_file())
            self.assertTrue((workspace / "review/sensitive_text_hits.jsonl").is_file())
            self.assertTrue((workspace / "metadata/file_metadata.jsonl").is_file())
            self.assertTrue((workspace / "chunks/chunks.jsonl").is_file())
            self.assertTrue((workspace / "indexes/vector_manifest.json").is_file())
            self.assertTrue((workspace / "retrieval/baseline_smoke_results.jsonl").is_file())
            self.assertTrue((workspace / "wiki/index.md").is_file())
            self.assertTrue((workspace / "reports/build_report.md").is_file())

            chunks = [
                json.loads(line)
                for line in (workspace / "chunks/chunks.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertTrue(chunks)
            self.assertIn("context_header", chunks[0])

            tool_runs = [
                json.loads(line)
                for line in (workspace / "logs/tool_runs.jsonl").read_text(encoding="utf-8").splitlines()
                if line.strip()
            ]
            self.assertGreaterEqual(len(tool_runs), len(commands))


def run_tool(command: list[str]) -> tuple[list[str], subprocess.CompletedProcess[str], dict]:
    completed = subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / command[0]), *command[1:]],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )
    return command, completed, json.loads(completed.stdout)


if __name__ == "__main__":
    unittest.main()
