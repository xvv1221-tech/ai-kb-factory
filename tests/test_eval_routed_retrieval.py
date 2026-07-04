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


class EvalRoutedRetrievalTest(unittest.TestCase):
    def test_eval_retrieval_supports_routed_metrics_and_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_eval_workspace(workspace)
            run_tool("build_fts_index.py", "--workspace", str(workspace))

            for retriever in ("vector", "fts", "hybrid", "routed"):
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
                )
                self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

            metrics = read_json(workspace / "evals/routed_eval_metrics.json")
            self.assertEqual(metrics["retriever"], "routed")
            self.assertIn("routing_accuracy", metrics)
            self.assertIn("selected_retriever_distribution", metrics)
            self.assertGreater(metrics["golden_question_count"], 0)

            results = read_jsonl(workspace / "evals/routed_eval_results.jsonl")
            self.assertTrue(any(item.get("selected_retriever") for item in results))

            report = (workspace / "evals/routed_comparison_report.md").read_text(encoding="utf-8")
            self.assertIn("Routed Retrieval Comparison Report", report)
            self.assertIn("Routing Accuracy", report)
            self.assertIn("Cases Where Routed Beats Default Hybrid", report)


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


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


if __name__ == "__main__":
    unittest.main()
