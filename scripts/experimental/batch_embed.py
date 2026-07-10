#!/usr/bin/env python3
"""Batch embed all chunks using SiliconFlow API."""
import json, os, sys, time

sys.path.insert(0, "/Users/asus/Documents/ai-kb-factory-harness")
os.environ["SILICONFLOW_API_KEY"] = "sk-tevnvdzaffkxxrujepystcfjidildjxtlyoswdwozgeyfvnb"

from pathlib import Path
from kb_harness.embedding_gateway import EmbeddingGateway
from kb_harness.io_utils import read_jsonl, write_jsonl, write_json
from kb_harness.path_utils import workspace_join
from kb_harness.tool_result import utc_now
import shutil

workspace = Path("/Users/asus/Documents/ai-kb-factory-harness/kb_workspace/suomike_001")

# Clean old
for p in [workspace / "indexes/vector", workspace / "indexes/vector_manifest.json"]:
    if p.exists():
        shutil.rmtree(p) if p.is_dir() else p.unlink()
(workspace / "indexes/vector").mkdir(parents=True, exist_ok=True)

chunks = read_jsonl(workspace_join(workspace, "chunks/chunks.jsonl"))
print(f"Total chunks: {len(chunks)}", flush=True)

gateway = EmbeddingGateway(workspace, mode="real", provider="siliconflow",
                           model="Qwen/Qwen3-VL-Embedding-8B", require_real=True)

BATCH = 32
embeddings = []
failed = 0
t0 = time.time()

for i in range(0, len(chunks), BATCH):
    batch = chunks[i:i+BATCH]
    texts = [str(c.get("text", "")) for c in batch]
    try:
        vecs = gateway._embed_real(texts)
        for c, v in zip(batch, vecs):
            embeddings.append({"chunk_id": c["chunk_id"], "file_id": c.get("file_id",""),
                               "source_file": c.get("source_file",""), "embedding": v})
    except Exception as e:
        failed += len(batch)
    
    if (i // BATCH) % 100 == 0:
        done = i + len(batch)
        pct = done / len(chunks) * 100
        rate = done / (time.time() - t0) if time.time() > t0 else 0
        eta = (len(chunks) - done) / rate / 60 if rate > 0 else 0
        print(f"[{done}/{len(chunks)}] {pct:.0f}% | {rate:.0f}/s | ETA {eta:.0f}min", flush=True)

write_jsonl(workspace / "indexes/vector/embeddings.jsonl", embeddings)
dim = len(embeddings[0]["embedding"]) if embeddings else 0
write_json(workspace / "indexes/vector_manifest.json", {
    "schema_version": "0.1.0", "created_at": utc_now(),
    "embedding_mode": "real", "provider": "siliconflow",
    "model": "Qwen/Qwen3-VL-Embedding-8B",
    "vector_count": len(embeddings), "dimension": dim,
    "chunk_count": len(chunks), "embedded_chunk_count": len(embeddings),
    "failed_chunk_count": failed
})

elapsed = time.time() - t0
print(f"\nDONE: {len(embeddings)}/{len(chunks)} | {dim}d | {failed} failed | {elapsed:.0f}s", flush=True)
