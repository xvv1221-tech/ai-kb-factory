from __future__ import annotations

import unittest

from tools.sensitive_content_scan import dedupe_hits, default_patterns, match_patterns


class SensitivePatternsTest(unittest.TestCase):
    def test_cost_words_and_plain_amount_are_low_risk(self) -> None:
        hits = scan("本方案说明成本、费用和价格，预计 5000 元用于测试环境。")

        self.assertTrue(hits)
        self.assertTrue(all(hit["severity"] != "high" for hit in hits))
        self.assertTrue(all(hit["action"] != "review" for hit in hits))
        self.assertTrue(any(hit["rule_group"] == "low_risk_keyword" for hit in hits))

    def test_api_secret_like_tokens_stay_blocked(self) -> None:
        hits = scan("Authorization: Bearer abcdefghijklmnop and key sk-xxx")

        secret_hits = [hit for hit in hits if hit["rule_group"] == "true_secret"]
        self.assertGreaterEqual(len(secret_hits), 2)
        self.assertTrue(all(hit["severity"] == "blocked" for hit in secret_hits))
        self.assertTrue(all(hit["action"] == "block" for hit in secret_hits))

    def test_contract_amount_enters_review(self) -> None:
        hits = scan("合同金额为 5000 元，付款节点另行确认。")

        money_hits = [hit for hit in hits if hit["rule_id"] == "money"]
        self.assertEqual(len(money_hits), 1)
        self.assertEqual(money_hits[0]["severity"], "high")
        self.assertEqual(money_hits[0]["action"], "review")

    def test_repeated_money_hits_are_deduped_with_duplicate_count(self) -> None:
        hits = scan("合同金额为 5000 元。合同金额为 5000 元。合同金额为 5000 元。")

        deduped = dedupe_hits(hits)
        money_hits = [hit for hit in deduped if hit["rule_id"] == "money"]
        self.assertEqual(len(money_hits), 1)
        self.assertEqual(money_hits[0]["duplicate_count"], 3)
        self.assertTrue(money_hits[0]["dedupe_key"])

    def test_secret_like_hits_are_not_collapsed(self) -> None:
        hits = scan("token: abcdefghijk1 token: abcdefghijk2")

        secret_hits = [hit for hit in dedupe_hits(hits) if hit["rule_group"] == "true_secret"]
        self.assertEqual(len(secret_hits), 2)
        self.assertTrue(all(hit["duplicate_count"] == 1 for hit in secret_hits))


def scan(text: str) -> list[dict]:
    return match_patterns(default_patterns(), text, file_item={"file_id": "file_demo", "source_path": "/tmp/demo.txt"}, location="page:1")


if __name__ == "__main__":
    unittest.main()
