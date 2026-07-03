from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


class ExpandedEvalSchemaTest(unittest.TestCase):
    def test_expanded_question_files_are_schema_valid_and_desensitized(self) -> None:
        golden = read_jsonl(REPO_ROOT / "evals/expanded_golden_questions.jsonl")
        rejection = read_jsonl(REPO_ROOT / "evals/expanded_rejection_questions.jsonl")

        self.assertGreaterEqual(len(golden), 25)
        self.assertLessEqual(len(golden), 50)
        self.assertGreaterEqual(len(rejection), 10)
        self.assertLessEqual(len(rejection), 15)

        required = {
            "question_id",
            "question",
            "question_type",
            "expected_source_files",
            "expected_terms",
            "expected_answer_hint",
            "difficulty",
            "must_retrieve",
            "notes",
        }
        question_types = {item["question_type"] for item in golden}
        self.assertTrue(
            {
                "exact_lookup",
                "semantic_lookup",
                "document_lookup",
                "entity_lookup",
                "cross_doc_summary",
                "comparison",
                "risk_trace",
                "setup_usage",
            }.issubset(question_types)
        )

        for item in golden + rejection:
            self.assertTrue(required.issubset(item), item)
            self.assertIn(item["difficulty"], {"easy", "medium", "hard"})
            serialized = json.dumps(item, ensure_ascii=False)
            self.assertNotRegex(serialized, re.compile(r"/Users/|/Volumes/|\\\\"))
            self.assertNotRegex(serialized, re.compile(r"sk-[A-Za-z0-9_-]{8,}"))
            self.assertLess(len(serialized), 1000)


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


if __name__ == "__main__":
    unittest.main()
