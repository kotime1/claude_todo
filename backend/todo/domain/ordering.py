"""Fractional ordering keys.

Siblings are sorted by a string key. To insert between two siblings we build a key that
sorts strictly between them, so reordering one item never rewrites the others.

Keys use digits ``0-9a-z`` (base 36) and compare as plain strings. The sort must be done
with a binary collation, which is SQLite's default for TEXT columns.

A key never ends in the lowest digit ("0"). That guarantees there is always room below
any key, so ``key_between(None, x)`` always works.
"""

from __future__ import annotations

DIGITS = "0123456789abcdefghijklmnopqrstuvwxyz"
BASE = len(DIGITS)
_INDEX = {c: i for i, c in enumerate(DIGITS)}
FIRST_KEY = "i"  # roughly the middle of the range


class OrderError(ValueError):
    pass


def _validate(key: str) -> None:
    if not key or any(c not in _INDEX for c in key):
        raise OrderError(f"Invalid order key: {key!r}")
    if key[-1] == DIGITS[0]:
        raise OrderError(f"Order key must not end in {DIGITS[0]!r}: {key!r}")


def _midpoint(low: str, high: str | None) -> str:
    """A key strictly between ``low`` and ``high`` (``high`` None means no upper bound).

    Treats keys as base-36 fractions: "i" is 0.i, "ib" is 0.ib, and so on.
    """
    result: list[str] = []
    i = 0
    while True:
        low_digit = _INDEX[low[i]] if i < len(low) else 0
        high_digit = _INDEX[high[i]] if high is not None and i < len(high) else BASE
        if low_digit == high_digit:
            # Shared prefix so far; copy it and look at the next digit.
            result.append(DIGITS[low_digit])
            i += 1
            continue
        mid = (low_digit + high_digit) // 2
        if mid > low_digit:
            result.append(DIGITS[mid])
            return "".join(result)
        # No whole digit fits between them, so keep low's digit and go one level deeper,
        # where the upper bound no longer constrains us.
        result.append(DIGITS[low_digit])
        i += 1
        high = None


def key_between(before: str | None, after: str | None) -> str:
    """Return a key sorting strictly between ``before`` and ``after`` (either may be None)."""
    if before is not None:
        _validate(before)
    if after is not None:
        _validate(after)
    if before is not None and after is not None and before >= after:
        raise OrderError("`before` must sort before `after`.")
    if before is None and after is None:
        return FIRST_KEY
    if before is None:
        return _below(after)  # type: ignore[arg-type]
    if after is None:
        return _above(before)
    return _midpoint(before, after)


def _above(before: str) -> str:
    """A key sorting after ``before``. Appending is the common case, so grow slowly:
    bump the last digit when possible instead of halving the remaining range each time."""
    last = _INDEX[before[-1]]
    if last < BASE - 1:
        return before[:-1] + DIGITS[last + 1]
    return before + FIRST_KEY


def _below(after: str) -> str:
    """A key sorting before ``after``. Possible because no key ends in '0'."""
    out: list[str] = []
    for c in after:
        d = _INDEX[c]
        if d > 1:
            out.append(DIGITS[d // 2])
            return "".join(out)
        # d is 1 (d == 0 can only be a non-final digit): copy it and go deeper.
        out.append(c)
    # `after` was all 0/1 digits ending in 1: append a middle digit under it.
    # e.g. "1" -> "0i" sorts before "1" and does not end in "0".
    out[-1] = DIGITS[0]
    out.append(FIRST_KEY)
    return "".join(out)
