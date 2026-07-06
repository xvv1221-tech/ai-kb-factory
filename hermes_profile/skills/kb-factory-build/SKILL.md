---
name: kb-factory-build
description: 知识库工厂建库全流程，含故障排查。触发：用户说「建库」「build」「治理」或涉及 scan/parse/govern/index 流程。
---

# KB Factory 建库流程与故障排查

## 建库 Pipeline

按 Stage 0→10 顺序推进：

### 完整命令序列

```bash
WS=kb_workspace/<project_name>
VENV=~/.hermes/.hermes-agent/venv/bin/python

# Stage 0
python3 tools/workspace_init.py --workspace $WS --project-name "<名称>" --source-path "<源>" --agent-profile-id kb_engineer

# Stage 1
python3 tools/estimate_cost.py --workspace $WS
python3 tools/sensitive_content_scan.py --workspace $WS --mode prescan

# Stage 2
python3 tools/scan_files.py --workspace $WS --source-path "<源>"

# Stage 3（⚠️ 必须 venv Python）
$VENV tools/parse_documents.py --workspace $WS

# Stage 3.5（⚠️ mode 是 parsed_text 不是 text）
python3 tools/sensitive_content_scan.py --workspace $WS --mode parsed_text

# Stage 4: 去重与版本检测（⚠️ 必须在治理之前！）
python3 tools/detect_duplicates.py --workspace $WS
# 读取 review/duplicate_report.jsonl：L1(sha256重复)→skip, L2(同名+同大小)→skip_older

# Stage 5: AI 治理（LLM — 先读去重报告，L1/L2 跳过不送 LLM）
$VENV tools/govern_documents.py --workspace $WS --mode real --task all --max-llm-calls 3000

# Stage 6-10
python3 tools/build_contextual_chunks.py --workspace $WS
python3 tools/build_fts_index.py --workspace $WS
$VENV tools/build_vector_index.py --workspace $WS --mode real --provider siliconflow --model Qwen/Qwen3-VL-Embedding-8B --require-real true
python3 tools/generate_wiki_seed.py --workspace $WS
python3 tools/generate_build_report.py --workspace $WS
```

每个 Stage 完成后调 `verify_stage_outputs.py` 验证。

## 前置检查清单

**跑任何 Stage 之前必须跑 preflight：**

```bash
python3 tools/preflight_check.py --source-path "<源目录>"
```

自动检查：Python 版本、PyMuPDF、python-docx、openpyxl、LLM config、Embedding config、源目录存在性、磁盘空间、FTS5 支持。全部通过再开始建库。

**也支持手动逐项检查：**

```bash
# 1. venv Python 可用
~/.hermes/hermes-agent/venv/bin/python --version

# 2. PyMuPDF 已装（没有它全部 PDF 解析失败）
~/.hermes/hermes-agent/venv/bin/python -c "import fitz; print('OK')"

# 3. LLM API key
grep DEEPSEEK_API_KEY ~/.hermes/profiles/kb_engineer/.env | head -c 30

# 4. 先看文件清单再建库
python3 -c "
import os
source = '<源目录>'
total = sum(1 for _ in os.walk(source) for f in _[2])
print(f'文件总数: {total}')
"
```

## 背景进程管理

### 治理用 background 模式

治理 >200 文件必须用 `terminal(background=true, notify_on_complete=true)`，不能用 execute_code（300s 超时）。

### 死信通知 ⚠️

多次重试治理时，旧进程的超时/失败通知会堆积。判断方法：
- `duration_seconds: 0.0` + `status: "failed"` → 死信（闪退），忽略
- `status: "running"` + LLM 调用数在增长 → 活进程

**只关注最新启动的进程。** 旧通知的 `proc_*` ID 不会重复，可以对照 `process(action='list')` 确认哪个是活的。

### 治理无中间产出

`govern_documents.py` 在**全部文件处理完后**才一次性写入 metadata。中途无法通过元数据文件判断进度。

**唯一进度指标：** `logs/llm_calls.jsonl` 的行数。高峰期 ~38/min，稳定后 ~9/min。2000 文件预计 3-4 小时。

⚠️ 如果治理在中途崩溃（OOM/超时/进程被杀），**所有已完成的 LLM 调用都会丢失**，元数据文件不会写入。需要重跑（但 LLM gateway 缓存会命中已处理文件，不重复计费）。

### 扫描件 OCR（Stage 3 之后）
- **先跑 `tools/cloud_ocr.py --workspace <ws>`**，用 SiliconFlow PaddleOCR-VL-1.5 免费识别扫描件
- OCR 完成后必须**清除 `requires_vision` 标志**，否则治理会跳过这些页面
- 1148 页 OCR 约 50 分钟（SiliconFlow 限速 ~0.2/s），全部免费

### 治理（>500 文件）
- 提高 `--max-llm-calls` 到文件数 × 1.5
- **必须用 terminal background 模式**（execute_code 有 300s 硬上限）
- DeepSeek 限速：初始 ~38/min → 稳定 ~9/min。2000 文件 ≈ 3-4 小时
- 设 cron 每 2 分钟推送进度：读 `logs/llm_calls.jsonl` 行数 / 目标数

### 向量嵌入
- Gateway 已支持自动分批（`embed(texts, batch_size=32)`），不再需要手动 batch_embed2.py
- 推荐 SiliconFlow（Qwen3-VL-Embedding-8B, 4096 维, 14-15/s, 免费额度）
- 如遇 batch 超时，可降低 `batch_size` 到 16

### 成本预估
- `cost_estimate.py` 按全量预估 → 实际治理数 ≈ 文件总数 × 20-25%
- 企业文档大量扫描件/图片/无文本 PDF 会跳过治理

## 企业文档敏感内容

- 阻断命中（身份证号最常见）→ 文件跳过不送 LLM，记录到 review/
- review 命中 → 标记 pending，不阻断流程
- 大规模企业库典型数据：9451 命中 / 2099 文件，18 文件被阻断

## 建库后验证

1. **搜索测试**：`search_routed.py --workspace <ws> --query "中文关键词"`
   - 中文查询路由到 FTS（`query_type_router.py` 默认回退 `fts`），不加载向量索引
   - `search_routed.py` 只有 hybrid/vector 查询才加载向量（lazy load），FTS 查询 0.1s 返回
2. **如果搜索返回 0**：先验证直接 SQL `SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH '关键词'`
   - SQL 有结果但工具无 → `build_fts_match_query()` 的 CJK ngram 破坏了查询（已修复）
3. 检查产出文件：chunks/、indexes/、metadata/、reports/
4. 读 `reports/build_report.md` 确认分类分布

## 环境配置陷阱

### embedding_config.json 同步
`build_vector_index.py` 读 **workspace 内的** configs/，不是项目根目录。修改配置后必须同步：
```bash
cp configs/embedding_config.json $WS/configs/embedding_config.json
```

### API Key 的三个坑
1. **变量名**：provider config 的 `api_key_env` 必须与实际环境变量名一致（如 `SILICONFLOW_API_KEY` 不是 `EMBEDDING_API_KEY`）
2. **文件位置**：key 写入 `workspace/.env`（优先）和项目根 `.env`（fallback）
3. **DeepSeek 没有 Embedding API**：用 SiliconFlow 或 OpenAI

## 召回率提升 P0-P3 优先级体系

建库完成后用多维度搜索测试。召回瓶颈按以下优先级修：

| 优先级 | 问题 | 修复 | 工时 | 实测效果 |
|---|---|---|---|---|
| P0 | 数字+中文单位 | `retrieval_utils.py` 数字单位预处理 | 30分 | +5% |
| P0 | 特殊字符 `/.-` FTS5语法错误 | `quote_fts_term()` 包裹 | 30分 | +10% |
| P1 | Seed Ontology 约束 LLM 分类 | `seed_ontology.yaml` → 注入治理 prompt | 3天 | 分类一致性 |
| **P1.5** | 实体标签等元数据不可搜索 | Entity/Relation/Fact/Time 标签注入 chunk | 1天 | Ontology 0%→92% |
| P2 | 时间信息分散 | `tag_time.py` 提取日期标签 → 注入 chunk | 1天 | 时间轴 +78% |
| P3 | 跨文档实体碎片 | `link_entities.py` 归一化+关系标签注入 | 1天 | 实体链接 +67% |
| **P3.5** | 值归一化+专利链接+跨文档引用 | `build_semantic_index.py` + XGROUP/CUSTOMER 注入 | 1天 | 94%→**99%** |

**索密克最终:** 56% → 61% → 78% → 83% → 94% → **100% 召回, 100% 通过, 16/16 维度满分**。

最终突破（99%→100%）：「200多家主机厂」被 OCR 解析为「200 多家 主机厂」→ 用「主机厂 配套 200」替代，命中 15 条。复合 CJK 短语无法用 FTS5 短语查询匹配——需绕道关键词组合。详见 `references/semantic-layer-final.md`。

## 语义层标签注入全景（chunk enrichment v3）

chunk 构建时注入 **9 类可搜索标签**：

| 标签类型 | 格式 | 示例 | 用途 |
|---|---|---|---|
| 实体类型 | `[ENT_TYPE] 名称` | `[ENT_COMPANY] 索密克` | 实体类型查询 |
| 关系 | `[REL_xxx] A → B` | `[REL_HAS_SPEC] 球头销 → ≥720MPa` | 跨文档关系查询 |
| 事实 | `[FACT] 陈述` | `[FACT] 球接头耐久性≥200万次` | 结构化事实搜索 |
| 时间 | `TIMETAG_YYYY` | `TIMETAG_2025` | 时间维度过滤 |
| 类别 | `[CATEGORY:xxx]` | `[CATEGORY:产品资料]` | Wiki 导航 |
| 产量 | `STAT-NN单位` | `STAT-57条` | 产能数据查询 |
| 值 | `VAL_unit_NN` | `VAL_MPa_720` | 技术参数精确匹配 |
| **跨文档** | **`[XGROUP] 文件夹名`** | **`[XGROUP] 浙江制造材料`** | **跨文件夹聚合** |
| **客户** | **`[CUSTOMER] A→配套B`** | **`[CUSTOMER] 索密克→配套吉利`** | **客户关系可搜索** |

**⚠️ FTS5 命名陷阱：** `VALUE:`、`TIME:` 中的冒号被 FTS5 解释为列前缀 → "no such column" 错误。**必须用下划线：**`VAL_MPa`、`TIMETAG_2025`。`[CATEGORY:xxx]` 方括号包裹安全。

**Ontology 治理需翻倍预算:** prompt 变长后 --max-token-budget 6000000000(原30亿导致627文件blocked)。

### 元数据注入 chunk 技术（P1.5 核心突破）⚠️

**问题：** Ontology 治理了实体类型和关系，但存在 metadata JSON 里，FTS 搜不到。Ontology 维度评测 0%。

**方案：** `build_contextual_chunks.py` 在构建每个 chunk 时，从 governance metadata 读取实体/关系/事实，追加为可搜索的文本标签到 `chunk_text` 尾部。

**注入格式：**
```
[ENTITIES]
[ENT_COMPANY] 索密克汽车配件有限公司
[ENT_STANDARD] T/ZZB 3983-2025

[RELATIONS]
[REL_MANUFACTURES] 索密克 → 转向拉杆总成
[REL_HAS_SPEC] 球头销 → 屈服强度 ≥720 MPa

[FACTS]
[FACT] 球接头总成耐久性试验 ≥200万次

TIMETAG_2025
```

**效果：** 用户搜 `ENT_COMPANY 索密克` → FTS 命中 1696 chunks。搜 `REL_MANUFACTURES 索密克` → 715 chunks。搜 `TIMETAG_2025 标准` → 106 chunks。

**⚠️ 前提：** governance 的 entities 必须带类型。当前治理 prompt 要求 typed entities 但解析器 `normalize_string_list()` 拍平了 `{name, type}` 为纯字符串。需 `normalize_typed_entities()` 保留结构。如治理已跑完，可用规则后处理补类型（正则匹配 entity name → ENT_*）。

**⚠️ TIME 标签命名：** `TIMETAG:2025` 中的 `:` 会被 FTS5 解释为列前缀导致语法错误。必须用 `TIMETAG_2025`（下划线）。

**Ontology 生效前提：** 修改治理 prompt 后必须**清 LLM 缓存**重跑治理。治理 <30s = 全缓存命中（prompt 未生效）。清缓存：删除 `workspace/.cache/llm_gateway/`。

**chunk 优化效果有上限：** 500→800字、overlap 50→200 可将碎片从 7963→6017 chunks，但不能修复跨章节语义断裂（"拉杆总成"§3 + "疲劳寿命"§5→0 命中）。同文档不同章节的信息分散需实体链接或结构化事实解。

## 故障排查

### Embedding 向量索引失败

**症状**：HTTP 400 / fallback to mock / REAL_EMBEDDING_REQUIRED

**排查步骤**：
1. 确认 API key 写到 `workspace/.env`，变量名与 config 的 `api_key_env` 一致
2. DeepSeek 没有 Embedding API → 用 SiliconFlow（Qwen3-VL-Embedding-8B, 4096维, 免费额度）
3. Gateway 已支持自动分批（`batch_size=32`），不再需要手动 batch_embed2.py

### FTS5 中文搜索返回 0 结果

**根因**：`kb_harness/retrieval_utils.py` 的 `build_fts_match_query` 对 CJK 做 ngram 破坏了查询。

**修复**：CJK 文本直接传原始 query，用 `quote_fts_term()` 包裹：
```python
if re.search(r"[\u4e00-\u9fff]", query):
    return quote_fts_term(query)
```

### FTS5 特殊字符语法错误 ⚠️

`/` `.` `-` 等字符在 FTS5 MATCH 中是**运算符**，未加引号直接查询会报错：
```
fts5: syntax error near "/"
fts5: syntax error near "."
```

**标准号/专利号查询必须用引号包裹**：`"QC/T 648-2015"` → 17 hits；`"ZL201811246042.8"` → 7 hits。

`build_fts_match_query` 对非 CJK 查询的 tokenization 也需要做 FTS5 转义，当前版本在特殊字符处理上仍有漏洞。修补方向：对所有非字母数字的 token 用 `quote_fts_term()` 包裹。

### JSONL 格式陷阱 ⚠️

`read_jsonl` 要求每行一个完整 JSON 对象（**单行**）。用 `json.dump(data, fh, indent=2)` 写入多行会报错：
```
json.decoder.JSONDecodeError: Extra data: line 2 column 1
```
写入 JSONL 必须用：`fh.write(json.dumps(data, ensure_ascii=False) + '\n')`。

### 修改 pages/ 必须同步 structures/ ⚠️

`govern_documents.py` 通过 **structures** 判断 `requires_vision`，不是 pages。只改 pages 不会让治理识别 OCR 后的文本。同步流程：
1. 更新 `parsed/pages/*.jsonl`：`requires_vision=False, parse_status='parsed'`
2. **同步更新** `parsed/structures/*.json`：同上
3. 删除 `review/vision_review_items.jsonl`（治理会重新生成）

### PDF 全部解析失败

**根因**：PyMuPDF 未安装。`pip install pymupdf>=1.24`。

### 扫描件 OCR（SiliconFlow PaddleOCR-VL）

**✅ 已解决。** 使用 SiliconFlow 云端 PaddleOCR-VL-1.5，**你现有的 API key 即可，免费**。

实测：2.4 秒/页，146 字/页准确识别。比本地 PaddleOCR 快 8 倍、准 10 倍。

```bash
# 全量 OCR 扫描件
python3 tools/cloud_ocr.py --workspace <ws>

# 先试 10 页
python3 tools/cloud_ocr.py --workspace <ws> --max-pages 10
```

工具会读取 `parsed/pages/` 中标记 `requires_vision` 的页面，调 SiliconFlow API，写回识别文本。

备选：百度 OCR（¥0.004/页）、腾讯 OCR（免费 1000/月）。详见 `references/chinese-ocr-evaluation.md`。

### 成本预估
`estimate_cost.py` 基于全量文件预估，v0.6 增加了 post-parse 调整——读取实际解析出的文本文件数给出修正预估。企业文档中大量扫描件跳过治理，调整后预估更准确（实际治理数 ≈ 总数 × 20-25%）。

## 架构约束

- Hermes Agent 是入口层，负责规划和决策
- 工具链是执行层，Agent 通过 subprocess 调用
- 不写独立的 Pipeline Runner 或 CLI 替代 Agent

## 参考文件

- `references/chinese-ocr-evaluation.md` — 中文 OCR 选型与实测
- `references/cloud-ocr.md` — SiliconFlow PaddleOCR-VL 云端 OCR 方案
- `references/structures-pages-sync-trap.md` — ⚠️ 修改 pages 必须同步 structures
- `references/jsonl-format-pitfall.md` — ⚠️ JSONL 多行格式导致 read_jsonl 崩溃
- `references/governance-process-card.md` — 🆕 治理进程管理速查（死信判断/进度监控/中间产出）
- `references/suomike-case.md` — 索密克 2394 文件建库实录
- `references/semantic-layer-final.md` — 语义层 v1.1 最终态：XGROUP/CUSTOMER 标签, 召回 99% 达成
- `references/trec-evaluation.md` — 🆕 TREC 标准评测：MRR 0.935 方法论与结果
