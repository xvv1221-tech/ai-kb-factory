# P0-P3 架构升级明细

## P0: 数字+单位分词（`retrieval_utils.py`）

查询预处理规则：

1. **中文测量单位黏合**: `(\d+)(条台套次件种个项批辆家)` → `\1\2 `  
   "57条线" → "57条 "（去掉冗余"线"）

2. **中文数量级拆分**: `(\d+)(万千百亿)([条台套件]?...)`  
   "200万次" → "200万 次"

3. **英文单位**: `(\d+)([A-Za-z]+)` → `\1 \2`  
   "720MPa" → "720 MPa"

4. **特殊符号清理**: `≥≤<>%` → 空格

5. **年份范围**: `(\d{4})-(\d{4})` → `\1 \2`

6. **常见 CJK 单字过滤**: 在多段 AND 查询中，过滤 `次年月日万元亿条台套件种项批辆` 等极端常见单字，避免 FTS5 噪声

## P1: Seed Ontology（`seed_ontology.yaml` + `govern_documents.py`）

12 实体类型 + 13 关系类型注入治理 prompt：

```
实体: ENT_COMPANY/STANDARD/PRODUCT/MATERIAL/PROCESS/EQUIPMENT/
      PERSON/PATENT/CERTIFICATION/AWARD/LOCATION/TIME
关系: REL_MANUFACTURES/USES_MATERIAL/HAS_SPEC/COMPLIES_WITH/
      HOLDS_PATENT/HAS_CERTIFICATION/APPLIES_FOR/DEVELOPS/
      HAS_CUSTOMER/LOCATED_IN/PART_OF/TESTED_WITH
```

约束规则：标准号→ENT_STANDARD、专利号→ENT_PATENT、技术参数→REL_HAS_SPEC

## P2: 时间标签（`tag_time.py`）

5 种时间格式提取：

| 模式 | 正则 | 示例 |
|---|---|---|
| 完整日期 | `(\d{4})[年\-./](\d{1,2})[月\-./](\d{1,2})日?` | 2025-12-31 |
| 年月 | `(\d{4})[年\-./](\d{1,2})月?` | 2025年12月 |
| 年份 | 独立 4 位数字 + "年" | 2020年 |
| 质保 | `(\d+)年[/／](\d+)万公里` | 10年/10万公里 |
| 建设周期 | `(\d{4}).+至.+(\d{4})` | 2025.1-2029.1 |

提取后写入 chunk 的 `time_tags` 字段，支持后续时间过滤搜索。

## P3: 实体链接（`link_entities.py`）

跨文档实体归一化规则：

| 实体类型 | 归一化方法 |
|---|---|
| ENT_STANDARD | `re.sub(r'\s+', ' ', n.upper())` — 去多余空格、大写 |
| ENT_PATENT | `.upper().replace(' ', '')` — 大写、去空格 |
| ENT_COMPANY | 去掉「有限公司」「股份有限公司」「（）」「()」等后缀 |
| 通用 | `.lower()` + 去空格 |

构建 `entity_index.jsonl`（按文件数降序）和 `file_entity_map.json`（文件→实体列表）。
