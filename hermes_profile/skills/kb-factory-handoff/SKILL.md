---
name: kb-factory-handoff
description: 知识库工厂项目交付包，新人接手入口。
version: 0.2.0
author: Hermes
metadata:
  hermes:
    tags: [KnowledgeBase, Manufacturing, Handoff, Enterprise]
---

# 知识库工厂 — 项目交付包

## 这是什么

AI 知识库工厂是基于 Hermes Agent 的企业文档知识库建设系统。完整 Pipeline：扫描→解析→去重→治理→索引→Wiki→评测。在索密克 2,394 个真实文件上达到 **MRR 0.935、召回 100%**。

## 系统架构

```
用户 → Hermes Agent (kb_engineer profile)
         ├─ 建库: Agent 调度 11 Stage → 27 CLI 工具 → workspace
         └─ 问答: FTS5 全文检索 → 带源文件引用
```

Agent 是大脑，不替代。不写独立 Pipeline Runner。

## 核心文件

| 路径 | 说明 |
|---|---|
| `tools/` | 27 个 CLI 工具 |
| `kb_harness/` | 共享库（io_utils, retrieval_utils, gateway）|
| `configs/seed_ontology.yaml` | 制造业 Ontology：12 实体 + 13 关系 |
| `reports/500_question_eval_final.md` | 500 题评测 |
| `reports/trec_eval_standard.json` | TREC 标准评测 |
| `kb_workspace/suomike_002/` | 索密克完整知识库 |

## 快速开始

```bash
cd /Users/asus/Documents/ai-kb-factory-harness

# 前置检查
python3 tools/preflight_check.py --source-path "/path/to/docs"

# Stage 0-2: 初始化+扫描
python3 tools/workspace_init.py --workspace kb_workspace/<name> ...
python3 tools/scan_files.py --workspace kb_workspace/<name> ...

# Stage 3: 解析（⚠️ venv Python）
~/.hermes/hermes-agent/venv/bin/python tools/parse_documents.py ...

# Stage 4: 去重（⚠️ 治理前）
python3 tools/detect_duplicates.py ...

# Stage 5: 治理（⚠️ background, 1-3h）
# Stage 7-10: chunk → FTS → wiki → report
```

## 搜索

```bash
bash tools/search.sh "关键词"
```

## 关键规则

1. 去重必须在治理前（Stage 4 → Stage 5）
2. 原始文件只读，不修改
3. 证据优先，带来源引用
4. 工具输出必须验证 JSON status
5. 不纯向量化，FTS5 中文优先

## Memory 允许/禁止

**允许:** 方法论、故障模式、术语映射、用户偏好
**禁止:** 企业正文、合同、财务、API key、未验证结论
