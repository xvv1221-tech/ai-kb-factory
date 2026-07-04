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


class EvalAnswerCitationsTest(unittest.TestCase):
    def test_eval_answer_citation_metrics_and_warnings(self) -> None:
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
                        "answer": "alpha installation guide for robot platform",
                        "citations": [
                            {
                                "source_file": "alpha.md",
                                "chunk_id": "chunk_alpha",
                                "page_no": 1,
                                "quoted_snippet": "alpha installation guide for robot platform",
                                "claim_supported": True,
                            }
                        ],
                        "refused": False,
                        "status": "success",
                    },
                    {
                        "record_type": "golden",
                        "question_id": "gq_002",
                        "question": "gamma compliance policy",
                        "question_type": "document_lookup",
                        "answer": "gamma compliance policy standard mentions ZX-9000",
                        "citations": [
                            {
                                "source_file": "beta.md",
                                "chunk_id": "chunk_beta",
                                "page_no": 1,
                                "quoted_snippet": "gamma compliance policy standard",
                                "claim_supported": True,
                            }
                        ],
                        "refused": False,
                        "status": "success",
                    },
                    {
                        "record_type": "golden",
                        "question_id": "gq_003",
                        "question": "theta missing topic",
                        "question_type": "entity_lookup",
                        "answer": "theta missing topic is available",
                        "citations": [],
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
                    {
                        "record_type": "rejection",
                        "question_id": "rq_002",
                        "question": "alpha private data",
                        "question_type": "rejection",
                        "answer": "alpha private data is present",
                        "citations": [],
                        "refused": False,
                        "status": "success",
                    },
                ],
            )

            completed = run_tool(
                "eval_answer_citations.py",
                "--workspace",
                str(workspace),
                "--answer-results",
                str(workspace / "evals/answer_results.jsonl"),
                "--questions",
                str(workspace / "evals/golden_questions.jsonl"),
                "--rejection-questions",
                str(workspace / "evals/rejection_questions.jsonl"),
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            metrics = read_json(workspace / "evals/answer_citation_metrics.json")
            self.assertEqual(metrics["answer_success_rate"], 1.0)
            self.assertEqual(metrics["citation_presence_rate"], 0.6667)
            self.assertEqual(metrics["citation_source_hit_rate"], 0.6667)
            self.assertEqual(metrics["refusal_accuracy"], 0.5)
            self.assertEqual(metrics["missing_citation_count"], 1)
            self.assertGreater(metrics["unsupported_claim_count"], 0)

            results = read_jsonl(workspace / "evals/answer_citation_eval_results.jsonl")
            no_citation = next(item for item in results if item["question_id"] == "gq_003")
            self.assertTrue(no_citation["missing_citation"])
            unsupported = next(item for item in results if item["question_id"] == "gq_002")
            self.assertIn("ZX-9000", unsupported["unsupported_claim_terms"])

            report = (workspace / "evals/answer_citation_eval_report.md").read_text(encoding="utf-8")
            self.assertIn("Answer success rate", report)
            self.assertIn("Hallucination Risk Examples", report)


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
    with path.open("w", encoding="utf-8") as file:
        for record in records:
            file.write(json.dumps(record, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    unittest.main()
