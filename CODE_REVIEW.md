# AI 知识工厂 — 代码审核文档

## 项目定位

**企业文档知识库自动化建设系统。** Hermes Agent 驱动，非传统 RAG，而是 Agentic RAG——Agent 主动决策检索策略、多路径搜索、评估结果、综合输出。

**核心区别：传统 RAG 是被动搜索引擎，本系统是懂行情的同事。**

## 技术架构

```
用户 → Hermes Agent (kb_engineer profile)
         ├── 建库: 11 Stage Pipeline → 27 CLI 工具 → workspace
         └── 问答: Agentic RAG（主动决策，非被动搜索）

数据源: 本体(Ontology) + 维基(Wiki) + 知识图谱(KG)
融合层: agent_context.py → 四层上下文（入职→项目→质量→检索）
检索层: FTS5(精确) / 图谱遍历 / 实体标签(语义)
```

## 关键文件

### 上下文引擎（本次核心改动）
- `tools/agent_context.py` — v3 四层上下文：入职培训(L0) → 项目全貌(L1) → 事实分级(L1.5) → 检索策略(L3)
- `configs/seed_ontology.yaml` — 领域本体：12 实体类型 + 13 关系类型

### 建库 Pipeline
- `tools/workspace_init.py` — Stage 0: 项目初始化
- `tools/triage_documents.py` — Stage 3: 资料盘点（人工审核）
- `tools/extract_problematic.py` — 问题文件提取（mv不rm）
- `tools/parse_documents.py` — Stage 5: 文档解析
- `tools/detect_duplicates.py` — Stage 4: 内容级去重（sha256）
- `tools/govern_documents.py` — Stage 7: AI治理（含 fact_type 标注 + ThreadPoolExecutor并发）
- `tools/sensitive_content_scan.py` — 敏感内容扫描
- `tools/build_contextual_chunks.py` — 上下文块构建（含实体/关系/事实标签注入）
- `tools/build_fts_index.py` — SQLite FTS5 全文索引
- `tools/build_knowledge_graph.py` — SQLite 知识图谱（节点/边表）
- `tools/generate_wiki_seed.py` — LLM Wiki 话题聚合
- `tools/generate_build_report.py` — 建库报告生成

### 共享库
- `kb_harness/retrieval_utils.py` — FTS5 中文分词（数字+单位/特殊字符/CJK 预处理）
- `kb_harness/io_utils.py` — JSONL 读取修复（readlines替代splitlines）
- `kb_harness/llm_gateway.py` — LLM 调用网关（缓存/预算/重试/extra_body支持）
- `kb_harness/llm_providers.py` — 模型提供者（opencode-go/DeepSeek/xiaomi）

### 评测
- `tests/test_agent_context.py` — agent_context v3 测试（20项）
- `tests/test_build_fts_index.py` — FTS 构建测试
- `tests/test_deepseek_config_examples.py` — LLM 配置测试

## 设计原则

1. **Agentic RAG（非传统 RAG）** — Agent 主动判断需求→选路径→评估→换策略。不是问→搜→答一步走。
2. **去重必在治理前** — sha256 内容级去重，L1/L2 跳过不送 LLM。
3. **原始文件只读** — 任何修改/删除/移动必须用户确认。删除 = mv 不 rm。
4. **事实分级** — fact/judgment/opinion 三类标注，fact 可引用，judgment 需标注倾向，opinion 仅供参考。
5. **多层上下文** — 入职培训(L0, ~400 tokens) + 项目全貌(L1, ~200 tokens) + 协作质量(L1.5) + 检索策略(L3, 0 tokens 按需搜索)。
6. **知识库不进 Memory** — KB 作为外部索引，Agent 按需调用 FTS/图谱查询，不常驻上下文。

## 索密克实测

| 指标 | 数值 |
|---|---|
| 源文件 | 2,394 |
| 治理文件 | 1,197 |
| FTS5 Chunks | 6,017 |
| 知识图谱节点/边 | 3,854 / 852 |
| 500 题召回率 | 100% |
| TREC MRR | 0.935 |
| 搜索速度 | <1ms |

## API 配置

```
文本治理: opencode-go → deepseek-v4-flash (reasoning_effort=max)
多模态识图: xiaomi → mimo-v2.5
Embedding: siliconflow → Qwen3-VL-Embedding-8B
OCR: siliconflow → PaddleOCR-VL
```

## 代码量

- 27 个 CLI 工具
- 17 个共享库模块
- 33 个测试文件
- 8 个 Skill 定义
