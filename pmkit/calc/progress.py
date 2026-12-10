"""Exercise 6: the four progress measures and CPI, per task and for the project.

Pure functions: plain values in, plain values out, no I/O.

Two independent inputs only (brief 6e): the Costs ledger (budget, effort) and the human
% Complete (value, schedule). Value and schedule are the same input weighted two ways.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from pmkit.calc.plan import Allocation

BLANK_PCT_MODES = ("exclude", "zero")

# Tautology check (brief 6e): % Complete "tracks" a ledger ratio when it is within
# TRACK_TOLERANCE of it on at least TRACK_SHARE of the comparable tasks, and there are at
# least TRACK_MIN_TASKS of them. A single task never triggers it.
TRACK_TOLERANCE = 0.02
TRACK_SHARE = 0.8
TRACK_MIN_TASKS = 3


@dataclass(frozen=True)
class TaskInput:
    task_id: str
    wbs_code: str | None
    name: str | None
    start: date | None
    end: date | None
    pct: float | None                    # None = blank = not assessed


@dataclass(frozen=True)
class LedgerLine:
    date: date | None
    status: str                          # Actual | Committed | Forecast
    amount: float
    hours: float | None
    task_id: str | None
    resource_type: str | None            # People | Equipment | ... ; None when unknown


@dataclass
class TaskProgress:
    task: TaskInput
    pct_used: float | None               # after the blank rule; None = excluded
    planned_cost: float = 0.0
    planned_hours: float = 0.0
    planned_hours_people: float = 0.0
    actual_cost: float = 0.0
    actual_hours: float = 0.0
    actual_hours_people: float = 0.0
    committed: float = 0.0

    @property
    def duration_days(self) -> int | None:
        t = self.task
        if t.start is None or t.end is None or t.end < t.start:
            return None
        return (t.end - t.start).days + 1           # inclusive (brief 6f)

    @property
    def earned_value(self) -> float | None:
        return None if self.pct_used is None else self.pct_used * self.planned_cost

    @property
    def cpi(self) -> float | None:
        ev = self.earned_value
        return None if ev is None or self.actual_cost == 0 else ev / self.actual_cost

    @property
    def effort_progress(self) -> float | None:
        return _div(self.actual_hours, self.planned_hours)

    @property
    def cost_ratio(self) -> float | None:
        return _div(self.actual_cost, self.planned_cost)


@dataclass
class Progress:
    tasks: list[TaskProgress]
    total_budget: float
    blank_pct: str
    consumed: float = 0.0
    actual_cost: float = 0.0                         # every Actual line, task or not
    actual_cost_on_tasks: float = 0.0                # Actual lines assigned to a WBS task
    actual_hours: float = 0.0
    actual_hours_people: float = 0.0
    planned_hours: float = 0.0
    planned_hours_people: float = 0.0
    excluded_tasks: list[str] = field(default_factory=list)
    lines_after_as_of: int = 0

    @property
    def counted(self) -> list[TaskProgress]:
        return [t for t in self.tasks if t.pct_used is not None]

    @property
    def earned_value(self) -> float:
        return sum(t.earned_value or 0.0 for t in self.counted)

    @property
    def budget_progress(self) -> float | None:
        return _div(self.consumed, self.total_budget)

    @property
    def value_progress(self) -> float | None:
        return _div(self.earned_value, sum(t.planned_cost for t in self.counted))

    @property
    def effort_progress(self) -> float | None:
        return _div(self.actual_hours, self.planned_hours)

    @property
    def effort_progress_people(self) -> float | None:
        return _div(self.actual_hours_people, self.planned_hours_people)

    @property
    def schedule_progress(self) -> float | None:
        rows = [t for t in self.counted if t.duration_days is not None]
        return _div(sum(t.duration_days * t.pct_used for t in rows),
                    sum(t.duration_days for t in rows))

    @property
    def unweighted_mean_pct(self) -> float | None:
        rows = self.counted
        return _div(sum(t.pct_used for t in rows), len(rows))

    @property
    def cpi(self) -> float | None:
        return None if self.actual_cost == 0 else self.earned_value / self.actual_cost

    @property
    def cpi_tasks_only(self) -> float | None:
        a = self.actual_cost_on_tasks
        return None if a == 0 else self.earned_value / a


def _div(a: float, b: float) -> float | None:
    return None if not b else a / b


def compute_progress(tasks: list[TaskInput], allocations: list[Allocation],
                     resource_types: dict[str, str | None], lines: list[LedgerLine],
                     total_budget: float, as_of: date | None,
                     blank_pct: str = "exclude") -> Progress:
    if blank_pct not in BLANK_PCT_MODES:
        raise ValueError(f"blank_pct must be one of {BLANK_PCT_MODES}, got {blank_pct!r}")
    by_id: dict[str, TaskProgress] = {}
    for t in tasks:
        pct = t.pct if t.pct is not None else (0.0 if blank_pct == "zero" else None)
        by_id[t.task_id] = TaskProgress(t, pct)
    p = Progress(list(by_id.values()), total_budget, blank_pct,
                 excluded_tasks=[t.task_id for t in tasks if t.pct is None and blank_pct == "exclude"])

    for a in allocations:
        people = resource_types.get(a.resource) == "People"
        p.planned_hours += a.planned_hours
        if people:
            p.planned_hours_people += a.planned_hours
        tp = by_id.get(a.task_id)
        if tp:
            tp.planned_cost += a.planned_cost
            tp.planned_hours += a.planned_hours
            if people:
                tp.planned_hours_people += a.planned_hours

    for l in lines:
        if as_of is not None and l.date is not None and l.date > as_of:
            p.lines_after_as_of += 1
            continue
        tp = by_id.get(l.task_id) if l.task_id else None
        people = l.resource_type == "People"
        if l.status == "Actual":
            hours = l.hours or 0.0
            p.actual_cost += l.amount
            p.consumed += l.amount
            p.actual_hours += hours
            if people:
                p.actual_hours_people += hours
            if tp:
                p.actual_cost_on_tasks += l.amount
                tp.actual_cost += l.amount
                tp.actual_hours += hours
                if people:
                    tp.actual_hours_people += hours
        elif l.status == "Committed":
            p.consumed += l.amount
            if tp:
                tp.committed += l.amount
    return p


@dataclass(frozen=True)
class TrackSignal:
    code: str                    # PCT_TRACKS_EFFORT | PCT_TRACKS_COST
    matching: list[str]          # task ids within tolerance
    compared: int


def tracking_signals(progress: Progress) -> list[TrackSignal]:
    """Symptom of the tautology trap: % Complete set from hours or cost spent (brief 6e)."""
    out = []
    for code, ratio in (("PCT_TRACKS_EFFORT", lambda t: t.effort_progress),
                        ("PCT_TRACKS_COST", lambda t: t.cost_ratio)):
        pairs = [(t.task.task_id, t.task.pct, ratio(t)) for t in progress.tasks
                 if t.task.pct is not None and t.task.pct > 0 and ratio(t)]
        if len(pairs) < TRACK_MIN_TASKS:
            continue
        close = [tid for tid, pct, r in pairs if abs(pct - r) <= TRACK_TOLERANCE]
        if len(close) >= TRACK_SHARE * len(pairs):
            out.append(TrackSignal(code, close, len(pairs)))
    return out
