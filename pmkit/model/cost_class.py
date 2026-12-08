"""Cost classes and which of them belong to a task.

João's classification (8 Dec 2026): Hours, Materials, Trips and Accommodation,
Adjustments, Other. Only Hours must be tied to a task; the rest are project-level
costs unless a row names a task itself. The list is read from Aux ("Cost Class")
when present, so it can be extended there.
"""

from __future__ import annotations

HOURS = "Hours"
OTHER = "Other"
TASK_ALLOCATED: frozenset[str] = frozenset({HOURS})

# Export "Cost Type" values that map to a class. A Cost Type that already is a
# class name (e.g. "Materials") is used as is; anything else falls back to Other.
EXPORT_COST_TYPE_MAP: dict[str, str] = {
    "Personnel Costs": HOURS,
}


def needs_task(cost_class: str) -> bool:
    return cost_class in TASK_ALLOCATED


def class_for_costs_row(explicit: str | None, cost_mode: str | None, hours: float | None) -> str:
    """Costs table: the typed Cost Class wins; without one, hourly work with hours is Hours."""
    if explicit:
        return explicit
    if cost_mode == "Hourly" and hours:
        return HOURS
    return OTHER


def class_for_export(cost_type: str | None, classes: tuple[str, ...]) -> tuple[str, bool]:
    """Export line: returns (class, mapped). mapped is False when we fell back to Other."""
    value = (cost_type or "").strip()
    if value in classes:
        return value, True
    if value in EXPORT_COST_TYPE_MAP:
        return EXPORT_COST_TYPE_MAP[value], True
    return OTHER, False
