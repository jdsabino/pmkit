"""Exercise 3: the capacity needed to spend the budget at the planned blended rate.

Pure. Working backwards from the envelope:

  blended_rate     = planned hourly cost / planned hours            (hourly resources only)
  hours_envelope   = total_budget - planned lumpsum cost            (fixed-price items are not hours)
  required_hours   = hours_envelope / blended_rate
  required_fte     = required people hours / (periods x period_hours)

Required hours are split between people and equipment in the plan's own hour mix, so the
split costs exactly the envelope at each group's own rate. The to-go figures do the same with
what is left: (total_budget - consumed - lumpsum still to come) over the remaining periods.
"""

from __future__ import annotations

from dataclasses import dataclass

from pmkit.calc.plan import Allocation

PEOPLE = "People"


@dataclass(frozen=True)
class RequiredSlice:
    envelope: float | None             # currency to be spent on hours
    hours: float | None
    people_hours: float | None
    other_hours: float | None
    people_fte: float | None           # average over the slice's periods
    periods: int | None
    reason: str | None = None


@dataclass(frozen=True)
class RequiredCapacity:
    blended_rate: float | None
    blended_rate_people: float | None
    blended_rate_other: float | None
    planned_hours: float
    planned_people_hours: float
    planned_hourly_cost: float
    planned_lumpsum: float
    lumpsum_to_come: float
    team_max_fte: float | None         # sum of Max FTE of People allocated on the project
    planned_people_fte: float | None   # the plan's own average, for comparison
    whole: RequiredSlice
    to_go: RequiredSlice


def _div(a: float | None, b: float | None) -> float | None:
    return None if a is None or not b else a / b


def _slice(envelope: float, rate: float | None, people_share: float | None, periods: int | None,
           period_hours: float, no_periods_reason: str) -> RequiredSlice:
    if rate is None:
        return RequiredSlice(envelope, None, None, None, None, periods, "NO_PLANNED_HOURS")
    hours = envelope / rate
    people = hours * (people_share or 0.0)
    fte = _div(people, (periods or 0) * period_hours)
    return RequiredSlice(envelope, hours, people, hours - people, fte, periods,
                         None if fte is not None or not people else no_periods_reason)


def required_capacity(total_budget: float, consumed: float, allocations: list[Allocation],
                      resource_types: dict[str, str | None],
                      max_fte: dict[str, float | None],
                      consumed_by_resource: dict[str, float],
                      periods_total: int | None, periods_elapsed: int | None,
                      period_hours: float) -> RequiredCapacity:
    hours = people_hours = hourly_cost = people_cost = lumpsum = 0.0
    lumpsum_by_res: dict[str, float] = {}
    people_on_project: set[str] = set()
    for a in allocations:
        if a.is_lumpsum:
            lumpsum += a.planned_cost
            lumpsum_by_res[a.resource] = lumpsum_by_res.get(a.resource, 0.0) + a.planned_cost
            continue
        hours += a.planned_hours
        hourly_cost += a.planned_cost
        if resource_types.get(a.resource) == PEOPLE:
            people_hours += a.planned_hours
            people_cost += a.planned_cost
            people_on_project.add(a.resource)

    rate = _div(hourly_cost, hours)
    rate_people = _div(people_cost, people_hours)
    rate_other = _div(hourly_cost - people_cost, hours - people_hours)
    share = _div(people_hours, hours)
    to_come = sum(max(v - consumed_by_resource.get(r, 0.0), 0.0) for r, v in lumpsum_by_res.items())

    caps = [max_fte.get(r) for r in people_on_project]
    team = None if not caps or any(c is None for c in caps) else sum(caps)

    whole = _slice(total_budget - lumpsum, rate, share, periods_total, period_hours, "NO_PERIODS")
    if periods_total is None or periods_elapsed is None:
        to_go = RequiredSlice(None, None, None, None, None, None, "NO_AS_OF")
    elif periods_total - periods_elapsed <= 0:
        to_go = RequiredSlice(None, None, None, None, None, 0, "NO_REMAINING_PERIODS")
    else:
        to_go = _slice(total_budget - consumed - to_come, rate, share,
                       periods_total - periods_elapsed, period_hours, "NO_REMAINING_PERIODS")
    return RequiredCapacity(
        rate, rate_people, rate_other, hours, people_hours, hourly_cost, lumpsum, to_come, team,
        _div(people_hours, (periods_total or 0) * period_hours), whole, to_go)
