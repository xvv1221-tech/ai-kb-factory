# Chunk Enrichment Patterns (P1.5)

## Problem

Ontology governance produces entity types, relations, facts — but they live in metadata JSON. FTS search can't find them. Ontology dimension: 0%.

## Solution

`build_contextual_chunks.py` injects metadata tags into every chunk's text as searchable labels.

## Tag Formats (⚠️ naming critical for FTS5)

| Tag | Format | Example | FTS Query |
|---|---|---|---|
| Category | `[CATEGORY:name]` | `[CATEGORY:产品资料]` | `CATEGORY:产品资料 控制臂` |
| Entity | `[ENT_TYPE] name` | `[ENT_COMPANY] 索密克` | `ENT_COMPANY 索密克` |
| Relation | `[REL_TYPE] subj → obj` | `[REL_MANUFACTURES] 索密克 → 转向拉杆` | `REL_MANUFACTURES 索密克` |
| Fact | `[FACT] text` | `[FACT] 球接头耐久性≥200万次` | `FACT 耐久性` |
| Time | `TIMETAG_YYYY` | `TIMETAG_2025` | `TIMETAG_2025 标准` |
| Stat | `STAT-NNunit` | `STAT-57条` | `STAT 57条` |

**Critical:** Time tags use `TIMETAG_2025` NOT `TIMETAG:2025` (`:` = FTS5 column prefix → syntax error). Stats use `STAT-57条` (hyphen OK in unquoted MATCH).

## Code Structure (in build_contextual_chunks.py)

```python
# In the chunk assembly loop:
entities = metadata.get("entities", [])  # [{name, type}, ...]
relations = metadata.get("relations", [])  # [{predicate, subject, object}, ...]
facts = metadata.get("facts", [])  # [{statement, ...}, ...]

# Entity tags
if entities:
    for e in entities:
        if e.get("type") != "unknown":
            entity_tags.append(f"[{e['type']}] {e['name']}")

# Relation tags
if relations:
    for r in relations:
        rel_tags.append(f"[{r['predicate']}] {r['subject']} → {r['object']}")

# Fact tags
if facts:
    for f in facts[:5]:
        fact_tags.append(f"[FACT] {str(f['statement'])[:200]}")

# Time tags (extract from chunk text using regex)
time_matches = re.findall(r'(\d{4})年', chunk_text)
for y in time_matches:
    time_tags.append(f"TIMETAG_{y}")

# Stat tags (extract number+unit pairs)
stat_matches = re.findall(r'(\d+)\s*(条|台套|台|个)', chunk_text)
for num, unit in stat_matches:
    stat_tags.append(f"STAT-{num}{unit}")
```

## Prerequisites

1. Governance metadata must have TYPED entities (not flattened strings)
2. Use `normalize_typed_entities()` not `normalize_string_list()` in govern_documents.py
3. If governance already ran, use rule-based post-processing to assign types
4. Ontology prompt should request entities with `{name, type}` format

## Effects (索密克 500q eval)

| Dimension | Before | After |
|---|---|---|
| Ontology | 0% | 92% |
| Entity Link | 33% | 100% |
| Time Axis | 0% | 78% |
| Wiki Nav | 12% | 72% |
| Mfg Capacity | 22% | 88% |
| **Overall Recall** | **56%** | **83%** |
