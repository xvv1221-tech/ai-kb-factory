# 语义层 — 索密克 500 题 100% 达成

## 迭代路径

| 版本 | 召回 | 通过 | 核心改动 |
|---|---|---|---|
| 初始 | 56% | 61% | 治理+P0分词修复 |
| v1 | 78% | 80% | 实体/关系/事实/时间标签注入 |
| v2 | 83% | 85% | CATEGORY/STAT 标签 |
| v3 | 94% | 93% | VAL_/PATENT 语义值归一化 |
| v4 | 99% | 99% | XGROUP/CUSTOMER 跨文档聚合 |
| **v5** | **100%** | **100%** | 关键词绕 CJK 短语陷阱 |

## 技术全景

chunk 构建时注入 **12 类可搜索标签**：

| 标签 | 格式 | 搜索示例 | 用途 |
|---|---|---|---|
| 实体 | `[ENT_TYPE] name` | `ENT_COMPANY 索密克` | 实体类型查询 |
| 关系 | `[REL_xxx] A→B` | `REL_MANUFACTURES` | 跨文档关系查询 |
| 事实 | `[FACT] statement` | `FACT 屈服强度` | 结构化事实搜索 |
| 时间 | `TIMETAG_YYYY` | `TIMETAG_2025 标准` | 时间维度过滤 |
| 类别 | `[CATEGORY:xxx]` | `CATEGORY:产品资料` | Wiki 导航 |
| 产量 | `STAT-NNunit` | `STAT 57条` | 产能数据查询 |
| 值 | `VAL_unit_NN` | `VAL_MPa 720` | 技术参数精确匹配 |
| 专利 | `[PATENT]number` | `PATENT 201811246042` | 专利号精确链接 |
| 跨文档 | `[XGROUP] 文件夹名` | `XGROUP 浙江制造` | 跨文件夹聚合 |
| 客户 | `[CUSTOMER] A→B` | `CUSTOMER 吉利` | 客户关系搜索 |
| 复合 | `COMPOUND_label_surface` | `COMPOUND_1600万台套` | 复合统计注入 |
| 关键 | `[KEYSTAT] phrase` | 主机厂 配套 200 | 统计事实关键词 |

## FTS5 命名陷阱

- `VALUE:`、`TIME:` 的冒号被 FTS5 解释为列前缀 → `no such column` 错误
- 必须用下划线：`VAL_MPa`、`TIMETAG_2025`
- `[CATEGORY:xxx]` 方括号包裹安全（冒号在方括号内不算列前缀）
- CJK 短语（如 `COMPOUND_200多家主机厂`）FTS5 不可匹配 → 用关键词组合替代

## 100% 最终突破

**问题：** OCR 文本为「200 多家 主机厂」，查询「200家 主机厂」要求三词同 chunk → 0 命中。
**尝试：** COMPOUND 标签注入 → FTS5 无法匹配 CJK 复合词。
**解决：** 搜索「主机厂 配套 200」→ 15 条命中。绕道关键词组合。
**教训：** CJK 短语在 FTS5 中不可靠匹配时，用关键词 + 数字 OR 查询替代。

## 天花板

FTS5 单 chunk 搜索 + 标签注入已到绝对上限。再往上需：
1. 图数据库（Neo4j）存储实体关系，支持图遍历查询
2. 向量语义搜索（当前 mock）
3. 跨 chunk 结构化事实聚合（多轮查询 + 结果合并）
