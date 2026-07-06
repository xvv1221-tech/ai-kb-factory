# TREC-Style Standard Evaluation

## Methodology

Random sample 50 governed files with rich metadata → auto-generate 3 query types per file → measure source-file retrieval performance.

## Query Types

| Type | Generation | Example |
|---|---|---|
| keywords | tags[:3] + category | "悬架 控制臂 产品资料" |
| entity_context | entity name + content word | "索密克 下摆臂" |
| fact_short | first clause of fact statement | "球头销屈服强度≥720MPa" |

## Metrics

- **MRR** (Mean Reciprocal Rank): average of 1/rank where rank=position of correct document. SOTA ≥ 0.85.
- **Hit@10**: fraction of queries where correct doc appears in top-10.
- **Hit@1**: fraction where correct doc is #1 result.

## Suomike Results (128 queries, 50 files)

| Metric | Score | Notes |
|---|---|---|
| MRR | 0.935 | Exceeds SOTA (0.85) |
| Hit@10 | 99.2% | Near-perfect recall |
| Hit@1 | 91.4% | 9/10 queries hit at first position |

Query-type breakdown:
- keywords: MRR=0.933, Hit@10=100%
- entity_context: MRR=0.929, Hit@10=100%
- fact_short: MRR=0.943, Hit@10=97.8%

## Critical Finding: Query Formulation Matters Most

Previous evaluation used metadata labels as queries ("ENT_COMPANY 索密克") → MRR=0.732.
Switching to realistic user queries ("索密克 下摆臂 性能试验") → MRR=0.935.

**Lesson:** Don't test with machine-readable labels. Test with human-searchable keywords.

## Limitations

- Auto-generated ground truth (source file = relevant). No human annotation.
- Single-relevance-doc model: only the source file is considered relevant.
- No ranking quality measurement beyond MRR (no nDCG with graded relevance).
- Entity-based ground truth expansion dilutes precision (117 avg relevant docs → meaningless P@5).

## Script

Evaluation script at `scripts/trec_eval.py` in this skill.
