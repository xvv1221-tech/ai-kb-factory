"""Budget guard helpers for LLM and embedding calls."""

from __future__ import annotations

from dataclasses import dataclass


class BudgetExceededError(RuntimeError):
    """Raised when a run budget would be exceeded."""


@dataclass
class BudgetGuard:
    max_calls: int = 200
    max_tokens: int = 1_000_000
    max_cost_usd: float | None = None
    calls_used: int = 0
    tokens_used: int = 0
    cost_used: float = 0.0

    def check(self, *, estimated_tokens: int, estimated_cost: float = 0.0) -> None:
        if self.calls_used + 1 > self.max_calls:
            raise BudgetExceededError(f"LLM call budget exceeded: {self.calls_used + 1}>{self.max_calls}")
        if self.tokens_used + estimated_tokens > self.max_tokens:
            raise BudgetExceededError(f"LLM token budget exceeded: {self.tokens_used + estimated_tokens}>{self.max_tokens}")
        if self.max_cost_usd is not None and self.cost_used + estimated_cost > self.max_cost_usd:
            raise BudgetExceededError(f"LLM cost budget exceeded: {self.cost_used + estimated_cost}>{self.max_cost_usd}")

    def consume(self, *, estimated_tokens: int, estimated_cost: float = 0.0) -> None:
        self.check(estimated_tokens=estimated_tokens, estimated_cost=estimated_cost)
        self.calls_used += 1
        self.tokens_used += estimated_tokens
        self.cost_used += estimated_cost


def estimate_tokens(text: str) -> int:
    # Conservative enough for budget guard without pulling tokenizer dependencies.
    return max(1, int(len(text) / 2))


def estimate_chat_cost(tokens_in: int, tokens_out: int, *, input_per_1k: float = 0.002, output_per_1k: float = 0.006) -> float:
    return round(tokens_in / 1000 * input_per_1k + tokens_out / 1000 * output_per_1k, 6)
