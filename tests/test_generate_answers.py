from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from test_eval_retrieval import make_eval_workspace


class GenerateAnswersTest(unittest.TestCase):
    def test_generate_answers_mock_produces_citations_and_refusals(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_eval_workspace(workspace)
            run_tool("build_fts_index.py", "--workspace", str(workspace))

            completed = run_tool(
                "generate_answers.py",
                "--workspace",
                str(workspace),
                "--questions",
                str(workspace / "evals/golden_questions.jsonl"),
                "--rejection-questions",
                str(workspace / "evals/rejection_questions.jsonl"),
                "--retriever",
                "routed",
                "--top-k",
                "3",
                "--provider",
                "fake",
                "--mode",
                "mock",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            tool_result = json.loads(completed.stdout)
            self.assertEqual(tool_result["status"], "success")
            self.assertEqual(tool_result["metrics"]["provider"], "fake")
            self.assertEqual(tool_result["metrics"]["llm_provider_calls"], 5)
            self.assertEqual(tool_result["metrics"]["answer_result_count"], 5)

            rows = read_jsonl(workspace / "evals/answer_results.jsonl")
            golden = [item for item in rows if item["record_type"] == "golden"]
            rejections = [item for item in rows if item["record_type"] == "rejection"]
            self.assertTrue(any(item["citations"] for item in golden if not item["refused"]))
            self.assertTrue(all(item["refused"] for item in rejections))
            self.assertTrue(all(item["answer"] for item in rows))

    def test_generate_answers_dry_run_does_not_write_results(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_eval_workspace(workspace)
            run_tool("build_fts_index.py", "--workspace", str(workspace))

            completed = run_tool(
                "generate_answers.py",
                "--workspace",
                str(workspace),
                "--questions",
                str(workspace / "evals/golden_questions.jsonl"),
                "--rejection-questions",
                str(workspace / "evals/rejection_questions.jsonl"),
                "--retriever",
                "routed",
                "--top-k",
                "3",
                "--provider",
                "fake",
                "--mode",
                "mock",
                "--dry-run",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertFalse((workspace / "evals/answer_results.jsonl").exists())


def run_tool(tool_name: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / tool_name), *args],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


if __name__ == "__main__":
    unittest.main()
