"""Exercise 4: capacity of specific resources, per period, against their ceiling.

Pure. Units:
  period_hours  = weeks_per_period x hours_per_week (flat, brief 4.4)
  fte           = planned hours in a period / period_hours        (People only)
  available     = Max FTE x period_hours
  utilisation   = planned hours / available hours (fraction; > 1 is over-allocated)

Max FTE is the resource's ceiling on this project. For instruments and other hourly
non-People resources it is read as availability: 1 = available a full working week.
Lumpsum resources consume no capacity (brief 6.1) and are only listed.
Over-allocation is judged per period, never on an average (plan finding 5).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pmkit.calc.plan import Allocation

PEOPLE = "People"
EPS = 1e-9


@dataclass(frozen=True)
class CapacityResource:
    name: str
    type: str | None
    cost_mode: str | None
    max_fte: float | None


@dataclass
class PeriodLoad:
    period: int
    hours: float
    fte: float | None              # People only
    available_hours: float | None
    utilisation: float | None

    @property
    def over(self) -> bool:
        if self.available_hours == 0:
            return self.hours > 0           # a ceiling of 0 with planned work
        return self.utilisation is not None and self.utilisation > 1 + EPS


@dataclass
class ResourceCapacity:
    resource: CapacityResource
    unit: str                      # "fte" (People) | "hours" (instruments, other hourly)
    by_period: list[PeriodLoad] = field(default_factory=list)

    @property
    def planned_hours(self) -> float:
        return sum(p.hours for p in self.by_period)

    @property
    def periods_used(self) -> int:
        return sum(1 for p in self.by_period if p.hours > 0)

    @property
    def average_fte(self) -> float | None:
        """Excel's Capacity FTE: hours / (periods used x period hours). Hides peaks."""
        fte = [p.fte for p in self.by_period if p.hours > 0 and p.fte is not None]
        return sum(fte) / len(fte) if fte else None

    @property
    def peak(self) -> PeriodLoad | None:
        loaded = [p for p in self.by_period if p.hours > 0]
        return max(loaded, key=lambda p: (p.hours, -p.period)) if loaded else None

    @property
    def overallocated(self) -> list[PeriodLoad]:
        return [p for p in self.by_period if p.over]

    @property
    def availability_known(self) -> bool:
        return self.resource.max_fte is not None


@dataclass
class Capacity:
    period_hours: float
    resources: list[ResourceCapacity]
    excluded_lumpsum: list[str]
    unknown_resources: list[str]

    def people_by_period(self) -> dict[int, tuple[float, float]]:
        """period -> (people hours, people FTE)."""
        out: dict[int, tuple[float, float]] = {}
        for rc in self.resources:
            if rc.unit != "fte":
                continue
            for p in rc.by_period:
                h, f = out.get(p.period, (0.0, 0.0))
                out[p.period] = (h + p.hours, f + (p.fte or 0.0))
        return dict(sorted(out.items()))

    def instrument_hours_by_period(self) -> dict[int, float]:
        out: dict[int, float] = {}
        for rc in self.resources:
            if rc.unit == "hours":
                for p in rc.by_period:
                    out[p.period] = out.get(p.period, 0.0) + p.hours
        return dict(sorted(out.items()))


def compute_capacity(allocations: list[Allocation], resources: dict[str, CapacityResource],
                     hours_per_week: float, weeks_per_period: float) -> Capacity:
    period_hours = hours_per_week * weeks_per_period
    hours: dict[str, dict[int, float]] = {}
    lumpsum: set[str] = set()
    unknown: set[str] = set()
    for a in allocations:
        if a.resource not in resources:
            unknown.add(a.resource)
            continue
        if a.is_lumpsum:
            lumpsum.add(a.resource)
            continue
        per = hours.setdefault(a.resource, {})
        for p, h in a.hours_by_period.items():
            per[p] = per.get(p, 0.0) + h

    result = []
    for name in sorted(hours):
        r = resources[name]
        is_people = r.type == PEOPLE
        available = r.max_fte * period_hours if r.max_fte is not None else None
        loads = []
        for p, h in sorted(hours[name].items()):
            if h == 0:
                continue
            loads.append(PeriodLoad(
                p, h,
                h / period_hours if (is_people and period_hours) else None,
                available,
                h / available if available else None,      # None when unknown or zero
            ))
        result.append(ResourceCapacity(r, "fte" if is_people else "hours", loads))
    return Capacity(period_hours, result, sorted(lumpsum), sorted(unknown))
