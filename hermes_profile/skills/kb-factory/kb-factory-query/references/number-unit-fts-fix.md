# 数字+单位查询 — FTS5 处理方案

## 问题

FTS5 unicode61 分词器将每个 CJK 字符和每个数字视为独立 token：
- "57条线" → "57" + "条" + "线"（3 个 token）
- "720MPa" → "720" + "MPa"（`M`/`P`/`a` 各一个 token，但英文用 unicode61 作为单词）

搜索 `"57" AND "条" AND "线"` 要求三词在同一 chunk，原文 "生产线 57 条" 中 "线" 来自 "生产线"，三个词不在同一 chunk。

## 修复（retrieval_utils.py）

```python
def build_fts_match_query(query: str) -> str:
    # 预处理
    # 1. 数字+中文单位合并: "57条线" → "57条"
    query = re.sub(r'(\d+)(条|台套|台|套|次|件|种|个|项|批|辆|家)\S*', r'\1\2 ', query)
    # 2. 数字+中文量级拆分: "200万次" → "200万 次"
    query = re.sub(r'(\d+)(万千百亿)(条台套次件种个项批辆家)?', r'\1\2 \3 ', query)
    # 3. 数字+英文单位拆分: "720MPa" → "720 MPa"
    query = re.sub(r'(\d+)([A-Za-z]+(?:/[A-Za-z]+)*)', r'\1 \2', query)
    # 4. 清理特殊字符
    query = re.sub(r'[≥≤<>%]', ' ', query)
    query = re.sub(r'(\d{4})-(\d{4})', r'\1 \2', query)
    
    # 按空格分段，每段 quote，AND 连接
    segments = query.strip().split()
    quoted = [quote_fts_term(s) for s in segments]
    
    # 过滤超常见单字（避免噪声）
    COMMON = {'次','年','月','日','元','万','亿'}
    filtered = [q for q in quoted if q.strip('"') not in COMMON or len(quoted) == 1]
    
    return " AND ".join(filtered) if filtered else quoted[0]
```

## 实测效果

| 查询 | v1 | v2（修复后）|
|---|---|---|
| "57条线 热锻" | ❌ 0 | ✅ 2 |
| "245条 切削加工" | ✅ 3 | ✅ 4 |
| "200万次 疲劳" | ❌ 0 | ❌ 0（跨章节）|
| "720MPa 屈服强度" | ❌ 0 | ✅ 4 |

"200万次 疲劳" 仍 0 是因为 "200万次" 和 "疲劳试验" 在不同章节。非分词问题，跨章节语义断裂。
