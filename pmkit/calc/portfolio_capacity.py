"""Exercise 4 across the portfolio: one resource's load summed over every project.

Pure. Projects may use different period types and T1 starts, so every planned period is
spread over calendar months in proportion to the days it shares with each month, and load
is compared per month against the resource's global availability (decision 4.3).

  month_hours  = hours in a full-time month (flat; same convention as the projects)
  fte          = hours in the month / month_hours                       (People)
  available    = global Available FTE on the 15th of the month x month_hours
  utilisation  = hours / available; above 1 is over-allocated
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta

EPS = 1e-9
PEOPLE = "People"


@dataclass(frozen=True)
class PeriodLoadIn:
    project: str
    resource: str
    type: str | None
    start: date                  # inclusive
    end: date                    # inclusive
    hours: float


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def _month_end(d: date) -> date:
    nxt = date(d.year + (d.month == 12), d.month % 12 + 1, 1)
    return nxt - timedelta(days=1)


def spread_to_months(start: date, end: date, hours: float) -> dict[str, float]:
    days = (end - start).days + 1
    if days <= 0 or hours == 0:
        return {}
    out: dict[str, float] = {}
    cur = start
    while cur <= end:
        stop = min(_month_end(cur), end)
        out[month_key(cur)] = out.get(month_key(cur), 0.0) + hours * ((stop - cur).days + 1) / days
        cur = stop + timedelta(days=1)
    return out


@dataclass
class MonthLoad:
    month: str
    hours: float
    by_project: dict[str, float]
    fte: float | None
    available_fte: float | None
    available_hours: float | None
    utilisation: float | None

    @property
    def over(self) -> bool:
        if self.available_hours == 0:
            return self.hours > EPS
        return self.utilisation is not None and self.utilisation > 1 + EPS


@dataclass
class PortfolioResource:
    name: str
    type: str | None
    types_seen: list[str]
    projects: list[str]
    in_global_file: bool
    by_month: list[MonthLoad] = field(default_factory=list)

    @property
    def unit(self) -> str:
        return "fte" if self.type == PEOPLE else "hours"

    @property
    def overallocated(self) -> list[MonthLoad]:
        return [m for m in self.by_month if m.over]

    @property
    def peak(self) -> MonthLoad | None:
        return max(self.by_month, key=lambda m: m.hours, default=None)


def portfolio_capacity(loads: list[PeriodLoadIn], month_hours: float,
                       availability, global_types: dict[str, str | None]
                       ) -> list[PortfolioResource]:
    """``availability(resource, day) -> fte | None`` reads the shared resources file."""
    hours: dict[str, dict[str, dict[str, float]]] = defaultdict(lambda: defaultdict(dict))
    types: dict[str, set[str]] = defaultdict(set)
    projects: dict[str, set[str]] = defaultdict(set)
    for ld in loads:
        if ld.type:
            types[ld.resource].add(ld.type)
        projects[ld.resource].add(ld.project)
        for m, h in spread_to_months(ld.start, ld.end, ld.hours).items():
            cell = hours[ld.resource][m]
            cell[ld.project] = cell.get(ld.project, 0.0) + h
    out = []
    for name in sorted(hours):
        seen = sorted(types[name])
        rtype = global_types.get(name) or (seen[0] if len(seen) == 1 else None)
        pr = PortfolioResource(name, rtype, seen, sorted(projects[name]), name in global_types)
        for m in sorted(hours[name]):
            by_p = hours[name][m]
            total = sum(by_p.values())
            y, mo = map(int, m.split("-"))
            fte_avail = availability(name, date(y, mo, 15))
            avail_h = None if fte_avail is None else fte_avail * month_hours
            pr.by_month.append(MonthLoad(
                m, total, dict(sorted(by_p.items())),
                total / month_hours if rtype == PEOPLE and month_hours else None,
                fte_avail, avail_h,
                None if not avail_h else total / avail_h))
        out.append(pr)
    return out
