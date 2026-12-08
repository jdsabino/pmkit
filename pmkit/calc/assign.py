"""Assign actual-cost lines that carry no Task ID to tasks (plan: "The actuals export").

Pure: plain values in, plain values out.

Routes, in order:
  given        the line already names a task (manual Costs rows)
  period_plan  the resource has planned work in that period: split pro rata to it
  single_task  no plan in that period, but the resource is planned on exactly one task
  unallocated  none of the above: counts in project totals, in no task
  project_level  not task work by its cost class (Materials, Trips and Accommodation,
               Adjustments, Other): a project-level cost by design, not a gap
"""

from __future__ import annotations

from dataclasses import dataclass

from pmkit.calc.plan import Allocation

ROUTES = ("given", "period_plan", "single_task", "unallocated", "project_level")


@dataclass(frozen=True)
class Share:
    task_id: str | None
    fraction: float
    route: str


def assign(resource: str | None, period: int | None, task_id: str | None,
           allocations: list[Allocation], task_work: bool = True) -> list[Share]:
    """task_work=False for cost classes that do not belong to a task (only Hours do)."""
    if task_id:
        return [Share(task_id, 1.0, "given")]
    if not task_work:
        return [Share(None, 1.0, "project_level")]
    if not resource:
        return [Share(None, 1.0, "unallocated")]
    mine = [a for a in allocations if a.resource == resource]
    if period is not None:
        weights: dict[str, float] = {}
        for a in mine:
            # Hours for hourly work; currency for lumpsum, which has no hours.
            w = a.t_values.get(period, 0.0)
            if w > 0:
                weights[a.task_id] = weights.get(a.task_id, 0.0) + w
        total = sum(weights.values())
        if total > 0:
            return [Share(t, w / total, "period_plan") for t, w in sorted(weights.items())]
    tasks = sorted({a.task_id for a in mine})
    if len(tasks) == 1:
        return [Share(tasks[0], 1.0, "single_task")]
    return [Share(None, 1.0, "unallocated")]
