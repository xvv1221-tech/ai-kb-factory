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


class SearchHybridTest(unittest.TestCase):
    def test_search_hybrid_fuses_vector_and_fts_results(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_eval_workspace(workspace)
            run_tool("build_fts_index.py", "--workspace", str(workspace))

            completed = run_tool(
                "search_hybrid.py",
                "--workspace",
                str(workspace),
                "--query",
                "alpha installation guide",
                "--top-k",
                "3",
                "--vector-top-k",
                "3",
                "--fts-top-k",
                "3",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            tool_result = json.loads(completed.stdout)
            self.assertEqual(tool_result["status"], "success")
            rows = read_jsonl(workspace / "retrieval/hybrid_results.jsonl")
            self.assertGreaterEqual(len(rows), 1)
            self.assertEqual(rows[0]["chunk_id"], "chunk_alpha")
            self.assertIn(rows[0]["source"], {"vector", "fts", "vector+fts"})
            self.assertIn("fused_score", rows[0])
            self.assertIn("vector_rank", rows[0])
            self.assertIn("fts_rank", rows[0])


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
