from __future__ import annotations

import unittest

from kb_harness.retrieval_utils import reciprocal_rank_fusion


class RRFTest(unittest.TestCase):
    def test_rrf_deduplicates_and_reranks_shared_hits(self) -> None:
        vector_results = [
            {"chunk_id": "a", "rank": 1, "score": 0.9, "content_snippet": "a"},
            {"chunk_id": "b", "rank": 2, "score": 0.8, "content_snippet": "b"},
        ]
        fts_results = [
            {"chunk_id": "b", "rank": 1, "score": 1.0, "content_snippet": "b"},
            {"chunk_id": "c", "rank": 2, "score": 0.7, "content_snippet": "c"},
        ]

        fused = reciprocal_rank_fusion(vector_results, fts_results, top_k=3, rrf_k=60)

        self.assertEqual([item["chunk_id"] for item in fused], ["b", "a", "c"])
        self.assertEqual(fused[0]["vector_rank"], 2)
        self.assertEqual(fused[0]["fts_rank"], 1)
        self.assertEqual(fused[0]["source"], "vector+fts")


if __name__ == "__main__":
    unittest.main()
