# Changelog

## v0.5a-real-api-smoke.1

- Added real API smoke runner for 10-20 non-sensitive files
- Added DeepSeek and OpenAI-compatible configuration examples
- Added real API validation report generation
- Added vision/multimodal review queue placeholders without enabling OCR or vision API calls
- Hardened real governance mode so sensitive scan outputs are required before LLM calls
- Added tests for the smoke runner, vision queue, embedding fallback and config examples
- Real external LLM / Embedding API calls are still not executed unless local `.env` credentials are configured

## v0.5a-gateway-mock.1

- Added v0.5a CLI Tool Harness
- Added LLM Gateway with provider abstraction, JSON repair, schema validation, cache, retry, budget guard and call logging
- Added Embedding Gateway with mock/real modes and fallback manifest reporting
- Upgraded govern_documents.py with mock/real mode and sensitive blocked-file handling
- Added fake Gateway end-to-end test
- Added document format fixtures for md/txt/docx/xlsx/pdf
- Added Wiki Seed and report generation workflow
- Real external LLM / Embedding API calls are not executed in this milestone
