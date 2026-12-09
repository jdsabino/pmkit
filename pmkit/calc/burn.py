"""Exercise 2: required linear burn rate, from the start and "to go" from today.

Pure. Money per period in project currency. The to-go rate spreads what is left of
the envelope (total budget - consumed, consumed = Actual + Committed) over the
periods not yet elapsed: commitments are money already spoken for, so they are
not available to spend again (brief section 8 sketch: 6,237.50).
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RequiredBurn:
    required_linear_per_period: float | None
    required_linear_reason: str | None
    required_to_go_per_period: float | None
    required_to_go_reason: str | None
    periods_remaining: int | None


def required_burn(total_budget: float, consumed: float, periods_total: int | None,
                  periods_elapsed: int | None) -> RequiredBurn:
    if not periods_total or periods_total <= 0:
        return RequiredBurn(None, "NO_PERIODS", None, "NO_PERIODS", None)
    linear = total_budget / periods_total
    if periods_elapsed is None:
        return RequiredBurn(linear, None, None, "NO_AS_OF", None)
    remaining = periods_total - periods_elapsed
    if remaining <= 0:
        return RequiredBurn(linear, None, None, "NO_REMAINING_PERIODS", 0)
    return RequiredBurn(linear, None, (total_budget - consumed) / remaining, None, remaining)
