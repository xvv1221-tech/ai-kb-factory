"""Shared retrieval helpers for vector, FTS5, and hybrid RRF search."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from kb_harness.embedding_gateway import EmbeddingGateway
from kb_harness.io_utils import read_json, read_jsonl, write_jsonl
from kb_harness.path_utils import workspace_join
from kb_harness.text_utils import simple_summary
from kb_harness.tool_result import utc_now
from kb_harness.vector_utils import cosine_similarity, fake_embedding

DEFAULT_RRF_K = 60


def chunk_text(chunk: dict[str, Any]) -> str:
    return str(chunk.get("chunk_text") or chunk.get("text") or "")


def metadata_text(chunk: dict[str, Any]) -> str:
    values = [
        chunk.get("context_header"),
        chunk.get("source_file"),
        chunk.get("category"),
        " ".join(str(item) for item in as_list(chunk.get("tags"))),
        " ".join(str(item) for item in as_list(chunk.get("entities"))),
        chunk_text(chunk),
    ]
    return "\n".join(str(value) for value in values if value)


def as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    return [value]


def tokenize(text: str) -> list[str]:
    return [token.lower() for token in re.findall(r"[A-Za-z0-9_\u4e00-\u9fff]{2,}", text)]


def lexical_score(query_terms: set[str], text: str) -> float:
    if not query_terms:
        return 0.0
    haystack = text.lower()
    hits = sum(1 for term in query_terms if term.lower() in haystack)
    return hits / len(query_terms)


def load_vector_index(workspace: Path) -> tuple[list[dict[str, Any]], dict[Any, Any], dict[str, Any]]:
    chunks = read_jsonl(workspace_join(workspace, "chunks/chunks.jsonl"))
    embeddings = read_jsonl(workspace_join(workspace, "indexes/vector/embeddings.jsonl"))
    manifest = read_json(workspace_join(workspace, "indexes/vector_manifest.json"), default={}) or {}
    embedding_by_chunk = {item.get("chunk_id"): item.get("vector") for item in embeddings}
    return chunks, embedding_by_chunk, manifest


def build_query_vectors(
    workspace: Path,
    manifest: dict[str, Any],
    queries: list[str],
    *,
    task_type: str,
    cache_path: Path | None = None,
) -> tuple[dict[str, list[float]], dict[str, Any]]:
    dimension = int(manifest.get("dimension") or 32)
    if manifest.get("embedding_mode") == "real" and manifest.get("fallback_used") is False:
        gateway = EmbeddingGateway(
            workspace,
            mode="real",
            provider=manifest.get("provider"),
            model=manifest.get("model"),
            dimensions=dimension,
            require_real=True,
        )
        cache = _load_query_embedding_cache(cache_path)
        cache_key_base = {
            "provider": gateway.provider,
            "model": gateway.model,
            "dimension": dimension,
        }
        query_vectors: dict[str, list[float]] = {}
        missing: list[str] = []
        for query in queries:
            key = _query_cache_key(query, cache_key_base)
            cached = cache.get(key)
            if cached is not None:
                query_vectors[query] = cached
            else:
                missing.append(query)
        if missing:
            vectors = gateway.embed(missing, task_type=task_type)
            new_records = []
            for query, vector in zip(missing, vectors):
                query_vectors[query] = vector
                new_records.append(
                    {
                        **cache_key_base,
                        "query_hash": hashlib.sha256(query.encode("utf-8")).hexdigest(),
                        "cache_key": _query_cache_key(query, cache_key_base),
                        "created_at": utc_now(),
                        "vector": vector,
                    }
                )
            _append_query_embedding_cache(cache_path, new_records)
        return query_vectors, {
            "query_embedding_mode": gateway.mode,
            "query_embedding_provider": gateway.provider,
            "query_embedding_model": gateway.model,
            "query_embedding_fallback_used": gateway.fallback_used,
            "query_embedding_cache_hits": len(queries) - len(missing),
            "query_embedding_cache_misses": len(missing),
        }
    return {query: fake_embedding(query, dimensions=dimension) for query in queries}, {
        "query_embedding_mode": "mock",
        "query_embedding_provider": "fake",
        "query_embedding_model": "fake-embedding",
        "query_embedding_fallback_used": False,
        "query_embedding_cache_hits": 0,
        "query_embedding_cache_misses": 0,
    }


def search_vector(
    query: Any,
    chunks: list[dict[str, Any]],
    embedding_by_chunk: dict[Any, Any],
    *,
    query_vector: list[float] | None,
    top_k: int,
) -> list[dict[str, Any]]:
    query_text = str(query or "")
    query_terms = set(tokenize(query_text))
    scored = []
    for chunk in chunks:
        text = chunk_text(chunk)
        lexical = lexical_score(query_terms, text)
        vector = embedding_by_chunk.get(chunk.get("chunk_id"))
        vector_score = cosine_similarity(query_vector or [], vector) if isinstance(vector, list) else 0.0
        score = lexical + max(0.0, vector_score)
        scored.append((score, chunk, lexical, vector_score))
    top = sorted(scored, key=lambda item: item[0], reverse=True)[:top_k]
    return [
        result_from_chunk(
            chunk,
            rank=rank,
            score=round(float(score), 6),
            extra={
                "lexical_score": round(float(lexical), 6),
                "vector_score": round(float(vector_score), 6),
                "source": "vector",
            },
        )
        for rank, (score, chunk, lexical, vector_score) in enumerate(top, start=1)
    ]


def search_fts_index(workspace: Path, query: str, *, top_k: int) -> list[dict[str, Any]]:
    db_path = workspace_join(workspace, "indexes/fts/fts.sqlite")
    if not db_path.exists():
        raise FileNotFoundError(f"FTS index missing: {db_path}")
    match_query = build_fts_match_query(query)
    if not match_query:
        return []
    with sqlite3.connect(db_path) as conn:
        conn.row_factory = sqlite3.Row
        try:
            rows = conn.execute(
                """
                SELECT
                  rowid,
                  chunk_id,
                  content,
                  context_header,
                  source_file,
                  file_id,
                  source_ref,
                  page_no,
                  bm25(chunks_fts) AS bm25_score
                FROM chunks_fts
                WHERE chunks_fts MATCH ?
                ORDER BY bm25_score ASC, rowid ASC
                LIMIT ?
                """,
                (match_query, top_k),
            ).fetchall()
        except sqlite3.OperationalError:
            rows = []
    results = []
    for rank, row in enumerate(rows, start=1):
        bm25_score = float(row["bm25_score"] or 0.0)
        score = -bm25_score if bm25_score < 0 else 1.0 / (1.0 + bm25_score)
        results.append(
            {
                "rank": rank,
                "chunk_id": row["chunk_id"],
                "file_id": row["file_id"],
                "source_ref": row["source_ref"],
                "source_file": row["source_file"],
                "page_no": row["page_no"],
                "score": round(float(score), 6),
                "fts_score": round(float(score), 6),
                "bm25_score": round(bm25_score, 6),
                "context_header": row["context_header"],
                "content_snippet": simple_summary(str(row["content"] or ""), max_chars=180),
                "source": "fts",
                "_source_file": str(row["source_file"] or ""),
                "_text": str(row["content"] or ""),
            }
        )
    return results


def reciprocal_rank_fusion(
    vector_results: list[dict[str, Any]],
    fts_results: list[dict[str, Any]],
    *,
    top_k: int,
    rrf_k: int = DEFAULT_RRF_K,
) -> list[dict[str, Any]]:
    by_chunk: dict[str, dict[str, Any]] = {}
    for source_name, results in (("vector", vector_results), ("fts", fts_results)):
        for result in results:
            chunk_id = str(result.get("chunk_id") or "")
            if not chunk_id:
                continue
            rank = int(result.get("rank") or 0)
            if rank <= 0:
                continue
            record = by_chunk.setdefault(
                chunk_id,
                {
                    **result,
                    "fused_score": 0.0,
                    "vector_rank": None,
                    "fts_rank": None,
                    "source": source_name,
                },
            )
            record["fused_score"] += 1.0 / (rrf_k + rank)
            record[f"{source_name}_rank"] = rank
            if source_name not in str(record.get("source", "")):
                record["source"] = "vector+fts"
            if source_name == "vector":
                record["vector_score"] = result.get("score")
            if source_name == "fts":
                record["fts_score"] = result.get("score")
    ranked = sorted(
        by_chunk.values(),
        key=lambda item: (
            float(item.get("fused_score") or 0.0),
            -(item.get("vector_rank") or 10**9),
            -(item.get("fts_rank") or 10**9),
        ),
        reverse=True,
    )[:top_k]
    for rank, item in enumerate(ranked, start=1):
        item["rank"] = rank
        item["fused_score"] = round(float(item.get("fused_score") or 0.0), 8)
        item["score"] = item["fused_score"]
    return ranked


def search_hybrid_index(
    workspace: Path,
    query: str,
    *,
    top_k: int,
    vector_top_k: int,
    fts_top_k: int,
    rrf_k: int = DEFAULT_RRF_K,
    query_vector: list[float] | None = None,
) -> list[dict[str, Any]]:
    chunks, embedding_by_chunk, _manifest = load_vector_index(workspace)
    vector_results = search_vector(query, chunks, embedding_by_chunk, query_vector=query_vector, top_k=vector_top_k)
    fts_results = search_fts_index(workspace, query, top_k=fts_top_k)
    return reciprocal_rank_fusion(vector_results, fts_results, top_k=top_k, rrf_k=rrf_k)


def result_from_chunk(chunk: dict[str, Any], *, rank: int, score: float, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    text = chunk_text(chunk)
    record = {
        "rank": rank,
        "chunk_id": chunk.get("chunk_id"),
        "file_id": chunk.get("file_id"),
        "source_ref": chunk.get("source_ref"),
        "source_file": chunk.get("source_file"),
        "page_no": chunk.get("page_no"),
        "score": score,
        "context_header": chunk.get("context_header"),
        "content_snippet": simple_summary(text, max_chars=180),
        "_source_file": str(chunk.get("source_file", "")),
        "_text": text,
    }
    if extra:
        record.update(extra)
    return record


def build_fts_search_text(chunk: dict[str, Any]) -> str:
    text = metadata_text(chunk)
    terms = tokenize(text)
    cjk_terms = cjk_ngrams(text)
    return " ".join([*terms, *cjk_terms])


def build_fts_match_query(query: str) -> str:
    """Build FTS5 MATCH query from user input. Handles CJK, special chars, and mixed queries."""
    if not query or not query.strip():
        return ""
    
    query = query.strip()
    
    # P0: Number+unit pre-processing
    # Chinese measurement: "57条线" → "57条" (keep num+unit, drop trailing noise)
    query = re.sub(r'(\d+)(条|台套|台|套|次|件|种|个|项|批|辆|家)\S*', r'\1 \2 ', query)
    # Chinese magnitude: "200万次" → "200万 次"
    query = re.sub(r'(\d+)([万千百亿])([条台套次件种个项批辆家])?', r'\1\2 \3 ', query)
    # English unit: "720MPa" → "720 MPa"  
    query = re.sub(r'(\d+)([A-Za-z]+(?:/[A-Za-z]+)*)', r'\1 \2', query)
    # Normalize: "≥720" → "720", "50%" → "50"
    query = re.sub(r'[≥≤<>%]', ' ', query)
    # Year ranges: "2025-2029" → "2025 2029"
    query = re.sub(r'(\d{4})-(\d{4})', r'\1 \2', query)
    
    FTS5_SPECIAL = re.compile(r'[/.()[\]{}"~*?:^#@&!]')
    HAS_CJK = bool(re.search(r"[\u4e00-\u9fff]", query))
    
    # Split into space-separated segments
    segments = query.split()
    if not segments:
        segments = [query]
    
    # For single-segment queries: simple quoting
    if len(segments) == 1:
        return quote_fts_term(segments[0])
    
    # Multi-segment: quote each and AND together
    # For CJK queries, each segment is a word; for ASCII with special chars, each is a code
    quoted = []
    for seg in segments:
        # If segment has FTS5 special chars, quote it
        if FTS5_SPECIAL.search(seg):
            quoted.append(quote_fts_term(seg))
        elif HAS_CJK and re.search(r"[\u4e00-\u9fff]", seg):
            # CJK segment without special chars
            quoted.append(quote_fts_term(seg))
        else:
            # Pure ASCII/numbers without special chars
            quoted.append(quote_fts_term(seg))
    
    if not quoted:
        return ""
    
    # Filter out ultra-common single-char terms (FTS5 noise)
    # But keep them when preceded by a number (e.g., "200家" → keep "家")
    COMMON_SINGLE = {'次', '年', '月', '日', '元', '万', '亿', '个', '条', '台', '套', '件', '种', '项', '批', '辆'}
    filtered = []
    for q in quoted:
        # If it's a quoted single CJK char that's ultra-common, skip unless alone
        inner = q.strip('"')
        if len(inner) == 1 and inner in COMMON_SINGLE and len(quoted) > 1:
            # Keep unit words when preceded by a number in adjacent segment
            idx = filtered.__len__() if 'filtered' in dir() else 0
            if idx > 0 and __import__('re').search(r'\d', filtered[-1].strip('"')):
                pass  # keep this unit word
            else:
                continue
        filtered.append(q)
    
    if not filtered:
        return quoted[0]  # Keep at least one term
    
    # Use AND for multi-segment (all terms must appear)
    return " AND ".join(filtered)


def cjk_ngrams(text: str) -> list[str]:
    grams: list[str] = []
    for seq in re.findall(r"[\u4e00-\u9fff]{2,}", text):
        for size in (2, 3):
            if len(seq) < size:
                continue
            grams.extend(seq[index : index + size] for index in range(0, len(seq) - size + 1))
    return grams


def quote_fts_term(term: str) -> str:
    return '"' + term.replace('"', '""') + '"'


def strip_internal_fields(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned = []
    for item in results:
        record = dict(item)
        record.pop("_source_file", None)
        record.pop("_text", None)
        cleaned.append(record)
    return cleaned


def _load_query_embedding_cache(cache_path: Path | None) -> dict[str, list[float]]:
    if cache_path is None or not cache_path.exists():
        return {}
    cache = {}
    for item in read_jsonl(cache_path):
        key = str(item.get("cache_key") or "")
        vector = item.get("vector")
        if key and isinstance(vector, list):
            cache[key] = vector
    return cache


def _append_query_embedding_cache(cache_path: Path | None, records: list[dict[str, Any]]) -> None:
    if cache_path is None or not records:
        return
    existing = read_jsonl(cache_path)
    write_jsonl(cache_path, [*existing, *records])


def _query_cache_key(query: str, meta: dict[str, Any]) -> str:
    payload = {
        "query": query,
        "provider": meta.get("provider"),
        "model": meta.get("model"),
        "dimension": meta.get("dimension"),
    }
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
