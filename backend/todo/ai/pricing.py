"""Model prices, for the spend cap.

Source: Anthropic's published prices (cached with the claude-api skill on 2026-11-03).
Prices change. Treat this table as a ceiling estimate and re-check it when models change;
a model that is not listed here is refused rather than assumed free, so a stale table fails
safe instead of silently letting spend go uncounted.

Cache reads and writes are not used by this app, so they are priced at the full input rate.
That can only overstate cost, which is the safe direction for a cap.
"""

from __future__ import annotations

from .provider import Usage

# USD per million tokens: (input, output)
PRICES: dict[str, tuple[float, float]] = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}

# Haiku 5.5 charges more for prompts over 100K tokens. This app never sends prompts that long
# (see MAX_PROMPT_CHARS in gate.py), so the standard rate applies.


class UnknownModelError(ValueError):
    pass


def price_of(model: str) -> tuple[float, float]:
    try:
        return PRICES[model]
    except KeyError:
        raise UnknownModelError(f"No price is known for model {model!r}.") from None


def cost_usd(model: str, usage: Usage) -> float:
    inp, out = price_of(model)
    billed_in = usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens
    return (billed_in * inp + usage.output_tokens * out) / 1_000_000


def worst_case_usd(model: str, input_tokens_estimate: int, max_output_tokens: int) -> float:
    """What a call could cost at most. Reserved before the call so overlapping calls cannot
    together exceed the cap."""
    inp, out = price_of(model)
    return (input_tokens_estimate * inp + max_output_tokens * out) / 1_000_000
