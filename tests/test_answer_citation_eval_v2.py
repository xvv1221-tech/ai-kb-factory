from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class AnswerCitationEvalV2Test(unittest.TestCase):
    def test_v2_comparison_and_demo_safe_policy(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_workspace(workspace, high_risk_weak=False)

            completed = run_tool(
                "eval_answer_citations_v2.py",
                "--workspace",
                str(workspace),
                "--answer-results",
                "evals/answer_results.jsonl",
                "--repaired-answer-results",
                "evals/repaired_answer_results.jsonl",
                "--evidence-results",
                "evals/evidence_verification_results.jsonl",
                "--questions",
                "evals/expanded_golden_questions.jsonl",
                "--rejection-questions",
                "evals/expanded_rejection_questions.jsonl",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            tool_result = json.loads(completed.stdout)
            self.assertEqual(tool_result["status"], "success")
            metrics = read_json(workspace / "evals/answer_citation_eval_v2_metrics.json")
            self.assertGreater(metrics["before_metrics"]["unsupported_claim_count"], 0)
            self.assertEqual(metrics["after_metrics"]["unsupported_claim_count"], 0)
            self.assertEqual(metrics["after_metrics"]["hallucination_risk_count"], 0)
            self.assertTrue(metrics["demo_safe_policy"]["demo_safe_candidate"])
            self.assertEqual(metrics["questions_improved_by_repair_count"], 1)

            rows = read_jsonl(workspace / "evals/answer_citation_eval_v2_results.jsonl")
            improved = next(item for item in rows if item["question_id"] == "gq_001")
            self.assertTrue(improved["improved_by_repair"])

            report = (workspace / "evals/answer_citation_eval_v2_report.md").read_text(encoding="utf-8")
            self.assertIn("demo_safe_candidate: true", report)

    def test_high_risk_weak_support_blocks_demo_safe(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_workspace(workspace, high_risk_weak=True)

            completed = run_tool(
                "eval_answer_citations_v2.py",
                "--workspace",
                str(workspace),
                "--answer-results",
                "evals/answer_results.jsonl",
                "--repaired-answer-results",
                "evals/repaired_answer_results.jsonl",
                "--evidence-results",
                "evals/evidence_verification_results.jsonl",
                "--questions",
                "evals/expanded_golden_questions.jsonl",
                "--rejection-questions",
                "evals/expanded_rejection_questions.jsonl",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            metrics = read_json(workspace / "evals/answer_citation_eval_v2_metrics.json")
            self.assertFalse(metrics["demo_safe_policy"]["demo_safe_candidate"])
            self.assertIn("high_risk_weak_support_zero", metrics["demo_safe_policy"]["blockers"])

    def test_calibrated_weak_support_can_clear_demo_safe_blocker(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_workspace(workspace, high_risk_weak=True)
            write_jsonl(
                workspace / "evals/weak_support_calibration_results.jsonl",
                [
                    {
                        "question_id": "gq_001",
                        "claim_id": "gq_001_claim_001",
                        "weak_support_reason": "valid_but_rule_too_strict",
                        "calibrated_weak_support_reason": "valid_but_rule_too_strict",
                        "risk_level": "low",
                        "calibrated_risk_level": "low",
                        "action": "keep",
                        "calibration_status": "accepted",
                    }
                ],
            )

            completed = run_tool(
                "eval_answer_citations_v2.py",
                "--workspace",
                str(workspace),
                "--answer-results",
                "evals/answer_results.jsonl",
                "--repaired-answer-results",
                "evals/repaired_answer_results.jsonl",
                "--evidence-results",
                "evals/evidence_verification_results.jsonl",
                "--weak-support-analysis",
                "evals/weak_support_calibration_results.jsonl",
                "--questions",
                "evals/expanded_golden_questions.jsonl",
                "--rejection-questions",
                "evals/expanded_rejection_questions.jsonl",
                "--output-prefix",
                "answer_citation_eval_v2_calibrated",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            metrics = read_json(workspace / "evals/answer_citation_eval_v2_calibrated_metrics.json")
            self.assertTrue(metrics["demo_safe_policy"]["demo_safe_candidate"])
            self.assertEqual(metrics["high_risk_weak_support_count"], 0)
            self.assertTrue((workspace / "evals/answer_citation_eval_v2_calibrated_report.md").exists())


def make_workspace(workspace: Path, *, high_risk_weak: bool) -> None:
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
    write_jsonl(
        workspace / "evals/expanded_golden_questions.jsonl",
        [
            {
                "question_id": "gq_001",
                "question": "alpha installation guide",
                "question_type": "exact_lookup",
                "expected_source_files": ["file_alpha"],
                "expected_terms": ["alpha", "installation"],
                "expected_answer_hint": "alpha installation",
                "difficulty": "easy",
                "must_retrieve": True,
            }
        ],
    )
    write_jsonl(
        workspace / "evals/expanded_rejection_questions.jsonl",
        [
            {
                "question_id": "rq_001",
                "question": "missing payroll topic",
                "reason": "out_of_scope",
                "must_refuse": True,
                "forbidden_overlap_terms": [],
            }
        ],
    )
    base_citation = {
        "source_file": "alpha.md",
        "chunk_id": "chunk_alpha",
        "page_no": 1,
        "quoted_snippet": "alpha installation guide for robot platform",
        "claim_supported": True,
    }
    write_jsonl(
        workspace / "evals/answer_results.jsonl",
        [
            {
                "record_type": "golden",
                "question_id": "gq_001",
                "question": "alpha installation guide",
                "question_type": "exact_lookup",
                "answer": "alpha installation guide for robot platform. ZX-9000 is certified.",
                "citations": [base_citation],
                "refused": False,
                "status": "success",
            },
            {
                "record_type": "rejection",
                "question_id": "rq_001",
                "question": "missing payroll topic",
                "question_type": "rejection",
                "answer": "当前知识库没有找到充分依据。",
                "citations": [],
                "refused": True,
                "status": "refused",
            },
        ],
    )
    write_jsonl(
        workspace / "evals/repaired_answer_results.jsonl",
        [
            {
                "record_type": "golden",
                "question_id": "gq_001",
                "question": "alpha installation guide",
                "question_type": "exact_lookup",
                "answer": "alpha installation guide for robot platform",
                "citations": [base_citation],
                "refused": False,
                "status": "success",
            },
            {
                "record_type": "rejection",
                "question_id": "rq_001",
                "question": "missing payroll topic",
                "question_type": "rejection",
                "answer": "当前知识库没有找到充分依据。",
                "citations": [],
                "refused": True,
                "status": "refused",
            },
        ],
    )
    if high_risk_weak:
        claim = "ZX-9000 is certified"
        keywords = ["ZX-9000", "certified"]
        snippets = ["alpha installation guide"]
    else:
        claim = "alpha installation guide for robot platform"
        keywords = ["alpha", "installation", "guide", "robot", "platform"]
        snippets = ["alpha installation guide for robot platform"]
    write_jsonl(
        workspace / "evals/evidence_verification_results.jsonl",
        [
            {
                "question_id": "gq_001",
                "claim_id": "gq_001_claim_001",
                "claim_text": claim,
                "claim_keywords": keywords,
                "citation_refs": ["chunk_alpha"],
                "support_status": "weakly_supported",
                "support_reason": "partial evidence overlap",
                "evidence_snippets": snippets,
            }
        ],
    )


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
