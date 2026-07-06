# Agentic RAG 示例

## 示例 1：简单精确查询

```
用户："ISO 56005 奖补政策对应哪个标准主题？"

Agent 分析：exact_lookup → 单轮 search_routed.py
检索结果：[Document_001] ISO 56005奖补政策汇总（浙江省）（score: 1.0）
答案生成："ISO 56005 奖补政策对应 ISO 56005 标准（创新管理-知识产权管理）主题"
证据验证：passed
返回：高置信度答案 + 1 条引用
```

## 示例 2：跨文档查询

```
用户："哪些资料同时涉及标准化试点、浙江省政策或 ISO 奖补方向？"

Agent 分析：cross_doc → 分解
  子问题1："标准化试点" → search_routed → 3 条结果
  子问题2："浙江省政策" → search_routed → 2 条结果
  子问题3："ISO 奖补" → search_routed → 2 条结果
去重、综合 → generate_answers.py → verify
返回：综合答案 + 4 条引用
```

## 示例 3：知识库外问题

```
用户："明天杭州西湖的天气预报"

Agent 分析：rejection → 不检索
返回："当前知识库没有找到充分依据。"
```
