"""Text splitting, masking, and lightweight analysis helpers."""

from __future__ import annotations

import re
from collections import Counter
from typing import Iterable


def mask_match(value: str) -> str:
    value = value.strip()
    if not value:
        return value
    if "@" in value:
        local, _, domain = value.partition("@")
        return f"{_mask_keep_edges(local, 1, 0)}@{_mask_keep_edges(domain, 1, 2)}"
    return _mask_keep_edges(value, 2, 2)


def split_text(text: str, *, chunk_size: int = 500, overlap: int = 50) -> list[dict[str, int | str]]:
    normalized = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not normalized:
        return []
    chunks: list[dict[str, int | str]] = []
    start = 0
    text_length = len(normalized)
    while start < text_length:
        hard_end = min(start + chunk_size, text_length)
        end = _best_split(normalized, start, hard_end)
        if end <= start:
            end = hard_end
        chunk_text = normalized[start:end].strip()
        if chunk_text:
            chunks.append({"text": chunk_text, "char_start": start, "char_end": end})
        if end >= text_length:
            break
        start = max(0, end - overlap)
        while start < text_length and normalized[start].isspace():
            start += 1
    return chunks


def top_terms(texts: Iterable[str], *, limit: int = 20) -> list[str]:
    counter: Counter[str] = Counter()
    for text in texts:
        for token in re.findall(r"[A-Za-z0-9_\u4e00-\u9fff]{2,}", text):
            if token.lower() in {"the", "and", "for", "with", "this", "that"}:
                continue
            counter[token] += 1
    return [term for term, _ in counter.most_common(limit)]


def simple_summary(text: str, *, max_chars: int = 160) -> str:
    compact = re.sub(r"\s+", " ", text).strip()
    if len(compact) <= max_chars:
        return compact
    return compact[: max_chars - 1].rstrip() + "..."


def redact_sensitive_text(text: str, *, max_chars: int | None = None) -> str:
    redacted = str(text)
    patterns = [
        r"(?<!\d)\d{6}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)",
        r"(?<!\d)1[3-9]\d{9}(?!\d)",
        r"[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}",
        r"(?:¥|￥|RMB|CNY)?\s?\d+(?:\.\d+)?\s?(?:万元|元|万|million|M)",
    ]
    for pattern in patterns:
        redacted = re.sub(pattern, "[REDACTED]", redacted, flags=re.IGNORECASE)
    redacted = re.sub(r"\s+", " ", redacted).strip()
    if max_chars is not None:
        redacted = simple_summary(redacted, max_chars=max_chars)
    return redacted


def _mask_keep_edges(value: str, prefix: int, suffix: int) -> str:
    if len(value) <= prefix + suffix:
        return "*" * len(value)
    return f"{value[:prefix]}{'*' * (len(value) - prefix - suffix)}{value[-suffix:] if suffix else ''}"


def _best_split(text: str, start: int, hard_end: int) -> int:
    if hard_end >= len(text):
        return len(text)
    window = text[start:hard_end]
    for pattern in ["\n\n", "\n", "。", "！", "？", ".", "!", "?", "；", ";", "，", ","]:
        pos = window.rfind(pattern)
        if pos >= int(len(window) * 0.55):
            return start + pos + len(pattern)
    return hard_end
