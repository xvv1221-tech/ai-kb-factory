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
from tools.verify_answer_evidence import split_claims


class VerifyAnswerEvidenceTest(unittest.TestCase):
    def test_split_claims_filters_transitions_and_refusals(self) -> None:
        claims = split_claims(
            "根据已检索证据：alpha installation guide supports robot platform [chunk_alpha]；"
            "ZX-9000 is certified. 当前知识库没有找到充分依据。"
        )

        self.assertIn("alpha installation guide supports robot platform", claims)
        self.assertIn("ZX-9000 is certified", claims)
        self.assertNotIn("根据已检索证据", claims)
        self.assertNotIn("当前知识库没有找到充分依据", claims)

    def test_verify_detects_missing_and_unsupported_claims(self) -> None:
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
                        "answer": "alpha installation guide supports robot platform. ZX-9000 is certified.",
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
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            tool_result = json.loads(completed.stdout)
            self.assertEqual(tool_result["status"], "success_with_warnings")
            metrics = read_json(workspace / "evals/evidence_verification_metrics.json")
            self.assertEqual(metrics["total_claims"], 3)
            self.assertEqual(metrics["unsupported_claim_count"], 1)
            self.assertEqual(metrics["missing_citation_claim_count"], 1)

            rows = read_jsonl(workspace / "evals/evidence_verification_results.jsonl")
            unsupported = [item for item in rows if item["support_status"] == "unsupported"]
            missing = [item for item in rows if item["support_status"] == "missing_citation"]
            self.assertEqual(unsupported[0]["recommended_action"], "remove")
            self.assertEqual(missing[0]["recommended_action"], "revise")
            self.assertIn("chunk_beta", missing[0]["citation_refs"])

            report = (workspace / "evals/evidence_verification_report.md").read_text(encoding="utf-8")
            self.assertIn("Total claims", report)
            self.assertIn("Recommended Repairs", report)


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
