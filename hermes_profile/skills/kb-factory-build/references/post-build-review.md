# 建库后审查与批量修复

## 触发条件

Agent 跑完全部 Stage 后，**主动审查以下维度**，而非被动等用户发现：

## 审查清单

### 1. 产出完整性
- [ ] FTS 索引存在且可搜索（直接 SQL 验证）
- [ ] 向量索引存在且维度正确
- [ ] chunks/chunks.jsonl 行数 > 0
- [ ] metadata/file_metadata.jsonl 有治理结果
- [ ] reports/build_report.md 有分类分布
- [ ] wiki/index.md 有话题导航（非空白条目堆砌）

### 2. 搜索可用性
- [ ] 至少 3 个中文关键词搜索返回 > 0 条
- [ ] 如返回 0：直接 SQL 验证 → 排查 build_fts_match_query
- [ ] search_fts.py CLI 输出与直接 SQL 一致

### 3. 分类合理性
- [ ] 「其他资料」占比 < 50%（超过说明分类失败）
- [ ] 至少 3 个不同类别的文件数 > 5
- [ ] 无全空摘要的文件被分类（说明治理失败）

### 4. 去重效果
- [ ] duplicate_report.jsonl 有 L1/L2/L3 分级
- [ ] L1 确定重复文件未进入治理（文件数 < 治理数 = 浪费）
- [ ] 同名版本文件只保留了最新

### 5. Wiki 可用性
- [ ] 有话题聚类，非平铺文件清单
- [ ] 空白摘要的文件已过滤
- [ ] 实体索引有实际条目

## 审查后行动

发现任何问题 → **批量修复，不等用户要求**：

1. 列明所有问题 + 严重程度
2. 优先修 P0（搜索不可用、产出缺失）
3. 修完重新验证
4. 汇报修复结果

## 本次索密克建库发现的典型问题

| 问题 | 严重程度 | 修复 |
|---|---|---|
| 去重在治理之后 → L1 重复文件白送 LLM | P1 | SOUL.md + detect_duplicates.py 已修 |
| 搜索工具不可靠 → Agent 被迫手写 SQL | P0 | retrieval_utils.py 已修 |
| Wiki 是文件清单，非话题导航 | P1 | generate_wiki_seed.py 已修 |
| Embedding 配置 7 次尝试才成功 | P1 | embedding_gateway.py 加分批 + 配置统一化 |
| 治理后的 pending review 全跳过 | P2 | 标记，后续人工复核 |
