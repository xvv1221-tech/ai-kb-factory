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


class RepairAnswersTest(unittest.TestCase):
    def test_repair_removes_unsupported_and_adds_missing_citation(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_eval_workspace(workspace)
            write_jsonl(
                workspace / "evals/answer_results.jsonl",
                [
                    {
                        "record_type": "golden",
                        "question_id": "gq_001",
                        "question": "alpha installation guide",
                        "question_type": "exact_lookup",
                        "answer": "alpha installation guide for robot platform. ZX-9000 is certified.",
                        "citations": [
                            {
                                "source_file": "alpha.md",
                                "chunk_id": "chunk_alpha",
                                "page_no": 1,
                                "quoted_snippet": "alpha installation guide for robot platform",
                                "claim_supported": True,
                            }
                        ],
                        "retrieved_chunk_ids": ["chunk_alpha"],
                        "refused": False,
                        "status": "success",
                    },
                    {
                        "record_type": "golden",
                        "question_id": "gq_002",
                        "question": "gamma compliance policy",
                        "question_type": "document_lookup",
                        "answer": "gamma compliance policy standard",
                        "citations": [],
                        "retrieved_chunk_ids": ["chunk_beta"],
                        "refused": False,
                        "status": "success",
                    },
                    {
                        "record_type": "rejection",
                        "question_id": "rq_001",
                        "question": "payroll bank account",
                        "question_type": "rejection",
                        "answer": "当前知识库没有找到充分依据。",
                        "citations": [],
                        "refused": True,
                        "status": "refused",
                    },
                ],
            )

            completed = run_tool(
                "verify_answer_evidence.py",
                "--workspace",
                str(workspace),
                "--answer-results",
                "evals/answer_results.jsonl",
                "--chunks",
                "chunks/chunks.jsonl",
                "--repair",
                "true",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            repaired = read_jsonl(workspace / "evals/repaired_answer_results.jsonl")
            first = next(item for item in repaired if item["question_id"] == "gq_001")
            second = next(item for item in repaired if item["question_id"] == "gq_002")
            refused = next(item for item in repaired if item["question_id"] == "rq_001")

            self.assertNotIn("ZX-9000", first["answer"])
            self.assertFalse(first["refused"])
            self.assertIn("chunk_beta", [item["chunk_id"] for item in second["citations"]])
            self.assertFalse(second["refused"])
            self.assertTrue(refused["refused"])
            self.assertEqual(refused["answer"], "当前知识库没有找到充分依据。")

            metrics = read_json(workspace / "evals/evidence_verification_metrics.json")
            self.assertEqual(metrics["unsupported_claim_count"], 1)
            self.assertIsNotNone(metrics["after_answer_citation_metrics"])
            self.assertEqual(metrics["after_answer_citation_metrics"]["missing_citation_count"], 0)

    def test_repair_forces_refusal_when_no_supported_claim_remains(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_eval_workspace(workspace)
            write_jsonl(
                workspace / "evals/answer_results.jsonl",
                [
                    {
                        "record_type": "golden",
                        "question_id": "gq_003",
                        "question": "theta missing topic",
                        "question_type": "entity_lookup",
                        "answer": "ZX-9000 is certified.",
                        "citations": [
                            {
                                "source_file": "alpha.md",
                                "chunk_id": "chunk_alpha",
                                "page_no": 1,
                                "quoted_snippet": "alpha installation guide for robot platform",
                                "claim_supported": True,
                            }
                        ],
                        "retrieved_chunk_ids": ["chunk_alpha"],
                        "refused": False,
                        "status": "success",
                    }
                ],
            )

            completed = run_tool(
                "verify_answer_evidence.py",
                "--workspace",
                str(workspace),
                "--answer-results",
                "evals/answer_results.jsonl",
                "--repair",
                "true",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            repaired = read_jsonl(workspace / "evals/repaired_answer_results.jsonl")
            self.assertTrue(repaired[0]["refused"])
            self.assertEqual(repaired[0]["status"], "refused")
            self.assertEqual(repaired[0]["refusal_reason"], "unsupported_by_cited_evidence")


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


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records), encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
