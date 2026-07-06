---
name: enterprise-kb-build
description: 企业级知识库建设实战经验 — 2394 文件真实项目全流程记录
category: kb-factory
---

# enterprise-kb-build

## 作用

记录企业级知识库建设的实战数据、瓶颈、修复方案。基于 2394 文件真实制造企业项目（索密克汽车配件）。

## 建库数据参考

| 阶段 | 数量 | 备注 |
|---|---|---|
| 源文件总数 | 2394 | 35 种格式 |
| 支持格式 | 2106 | .pdf 671, .docx 155, .xlsx 27, .pptx 29, .doc 96 |
| 文本解析成功 | 471 | PyMuPDF 必须安装 |
| 解析失败 | 685 | .doc 96 + 损坏/加密 PDF |
| 不支持格式 | 288 | .png/.jpg/.zip/.db/.dwg 等 |
| OCR 需求 | 1628 | 扫描件/图片，v0.6 不支持 |

## 治理数据

| 指标 | 数值 |
|---|---|
| LLM 治理成功 | 453 文件 |
| 敏感阻断（跳过） | 18 文件（身份证号） |
| LLM 调用 | 496 次 (453 governance + 43 other) |
| 实际成本 | ~$0.10 (DeepSeek) |
| 成本预估偏差 | estimate_cost.py 按 2106 全量估算，实际仅 453 可治理 |

## 成本预估陷阱

`estimate_cost.py` 按 file_inventory 全量估算，不区分：
- 扫描件（无文本可治理）
- 敏感阻断文件（跳过）
- 解析失败文件（跳过）

**实际治理量通常为预估的 20%-50%。** 建库计划应分两轮：第一轮解析后根据实际可文本数量修正预估，第二轮再执行治理。

## 向量索引

| 指标 | 数值 |
|---|---|
| Chunks | 16995 |
| 向量化成功 | 16992 (99.98%) |
| 维度 | 4096 (Qwen3-VL-Embedding-8B) |
| Provider | SiliconFlow |
| 存储 | 1.5 GB |
| 耗时 | ~26 min (531 batches × 32) |

## 关键修复

1. **FTS5 中文搜索** — `build_fts_match_query` CJK ngram 导致 0 结果，修复后正常
2. **Embedding 分批** — `EmbeddingGateway.embed()` 无分批，需手工 batch
3. **API Key 路径** — Gateway 从 `cwd/.env` + `workspace/.env` 读取，非 profile .env
