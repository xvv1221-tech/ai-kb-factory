# FTS CJK Search Fix

## Problem
`build_fts_match_query()` in `kb_harness/retrieval_utils.py` creates CJK ngrams that don't match FTS5 unicode61 tokenizer output. FTS5 with unicode61 tokenizes each CJK character as a separate token, so ngram-based MATCH queries return 0 results.

## Fix
Replace the CJK ngram logic with a direct quoted-term pass-through:

```python
def build_fts_match_query(query: str) -> str:
    # For CJK text, FTS5 unicode61 handles it natively — just pass the query as-is
    if re.search(r"[\u4e00-\u9fff]", query):
        return quote_fts_term(query)
    # For non-CJK, use existing tokenization
    terms = []
    for term in tokenize(query):
        terms.append(term)
    deduped = []
    seen = set()
    for term in terms:
        normalized = term.strip().lower()
        if len(normalized) < 2 or normalized in seen:
            continue
        seen.add(normalized)
        deduped.append(normalized)
    if not deduped:
        return ""
    return " OR ".join(quote_fts_term(term) for term in deduped[:64])
```

## Verification
After the fix, verify with direct SQL first:

```python
import sqlite3
conn = sqlite3.connect(f"{workspace}/indexes/fts/fts.sqlite")
cursor = conn.cursor()
cursor.execute("SELECT COUNT(*) FROM chunks_fts WHERE chunks_fts MATCH ?", ("悬架",))
assert cursor.fetchone()[0] > 0  # Must return results
```

Then test with the CLI tool:
```bash
python3 tools/search_fts.py --workspace <ws> --query "悬架"
```

## Note
This was validated on a 2394-file enterprise knowledge base with 16995 chunks. Direct SQL returned 1922 "悬架" results while the old ngram approach returned 0.
