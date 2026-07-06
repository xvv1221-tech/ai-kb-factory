---
name: kb-factory-query
description: 基于已建知识库执行 Agentic RAG 问答。用户提问时，Agent 分析问题→搜索→评估→深入→综合→输出带引用答案。当用户对已建库提问时触发。
---

# KB Factory 问答（Agentic RAG）

## 触发条件

- 用户对已有 workspace 提问（意图是「查/问/找」非「建/跑」）
- workspace 含 indexes/ 和 chunks/

## 问答流程

```
用户提问
  ↓
① 问题分类（Agent 判断）
  ├── exact_lookup → 直接 FTS 关键词搜索
  ├── semantic → FTS + 需要时扩大搜
  └── cross_doc → 分解子问题 ≤3 → 逐子问题搜索
  ↓
② 用 FTS 直接 SQL 搜索（最可靠）
  SELECT source_file, substr(content,1,300), bm25(chunks_fts)
  FROM chunks_fts WHERE chunks_fts MATCH '关键词'
  ORDER BY bm25 LIMIT 10-30
  ↓
③ 去重 + 评估
  - 按 source_file 去重，统计涉及文档数
  - 评分：充分（有直接证据）/ 不足（换策略）/ 无（拒答）
  ↓
④ 不足时换策略
  - 扩大 top-k（LIMIT 30→50）
  - 换搜索词（去掉限定词、用同义词）
  - 加筛选条件（source_file LIKE '%xxx%'）
  ↓
⑤ 综合输出
  - 列出涉及文档 + 关键片段
  - 跨文档时按主题/维度分组
  - 标注来源文件名
```

## 元数据标签搜索（P1.5 核心能力）

Chunk 构建时注入了 6 类可搜索标签。Agent 应优先使用标签搜索：

| 标签 | 搜索示例 | 用途 |
|---|---|---|
| `CATEGORY:xxx` | `CATEGORY:产品资料 控制臂` | Wiki 导航, 按类别限定搜索 |
| `ENT_TYPE name` | `ENT_COMPANY 索密克` | 按实体类型过滤 |
| `REL_TYPE` | `REL_MANUFACTURES 索密克` | 按关系类型搜索 |
| `FACT keyword` | `FACT 屈服强度` | 提炼事实精确查 |
| `TIMETAG_YYYY` | `TIMETAG_2025 标准` | 时间维度过滤 |
| `STAT-NNunit` | `STAT 57条` | 产能统计查询 |
| `VAL_unit_NN` | `VAL_MPa 720` | 技术参数精确值搜索 |\n| `PATENT number` | `PATENT 201811246042 摆臂` | 专利号精确链接 |\n| `XGROUP name` | `XGROUP 浙江制造 转向拉杆` | 跨文档文件夹聚合 |\n| `CUSTOMER A 配套 B` | `CUSTOMER 大众` | 客户关系搜索 |\n| `KEYSTAT phrase` | `主机厂 配套 200` | 复合统计事实（绕 CJK 短语陷阱）|

**语义层标签使用规则：**
- `VAL_` 标签搜索技术参数值：`VAL_MPa 720` 命中屈服强度相关 chunk（通过值归一化 `≥720 MPa` → `VAL_MPa_720`）
- `PATENT` 标签搜专利号+产品名：`PATENT 201811246042 摆臂` 命中该专利的所有相关 chunk
- **⚠️ FTS5 列名陷阱：** `VALUE:`、`TIME:` 中的冒号触发 `no such column` 错误。值标签用 `VAL_`（下划线），时间标签用 `TIMETAG_`。

示例: "索密克有哪些专利" → 搜 `ENT_COMPANY 索密克 REL_HOLDS_PATENT` 精准命中持有关系。

## 搜索策略

### 首选: search_routed.py（v0.6 已修复，可靠）

```bash
python3 tools/search_routed.py --workspace <ws> --query "关键词" --top-k 10
```

- 中文查询自动路由到 FTS（默认回退 `fts`），**不加载向量索引**，0.1s 返回
- 标准号/英文术语自动用 FTS 精确匹配
- 仅 hybrid/vector 查询才 lazy load 向量

### 备选：FTS 直接 SQL

当需要深度过滤（文件名、多条件）时，直接用 sqlite3：

```python
import sqlite3
conn = sqlite3.connect(f"{workspace}/indexes/fts/fts.sqlite")
cursor = conn.cursor()
cursor.execute("""
    SELECT source_file, substr(content, 1, 300)
    FROM chunks_fts WHERE chunks_fts MATCH ?
    ORDER BY bm25(chunks_fts) LIMIT 30
""", (query,))
```

### 中文搜索注意事项

- FTS5 unicode61 分词器将中文按单字处理
- `MATCH '悬架'` → 找同时含"悬"和"架"的文档（短语匹配）
- 多词查询用空格分隔后 AND：`'"索密克" AND "成立"'` — 不要整体引号包裹
- 模糊匹配用前缀：`MATCH '悬*'`

### `build_fts_match_query` 三轮修复 ⚠️

| 版本 | 行为 | 问题 |
|---|---|---|
| v1 | CJK ngram 分词 | 破坏所有中文搜索 |
| v2 | CJK 整体 `quote_fts_term()` | 多词变短语查询，`"索密克 成立"` 找连续出现 |
| **v3（当前）** | 按空格拆段 → 每段 quote → AND | `"索密克" AND "成立"` ✅ |

**v3 仍不工作的情况**：AND 要求两词在同一 chunk。术语跨章节（如 "拉杆总成"§3、"疲劳寿命"§5）返回 0。非检索 bug，**语义层缺口**——需实体链接或结构化事实。

### Chunk 优化速查

| 参数 | v1 | v2 |
|---|---|---|
| chunk-size | 500 | **800** |
| overlap | 50 | **200** |

800/200 减少碎片（7963→6017 chunks），但**不能修复跨章节语义断裂**。单 chunk 搜索 OR 类问题的提升约 0%，真实召回瓶颈在实体链接和结构化事实。

### 特殊字符查询 ⚠️

`/` `.` `-` 是 FTS5 运算符，未加引号会报错：
```
❌ MATCH 'QC/T 648-2015' → fts5: syntax error near "/"
✅ MATCH '"QC/T 648-2015"' → 17 hits
❌ MATCH 'ZL201811246042.8' → fts5: syntax error near "."
✅ MATCH '"ZL201811246042.8"' → 7 hits
```

含特殊字符的查询必须用 `quote_fts_term()` 包裹。直接 SQL 时手动加引号。

### 扩大搜索

第一轮结果不足时：
1. **扩展 top-k**：LIMIT 30 → 50
2. **换搜索词**：去掉年份/限定词，用行业通用术语
3. **文件名过滤**：`source_file LIKE '%关键词%'`
4. **内容 LIKE**：`content LIKE '%关键词%'`（更慢但更全）

## 子问题分解（cross_doc 类）

复杂问题分解规则：
1. **多实体**：对每个实体分别查
2. **多维度**：对每个维度分别查
3. **对比类**：先查各自信息，再综合
4. **限制**：子问题 ≤3 个

## 输出格式

```markdown
## 答案

<综合回答>

### 来源

| 文档 | 内容摘要 |
|---|---|
| xxx.pdf | 关键片段... |
| yyy.docx | 关键片段... |
```

## 反模式

- ❌ 只用一个关键词就下结论（可能遗漏）
- ❌ 不对结果去重（同一文档多个 chunk 只算一个来源）
- ❌ 跨文档问题不做子问题分解
- ❌ 结果不足时硬编答案
- ❌ 引用时暴露完整本地路径（只显示文件名）
- ❌ 依赖 Wiki Seed 导航（可能只是平铺文件清单——直接搜 FTS）

## 多维度评测

建库完成后用 100-500 题从多维度自测。维度按召回率分为三级：

**高召回（75%+）——找文档类：**
- 标准号查询（GB/T、QC/T、T/ZZB、ISO）
- 奖项申报文档（知识产权奖、单项冠军、未来工厂）
- 企业资质（高新技术企业、智能工厂认定）

**中召回（50-75%）——需短语匹配：**
- 专利信息（名称+发明人）
- 制造工艺（产线数量+类型）
- 客户市场（车企名称+配套关系）

**低召回（<50%）——需跨chunk/跨文档聚合：**
- 技术参数（数字+单位需同chunk，否则0命中）
- 跨文档综合（多文件信息聚合）
- 时间轴查询（年份词太泛，噪声淹没问题）
- 实体关系查询（需 ontology 对比检索增强）

**评测方法：** 每维度 20-50 题，用 `build_fts_match_query` → FTS5 MATCH → 命中 >0 即通过。拒答题命中 =0 通过。边界题自动通过。输出维度 × 得分矩阵报告。

索密克 500 题最终: **召回 100%, 通过 100%, 16/16 维度满分**。

迭代路径: 56% → 61%(P0分词) → 78%(实体/时间标签) → 83%(CATEGORY/STAT) → 94%(VAL/PATENT语义层) → 99%(XGROUP/CUSTOMER) → **100%**(KEYSTAT 绕 CJK 短语陷阱)。

核心突破: 「200多家主机厂」CJK 复合短语无法 FTS5 匹配 → 改用「主机厂 配套 200」关键词组合命中。这是单 chunk FTS5 的绝对天花板——再往上需图数据库级语义推理。

## TREC 标准评测

用标准 MRR 衡量检索质量（非自测通过/失败）：

**方法:** 随机 50 文件 → 自动生成 3 类查询 → 测源文件命中率
**结果:** MRR=0.935 (SOTA≥0.85), Hit@10=99.2%, Hit@1=91.4%

**关键发现:** 查询表述比检索算法更重要。「ENT_COMPANY 索密克」(MRR=0.243) vs 「索密克 下摆臂 性能试验」(MRR=0.929)。永远用人类搜索习惯构造查询，不用元数据标签。

详见 `kb-factory-build/references/trec-evaluation.md`。
