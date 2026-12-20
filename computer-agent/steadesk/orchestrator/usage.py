"""Token and cost accounting for one agent task, plus the optional budget."""

from __future__ import annotations

from dataclasses import dataclass, field

from steadesk.llms.pricing import get_price, request_cost, split_input
from steadesk.llms.views import ChatLLMUsage


class BudgetExceeded(RuntimeError):
    """Raised by the agent loop when a task's spend reaches its budget."""


@dataclass
class UsageTracker:
    model: str | None
    budget_usd: float | None = None
    llm_calls: int = 0
    input_tokens: int = 0         # uncached input
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0
    cost_usd: float | None = field(default=None)

    def __post_init__(self) -> None:
        # Unknown price → dollars stay None; tokens are still counted.
        self.cost_usd = 0.0 if get_price(self.model) else None

    def add(self, usage: ChatLLMUsage | None) -> None:
        self.llm_calls += 1
        if usage is None:
            return
        uncached, read, write = split_input(usage)
        self.input_tokens += uncached
        self.cache_read_tokens += read
        self.cache_write_tokens += write
        self.output_tokens += usage.completion_tokens or 0
        cost = request_cost(self.model, usage)
        if cost is not None and self.cost_usd is not None:
            self.cost_usd += cost

    @property
    def over_budget(self) -> bool:
        return (
            self.budget_usd is not None
            and self.cost_usd is not None
            and self.cost_usd >= self.budget_usd
        )

    @property
    def total_input_tokens(self) -> int:
        return self.input_tokens + self.cache_read_tokens + self.cache_write_tokens

    @property
    def cache_hit_rate(self) -> float | None:
        total = self.total_input_tokens
        return round(self.cache_read_tokens / total, 4) if total else None

    def to_dict(self) -> dict:
        price = get_price(self.model)
        return {
            "model": self.model,
            "llm_calls": self.llm_calls,
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cache_read_tokens": self.cache_read_tokens,
            "cache_write_tokens": self.cache_write_tokens,
            "total_tokens": self.total_input_tokens + self.output_tokens,
            "cache_hit_rate": self.cache_hit_rate,
            "cost_usd": round(self.cost_usd, 6) if self.cost_usd is not None else None,
            "cost_estimated": bool(price and price.estimated),
            "budget_usd": self.budget_usd,
        }
