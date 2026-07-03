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

from test_build_fts_index import make_fts_workspace


class SearchFTSTest(unittest.TestCase):
    def test_search_fts_returns_ranked_result_for_chinese_query(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_fts_workspace(workspace)
            run_tool("build_fts_index.py", "--workspace", str(workspace))

            completed = run_tool("search_fts.py", "--workspace", str(workspace), "--query", "浙江 标准化 培训", "--top-k", "2")

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            tool_result = json.loads(completed.stdout)
            self.assertEqual(tool_result["status"], "success")
            rows = read_jsonl(workspace / "retrieval/fts_results.jsonl")
            self.assertGreaterEqual(len(rows), 1)
            self.assertEqual(rows[0]["chunk_id"], "chunk_cn")
            self.assertIn("context_header", rows[0])
            self.assertIn("content_snippet", rows[0])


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
