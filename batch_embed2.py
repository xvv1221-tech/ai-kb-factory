#!/usr/bin/env python3
"""Direct SiliconFlow batch embedder — bypass gateway, better error handling."""
import json, os, sys, time, urllib.request, urllib.error

sys.path.insert(0, "/Users/asus/Documents/ai-kb-factory-harness")
from kb_harness.io_utils import read_jsonl, write_jsonl, write_json
from kb_harness.path_utils import workspace_join
from kb_harness.tool_result import utc_now
from pathlib import Path
import shutil

API_KEY = "sk-tevnvdzaffkxxrujepystcfjidildjxtlyoswdwozgeyfvnb"
API_URL = "https://api.siliconflow.cn/v1/embeddings"
MODEL = "Qwen/Qwen3-VL-Embedding-8B"
BATCH = 32

workspace = Path("/Users/asus/Documents/ai-kb-factory-harness/kb_workspace/suomike_001")

# Clean
for p in [workspace / "indexes/vector", workspace / "indexes/vector_manifest.json"]:
    if p.exists():
        shutil.rmtree(p) if p.is_dir() else p.unlink()
(workspace / "indexes/vector").mkdir(parents=True, exist_ok=True)

chunks = read_jsonl(workspace_join(workspace, "chunks/chunks.jsonl"))
print(f"Chunks: {len(chunks)}", flush=True)

embeddings = []
failed = 0
t0 = time.time()
errors = {}

for i in range(0, len(chunks), BATCH):
    batch = chunks[i:i+BATCH]
    texts = [str(c.get("text", "") or c.get("content", "")) for c in batch]
    # Filter empty
    valid = [(j, t) for j, t in enumerate(texts) if t.strip()]
    if not valid:
        failed += len(batch)
        continue
    
    idxs, clean_texts = zip(*valid)
    body = json.dumps({"model": MODEL, "input": list(clean_texts)}).encode()
    req = urllib.request.Request(API_URL, data=body,
        headers={"Authorization": f"Bearer {API_KEY}", "Content-Type": "application/json"},
        method="POST")
    
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read())
        vecs = [d["embedding"] for d in data["data"]]
        for j, orig_idx in enumerate(idxs):
            c = batch[orig_idx]
            embeddings.append({"chunk_id": c["chunk_id"], "file_id": c.get("file_id",""),
                               "source_file": c.get("source_file",""), "embedding": vecs[j]})
    except urllib.error.HTTPError as e:
        detail = e.read().decode()[:200]
        err_key = str(e.code)
        errors[err_key] = errors.get(err_key, 0) + 1
        failed += len(batch)
        if errors[err_key] <= 2:
            print(f"  HTTP {e.code}: {detail}", flush=True)
    except Exception as e:
        failed += len(batch)
        err_key = type(e).__name__
        errors[err_key] = errors.get(err_key, 0) + 1
    
    done = i + len(batch)
    if done % (BATCH * 20) == 0 or done >= len(chunks):
        pct = done / len(chunks) * 100
        elapsed = time.time() - t0
        rate = done / elapsed if elapsed > 0 else 0
        eta = (len(chunks) - done) / rate / 60 if rate > 0 else 0
        print(f"[{done}/{len(chunks)}] {pct:.0f}% | ok={len(embeddings)} fail={failed} | {rate:.0f}/s | ETA {eta:.0f}min", flush=True)

# Write results
write_jsonl(workspace / "indexes/vector/embeddings.jsonl", embeddings)
dim = len(embeddings[0]["embedding"]) if embeddings else 0
write_json(workspace / "indexes/vector_manifest.json", {
    "schema_version": "0.1.0", "created_at": utc_now(),
    "embedding_mode": "real", "provider": "siliconflow", "model": MODEL,
    "vector_count": len(embeddings), "dimension": dim,
    "chunk_count": len(chunks), "embedded_chunk_count": len(embeddings),
    "failed_chunk_count": failed
})

print(f"\nDONE: {len(embeddings)}/{len(chunks)} | {dim}d | failed={failed} | {time.time()-t0:.0f}s", flush=True)
if errors:
    print(f"Errors: {errors}", flush=True)
