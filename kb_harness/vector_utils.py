"""Deterministic mock embedding helpers."""

from __future__ import annotations

import hashlib
import math


def fake_embedding(text: str, *, dimensions: int = 32) -> list[float]:
    vector = [0.0 for _ in range(dimensions)]
    if not text:
        return vector
    tokens = _char_ngrams(text)
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1 if digest[4] % 2 == 0 else -1
        vector[index] += sign * (1 + digest[5] / 255.0)
    norm = math.sqrt(sum(value * value for value in vector)) or 1.0
    return [round(value / norm, 8) for value in vector]


def cosine_similarity(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    left_norm = math.sqrt(sum(value * value for value in left)) or 1.0
    right_norm = math.sqrt(sum(value * value for value in right)) or 1.0
    return sum(a * b for a, b in zip(left, right)) / (left_norm * right_norm)


def _char_ngrams(text: str) -> list[str]:
    compact = "".join(ch for ch in text.lower() if not ch.isspace())
    if len(compact) <= 3:
        return [compact] if compact else []
    return [compact[index : index + 3] for index in range(0, len(compact) - 2)]
