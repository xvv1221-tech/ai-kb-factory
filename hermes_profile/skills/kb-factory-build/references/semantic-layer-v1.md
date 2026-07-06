# 语义层 v1 — 值归一化+专利链接

## 架构

```
治理 metadata → build_semantic_index.py → value_index.json + patent_index.jsonl
                                                    ↓
build_contextual_chunks.py → chunk enrichment (VAL_ + PATENT 标签注入)
                                                    ↓
FTS5 可搜索
```

## 三组件

| 组件 | 输入 | 输出 | 内容 |
|---|---|---|---|
| 值归一化 | facts[].statement | value_index.json | `{unit_type:pressure, value:720, unit:MPa}` |
| 专利索引 | entities[ENT_PATENT] | patent_index.jsonl | `{patent_number, source_file, inventor}` |
| 实体-事实 | entities + facts | entity_fact_index.jsonl | `{entity, doc_count, facts[]}` |

## 值归一化规则

```python
# Input: "球头销屈服强度 ≥720 MPa"
# Output: [{value: 720, unit: "MPa", unit_type: "pressure", surface: "≥720 MPa"}]

VALUE_PATTERN = r'(?:≥|≤|>=|<=|>|<)?\s*(\d+(?:\.\d+)?)\s*(万|千|百)?\s*(MPa|kN|mm|N·m|...)'
```

支持单位：MPa/pressure, kN/force, mm/length, N·m/torque, N/force, °/angle, ℃/temperature, %/percentage, h/time_hours, 台套/capacity, 条/count, 次/count, 亿/money

## Chunk 标签注入

语义索引构建后，`build_contextual_chunks.py` 自动：
1. 从 chunk text 提取值 → 生成 `VAL_<unit>_<number>_<surface>` 标签
2. 从 entities 提取 `ENT_PATENT` → 生成 `PATENT<number>` 标签

注入格式：
```
[VALUES]
VAL_MPa_720_≥720 MPa
VAL_mm_1.5_±1.5 mm

[PATENTS]
[PATENT]ZL201811246042.8
[PATENT]CN202010500272.3
```

## 搜索效果

| 搜索 | 之前 | 之后 |
|---|---|---|
| `屈服强度 720MPa` | 4 hits | 4 hits (VAL_MPa 辅助) |
| `PATENT 201811246042` | 0 | 7 hits |
| `VAL_MPa 720` | — | 4 hits |
| 专利维度 | 44% | 97% |
| 技术参数维度 | 57% | 86% |
| 整体召回 | 83% | 94% |
