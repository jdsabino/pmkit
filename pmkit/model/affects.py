"""Which blocks or measures a finding bears on (design request: findings[].affects).

Errors: every block whose blocking_findings lists the finding, taken from the gating itself.
Warnings and info: the fixed table below, which is domain knowledge. Paths name a block or a
field inside it ("progress.cpi", "progress.tasks[].cpi"), so a viewer can match on a prefix.
A code that is not listed affects nothing computed: it is context only.
"""

from __future__ import annotations

from typing import Any

AFFECTS: dict[str, tuple[str, ...]] = {
    "PLAN_BELOW_ENVELOPE": ("budget.headroom", "budget.planned_pct_of_total",
                            "progress.value_progress", "forecast.vac"),
    "PLAN_OVER_BUDGET": ("budget.headroom", "budget.planned_pct_of_total",
                         "progress.value_progress", "forecast.vac"),
    "BUDGET_ENVELOPE_MISMATCH": ("budget.total_budget", "budget.reconciliation"),
    "COMMITMENT_STALE": ("budget.committed", "budget.consumed", "progress.budget_progress",
                         "progress.budget_progress_committed", "burn.required_to_go_per_period",
                         "forecast.open_commitments"),
    "CONSUMED_OVER_BUDGET": ("budget.remaining", "burn.required_to_go_per_period"),
    "PCT_BLANK": ("progress.value_progress", "progress.schedule_progress", "progress.cpi",
                  "forecast"),
    "PCT_TRACKS_EFFORT": ("progress.value_progress", "progress.effort_progress", "progress.cpi",
                          "progress.comparisons"),
    "PCT_TRACKS_COST": ("progress.value_progress", "progress.budget_progress", "progress.cpi",
                        "progress.comparisons"),
    "ZERO_COST_TASK": ("progress.value_progress",),
    "UNALLOCATED_ACTUALS": ("progress.tasks[].actual_cost", "progress.tasks[].cpi",
                            "progress.tasks[].budget_progress", "progress.cpi_tasks_only"),
    "CHECK_FLAG": ("budget.actual", "actual_burn"),
    "IMPORT_TOTAL_MISMATCH": ("budget.actual", "actual_burn"),
    "NO_AVAILABILITY": ("capacity.by_resource[].utilisation_pct", "required_capacity.team_max_fte"),
    "ALLOCATION_OUTSIDE_TASK_WINDOW": ("capacity", "actual_burn.series[].planned"),
    # portfolio
    "GLOBAL_RESOURCES_MISSING": ("capacity",),
    "GLOBAL_RESOURCE_UNKNOWN": ("capacity",),
    "RESOURCE_TYPE_MISMATCH": ("capacity",),
}

BLOCKS = ("budget", "burn", "actual_burn", "capacity", "progress", "required_capacity",
          "forecast", "deliverables", "events")


def _key(f: dict[str, Any]) -> tuple:
    return f["code"], f["sheet"], f["row"], f["field"]


def add_affects(doc: dict[str, Any]) -> None:
    """Set affects on every finding of a project document, in place."""
    blocked: dict[tuple, list[str]] = {}
    for name in BLOCKS:
        block = doc.get(name)
        for f in (block or {}).get("blocking_findings") or []:
            blocked.setdefault(_key(f), []).append(name)
    for f in doc["validation"]["findings"]:
        f["affects"] = sorted(set(blocked.get(_key(f), [])) | set(AFFECTS.get(f["code"], ())))


def affects_for(code: str) -> list[str]:
    return list(AFFECTS.get(code, ()))
