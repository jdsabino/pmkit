"""Exercise 5: actual burn, linear and non-linear, against the required rates.

Pure. Burn *rates* use Actual lines only: a Committed PO consumes budget but must not inflate
the rate (brief 6.2). Committed is still shown per period and in consumed.

  linear rate       = actual to date / periods elapsed
  trailing-N rate   = actual in the last N complete periods / N
  period-over-period = change in actual from one period to the next
  series            = planned, actual, committed per T period, with cumulatives
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class BurnLine:
    date: date | None
    period: int | None           # T period; <= 0 before T1; None without a date
    status: str
    amount: float


@dataclass
class SeriesRow:
    period: int
    planned: float = 0.0
    actual: float = 0.0
    committed: float = 0.0
    cum_planned: float = 0.0
    cum_actual: float = 0.0
    cum_consumed: float = 0.0
    complete: bool = True        # the period ended on or before as_of
    in_future: bool = False      # the period starts after as_of: no actuals yet by definition


@dataclass
class ActualBurn:
    series: list[SeriesRow] = field(default_factory=list)
    actual_to_date: float = 0.0
    committed_to_date: float = 0.0
    before_start: float = 0.0            # Actual dated before the first row, in the first cumulative
    undated: float = 0.0                 # Actual lines without a date: in totals, not the series
    periods_elapsed: int | None = None
    trailing_n: int = 3
    linear_rate: float | None = None
    linear_reason: str | None = None
    trailing_rate: float | None = None
    trailing_reason: str | None = None
    lines_after_as_of: int = 0


def actual_burn(lines: list[BurnLine], planned_by_period: dict[int, float],
                elapsed_t: int, periods_elapsed: int | None, last_period: int,
                as_of: date | None, trailing_n: int = 3,
                current_period: int | None = None, first_period: int = 1) -> ActualBurn:
    """``elapsed_t``: whole T periods ended by as_of. ``periods_elapsed``: the project's own count
    (from its start date), the denominator of the linear rate as in exercise 2.
    ``last_period``: the last T period to show (plan end or the period holding as_of).
    ``current_period``: the T period holding as_of; later periods are in the future.
    ``first_period``: the first T period to show; 0 or negative reaches back before T1 (the
    project may start before the plan's T columns do)."""
    if current_period is None:
        current_period = elapsed_t + 1
    out = ActualBurn(periods_elapsed=periods_elapsed, trailing_n=trailing_n)
    rows = {n: SeriesRow(n, planned=planned_by_period.get(n, 0.0))
            for n in range(first_period, last_period + 1)}
    for l in lines:
        if as_of is not None and l.date is not None and l.date > as_of:
            out.lines_after_as_of += 1
            continue
        if l.status == "Actual":
            out.actual_to_date += l.amount
        elif l.status == "Committed":
            out.committed_to_date += l.amount
        else:
            continue
        if l.period is None:
            if l.status == "Actual":
                out.undated += l.amount
            continue
        if l.period < first_period:
            if l.status == "Actual":
                out.before_start += l.amount
            continue
        row = rows.setdefault(l.period, SeriesRow(l.period, planned=planned_by_period.get(l.period, 0.0)))
        if l.status == "Actual":
            row.actual += l.amount
        else:
            row.committed += l.amount

    cp, ca, cc = 0.0, out.before_start, 0.0
    for n in sorted(rows):
        r = rows[n]
        r.complete = n <= elapsed_t
        r.in_future = n > current_period
        cp += r.planned
        ca += r.actual
        cc += r.committed
        r.cum_planned, r.cum_actual, r.cum_consumed = cp, ca, ca + cc
        out.series.append(r)

    if out.actual_to_date == 0:
        out.linear_reason = out.trailing_reason = "NO_ACTUALS"
        return out
    if not periods_elapsed:
        out.linear_reason = "NO_PERIODS" if periods_elapsed is None else "INSUFFICIENT_HISTORY"
    else:
        out.linear_rate = out.actual_to_date / periods_elapsed
    if elapsed_t < trailing_n or trailing_n <= 0:
        out.trailing_reason = "INSUFFICIENT_HISTORY"
    else:
        window = [r.actual for r in out.series if elapsed_t - trailing_n < r.period <= elapsed_t]
        out.trailing_rate = sum(window) / trailing_n
    return out


def variance(actual_rate: float | None, required_rate: float | None,
             tolerance: float = 0.10) -> tuple[float | None, float | None, str | None]:
    """(actual - required, actual / required - 1, "over" | "under" | "on").

    "on" when the actual rate is within ``tolerance`` (a fraction of required) of required."""
    if actual_rate is None or required_rate is None:
        return None, None, None
    diff = actual_rate - required_rate
    pct = None if required_rate == 0 else actual_rate / required_rate - 1
    if pct is None:
        state = "on" if abs(diff) < 0.005 else ("over" if diff > 0 else "under")
    else:
        state = "on" if abs(pct) <= tolerance + 1e-12 else ("over" if diff > 0 else "under")
    return diff, pct, state
