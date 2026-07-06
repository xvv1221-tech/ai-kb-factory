---
name: agentic-retrieval-skill
description: Agentic RAG 问答 — Agent 规划检索策略、多轮搜索、综合结果、验证证据、输出带引用答案。
category: kb-factory
---

# agentic-retrieval-skill

## 作用

基于已建知识库执行 Agentic RAG 问答。Agent 分析问题 → 规划检索策略 → 执行多轮搜索 → 综合结果 → 验证证据 → 输出带引用答案。

## 前置条件

- workspace 已建库完成（含 indexes/ 和 chunks/）
- Stage 8 已完成（双索引就绪）

## 工作流

### Step 1: 问题分析

| 类型 | 特征 | 检索策略 |
|---|---|---|
| exact_lookup | 标准号、文件名、精确实体 | 单轮 search_routed.py |
| semantic | 概念性、描述性问题 | search_routed.py（含 hybrid fallback） |
| cross_doc | 跨文档、多实体、对比 | 分解子问题 → 多轮检索 |
| rejection | 超出知识库范围 | 不检索，直接拒答 |

### Step 2: 子问题分解（仅 cross_doc）

- 提取核心实体和查询维度
- **子问题 ≤ 3 个**，避免检索噪音

### Step 3: 检索执行

调用 search_routed.py / search_fts.py / search_hybrid.py。解析 JSON 输出，提取 top-5 结果。

### Step 4: 结果评估

- 充分：score > 0.7 且片段直接相关 → 进入合成
- 不足：换策略重搜，最多 2 次
- 无结果：标记低置信度或拒答

### Step 5-7: 合成→验证→返回

generate_answers.py → verify_answer_evidence.py → 带引用答案返回用户。

## ⚠️ 已知坑（本会话验证）

### FTS5 中文搜索返回 0 结果

**根因**：`kb_harness/retrieval_utils.py` 的 `build_fts_match_query()` 对 CJK 文本做 ngram 分词，但 FTS5 表用 `unicode61` tokenizer，token 不匹配。

**修复**：检测 CJK 字符时直接 `quote_fts_term(query)`，不做 ngram。修改后 `search_fts.py "悬架"` 从 0 恢复为 1922 条结果。

### Embedding Gateway 不分批

**根因**：`EmbeddingGateway.embed(texts)` 一次发送全部 texts，16995 chunks → 8MB payload → HTTP 400。

**解决**：绕过 `embed()`，直接调 `gateway._embed_real(batch)` 每批 32 条。

### search_fts.py CLI 返回 0 但直接 SQL 正常

**根因**：build_fts_match_query 的 token 化失败。当 CLI 工具返回 0 结果时，用 `sqlite3` 直接 MATCH 验证数据库是否真的有数据——有则修 `build_fts_match_query`，没有则检查索引构建。

### API Key 解析路径

Gateway 读 `cwd/.env` 和 `workspace/.env`，**不读** `~/.hermes/profiles/` 的 .env。需在项目根目录和 workspace 都放 .env，或 subprocess 显式传 env。

## 反模式

- ❌ 检索结果不足时硬编答案
- ❌ 跳过证据验证
- ❌ 对知识库外问题强行检索
- ❌ 分解出 5+ 个子问题
- ❌ 答案里引入知识库外的知识

## 参考文档

- `references/fts-cjk-fix.md` — FTS5 中文搜索修复（含完整 diff 和验证方法）
- `references/embedding-batching.md` — Embedding 大批量分批方案（含独立脚本模式）
