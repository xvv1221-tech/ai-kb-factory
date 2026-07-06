# agentic-retrieval-skill

## 作用

基于已建知识库执行 Agentic RAG 问答。Agent 分析问题 → 规划检索策略 → 执行多轮搜索 → 综合结果 → 验证证据 → 输出带引用答案。

## 阶段

v0.6 P0（Agentic RAG 核心）

## 前置条件

- workspace 已建库完成（含 indexes/ 和 chunks/）
- Stage 8 已完成（双索引就绪）

## 工作流

### Step 1: 问题分析

读取用户问题，判断类型：

| 类型 | 特征 | 检索策略 |
|---|---|---|
| exact_lookup | 标准号、文件名、精确实体 | 单轮 search_routed.py |
| semantic | 概念性、描述性问题 | search_routed.py（含 hybrid fallback） |
| cross_doc | 跨文档、多实体、对比 | 分解子问题 → 多轮检索 |
| rejection | 超出知识库范围 | 不检索，直接拒答 |

### Step 2: 子问题分解（仅 cross_doc）

如果判断为 cross_doc，Agent 分析问题并分解：

- 提取核心实体（标准号、产品名、政策名、文件名）
- 提取查询维度（状态、时间、类型、关系）
- 对每个实体 × 维度组合，生成子查询
- **限制**：子问题 ≤ 3 个

### Step 3: 检索执行

对每个子问题：

```bash
python3 tools/search_routed.py --workspace <ws> --query "<子查询>"
```

解析输出的 JSON，提取 top-5 结果：
- `chunk_id`
- `source_file`
- `score`
- `snippet`（200 字预览）
- `retriever_used`（fts/hybrid/vector）

### Step 4: 结果评估

对每轮检索结果打分：

```
充分：score > 0.7 且 snippet 直接回答问题
可接受：score > 0.4 且 snippet 相关
不足：score < 0.4 或 snippet 无关
```

如果结果「不足」：
1. 尝试换检索策略（告知 search_routed.py 内部会 fallback，但 Agent 可手动指定 search_fts.py 或 search_hybrid.py）
2. 放宽查询条件（去掉年份、去掉限定词）
3. 最多重试 2 次

### Step 5: 答案生成

汇总所有有效检索结果，调用：

```bash
python3 tools/generate_answers.py --workspace <ws>
```

generate_answers.py 会读取 evals/ 下的问题定义，对检索结果进行 LLM 合成。如果针对单个问题，Agent 需要：
1. 将检索结果写入临时文件
2. 构造符合 generate_answers.py 输入格式的查询
3. 调用工具生成答案

### Step 6: 证据验证

```bash
python3 tools/verify_answer_evidence.py --workspace <ws>
```

验证结果检查：
- `unsupported_claim_count` = 0 → 全部可支撑
- `missing_citation_count` = 0 → 全部有引用
- `hallucination_risk_count` = 0 → 无幻觉风险

如果有 unsupported/missing/hallucination → 标记该答案「部分结论证据较弱」

### Step 7: 返回用户

输出格式：

```
**答案**：<综合答案文本>

**来源**：
- [Document_XXX] <引用片段>（score: 0.92）
- [Document_YYY] <引用片段>（score: 0.85）

**置信度**：高 / 中 / 低
**说明**：<如有弱支撑或拒答原因，在此说明>
```

## 迭代示例

### 示例 1：简单精确查询

```
用户："ISO 56005 奖补政策对应哪个标准主题？"

Agent 分析：exact_lookup → 单轮 search_routed.py
检索结果：[Document_001] ISO 56005奖补政策汇总（浙江省）（score: 1.0）
答案生成："ISO 56005 奖补政策对应 ISO 56005 标准（创新管理-知识产权管理）主题"
证据验证：passed
返回：高置信度答案 + 1 条引用
```

### 示例 2：跨文档查询

```
用户："哪些资料同时涉及标准化试点、浙江省政策或 ISO 奖补方向？"

Agent 分析：cross_doc → 分解
  子问题1："标准化试点" → search_routed → 3 条结果
  子问题2："浙江省政策" → search_routed → 2 条结果
  子问题3："ISO 奖补" → search_routed → 2 条结果 (可能重复)
去重、综合 → generate_answers.py → verify
返回：综合答案 + 4 条引用
```

### 示例 3：知识库外问题

```
用户："明天杭州西湖的天气预报"

Agent 分析：rejection → 不检索
返回："当前知识库没有找到充分依据。"
```

## 工具清单

| 工具 | 用途 | 调用时机 |
|---|---|---|
| search_routed.py | 默认检索入口（含路由和 fallback） | 每个子问题 |
| search_fts.py | 纯关键词检索（降级备选） | 路由检索结果差时 |
| search_hybrid.py | 混合检索（降级备选） | 语义结果差时 |
| generate_answers.py | LLM 合成带引用答案 | 检索完成后 |
| verify_answer_evidence.py | 规则化证据验证 | 答案生成后 |

## 反模式

- ❌ 不分解就直接用一个大查询搜所有内容
- ❌ 分解出 5+ 个子问题（噪音淹没有效结果）
- ❌ 检索结果不足时硬编答案
- ❌ 跳过证据验证就直接返回答案
- ❌ 对知识库外问题强行检索
- ❌ 答案里引入知识库外的知识
