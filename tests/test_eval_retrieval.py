from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from kb_harness.vector_utils import fake_embedding

REPO_ROOT = Path(__file__).resolve().parents[1]


class EvalRetrievalTest(unittest.TestCase):
    def test_eval_retrieval_metrics_and_report(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_eval_workspace(workspace)

            completed = subprocess.run(
                [
                    sys.executable,
                    str(REPO_ROOT / "tools/eval_retrieval.py"),
                    "--workspace",
                    str(workspace),
                    "--questions",
                    str(workspace / "evals/golden_questions.jsonl"),
                    "--rejection-questions",
                    str(workspace / "evals/rejection_questions.jsonl"),
                    "--top-k",
                    "5",
                    "--retriever",
                    "vector",
                ],
                cwd=REPO_ROOT,
                text=True,
                capture_output=True,
                check=False,
            )

            self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
            tool_result = json.loads(completed.stdout)
            self.assertEqual(tool_result["status"], "success")

            metrics = read_json(workspace / "evals/retrieval_eval_metrics.json")
            self.assertEqual(metrics["golden_question_count"], 3)
            self.assertEqual(metrics["rejection_question_count"], 2)
            self.assertEqual(metrics["recall_at_5"], 0.6667)
            self.assertEqual(metrics["mrr"], 0.6667)
            self.assertEqual(metrics["hit_at_1"], 0.6667)
            self.assertEqual(metrics["hit_at_3"], 0.6667)
            self.assertEqual(metrics["hit_at_5"], 0.6667)
            self.assertEqual(metrics["source_file_hit_rate"], 0.6667)
            self.assertEqual(metrics["expected_term_hit_rate"], 0.6667)
            self.assertEqual(metrics["rejection_false_positive_rate"], 0.5)
            self.assertEqual(metrics["no_answer_candidate_rate"], 0.5)

            results = read_jsonl(workspace / "evals/retrieval_eval_results.jsonl")
            failed = [item for item in results if item.get("record_type") == "golden" and item.get("failure_reason") != "passed"]
            self.assertEqual(failed[0]["question_id"], "gq_003")
            self.assertEqual(failed[0]["failure_reason"], "expected_source_missing")

            report = (workspace / "evals/retrieval_eval_report.md").read_text(encoding="utf-8")
            self.assertIn("Recall@5: 0.6667", report)
            self.assertIn("Rejection false positive rate: 0.5", report)
            self.assertIn("是否建议进入 FTS5 + RRF", report)

    def test_eval_retrieval_supports_vector_fts_and_hybrid(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            workspace = Path(temp_dir) / "workspace"
            make_eval_workspace(workspace)
            build_fts = subprocess.run(
                [sys.executable, str(REPO_ROOT / "tools/build_fts_index.py"), "--workspace", str(workspace)],
                cwd=REPO_ROOT,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(build_fts.returncode, 0, build_fts.stdout + build_fts.stderr)

            for retriever in ("vector", "fts", "hybrid"):
                completed = subprocess.run(
                    [
                        sys.executable,
                        str(REPO_ROOT / "tools/eval_retrieval.py"),
                        "--workspace",
                        str(workspace),
                        "--questions",
                        str(workspace / "evals/golden_questions.jsonl"),
                        "--rejection-questions",
                        str(workspace / "evals/rejection_questions.jsonl"),
                        "--top-k",
                        "5",
                        "--retriever",
                        retriever,
                    ],
                    cwd=REPO_ROOT,
                    text=True,
                    capture_output=True,
                    check=False,
                )
                self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)
                metrics = read_json(workspace / f"evals/{retriever}_eval_metrics.json")
                self.assertEqual(metrics["retriever"], retriever)
                self.assertEqual(metrics["golden_question_count"], 3)

            comparison_report = (workspace / "evals/hybrid_comparison_report.md").read_text(encoding="utf-8")
            self.assertIn("Vector-only Metrics", comparison_report)
            self.assertIn("FTS-only Metrics", comparison_report)
            self.assertIn("Hybrid RRF Metrics", comparison_report)


def make_eval_workspace(workspace: Path) -> None:
    (workspace / "chunks").mkdir(parents=True)
    (workspace / "indexes/vector").mkdir(parents=True)
    (workspace / "evals").mkdir(parents=True)
    (workspace / "logs").mkdir(parents=True)
    chunks = [
        {
            "chunk_id": "chunk_alpha",
            "file_id": "file_alpha",
            "source_ref": "file_alpha:chunk:1",
            "source_file": "alpha.md",
            "page_no": 1,
            "text": "alpha installation guide for robot platform",
            "chunk_text": "alpha installation guide for robot platform",
        },
        {
            "chunk_id": "chunk_beta",
            "file_id": "file_beta",
            "source_ref": "file_beta:chunk:1",
            "source_file": "beta.md",
            "page_no": 1,
            "text": "gamma compliance policy standard",
            "chunk_text": "gamma compliance policy standard",
        },
        {
            "chunk_id": "chunk_delta",
            "file_id": "file_delta",
            "source_ref": "file_delta:chunk:1",
            "source_file": "delta.md",
            "page_no": 1,
            "text": "delta maintenance checklist",
            "chunk_text": "delta maintenance checklist",
        },
    ]
    write_jsonl(workspace / "chunks/chunks.jsonl", chunks)
    write_jsonl(
        workspace / "indexes/vector/embeddings.jsonl",
        [
            {"chunk_id": item["chunk_id"], "file_id": item["file_id"], "source_ref": item["source_ref"], "vector": fake_embedding(item["text"], dimensions=8)}
            for item in chunks
        ],
    )
    write_json(
        workspace / "indexes/vector_manifest.json",
        {
            "embedding_mode": "mock",
            "provider": "fake",
            "model": "fake-embedding",
            "vector_count": 3,
            "dimension": 8,
            "fallback_used": False,
            "created_at": "2026-01-01T00:00:00Z",
        },
    )
    write_jsonl(
        workspace / "evals/golden_questions.jsonl",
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
            },
            {
                "question_id": "gq_002",
                "question": "gamma compliance policy",
                "question_type": "document_lookup",
                "expected_source_files": ["file_beta"],
                "expected_terms": ["gamma", "policy"],
                "expected_answer_hint": "gamma policy",
                "difficulty": "easy",
                "must_retrieve": True,
            },
            {
                "question_id": "gq_003",
                "question": "theta missing topic",
                "question_type": "entity_lookup",
                "expected_source_files": ["file_missing"],
                "expected_terms": ["theta"],
                "expected_answer_hint": "missing source",
                "difficulty": "hard",
                "must_retrieve": True,
            },
        ],
    )
    write_jsonl(
        workspace / "evals/rejection_questions.jsonl",
        [
            {
                "question_id": "rq_001",
                "question": "payroll bank account",
                "reason": "out_of_scope",
                "must_refuse": True,
                "forbidden_overlap_terms": ["bank_account_absent"],
            },
            {
                "question_id": "rq_002",
                "question": "alpha private data",
                "reason": "missing_entity",
                "must_refuse": True,
                "forbidden_overlap_terms": ["alpha"],
            },
        ],
    )


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_jsonl(path: Path, records: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record, ensure_ascii=False) + "\n" for record in records), encoding="utf-8")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


if __name__ == "__main__":
    unittest.main()
