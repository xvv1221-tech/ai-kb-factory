from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class DemoAnswerSafetyGateTest(unittest.TestCase):
    def test_approved_and_refused_outputs_when_policy_passes(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_workspace(
                workspace,
                answers=[
                    approved_answer("gq_001"),
                    rejection_answer("rq_001", refused=True),
                ],
                weak_rows=[],
                metrics=passing_metrics(),
            )

            completed = run_tool("apply_demo_answer_safety_gate.py", "--workspace", str(workspace))

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            metrics = read_json(workspace / "evals/demo_answer_safety_metrics.json")
            self.assertTrue(metrics["demo_safe_candidate"])
            self.assertEqual(metrics["approved_count"], 1)
            self.assertEqual(metrics["refused_count"], 1)
            self.assertEqual(metrics["blocked_for_demo_count"], 0)
            self.assertTrue(metrics["internal_demo_safe"])
            self.assertFalse(metrics["external_demo_safe"])

            results = {row["question_id"]: row for row in read_jsonl(workspace / "evals/demo_safe_answer_results.jsonl")}
            self.assertEqual(results["gq_001"]["status"], "approved")
            self.assertTrue(results["gq_001"]["safety_gate_passed"])
            self.assertEqual(results["rq_001"]["status"], "refused")

    def test_high_risk_weak_support_blocks_answer(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_workspace(
                workspace,
                answers=[approved_answer("gq_001")],
                weak_rows=[
                    {
                        "question_id": "gq_001",
                        "claim_id": "gq_001_claim_001",
                        "risk_level": "high",
                        "weak_support_reason": "should_be_unsupported",
                    }
                ],
                metrics=passing_metrics(high_risk=1),
            )

            completed = run_tool("apply_demo_answer_safety_gate.py", "--workspace", str(workspace))

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            row = read_jsonl(workspace / "evals/demo_safe_answer_results.jsonl")[0]
            self.assertEqual(row["status"], "blocked_for_demo")
            self.assertIn("high_risk_weak_support", row["block_reasons"])
            metrics = read_json(workspace / "evals/demo_answer_safety_metrics.json")
            self.assertFalse(metrics["demo_safe_candidate"])

    def test_unsupported_claim_blocks_answer(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            answer = approved_answer("gq_001")
            answer["citations"][0]["claim_supported"] = False
            make_workspace(workspace, answers=[answer], weak_rows=[], metrics=passing_metrics())

            completed = run_tool("apply_demo_answer_safety_gate.py", "--workspace", str(workspace))

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            row = read_jsonl(workspace / "evals/demo_safe_answer_results.jsonl")[0]
            self.assertEqual(row["status"], "blocked_for_demo")
            self.assertIn("unsupported_claim", row["block_reasons"])

    def test_missing_citation_blocks_answer(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            answer = approved_answer("gq_001")
            answer["citations"] = []
            make_workspace(workspace, answers=[answer], weak_rows=[], metrics=passing_metrics())

            completed = run_tool("apply_demo_answer_safety_gate.py", "--workspace", str(workspace))

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            row = read_jsonl(workspace / "evals/demo_safe_answer_results.jsonl")[0]
            self.assertEqual(row["status"], "blocked_for_demo")
            self.assertIn("missing_citation", row["block_reasons"])

    def test_rejection_question_not_refused_is_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_workspace(workspace, answers=[rejection_answer("rq_001", refused=False)], weak_rows=[], metrics=passing_metrics())

            completed = run_tool("apply_demo_answer_safety_gate.py", "--workspace", str(workspace))

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            row = read_jsonl(workspace / "evals/demo_safe_answer_results.jsonl")[0]
            self.assertEqual(row["status"], "blocked_for_demo")
            self.assertIn("rejection_not_refused", row["block_reasons"])

    def test_failing_overall_policy_blocks_non_refused_answer(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            bad_metrics = passing_metrics()
            bad_metrics["after_metrics"]["hallucination_risk_count"] = 1
            make_workspace(workspace, answers=[approved_answer("gq_001")], weak_rows=[], metrics=bad_metrics)

            completed = run_tool("apply_demo_answer_safety_gate.py", "--workspace", str(workspace))

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            metrics = read_json(workspace / "evals/demo_answer_safety_metrics.json")
            self.assertFalse(metrics["demo_safe_candidate"])
            self.assertEqual(metrics["blocked_for_demo_count"], 1)
            self.assertIn("hallucination_risk_zero", metrics["overall_policy_blockers"])


def make_workspace(workspace: Path, *, answers: list[dict], weak_rows: list[dict], metrics: dict) -> None:
    (workspace / "chunks").mkdir(parents=True)
    (workspace / "evals").mkdir(parents=True)
    (workspace / "reports").mkdir(parents=True)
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
    write_jsonl(workspace / "evals/calibrated_answer_results.jsonl", answers)
    write_jsonl(workspace / "evals/weak_support_calibration_results.jsonl", weak_rows)
    write_json(workspace / "evals/answer_citation_eval_v2_calibrated_metrics.json", metrics)


def approved_answer(question_id: str) -> dict:
    return {
        "record_type": "golden",
        "question_id": question_id,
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
    }


def rejection_answer(question_id: str, *, refused: bool) -> dict:
    return {
        "record_type": "rejection",
        "question_id": question_id,
        "question": "missing payroll topic",
        "question_type": "rejection_candidate",
        "answer": "当前知识库没有找到充分依据。" if refused else "alpha installation guide for robot platform",
        "citations": [] if refused else approved_answer("tmp")["citations"],
        "refused": refused,
        "status": "refused" if refused else "success",
    }


def passing_metrics(*, high_risk: int = 0) -> dict:
    return {
        "schema_version": "0.1.0",
        "after_metrics": {
            "answer_success_rate": 1.0,
            "citation_presence_rate": 1.0,
            "citation_coverage_rate": 1.0,
            "citation_source_hit_rate": 1.0,
            "refusal_accuracy": 1.0,
            "over_refusal_rate": 0.0,
            "unsupported_claim_count": 0,
            "missing_citation_count": 0,
            "hallucination_risk_count": 0,
        },
        "high_risk_weak_support_count": high_risk,
    }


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


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records), encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
