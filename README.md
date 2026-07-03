# AI 知识库工厂 CLI Tool Harness

本项目是「AI 知识库工厂 / 数字知识工程师 Agent」的本地 CLI Tool Harness。
Agent 层由 Hermes 负责编排，本仓库只提供 Runtime 无关的确定性工具、Workspace 模板、JSON Schema 和最小验收测试。

## 当前范围

- 初始化 Python 项目结构、Workspace Template、Tool Result 协议、Stage Contract 和核心 JSON Schemas。
- 实现 v0.5a 最小可运行建库闭环：扫描、成本估算、敏感扫描、解析、mock/real 治理、去重、chunk、mock/real embedding、baseline smoke、Wiki Seed、报告。
- `govern_documents.py` 支持 `--mode mock`、`--mode real --provider fake` 和 OpenAI-compatible provider；真实外部 API 需要本地 `.env` 和 config。

## 核心约束

- 不修改原始文件。
- 所有工具通过 CLI 调用。
- 所有工具向 stdout 输出 JSON。
- 所有工具写入 `workspace/logs/tool_runs.jsonl`。
- `failed` / `blocked` 必须包含 `error_code`，并写入 `workspace/logs/errors.jsonl`。
- 所有工具支持 `--dry-run`。
- 工具只写入 workspace 内部路径。
- 所有模型调用必须经过 LLM Gateway；blocked sensitive 和 requires_vision 文件不进入文本 LLM。
- 不实现 Web UI、Streamlit、FastAPI 或 Agent Runtime。

## 快速开始

```bash
python3 tools/workspace_init.py \
  --workspace ./kb_workspace/my_project \
  --project-name "my_project" \
  --source-path "/path/to/input_docs" \
  --agent-profile-id "kb_engineer"
```

校验初始化阶段：

```bash
python3 tools/verify_stage_outputs.py \
  --workspace ./kb_workspace/my_project \
  --stage-id stage_0_init
```

## v0.5a 最小闭环

### Smoke 模式

```bash
python3 tools/workspace_init.py \
  --workspace ./kb_workspace/my_project \
  --project-name "my_project" \
  --source-path ./examples/sample_docs \
  --agent-profile-id "kb_engineer"

python3 tools/scan_files.py \
  --workspace ./kb_workspace/my_project \
  --source-path ./examples/sample_docs

python3 tools/estimate_cost.py \
  --workspace ./kb_workspace/my_project

python3 tools/sensitive_content_scan.py \
  --workspace ./kb_workspace/my_project \
  --mode prescan

python3 tools/parse_documents.py \
  --workspace ./kb_workspace/my_project

python3 tools/sensitive_content_scan.py \
  --workspace ./kb_workspace/my_project \
  --mode parsed_text

python3 tools/govern_documents.py \
  --workspace ./kb_workspace/my_project \
  --mode mock

python3 tools/detect_duplicates.py \
  --workspace ./kb_workspace/my_project

python3 tools/build_contextual_chunks.py \
  --workspace ./kb_workspace/my_project

python3 tools/build_vector_index.py \
  --workspace ./kb_workspace/my_project

python3 tools/search_baseline.py \
  --workspace ./kb_workspace/my_project

python3 tools/generate_wiki_seed.py \
  --workspace ./kb_workspace/my_project

python3 tools/generate_build_report.py \
  --workspace ./kb_workspace/my_project
```

### Fake Gateway 模式

Fake Gateway 不需要 API key，但会真实走 `kb_harness/llm_gateway.py` 的缓存、预算、JSON repair、schema validation 和 `logs/llm_calls.jsonl` 记录。

```bash
python3 tools/govern_documents.py \
  --workspace ./kb_workspace/my_project \
  --mode real \
  --provider fake \
  --task all
```

后续步骤继续：

```bash
python3 tools/detect_duplicates.py --workspace ./kb_workspace/my_project
python3 tools/build_contextual_chunks.py --workspace ./kb_workspace/my_project
python3 tools/build_vector_index.py --workspace ./kb_workspace/my_project --mode real
python3 tools/search_baseline.py --workspace ./kb_workspace/my_project
python3 tools/generate_wiki_seed.py --workspace ./kb_workspace/my_project
python3 tools/generate_build_report.py --workspace ./kb_workspace/my_project
```

### Retrieval Eval 模式

`search_baseline.py` 只验证检索链路能跑通。正式检索评测使用 `eval_retrieval.py`，只评估 retrieval，不调用 DeepSeek，不生成最终答案。

```bash
python3 tools/generate_eval_question_candidates.py \
  --workspace ./kb_workspace/my_project

python3 tools/eval_retrieval.py \
  --workspace ./kb_workspace/my_project \
  --questions ./kb_workspace/my_project/evals/golden_questions.jsonl \
  --rejection-questions ./kb_workspace/my_project/evals/rejection_questions.jsonl \
  --top-k 5 \
  --retriever vector
```

输出：

- `evals/vector_eval_results.jsonl`
- `evals/vector_eval_metrics.json`
- `evals/vector_eval_report.md`

当前指标包括 Recall@5、MRR、Hit@1/3/5、Source file hit rate、Expected term hit rate、Rejection false positive rate 和 No-answer candidate rate。候选题生成器只写 `status=pending_human_review` 的候选题，不会自动修改正式 golden set。

### Hybrid Retrieval 模式

v0.5b hybrid retrieval 增加 FTS5 和 RRF，只做检索评测，不做 Query Planning、Router、Evidence Verifier 或 Answer Generator。

```bash
python3 tools/build_fts_index.py \
  --workspace ./kb_workspace/my_project

python3 tools/eval_retrieval.py \
  --workspace ./kb_workspace/my_project \
  --questions ./kb_workspace/my_project/evals/golden_questions.jsonl \
  --rejection-questions ./kb_workspace/my_project/evals/rejection_questions.jsonl \
  --top-k 5 \
  --retriever fts

python3 tools/eval_retrieval.py \
  --workspace ./kb_workspace/my_project \
  --questions ./kb_workspace/my_project/evals/golden_questions.jsonl \
  --rejection-questions ./kb_workspace/my_project/evals/rejection_questions.jsonl \
  --top-k 5 \
  --retriever hybrid
```

新增输出：

- `indexes/fts/fts.sqlite`
- `indexes/fts_manifest.json`
- `evals/fts_eval_metrics.json`
- `evals/hybrid_eval_metrics.json`
- `evals/hybrid_comparison_report.md`

Hybrid 使用 reciprocal rank fusion。若 vector index 是 real embedding，query embedding 会写入 workspace-local `evals/query_embeddings.jsonl` cache；后续 hybrid 评测复用该 cache，避免重复请求 embedding API。

## v0.5a Real API Smoke

`v0.5a-gateway-mock.1` 已完成 CLI Tool Harness、LLM Gateway、Embedding Gateway、Fake Provider E2E、stage verification、Wiki Seed 和报告生成。`v0.5a-real-api-smoke.1` 要验证的是：10-20 个非敏感真实文件在真实 LLM API 下能否完成分类、摘要、标签、实体抽取、review queue、成本日志、敏感阻断和报告输出。

当前多模态只做预留：`vision_enabled=false`，解析阶段会标记 `requires_vision` 并写入 `review/vision_review_items.jsonl`，但不会调用 vision API、OCR、CAD 或图纸解析。

### 配置 `.env`

复制配置和环境变量：

```bash
cp .env.example .env
# 编辑 .env，只填写本地真实 key；不要提交 .env
DEEPSEEK_API_KEY=
OPENAI_API_KEY=
EMBEDDING_API_KEY=
cp configs/llm_config.example.json configs/llm_config.json
cp configs/embedding_config.example.json configs/embedding_config.json
```

### DeepSeek / OpenAI-compatible 文本治理

DeepSeek 适合作为文本治理 API：分类、摘要、标签、实体抽取、问题/原因/措施抽取和报告生成；不要把 DeepSeek 当多模态 API 使用。

把 `configs/llm_config.json` 的 defaults 改成真实 provider，例如 DeepSeek：

```json
{
  "defaults": {
    "provider": "deepseek",
    "model": "deepseek-v4-flash",
    "reasoning_model": "deepseek-v4-pro",
    "json_mode": true,
    "max_retries": 2,
    "timeout_seconds": 60,
    "max_calls_per_run": 20,
    "max_estimated_tokens_per_run": 200000,
    "budget_usd_limit": 5.0,
    "vision_enabled": false
  }
}
```

或 OpenAI-compatible：

```json
{
  "defaults": {
    "provider": "openai_compatible",
    "model": "gpt-4o-mini"
  }
}
```

### 配置 embedding API

`configs/embedding_config.example.json` 支持 `openai_compatible` 和 `deepseek` provider 示例。真实 embedding 缺少 key 或调用失败时会 fallback 到 mock，并在 `indexes/vector_manifest.json`、`reports/build_report.md` 和 `reports/real_api_validation_report.md` 标记 `fallback_used=true`。

### Fake Gateway 复跑

Fake Gateway 不需要 API key，适合检查脚本和 stage verification：

```bash
scripts/run_v05a_real_api_smoke.sh \
  --source-path ./examples/sample_docs \
  --workspace ./kb_workspace/fake_gateway_smoke \
  --provider fake \
  --max-files 20 \
  --yes
```

### 真实 API smoke

```bash
scripts/run_v05a_real_api_smoke.sh \
  --source-path /path/to/non_sensitive_real_docs \
  --workspace ./kb_workspace/real_api_smoke_001 \
  --provider deepseek \
  --max-files 20
```

脚本流程：`workspace_init -> scan --max-files -> estimate -> sensitive prescan -> parse -> sensitive text scan -> govern real -> duplicate -> chunk -> vector real -> baseline --auto-smoke -> wiki -> report -> verify stage_0..stage_10 -> refresh report`。

如果预计成本超过阈值，脚本会暂停并要求确认；非交互环境可在人工确认后加 `--yes`。如果文本 LLM provider 不是 `fake` 且缺少 API key/base_url，脚本会直接退出。Embedding key 缺失可以 fallback mock，但报告必须显示 fallback。

### 准备真实资料

- 只放 10-20 个非敏感文件。
- 不要放真实个人身份信息、客户合同、报价、财务、薪资或商业秘密。
- 建议先选 txt/md/docx/xlsx/pdf 的小文件；扫描件、图片和图纸会进入 `requires_vision` 队列，不会进入文本 LLM。
- 脚本不会修改 `source_path` 下的原始文件。

### 不要提交的输出

- `.env`
- `kb_workspace/`、`*_workspace/`、真实 workspace 输出
- `logs/`、`.cache/`、`indexes/vector/`、`parsed/`、`chunks/`、`metadata/`、`reports/`、`retrieval/`、`evals/` 的真实运行结果

查看 validation report：

```bash
open ./kb_workspace/real_api_smoke_001/reports/real_api_validation_report.md
```

### Hermes 接管判断

可以让 Hermes Agent 接管编排/复核的最低条件：

- `reports/real_api_validation_report.md` 已生成。
- `stage_0` 到 `stage_10` 均为 `passed` 或 `passed_with_warnings`。
- `blocked sensitive`、`llm_failed`、`requires_vision` 的处理边界清楚。
- `logs/llm_calls.jsonl` 有真实 LLM 调用记录，且预算未超限。
- 如果 `embedding fallback_used=true`，只说明文本治理可验收，真实 embedding 检索仍未验证。

### 单步 Real API 模式

如果不使用脚本，也可以手动运行真实治理：

```bash
python3 tools/govern_documents.py \
  --workspace ./kb_workspace/my_project \
  --mode real \
  --provider deepseek \
  --task all
```

说明：

- `build_vector_index.py` 默认使用 deterministic fake embeddings，便于无 API key 环境测试。
- `build_vector_index.py --mode real` 在缺少 embedding API key 或请求失败时会 fallback 到 mock，并在 `indexes/vector_manifest.json` 和报告中标记。
- `search_baseline.py` 只输出 Shadow Baseline smoke test；正式 Recall/MRR/Hit@K 指标由 `eval_retrieval.py` 输出。
- 文档解析优先使用可选依赖 `pymupdf`、`python-docx`、`openpyxl`、`python-pptx`；缺依赖时 txt/md 仍可跑通，docx/pptx 有标准库兜底，xlsx/pdf 缺依赖会记录单文件错误。

安装真实文档解析依赖：

```bash
pip install -e ".[documents]"
```

查看报告：

```bash
open ./kb_workspace/my_project/reports/build_report.md
open ./kb_workspace/my_project/reports/quality_report.md
open ./kb_workspace/my_project/reports/cost_report.md
```

## Hermes 接管判断

满足以下条件后，可以让 Hermes Agent 接管真实资料试跑：

- `verify_stage_outputs.py` 对 `stage_0_init` 到 `stage_10_report` 均返回 `passed` 或 `passed_with_warnings`。
- `reports/build_report.md` 能看到 governance mode、LLM 调用统计、embedding mode、pending review 数量和 blocked sensitive 数量。
- `review/sensitive_text_hits.jsonl` 中 blocked 文件已经由 `govern_documents.py` 跳过，未进入 LLM Gateway。
- `logs/tool_runs.jsonl` 和 `logs/llm_calls.jsonl` 有完整记录。
- 如果启用 real API，`.env` 和 `configs/*_config.json` 已确认，预算阈值未超限。

生成 Markdown 校验报告：

```bash
python3 tools/verify_stage_outputs.py \
  --workspace ./kb_workspace/my_project \
  --stage-id stage_0_init \
  --report-md
```

## Tool Result 协议

所有 CLI 工具都输出同一结构：

```json
{
  "tool_name": "workspace_init.py",
  "tool_version": "0.1.0",
  "run_id": "run_xxx",
  "stage_id": "stage_0_init",
  "status": "success",
  "started_at": "2026-07-02T00:00:00Z",
  "ended_at": "2026-07-02T00:00:01Z",
  "duration_seconds": 1.0,
  "input_paths": [],
  "output_paths": [],
  "metrics": {},
  "warnings": [],
  "errors": [],
  "error_code": null
}
```

允许状态：

- `success`
- `success_with_warnings`
- `failed`
- `blocked`
- `skipped`

`verify_stage_outputs.py` 会在 Tool Result 中额外返回 `verification` 字段，内容为阶段校验结果。

## 运行测试

```bash
python3 -m unittest discover -s tests
```

如果本地安装了 pytest，也可以运行：

```bash
python3 -m pytest
```

## 目录说明

- `tools/`: Hermes 可调用的 CLI 工具。
- `kb_harness/`: 工具共享库。
- `schemas/`: Tool Result、Stage Contract 和关键产物的 JSON Schema。
- `configs/`: LLM Gateway、Embedding、阈值、分类体系示例配置。
- `kb_workspace_template/`: 初始化 workspace 时复制的模板。
- `docs/reference/`: 当前方案和评审参考文档。
