"""The plan, recomputed from the T-cell phasing (brief 6.1).

Pure functions: plain values in, plain values out, no I/O.
Hourly allocations: T cells are hours, cost = hours x rate.
Lumpsum allocations: T cells are currency, hours = 0 (no capacity demand).
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Allocation:
    alloc_id: str
    resource: str
    task_id: str
    cost_mode: str                       # "Hourly" | "Lumpsum"
    rate: float | None                   # None for lumpsum
    t_values: dict[int, float]           # period -> hours (Hourly) or currency (Lumpsum)

    @property
    def is_lumpsum(self) -> bool:
        return self.cost_mode == "Lumpsum"

    @property
    def hours_by_period(self) -> dict[int, float]:
        return {} if self.is_lumpsum else dict(self.t_values)

    @property
    def cost_by_period(self) -> dict[int, float]:
        if self.is_lumpsum:
            return dict(self.t_values)
        rate = self.rate or 0.0
        return {p: v * rate for p, v in self.t_values.items()}

    @property
    def planned_hours(self) -> float:
        return sum(self.hours_by_period.values())

    @property
    def planned_cost(self) -> float:
        return sum(self.cost_by_period.values())

    @property
    def periods_used(self) -> int:
        return sum(1 for v in self.t_values.values() if v > 0)


@dataclass
class TaskPlan:
    task_id: str
    planned_hours: float = 0.0
    planned_cost: float = 0.0
    allocations: list[str] = field(default_factory=list)


def plan_by_task(allocations: list[Allocation]) -> dict[str, TaskPlan]:
    out: dict[str, TaskPlan] = {}
    for a in allocations:
        tp = out.setdefault(a.task_id, TaskPlan(a.task_id))
        tp.planned_hours += a.planned_hours
        tp.planned_cost += a.planned_cost
        tp.allocations.append(a.alloc_id)
    return out


def total_planned_cost(allocations: list[Allocation]) -> float:
    return sum(a.planned_cost for a in allocations)


def total_planned_hours(allocations: list[Allocation]) -> float:
    return sum(a.planned_hours for a in allocations)
