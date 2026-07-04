# CLI Tools

All tools in this directory are Runtime neutral. Hermes or any other Agent Runtime should call them through CLI and read the returned JSON.

## Implemented

- `workspace_init.py`: creates a standard workspace from `kb_workspace_template/`.
- `verify_stage_outputs.py`: verifies declared inputs and outputs for a stage.
- `scan_files.py`: scans source files and writes `file_inventory.json` plus `raw_files_manifest.json`.
- `estimate_cost.py`: estimates pages, tokens, calls, and low/medium/high cost tiers without LLM calls.
- `sensitive_content_scan.py`: scans path prescan and parsed text with masked hits.
- `parse_documents.py`: parses txt/md plus optional pdf/docx/xlsx/pptx adapters.
- `govern_documents.py`: mock metadata generation; real Gateway mode is blocked in this round.
- `detect_duplicates.py`: SHA256 duplicate and filename-version hints.
- `build_contextual_chunks.py`: 500-char chunks with 50-char overlap and context headers.
- `build_vector_index.py`: deterministic mock or OpenAI-compatible real vector index.
- `search_baseline.py`: Shadow Baseline smoke retrieval.
- `build_fts_index.py`: SQLite FTS5 index over contextual chunks.
- `search_fts.py`: FTS5-only retrieval for one query.
- `search_hybrid.py`: Vector + FTS5 reciprocal rank fusion retrieval for one query.
- `generate_eval_question_candidates.py`: rule-based retrieval eval candidate generation for human review.
- `eval_retrieval.py`: retrieval-only evaluation for vector, FTS5, or hybrid retrievers with Recall@5, MRR, Hit@K, source hit, term hit, rejection metrics, and hybrid comparison report.
- `generate_wiki_seed.py`: navigation-only wiki seed.
- `generate_build_report.py`: build, cost, and quality reports.
- `package_demo_workspace.py`: packages a redacted internal demo bundle from a demo-safe workspace without raw chunks, logs, caches, indexes, or provider configs.
