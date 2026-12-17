"""Exercise 7: forecasting (decision 4.2).

Pure. Three cost methods side by side, never averaged:

  remaining_plan   EAC = AC + (BAC - EV)                  the rest goes to plan
  cpi_based        EAC = AC + (BAC - EV) / CPI            past cost efficiency continues
  curve            EAC = AC + trailing rate x periods left the current spend pace continues

BAC is the planned cost (Resource map). Every ETC is floored at open commitments: a PO already
raised will be paid whatever the method says (plan, "The example shows the failure").

Headline: remaining_plan until CPI is mature (at least MATURE_PERIODS periods of actuals and
value progress of at least MATURE_VALUE), then cpi_based.

Completion date: Earned Schedule (Lipke 2003), which uses the time-phased planned value in the
T columns. Unlike the currency SPI it does not drift to 1 at the end of a late project.
  ES      = C + (EV - PV_C) / (PV_{C+1} - PV_C), C = whole periods with cumulative PV <= EV
  SPI(t)  = ES / AT                     AT = periods elapsed at as_of (fractional)
  IEAC(t) = PD / SPI(t)                 PD = planned duration: periods until PV reaches BAC
"""

from __future__ import annotations

from dataclasses import dataclass, field

MATURE_PERIODS = 3
MATURE_VALUE = 0.5
CURVE_MIN_PERIODS = 6


@dataclass(frozen=True)
class ForecastInputs:
    bac: float                         # planned cost
    total_budget: float
    ac: float                          # actual cost to date
    ev: float                          # earned value
    open_commitments: float
    cpi: float | None
    value_progress: float | None
    trailing_rate: float | None        # actual cost per period, trailing N
    periods_with_actuals: int          # complete periods since the first actual
    periods_remaining: int | None      # project periods left after as_of
    planned_hours: float
    earned_hours: float                # sum(pct x planned_hours) over assessed tasks
    actual_hours: float
    trailing_hours_rate: float | None
    people_share: float | None         # planned people hours / planned hours
    period_hours: float | None


@dataclass
class Method:
    name: str
    eac: float | None = None
    etc: float | None = None
    etc_floored: bool = False
    vac: float | None = None           # BAC - EAC
    vac_envelope: float | None = None  # total budget - EAC
    hours_to_complete: float | None = None
    implied_fte_to_complete: float | None = None
    refused_reason: str | None = None
    assumptions: list[str] = field(default_factory=list)
    subjective_inputs: list[str] = field(default_factory=list)


def _finish(m: Method, raw_etc: float, inp: ForecastInputs, hours: float | None) -> Method:
    m.etc = max(raw_etc, inp.open_commitments)
    m.etc_floored = m.etc > raw_etc
    m.eac = inp.ac + m.etc
    m.vac = inp.bac - m.eac
    m.vac_envelope = inp.total_budget - m.eac
    m.hours_to_complete = None if hours is None else max(hours, 0.0)
    if (m.hours_to_complete is not None and inp.people_share is not None and inp.period_hours
            and inp.periods_remaining):
        m.implied_fte_to_complete = (m.hours_to_complete * inp.people_share
                                     / (inp.periods_remaining * inp.period_hours))
    return m


def remaining_plan(inp: ForecastInputs) -> Method:
    m = Method("remaining_plan", assumptions=[
        "Work still to do costs what the plan says; past variance does not repeat",
        "Open commitments are paid in full"], subjective_inputs=["% Complete"])
    return _finish(m, inp.bac - inp.ev, inp, inp.planned_hours - inp.earned_hours)


def cpi_based(inp: ForecastInputs) -> Method:
    m = Method("cpi_based", assumptions=[
        "Cost efficiency to date (CPI) continues for the remaining work",
        "Hours efficiency to date (earned hours / actual hours) continues",
        "Open commitments are paid in full"], subjective_inputs=["% Complete"])
    if inp.cpi is None:
        m.refused_reason = "NO_ACTUAL_COST"
        return m
    if inp.cpi <= 0:                   # cost spent, nothing earned: no efficiency to extrapolate
        m.refused_reason = "NO_EARNED_VALUE"
        return m
    hpi = inp.earned_hours / inp.actual_hours if inp.actual_hours else None
    hours = None if not hpi else (inp.planned_hours - inp.earned_hours) / hpi
    return _finish(m, (inp.bac - inp.ev) / inp.cpi, inp, hours)


def curve(inp: ForecastInputs) -> Method:
    m = Method("curve", assumptions=[
        "Spending continues at the trailing actual rate until the project end date",
        "Ignores how much work is left; a check on the pace, not on the scope",
        "Open commitments are paid in full"])
    if inp.periods_with_actuals < CURVE_MIN_PERIODS or inp.trailing_rate is None:
        m.refused_reason = "INSUFFICIENT_HISTORY"
        return m
    if inp.periods_remaining is None:
        m.refused_reason = "NO_AS_OF"
        return m
    hours = None if inp.trailing_hours_rate is None else inp.trailing_hours_rate * inp.periods_remaining
    return _finish(m, inp.trailing_rate * inp.periods_remaining, inp, hours)


def is_mature(inp: ForecastInputs) -> bool:
    return (inp.periods_with_actuals >= MATURE_PERIODS and inp.value_progress is not None
            and inp.value_progress >= MATURE_VALUE)


def forecast_methods(inp: ForecastInputs) -> tuple[list[Method], str, str]:
    methods = [remaining_plan(inp), cpi_based(inp), curve(inp)]
    mature = is_mature(inp)
    headline = "cpi_based" if mature and methods[1].refused_reason is None else "remaining_plan"
    confidence = "medium" if mature else "low"
    return methods, headline, confidence


@dataclass(frozen=True)
class EarnedSchedule:
    es: float | None
    at: float | None
    spi_t: float | None
    planned_duration: int | None
    ieac_t: float | None               # forecast duration, in periods from T1
    reason: str | None


def earned_schedule(pv_by_period: dict[int, float], ev: float, at: float | None) -> EarnedSchedule:
    periods = sorted(p for p in pv_by_period if p >= 1)
    if not periods or sum(pv_by_period.values()) <= 0:
        return EarnedSchedule(None, at, None, None, None, "NO_PLANNED_VALUE")
    last = max(p for p in periods if pv_by_period[p] > 0)
    cum = [0.0]
    for n in range(1, last + 1):
        cum.append(cum[-1] + pv_by_period.get(n, 0.0))
    if ev <= 0:
        return EarnedSchedule(0.0, at, None, last, None, "NO_EARNED_VALUE")
    if ev >= cum[-1] - 1e-9:
        es = float(last)
    else:
        c = max(i for i in range(len(cum)) if cum[i] <= ev + 1e-9)
        step = cum[c + 1] - cum[c]
        es = c + ((ev - cum[c]) / step if step else 0.0)
    if not at:
        return EarnedSchedule(es, at, None, last, None, "INSUFFICIENT_HISTORY")
    spi = es / at
    return EarnedSchedule(es, at, spi, last, last / spi if spi else None,
                          None if spi else "NO_EARNED_VALUE")
