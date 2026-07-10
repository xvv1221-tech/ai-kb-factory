#!/usr/bin/env python3
"""Batch embed chunks with incremental saving."""
import json, os, time, urllib.request, shutil, sys
from pathlib import Path

sys.path.insert(0, "/Users/asus/Documents/ai-kb-factory-harness")
from kb_harness.io_utils import read_jsonl
from kb_harness.path_utils import workspace_join
from kb_harness.tool_result import utc_now

ws = Path("/Users/asus/Documents/ai-kb-factory-harness/kb_workspace/suomike_002")
chunks = read_jsonl(workspace_join(ws, "chunks/chunks.jsonl"))
print(f"Chunks: {len(chunks)}", flush=True)

for p in [ws/"indexes/vector", ws/"indexes/vector_manifest.json"]:
    if p.exists(): shutil.rmtree(p) if p.is_dir() else p.unlink()
(ws/"indexes/vector").mkdir(parents=True, exist_ok=True)

K = "sk-tevnvdzaffkxxrujepystcfjidildjxtlyoswdwozgeyfvnb"
U = "https://api.siliconflow.cn/v1/embeddings"
M = "Qwen/Qwen3-VL-Embedding-8B"
B = 32

emb = []
fail = 0
t0 = time.time()
save_every = 50  # batches

for i in range(0, len(chunks), B):
    batch = chunks[i:i+B]
    texts = [str(c.get("text","") or c.get("content","")) for c in batch]
    valid = [(j,t) for j,t in enumerate(texts) if t.strip()]
    if not valid: fail += len(batch); continue
    idxs, clean = zip(*valid)
    req = urllib.request.Request(U, data=json.dumps({"model":M,"input":list(clean)}).encode(),
        headers={"Authorization":f"Bearer {K}","Content-Type":"application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            data = json.loads(resp.read())
        vecs = [d["embedding"] for d in data["data"]]
        for j, oi in enumerate(idxs):
            c = batch[oi]
            emb.append({"chunk_id":c["chunk_id"],"file_id":c.get("file_id",""),
                        "source_file":c.get("source_file",""),"embedding":vecs[j]})
    except Exception as e:
        fail += len(batch)
    
    batch_num = i // B
    if batch_num > 0 and batch_num % save_every == 0:
        # Incremental save
        with open(ws/"indexes/vector/embeddings_partial.jsonl", 'w') as f:
            for e in emb:
                f.write(json.dumps(e, ensure_ascii=False) + '\n')
        elapsed = time.time() - t0
        rate = len(emb) / elapsed if elapsed > 0 else 0
        eta = (len(chunks) - i) / rate / 60 if rate > 0 else 0
        print(f"[{i}/{len(chunks)}] {i/len(chunks)*100:.0f}% | {len(emb)} ok, {fail} fail | {rate:.0f}/s | ETA {eta:.0f}min", flush=True)

# Final save
with open(ws/"indexes/vector/embeddings.jsonl", 'w') as f:
    for e in emb:
        f.write(json.dumps(e, ensure_ascii=False) + '\n')

dim = len(emb[0]["embedding"]) if emb else 0
with open(ws/"indexes/vector_manifest.json", 'w') as f:
    json.dump({
        "schema_version":"0.1.0","created_at":utc_now(),
        "embedding_mode":"real","provider":"siliconflow","model":M,
        "vector_count":len(emb),"dimension":dim,
        "chunk_count":len(chunks),"embedded_chunk_count":len(emb),
        "failed_chunk_count":fail
    }, f, ensure_ascii=False, indent=2)

elapsed = time.time() - t0
print(f"DONE: {len(emb)}/{len(chunks)}, {dim}d, fail={fail}, {elapsed:.0f}s", flush=True)
