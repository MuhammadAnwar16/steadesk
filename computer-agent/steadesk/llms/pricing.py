"""Per-model token prices, used to show what a task cost and to enforce budgets.

Prices are US dollars per million tokens, standard (non-batch) API rates as
published by the providers in December 2026. ``None`` for a model means
"unknown": tokens are still counted, the dollar figure is not shown.

Update this table when prices change; nothing else needs to know.
"""

from __future__ import annotations

from dataclasses import dataclass

from steadesk.llms.views import ChatLLMUsage


@dataclass(frozen=True, slots=True)
class Price:
    input: float          # uncached input
    output: float
    cache_read: float     # input served from the prompt cache
    cache_write: float    # input written to the cache (5-minute TTL)
    # Some models charge more once a single request's prompt passes a size.
    long_context_threshold: int | None = None
    long_input: float | None = None
    long_output: float | None = None
    estimated: bool = False   # some rates were derived, not published


PRICES: dict[str, Price] = {
    # Anthropic: cache writes are 1.25x input for the 5-minute TTL Steadesk uses.
    "claude-opus-5-5": Price(input=4.00, output=20.00, cache_read=0.20, cache_write=5.00),
    "claude-sonnet-5-5": Price(input=2.00, output=10.00, cache_read=0.10, cache_write=2.50),
    # Haiku 5.5 doubles in tier past 100K prompt tokens. Its cache rates are not
    # published separately here, so they use the usual 0.1x / 1.25x of input.
    "claude-haiku-5-5": Price(
        input=0.10, output=0.50, cache_read=0.01, cache_write=0.125,
        long_context_threshold=100_000, long_input=0.50, long_output=2.50, estimated=True,
    ),
    # OpenAI: cached input is billed instead of input; there is no cache-write charge.
    "gpt-5.4": Price(input=2.50, output=15.00, cache_read=0.25, cache_write=2.50),
    "gpt-5.4-mini": Price(input=0.75, output=4.50, cache_read=0.075, cache_write=0.75),
    # GPT-5.2's cached rate is not published; 0.1x input like its siblings.
    "gpt-5.2": Price(input=1.75, output=14.00, cache_read=0.175, cache_write=1.75, estimated=True),
}


def get_price(model: str | None) -> Price | None:
    if not model:
        return None
    if model in PRICES:
        return PRICES[model]
    # Dated snapshots ("gpt-5.4-2026-03-05") share their family's price.
    for known in sorted(PRICES, key=len, reverse=True):
        if model.startswith(known + "-"):
            return PRICES[known]
    return None


def split_input(usage: ChatLLMUsage) -> tuple[int, int, int]:
    """Return (uncached input, cache reads, cache writes) for one request.

    Providers disagree on whether ``prompt_tokens`` already contains cached
    tokens; ``usage.prompt_includes_cache`` says which.
    """
    read = usage.cache_read_tokens or 0
    write = usage.cache_write_tokens or 0
    prompt = usage.prompt_tokens or 0
    uncached = max(prompt - read - write, 0) if usage.prompt_includes_cache else prompt
    return uncached, read, write


def request_cost(model: str | None, usage: ChatLLMUsage | None) -> float | None:
    """Dollar cost of one request, or None when the model's price is unknown."""
    price = get_price(model)
    if price is None or usage is None:
        return None
    uncached, read, write = split_input(usage)
    rate_in, rate_out = price.input, price.output
    if price.long_context_threshold and uncached + read + write > price.long_context_threshold:
        rate_in = price.long_input or rate_in
        rate_out = price.long_output or rate_out
    scale = rate_in / price.input if price.input else 1.0   # cache rates follow the tier
    dollars = (
        uncached * rate_in
        + read * price.cache_read * scale
        + write * price.cache_write * scale
        + (usage.completion_tokens or 0) * rate_out
    )
    return dollars / 1_000_000
