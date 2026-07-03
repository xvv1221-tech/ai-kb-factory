from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class GenerateEvalQuestionCandidatesTest(unittest.TestCase):
    def test_generates_pending_human_review_candidates_without_llm_calls(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_candidate_workspace(workspace)

            completed = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "tools/generate_eval_question_candidates.py"),
                    "--workspace",
                    str(workspace),
                    "--max-candidates",
                    "5",
                ],
                cwd=REPO_ROOT,
                text=True,
                capture_output=True,
                check=False,
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            tool_result = json.loads(completed.stdout)
            self.assertIn(tool_result["status"], {"success", "success_with_warnings"})
            self.assertGreater(tool_result["metrics"]["candidates"], 0)

            candidates = read_jsonl(workspace / "evals/golden_question_candidates.jsonl")
            self.assertTrue(candidates)
            self.assertTrue(all(item["status"] == "pending_human_review" for item in candidates))
            sourced = [item for item in candidates if item["generation_method"] != "rule_based_wiki_terms"]
            self.assertTrue(sourced)
            self.assertTrue(all(item["candidate_source_files"] for item in sourced))
            self.assertTrue(all(item["generation_method"].startswith("rule_based") for item in candidates))
            self.assertFalse((workspace / "evals/golden_questions.jsonl").exists())

            llm_calls = workspace / "logs/llm_calls.jsonl"
            self.assertEqual(llm_calls.read_text(encoding="utf-8"), "")


def make_candidate_workspace(workspace: Path) -> None:
    (workspace / "metadata").mkdir(parents=True)
    (workspace / "chunks").mkdir(parents=True)
    (workspace / "wiki").mkdir(parents=True)
    write_jsonl(
        workspace / "metadata/file_metadata.jsonl",
        [
            {
                "file_id": "file_tool",
                "category_level1": "产品资料",
                "tags": ["AI Agent", "Slack集成", "配置指南"],
                "entities": ["ClawdBot"],
            }
        ],
    )
    write_jsonl(
        workspace / "chunks/chunks.jsonl",
        [
            {
                "chunk_id": "chunk_tool_1",
                "file_id": "file_tool",
                "category": "产品资料",
                "tags": ["AI Agent", "Slack集成"],
                "text": "ClawdBot Slack 集成 配置指南 Token 安装步骤",
                "chunk_text": "ClawdBot Slack 集成 配置指南 Token 安装步骤",
            }
        ],
    )
    (workspace / "wiki/index.md").write_text("# Wiki\n\nAI Agent Slack 集成 配置指南\n", encoding="utf-8")


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records), encoding="utf-8")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


if __name__ == "__main__":
    unittest.main()
