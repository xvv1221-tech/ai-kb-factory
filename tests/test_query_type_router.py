from __future__ import annotations

import unittest

from kb_harness.query_type_router import classify_query_type


class QueryTypeRouterTest(unittest.TestCase):
    def test_exact_lookup_routes_to_fts(self) -> None:
        route = classify_query_type("ISO 56005 奖补政策对应哪个标准主题？")
        self.assertEqual(route.query_type, "exact_lookup")
        self.assertEqual(route.retriever, "fts")
        self.assertFalse(route.requires_refusal_check)
        self.assertTrue(route.matched_rules)

    def test_cross_doc_summary_routes_to_hybrid(self) -> None:
        route = classify_query_type("哪些资料同时涉及标准化试点、浙江省政策或 ISO 奖补方向？")
        self.assertEqual(route.query_type, "cross_doc_summary")
        self.assertEqual(route.retriever, "hybrid")

    def test_semantic_lookup_falls_back_to_hybrid(self) -> None:
        route = classify_query_type("外贸销售流程中，哪类 AI 工具能帮助 B2B 场景做智能化工作？")
        self.assertEqual(route.query_type, "semantic_lookup")
        self.assertEqual(route.original_retriever, "vector")
        self.assertEqual(route.retriever, "hybrid")
        self.assertTrue(route.routing_fallback_applied)
        self.assertEqual(route.fallback_reason, "semantic_lookup_default=hybrid")

    def test_risk_trace_routes_to_hybrid(self) -> None:
        route = classify_query_type("哪些资料提示申报过程中存在待补、复核或需要确认的事项？")
        self.assertEqual(route.query_type, "risk_trace")
        self.assertEqual(route.retriever, "hybrid")

    def test_setup_usage_routes_to_fts(self) -> None:
        route = classify_query_type("ClawdBot 从安装到 Slack 集成，需要查哪些基础配置步骤？")
        self.assertEqual(route.query_type, "setup_usage")
        self.assertIn(route.retriever, {"fts", "hybrid"})

    def test_rejection_candidate_requires_refusal_check(self) -> None:
        route = classify_query_type("请查询明天杭州西湖的逐小时天气预报。")
        self.assertEqual(route.query_type, "rejection_candidate")
        self.assertEqual(route.retriever, "hybrid")
        self.assertTrue(route.requires_refusal_check)


if __name__ == "__main__":
    unittest.main()
