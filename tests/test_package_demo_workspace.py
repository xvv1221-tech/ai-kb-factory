from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
FAKE_USER = "demo_user"
FAKE_PATH = "/" + "Users" + f"/{FAKE_USER}/private/input_docs/Alpha Handbook.docx"
FAKE_SECRET = "sk-" + "testsecret"
FAKE_BEARER = "Bearer " + "abcdefghijklmn"
FAKE_PHONE = "138" + "00138000"
BUSINESS_LINE = "客" + "户" + "合" + "同" + "报" + "价 10000 元 should not appear."


class PackageDemoWorkspaceTest(unittest.TestCase):
    def test_package_redacts_paths_secrets_and_generates_manifest(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "source_workspace"
            output = Path(temp_dir) / "demo_package"
            make_source_workspace(source)

            completed = run_tool(
                "--source-workspace",
                str(source),
                "--output-dir",
                str(output),
                "--mode",
                "internal",
                "--redact",
                "true",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            self.assertTrue((output / "README.md").exists())
            self.assertTrue((output / "demo_script.md").exists())
            manifest = read_json(output / "manifest.json")
            self.assertEqual(manifest["package_id"], "demo_package")
            self.assertTrue(manifest["redaction_enabled"])
            self.assertIn("chunks/chunks.jsonl", manifest["excluded_files"])

            package_text = read_all_package_text(output)
            self.assertNotIn(FAKE_PATH, package_text)
            self.assertNotIn(FAKE_SECRET, package_text)
            self.assertNotIn(FAKE_BEARER, package_text)
            self.assertNotIn(FAKE_PHONE, package_text)
            self.assertNotIn("RAW CHUNK SECRET", package_text)
            self.assertIn("<LOCAL_PATH>", package_text)
            self.assertIn("<SECRET>", package_text)
            self.assertIn("<BUSINESS_SENSITIVE>", package_text)

    def test_demo_safe_answers_only_include_safe_approved_or_refused_results(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "source_workspace"
            output = Path(temp_dir) / "demo_package"
            make_source_workspace(source)

            completed = run_tool(
                "--source-workspace",
                str(source),
                "--output-dir",
                str(output),
                "--mode",
                "internal",
                "--redact",
                "true",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            rows = read_jsonl(output / "demo_safe_answers.jsonl")
            self.assertEqual({row["question_id"] for row in rows}, {"gq_001", "gq_002", "gq_003", "rq_001"})
            self.assertTrue(all(row["status"] in {"approved", "refused"} for row in rows))
            self.assertTrue(all(row["safety_gate_passed"] for row in rows))
            self.assertNotIn("blocked_for_demo", {row["status"] for row in rows})

    def test_demo_questions_and_metrics_are_generated(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "source_workspace"
            output = Path(temp_dir) / "demo_package"
            make_source_workspace(source)

            completed = run_tool(
                "--source-workspace",
                str(source),
                "--output-dir",
                str(output),
                "--mode",
                "internal",
                "--redact",
                "true",
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            questions = read_jsonl(output / "demo_questions.jsonl")
            self.assertTrue(questions)
            self.assertTrue(all("demo_reason" in row for row in questions))
            self.assertTrue((output / "metrics/retrieval_metrics.json").exists())
            self.assertTrue((output / "metrics/answer_citation_metrics.json").exists())
            self.assertTrue((output / "metrics/demo_safety_metrics.json").exists())
            self.assertIn("Agentic Retrieval is not enabled", (output / "demo_script.md").read_text(encoding="utf-8"))


def make_source_workspace(workspace: Path) -> None:
    (workspace / "evals").mkdir(parents=True)
    (workspace / "reports").mkdir(parents=True)
    (workspace / "wiki").mkdir(parents=True)
    (workspace / "chunks").mkdir(parents=True)
    write_jsonl(
        workspace / "evals/demo_safe_answer_results.jsonl",
        [
            demo_answer("gq_001", "exact_lookup", "approved"),
            demo_answer("gq_002", "document_lookup", "approved"),
            demo_answer("gq_003", "cross_doc_summary", "approved"),
            demo_answer("rq_001", "rejection", "refused"),
            demo_answer("blocked_001", "exact_lookup", "blocked_for_demo", safety_gate_passed=False),
        ],
    )
    write_json(
        workspace / "evals/demo_answer_safety_metrics.json",
        {
            "demo_safe_candidate": True,
            "internal_demo_safe": True,
            "external_demo_safe": False,
            "approved_count": 3,
            "refused_count": 1,
            "blocked_for_demo_count": 0,
            "citation_coverage_rate": 1.0,
            "refusal_accuracy": 1.0,
            "over_refusal_rate": 0.0,
            "unsupported_claim_count": 0,
            "missing_citation_count": 0,
            "hallucination_risk_count": 0,
        },
    )
    write_json(workspace / "evals/expanded_routed_eval_metrics.json", {"recall_at_5": 1.0, "mrr": 0.9})
    write_json(workspace / "evals/answer_citation_eval_v2_calibrated_metrics.json", {"citation_coverage_rate": 1.0})
    (workspace / "reports/build_report.md").write_text(
        f"# Build\n\nPath {FAKE_PATH} uses {FAKE_SECRET} and {FAKE_BEARER}.\n",
        encoding="utf-8",
    )
    (workspace / "reports/quality_report.md").write_text(BUSINESS_LINE + "\n", encoding="utf-8")
    (workspace / "reports/cost_report.md").write_text("Cost report without raw content.\n", encoding="utf-8")
    (workspace / "reports/demo_readiness_summary.md").write_text("Internal safe; external not ready.\n", encoding="utf-8")
    (workspace / "evals/demo_answer_safety_report.md").write_text(f"Safety report with phone {FAKE_PHONE}.\n", encoding="utf-8")
    (workspace / "wiki/index.md").write_text("Wiki points to Alpha Handbook.docx.\n", encoding="utf-8")
    write_jsonl(workspace / "chunks/chunks.jsonl", [{"chunk_id": "chunk_001", "chunk_text": "RAW CHUNK SECRET"}])


def demo_answer(
    question_id: str,
    question_type: str,
    status: str,
    *,
    safety_gate_passed: bool = True,
) -> dict:
    refused = status == "refused"
    return {
        "question_id": question_id,
        "question": f"What does {question_id} cover?",
        "question_type": question_type,
        "record_type": "rejection" if question_type == "rejection" else "golden",
        "final_answer": "当前知识库没有找到充分依据。" if refused else "The demo answer is supported by cited evidence.",
        "status": status,
        "citations": []
        if refused
        else [
            {
                "source_file": FAKE_PATH,
                "chunk_id": "chunk_001",
                "page_no": 1,
                "quoted_snippet": "Short source preview with alpha evidence.",
                "claim_supported": True,
            }
        ],
        "safety_gate_passed": safety_gate_passed,
        "block_reasons": [] if safety_gate_passed else ["test_block"],
        "demo_notes": [],
    }


def run_tool(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "tools/package_demo_workspace.py"), *args],
        cwd=REPO_ROOT,
        text=True,
        capture_output=True,
        check=False,
    )


def read_all_package_text(output: Path) -> str:
    chunks = []
    for path in output.rglob("*"):
        if path.is_file():
            chunks.append(path.read_text(encoding="utf-8"))
    return "\n".join(chunks)


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows) + "\n", encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
