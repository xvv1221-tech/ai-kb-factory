from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class AnalyzeWeakSupportTest(unittest.TestCase):
    def test_classifies_weak_support_reasons_and_risk(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_workspace(workspace)
            write_jsonl(
                workspace / "evals/evidence_verification_results.jsonl",
                [
                    {
                        "question_id": "gq_001",
                        "claim_id": "gq_001_claim_001",
                        "claim_text": "以下资料同时涉及 alpha installation guide and robot platform",
                        "claim_keywords": ["alpha", "installation", "robot", "platform"],
                        "citation_refs": ["chunk_alpha"],
                        "support_status": "weakly_supported",
                        "support_reason": "partial evidence overlap: alpha, installation",
                        "evidence_snippets": ["alpha installation guide for robot platform"],
                    },
                    {
                        "question_id": "gq_002",
                        "claim_id": "gq_002_claim_001",
                        "claim_text": "ZX-9000 is certified",
                        "claim_keywords": ["ZX-9000", "certified"],
                        "citation_refs": ["chunk_alpha"],
                        "support_status": "weakly_supported",
                        "support_reason": "partial evidence overlap",
                        "evidence_snippets": ["alpha installation guide"],
                    },
                    {
                        "question_id": "gq_003",
                        "claim_id": "gq_003_claim_001",
                        "claim_text": "alpha",
                        "claim_keywords": ["alpha"],
                        "citation_refs": ["chunk_alpha"],
                        "support_status": "weakly_supported",
                        "support_reason": "partial evidence overlap: alpha",
                        "evidence_snippets": ["alpha"],
                    },
                ],
            )

            completed = run_tool(
                "analyze_weak_support.py",
                "--workspace",
                str(workspace),
                "--evidence-results",
                "evals/evidence_verification_results.jsonl",
                "--answer-results",
                "evals/answer_results.jsonl",
                "--chunks",
                "chunks/chunks.jsonl",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            metrics = json.loads(completed.stdout)["metrics"]
            self.assertEqual(metrics["weakly_supported_claim_count"], 3)
            self.assertEqual(metrics["high_risk_weak_support_count"], 1)

            rows = read_jsonl(workspace / "evals/weak_support_analysis.jsonl")
            reasons = {row["claim_id"]: row["weak_support_reason"] for row in rows}
            self.assertEqual(reasons["gq_001_claim_001"], "claim_too_broad")
            self.assertEqual(reasons["gq_002_claim_001"], "should_be_unsupported")
            self.assertEqual(reasons["gq_003_claim_001"], "citation_too_short")

            report = (workspace / "evals/weak_support_analysis_report.md").read_text(encoding="utf-8")
            self.assertIn("Weakly supported claims", report)


def make_workspace(workspace: Path) -> None:
    (workspace / "chunks").mkdir(parents=True)
    (workspace / "evals").mkdir(parents=True)
    write_jsonl(
        workspace / "chunks/chunks.jsonl",
        [
            {
                "chunk_id": "chunk_alpha",
                "file_id": "file_alpha",
                "source_file": "alpha.md",
                "page_no": 1,
                "chunk_text": "alpha installation guide for robot platform",
            }
        ],
    )
    write_jsonl(workspace / "evals/answer_results.jsonl", [{"question_id": "gq_001"}])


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


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records), encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
