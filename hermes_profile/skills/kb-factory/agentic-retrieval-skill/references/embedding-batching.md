# Embedding Gateway Batching Workaround

## Problem
`EmbeddingGateway.embed(texts)` sends ALL texts in one `_embed_real()` call. With 16995 chunks of ~500 chars each, the payload exceeds API limits → HTTP 400.

## Solution
Bypass `gateway.embed()` and call `gateway._embed_real()` per batch. Write results incrementally to disk.

## Pattern (batch_embed2.py)
```python
BATCH = 32
embeddings = []
for i in range(0, len(chunks), BATCH):
    batch = chunks[i:i+BATCH]
    texts = [str(c.get("text", "")) for c in batch]
    try:
        vecs = gateway._embed_real(texts)
        for c, v in zip(batch, vecs):
            embeddings.append({"chunk_id": c["chunk_id"], "embedding": v})
    except Exception as e:
        failed += len(batch)
```

## Direct API Alternative (bypass gateway)
When the gateway has env-variable issues, use urllib directly:
```python
import urllib.request, json
body = json.dumps({"model": MODEL, "input": texts}).encode()
req = urllib.request.Request(API_URL, data=body,
    headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
    method="POST")
with urllib.request.urlopen(req, timeout=60) as resp:
    data = json.loads(resp.read())
vectors = [d["embedding"] for d in data["data"]]
```

## Validated With
- SiliconFlow API, Qwen/Qwen3-VL-Embedding-8B, 4096 dimensions
- 16995 chunks processed in 531 batches (batch_size=32)
- 16992 succeeded, 3 failed (1 timeout), ~26 minutes
