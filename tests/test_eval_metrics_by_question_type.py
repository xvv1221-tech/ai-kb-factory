from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
if str(TESTS_DIR) not in sys.path:
    sys.path.insert(0, str(TESTS_DIR))

from test_eval_retrieval import make_eval_workspace

REPO_ROOT = Path(__file__).resolve().parents[1]


class EvalMetricsByQuestionTypeTest(unittest.TestCase):
    def test_metrics_are_grouped_by_question_type_and_difficulty(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_eval_workspace(workspace)
            run_tool("build_fts_index.py", "--workspace", str(workspace))

            for retriever in ("vector", "fts", "hybrid"):
                completed = run_tool(
                    "eval_retrieval.py",
                    "--workspace",
                    str(workspace),
                    "--questions",
                    str(workspace / "evals/golden_questions.jsonl"),
                    "--rejection-questions",
                    str(workspace / "evals/rejection_questions.jsonl"),
                    "--top-k",
                    "5",
                    "--retriever",
                    retriever,
                    "--output-prefix",
                    "expanded",
                )
                self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

            metrics = read_json(workspace / "evals/expanded_vector_eval_metrics.json")
            self.assertIn("metrics_by_question_type", metrics)
            self.assertIn("exact_lookup", metrics["metrics_by_question_type"])
            self.assertEqual(metrics["metrics_by_question_type"]["exact_lookup"]["question_count"], 1)
            self.assertIn("metrics_by_difficulty", metrics)
            self.assertIn("easy", metrics["metrics_by_difficulty"])

            report = (workspace / "evals/expanded_retrieval_comparison_report.md").read_text(encoding="utf-8")
            self.assertIn("Overall Metrics", report)
            self.assertIn("Metrics By Question Type", report)
            self.assertIn("Metrics By Difficulty", report)
            self.assertIn("Recommendation For Default Retrieval Policy", report)


def run_tool(tool_name: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools" / tool_name), *args],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
