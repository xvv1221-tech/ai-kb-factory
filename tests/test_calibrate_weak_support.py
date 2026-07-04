from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class CalibrateWeakSupportTest(unittest.TestCase):
    def test_high_risk_false_positive_is_accepted_when_salient_terms_overlap(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_workspace(workspace, false_positive=True)

            completed = run_tool("calibrate_weak_support.py", "--workspace", str(workspace))

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            metrics = read_json(workspace / "evals/weak_support_calibration_metrics.json")
            self.assertEqual(metrics["high_risk_weak_support_before"], 1)
            self.assertEqual(metrics["high_risk_weak_support_after"], 0)

            rows = read_jsonl(workspace / "evals/weak_support_calibration_results.jsonl")
            self.assertEqual(rows[0]["calibration_status"], "accepted")
            self.assertEqual(rows[0]["risk_level"], "low")
            self.assertEqual(rows[0]["weak_support_reason"], "valid_but_rule_too_strict")

            answers = read_jsonl(workspace / "evals/calibrated_answer_results.jsonl")
            self.assertFalse(answers[0]["refused"])
            self.assertIn("当前资料中可见", answers[0]["answer"])

    def test_high_risk_without_overlap_is_removed_or_refused(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_workspace(workspace, false_positive=False)

            completed = run_tool("calibrate_weak_support.py", "--workspace", str(workspace))

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            tool_result = json.loads(completed.stdout)
            self.assertEqual(tool_result["status"], "success_with_warnings")

            rows = read_jsonl(workspace / "evals/weak_support_calibration_results.jsonl")
            self.assertEqual(rows[0]["action"], "remove_claim")
            self.assertEqual(rows[0]["risk_level"], "high")

            answers = read_jsonl(workspace / "evals/calibrated_answer_results.jsonl")
            self.assertTrue(answers[0]["refused"])
            self.assertEqual(answers[0]["refusal_reason"], "high_risk_weak_support_removed")

    def test_valid_but_rule_too_strict_is_low_risk_and_citation_too_short_stays_weak(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_workspace(workspace, false_positive=True)
            append_jsonl(
                workspace / "evals/weak_support_analysis.jsonl",
                [
                    {
                        "question_id": "gq_002",
                        "claim_id": "gq_002_claim_001",
                        "weak_support_reason": "valid_but_rule_too_strict",
                        "risk_level": "medium",
                        "recommended_action": "mark_supported",
                    },
                    {
                        "question_id": "gq_003",
                        "claim_id": "gq_003_claim_001",
                        "weak_support_reason": "citation_too_short",
                        "risk_level": "medium",
                        "recommended_action": "expand_context",
                    },
                ],
            )
            append_jsonl(
                workspace / "evals/evidence_verification_results.jsonl",
                [
                    {
                        "question_id": "gq_002",
                        "claim_id": "gq_002_claim_001",
                        "claim_text": "alpha platform setup",
                        "citation_refs": ["chunk_alpha"],
                        "evidence_snippets": ["alpha platform setup"],
                    },
                    {
                        "question_id": "gq_003",
                        "claim_id": "gq_003_claim_001",
                        "claim_text": "alpha",
                        "citation_refs": ["chunk_alpha"],
                        "evidence_snippets": ["alpha"],
                    },
                ],
            )

            completed = run_tool("calibrate_weak_support.py", "--workspace", str(workspace))

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            rows = {row["claim_id"]: row for row in read_jsonl(workspace / "evals/weak_support_calibration_results.jsonl")}
            self.assertEqual(rows["gq_002_claim_001"]["risk_level"], "low")
            self.assertEqual(rows["gq_002_claim_001"]["calibration_status"], "accepted")
            self.assertEqual(rows["gq_003_claim_001"]["risk_level"], "medium")
            self.assertEqual(rows["gq_003_claim_001"]["calibration_status"], "needs_context_expansion")


def make_workspace(workspace: Path, *, false_positive: bool) -> None:
    (workspace / "evals").mkdir(parents=True)
    if false_positive:
        claim = "enterprise update requires business license and inspection report"
        snippets = ["business license inspection report"]
    else:
        claim = "ZX-9000 is certified"
        snippets = ["business license inspection report"]
    citation = {
        "source_file": "redacted.md",
        "chunk_id": "chunk_alpha",
        "page_no": 1,
        "quoted_snippet": snippets[0],
        "claim_supported": True,
    }
    write_jsonl(
        workspace / "evals/weak_support_analysis.jsonl",
        [
            {
                "question_id": "gq_001",
                "claim_id": "gq_001_claim_001",
                "weak_support_reason": "should_be_unsupported",
                "risk_level": "high",
                "recommended_action": "remove_claim",
            }
        ],
    )
    write_jsonl(
        workspace / "evals/evidence_verification_results.jsonl",
        [
            {
                "question_id": "gq_001",
                "claim_id": "gq_001_claim_001",
                "claim_text": claim,
                "citation_refs": ["chunk_alpha"],
                "evidence_snippets": snippets,
            }
        ],
    )
    write_jsonl(
        workspace / "evals/repaired_answer_results.jsonl",
        [
            {
                "record_type": "golden",
                "question_id": "gq_001",
                "question": "redacted question",
                "question_type": "semantic_lookup",
                "answer": f"当前资料中可见，{claim}",
                "citations": [citation],
                "refused": False,
                "status": "success",
                "warnings": [],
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


def append_jsonl(path: Path, records: list[dict]) -> None:
    with path.open("a", encoding="utf-8") as handle:
        for record in records:
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    unittest.main()
