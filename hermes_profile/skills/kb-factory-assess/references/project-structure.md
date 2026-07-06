# KB Factory Project Reference

## Project Layout

```
ai-kb-factory-harness/
├── README.md
├── pyproject.toml
├── CHANGELOG.md
├── .env / .env.example
├── configs/          # taxonomy.yaml, thresholds.json, embedding/llm configs
├── tools/            # CLI tool harness (scan, parse, govern, chunk, index, eval, etc.)
├── tests/            # Unit tests
├── kb_harness/       # Core library
├── schemas/          # JSON schemas for outputs
├── scripts/          # Helper scripts
├── kb_workspace/     # All workspaces (hermes_run_*, real_embedding_smoke_*, etc.)
├── kb_workspace_template/
├── demo_packages/    # Packaged demo outputs
├── evals/            # Evaluation question sets
├── docs/
│   ├── reports/      # Acceptance reports
│   └── validation/   # Milestone validation summaries
└── examples/
```

## Key Workspace: real_embedding_smoke_003

```
real_embedding_smoke_003/
├── AGENT.md
├── workspace_meta.json       # workspace_id, created_at, source_path, tool_versions
├── execution_log.md          # All tool runs with timestamps and status
├── stage_contracts.json      # Input/output contracts per stage
├── task.md
├── chunks/chunks.jsonl       # Generated chunks
├── indexes/
│   ├── fts/fts.sqlite        # FTS5 index
│   ├── vector/embeddings.jsonl  # Vector embeddings
│   └── fts_manifest.json / vector_manifest.json
├── evals/                    # ALL evaluation results live here
│   ├── demo_safe_answer_results.jsonl    # Safety-gated answers (with real paths)
│   ├── evidence_verification_results.jsonl  # Claim-level verification
│   ├── evidence_verification_metrics.json
│   ├── evidence_verification_report.md
│   ├── answer_citation_eval_v2_calibrated_results.jsonl
│   ├── answer_citation_eval_v2_calibrated_metrics.json
│   ├── answer_citation_eval_v2_calibrated_weak_support_analysis.jsonl
│   ├── expanded_routed_eval_results.jsonl    # Routed retrieval eval
│   ├── demo_answer_safety_metrics.json
│   ├── demo_answer_safety_report.md
│   └── demo_readiness_summary.md (symlink to reports/)
├── reports/
│   ├── demo_readiness_summary.md
│   ├── build_report.md
│   ├── cost_report.md
│   └── real_embedding_validation_report.md
├── logs/
│   ├── llm_calls.jsonl
│   ├── tool_runs.jsonl
│   └── errors.jsonl
├── metadata/
│   ├── file_metadata.jsonl
│   ├── extracted_facts.jsonl
│   └── industry_glossary.jsonl
├── review/
│   ├── review_items.jsonl
│   ├── duplicate_report.jsonl
│   └── correction_rules.jsonl
├── configs/
│   ├── embedding_config.json / llm_config.json
│   ├── sensitive_patterns.yaml
│   └── taxonomy.yaml
├── schemas/           # Local schema copies
├── wiki/
├── handoff/
└── memory/
```

## Demo Package: demo_v0.5b_001

```
demo_packages/demo_v0.5b_001/
├── manifest.json          # Package metadata, safety_summary, redaction_map
├── README.md
├── demo_questions.jsonl   # 9 curated demo questions (4 types)
├── demo_safe_answers.jsonl # 46 answers with safety gate (33 approved, 13 refused)
├── demo_script.md         # Demo presentation flow
├── demo_summary.md        # Quick summary
├── metrics/               # Subset of eval metrics
├── reports/               # Redacted build/quality/cost reports
└── wiki/                  # Redacted wiki index
```

## Eval Data Cross-Reference

| Question | File | Key Fields |
|---|---|---|
| Per-answer safety status | `demo_safe_answer_results.jsonl` | status, safety_gate_passed, citations, final_answer |
| Claim-level evidence | `evidence_verification_results.jsonl` | claims[].support_status, unsupported_claim_count |
| Citation quality | `answer_citation_eval_v2_calibrated_results.jsonl` | citation_coverage, expected_term_coverage |
| Retrieval performance | `expanded_routed_eval_results.jsonl` | evaluation.recall_at_5, evaluation.source_hit |
| Weak support details | `*_weak_support_analysis.jsonl` | weak_support_risks, weak_support_reasons |
| Global safety metrics | `demo_answer_safety_metrics.json` | approved_count, refused_count, citation_coverage_rate, refusal_accuracy |
