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


class SearchRoutedTest(unittest.TestCase):
    def test_search_routed_writes_route_and_results(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_eval_workspace(workspace)
            run_tool("build_fts_index.py", "--workspace", str(workspace))

            completed = run_tool(
                "search_routed.py",
                "--workspace",
                str(workspace),
                "--query",
                "alpha installation guide v1.0",
                "--top-k",
                "3",
                "--explain",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            tool_result = json.loads(completed.stdout)
            self.assertEqual(tool_result["status"], "success")
            self.assertEqual(tool_result["metrics"]["selected_retriever"], "fts")
            self.assertIn("routing_decision", tool_result)

            rows = read_jsonl(workspace / "retrieval/routed_results.jsonl")
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["selected_retriever"], "fts")
            self.assertGreaterEqual(len(rows[0]["retrieval_results"]), 1)
            self.assertEqual(rows[0]["retrieval_results"][0]["chunk_id"], "chunk_alpha")

    def test_search_routed_marks_refusal_candidate(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_eval_workspace(workspace)
            run_tool("build_fts_index.py", "--workspace", str(workspace))

            completed = run_tool(
                "search_routed.py",
                "--workspace",
                str(workspace),
                "--query",
                "请查询明天杭州西湖的逐小时天气预报。",
                "--top-k",
                "3",
                "--explain",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            tool_result = json.loads(completed.stdout)
            self.assertEqual(tool_result["metrics"]["query_type"], "rejection_candidate")
            self.assertTrue(tool_result["metrics"]["requires_refusal_check"])

    def test_search_routed_records_semantic_fallback(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_eval_workspace(workspace)
            run_tool("build_fts_index.py", "--workspace", str(workspace))

            completed = run_tool(
                "search_routed.py",
                "--workspace",
                str(workspace),
                "--query",
                "哪类工具适合帮助平台做智能化工作？",
                "--top-k",
                "3",
                "--explain",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            tool_result = json.loads(completed.stdout)
            self.assertEqual(tool_result["metrics"]["query_type"], "semantic_lookup")
            self.assertEqual(tool_result["metrics"]["original_retriever"], "vector")
            self.assertEqual(tool_result["metrics"]["selected_retriever"], "hybrid")
            self.assertTrue(tool_result["metrics"]["routing_fallback_applied"])
            self.assertEqual(tool_result["metrics"]["fallback_reason"], "semantic_lookup_default=hybrid")
            rows = read_jsonl(workspace / "retrieval/routed_results.jsonl")
            self.assertEqual(rows[0]["selected_retriever"], "hybrid")
            self.assertTrue(rows[0]["routing_fallback_applied"])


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
