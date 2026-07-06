---
name: agentic-retrieval
description: 基于已建知识库执行 Agentic RAG 问答。Agent 分析问题类型 → 规划检索策略 → 执行多轮搜索 → 评估结果质量 → 综合多源答案 → 验证证据 → 输出带引用答案。覆盖简单精确查询、语义搜索、跨文档综合、拒答四类问题。当用户对已有 workspace 提问时触发。
---

# Agentic RAG 问答

## 触发条件

- 用户对已建库的 workspace 提问
- 用户意图是「查/问/找」而非「建/处理/跑」
- Workspace 含 indexes/ 和 chunks/

## 核心原则

**Agent 是检索的大脑，工具是执行的手。** Agent 负责分析问题、规划策略、评估结果、决定迭代。工具负责执行检索、生成答案、验证证据。Agent 不直接调 LLM，工具不自己做判断。

## 七步工作流

### Step 1: 问题分析

| 类型 | 特征 | 检索策略 |
|---|---|---|
| exact_lookup | 标准号、文件名、精确实体 | 单轮 search_routed.py |
| semantic | 概念性、描述性 | search_routed.py（含 hybrid fallback） |
| cross_doc | 跨文档、多实体、对比 | 分解子问题 → 多轮检索 |
| rejection | 超出知识库范围 | 不检索，直接拒答 |

### Step 2: 查询分解

仅 cross_doc 类型。提取核心实体和查询维度，对每个实体×维度组合生成子查询。子问题 ≤ 3 个。

### Step 3: 检索执行

每个子问题调用 `search_routed.py --workspace <ws> --query "<query>"`。解析 JSON 输出，提取 top-5 结果。

### Step 4: 结果评估

- 充分（score > 0.7 且 snippet 直接回答）→ 进入合成
- 不足（score < 0.4 或 snippet 无关）→ 换策略重搜（fts 替代 hybrid、放宽关键词）
- 最多重试 2 次

### Step 5: 答案生成

调用 `generate_answers.py --workspace <ws>`。LLM 多文档合成 + 引用。

### Step 6: 证据验证

调用 `verify_answer_evidence.py --workspace <ws>`。检查 unsupported / missing citation / hallucination risk。

### Step 7: 返回用户

```
**答案**：<综合答案>
**来源**：- [Document_XXX] <引用片段>（score: 0.92）
**置信度**：高/中/低
**说明**：<弱支撑或拒答原因>
```

## 反模式

- ❌ 不分解就用大查询搜所有
- ❌ 分解 5+ 个子问题（噪音）
- ❌ 检索不足时硬编答案
- ❌ 跳过证据验证
- ❌ 引入知识库外知识

## 工具清单

| 工具 | 用途 |
|---|---|
| search_routed.py | 默认检索入口 |
| search_fts.py | 降级关键词检索 |
| search_hybrid.py | 降级混合检索 |
| generate_answers.py | LLM 合成 | **注意**：此工具从 `evals/` 预定义问题集读取输入，不能直接传入单个问题。Agent 做即兴问答时需先写临时问题文件到 evals/，或直接用 search_routed 结果自行综合。v0.6 建议给此工具加 `--question` 参数。 |
| verify_answer_evidence.py | 证据验证 |
