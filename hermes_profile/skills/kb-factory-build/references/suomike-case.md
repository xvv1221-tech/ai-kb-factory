# 索密克建库实录（2394 文件 → 1184 治理，Ontology 生效）

## v3 数据流（含 Ontology + 全标签注入）

2394 源文件 → 2106 支持 → 2099 解析 + 1148 OCR → 1184 LLM 治理（Ontology prompt + 实体类型） → 6017 chunks（800字，entity+rel+fact+time+cat+stat 全标签注入）→ FTS5 + mock 向量

## 最终 500 题评测

**召回率 83%，通过率 85%。** 7 个维度满分（事实/企业/关系/制造工艺/奖项/实体类型/时间轴），13 个 ≥70%。

## 召回率演进

```
Baseline: 56%
+P0 分词修复: 56%
+P1 Ontology: 56%（缓存未生效）
清缓存重跑: 61%
+元数据标签注入: 78%（Ontology 0%→92%, 实体链接 33%→100%, 时间轴 0%→78%）
+Wiki/STAT 标签注入: 83%（Wiki 12%→72%, 制造产能 22%→88%）
```

## 元数据注入 chunk（核心突破）

chunk 构建时注入 6 类标签：
- `[CATEGORY:类别名]` — Wiki 导航可搜索
- `[ENT_TYPE] 实体名` — 实体类型可搜索  
- `[REL_TYPE] 主体 → 客体` — 关系可搜索
- `[FACT] 事实文本` — 提炼事实可搜索
- `TIMETAG_YYYY` — 时间维度可搜索（⚠️ 用 `_` 不用 `:` 不用 `-`，否则 FTS5 报错 no such column）
- `STAT-NN单位` — 产能统计可搜索（数字+单位配对，如 STAT-57条）

## Pipeline 顺序（已修正）

```
Stage 0-3: 初始化 → 扫描 → 解析
Stage 3 OCR: cloud_ocr.py（SiliconFlow PaddleOCR-VL，免费）
Stage 4: 去重与版本检测（L1-L4 分级，L1/L2 跳过）
Stage 5: AI 治理（读去重报告，跳过 L1/L2）
Stage 7-10: Chunk → 索引 → Wiki → 报告
```

## 关键教训

### 1. 去重必须在治理之前
原顺序 Stage 4 治理 → Stage 5 去重。362 个 L1/L2 文件被白送 LLM。

### 2. OCR 后必须同步 structures + pages
`govern_documents.py` 通过 `parsed/structures/*.json` 判断 `requires_vision`，不是 `parsed/pages/*.jsonl`。两个目录都要更新。

### 3. 治理需清缓存
修改 governance prompt 后必须删 `workspace/.cache/llm_gateway/` 才会生效。治理 <30s = 全缓存命中（prompt 未生效）。清缓存后 1198 文件重跑约 96 分钟。

### 4. Ontology prompt 需翻倍预算
Ontology prompt 比原始长，治理需 `--max-token-budget 6000000000`（原 3000000000 导致 627 文件 blocked）。

### 5. entity 类型必须 preserve
`normalize_string_list()` 会把 LLM 返回的 `{name, type}` 拍平为纯字符串。需用 `normalize_typed_entities()` 保留类型字段。如治理已跑完，可用规则后处理补类型（正则匹配 entity name）。

### 6. JSONL 必须单行
`read_jsonl` 要求每行一个 JSON。`json.dump(data, fh, indent=2)` → 多行 → 崩溃。必须 `json.dumps(data) + '\n'`。

### 7. 死信进程通知
多次重试治理时旧进程的 failed 通知会堆积。`duration_seconds: 0.0` + `status: "failed"` → 死信，忽略。只看最新 PID。

### 8. 云端 OCR 完胜本地
SiliconFlow PaddleOCR-VL: 2.4s/页, 1046 字/页, 免费。本地 PaddleOCR: 20s/页, 15 字/页。

## 距 95% 的差距

技术参数（57%）、专利（44%）、跨文档（63%）需语义层值对齐和实体链接。纯文本注入已达天花板。
