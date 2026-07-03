# AI 知识库工厂 CLI Tool Harness

本项目是「AI 知识库工厂 / 数字知识工程师 Agent」的本地 CLI Tool Harness。
Agent 层由 Hermes 负责编排，本仓库只提供 Runtime 无关的确定性工具、Workspace 模板、JSON Schema 和最小验收测试。

## 当前范围

- 初始化 Python 项目结构、Workspace Template、Tool Result 协议、Stage Contract 和核心 JSON Schemas。
- 实现 v0.5a 最小可运行建库闭环：扫描、成本估算、敏感扫描、解析、mock 治理、去重、chunk、mock 向量索引、baseline smoke、Wiki Seed、报告。
- `govern_documents.py` 当前只实现 `--mode mock`；真实 LLM Gateway 调用保留接口但默认阻断。

## 核心约束

- 不修改原始文件。
- 所有工具通过 CLI 调用。
- 所有工具向 stdout 输出 JSON。
- 所有工具写入 `workspace/logs/tool_runs.jsonl`。
- `failed` / `blocked` 必须包含 `error_code`，并写入 `workspace/logs/errors.jsonl`。
- 所有工具支持 `--dry-run`。
- 工具只写入 workspace 内部路径。
- 本轮不实现 LLM 调用，只预留 Gateway 配置接口。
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

### Real API 模式

复制配置和环境变量：

```bash
cp .env.example .env
# 编辑 .env，填写 OPENAI_API_KEY
cp configs/llm_config.example.json configs/llm_config.json
cp configs/embedding_config.example.json configs/embedding_config.json
```

把 `configs/llm_config.json` 的 defaults 改成真实 provider，例如：

```json
{
  "defaults": {
    "provider": "openai_compatible",
    "model": "gpt-4o-mini"
  }
}
```

运行真实治理：

```bash
python3 tools/govern_documents.py \
  --workspace ./kb_workspace/my_project \
  --mode real \
  --provider openai_compatible \
  --task all
```

真实 embedding：

```bash
python3 tools/build_vector_index.py \
  --workspace ./kb_workspace/my_project \
  --mode real \
  --provider openai_compatible
```

说明：

- `build_vector_index.py` 默认使用 deterministic fake embeddings，便于无 API key 环境测试。
- `build_vector_index.py --mode real` 在缺少 embedding API key 或请求失败时会 fallback 到 mock，并在 `indexes/vector_manifest.json` 和报告中标记。
- `search_baseline.py` 只输出 Shadow Baseline smoke test，不输出正式 Recall/Precision 指标。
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
