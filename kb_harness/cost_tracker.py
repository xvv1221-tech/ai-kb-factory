"""Budget guard helpers for LLM and embedding calls."""

from __future__ import annotations

from dataclasses import dataclass


class BudgetExceededError(RuntimeError):
    """Raised when a run budget would be exceeded."""


@dataclass
class BudgetGuard:
    max_calls: int = 200
    max_tokens: int = 1_000_000
    calls_used: int = 0
    tokens_used: int = 0

    def check(self, *, estimated_tokens: int) -> None:
        if self.calls_used + 1 > self.max_calls:
            raise BudgetExceededError(f"LLM call budget exceeded: {self.calls_used + 1}>{self.max_calls}")
        if self.tokens_used + estimated_tokens > self.max_tokens:
            raise BudgetExceededError(f"LLM token budget exceeded: {self.tokens_used + estimated_tokens}>{self.max_tokens}")

    def consume(self, *, estimated_tokens: int) -> None:
        self.check(estimated_tokens=estimated_tokens)
        self.calls_used += 1
        self.tokens_used += estimated_tokens


def estimate_tokens(text: str) -> int:
    # Conservative enough for budget guard without pulling tokenizer dependencies.
    return max(1, int(len(text) / 2))


def estimate_chat_cost(tokens_in: int, tokens_out: int, *, input_per_1k: float = 0.002, output_per_1k: float = 0.006) -> float:
    return round(tokens_in / 1000 * input_per_1k + tokens_out / 1000 * output_per_1k, 6)
