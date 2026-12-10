"""Deliverables, events and the merged calendar (brief 6.3: recompute Excel's flags).

Pure. Excel's own rules, recomputed against as_of instead of the cached Report date:
  due_date      = Forecast if set, else Baseline
  variance_days = Actual - Baseline, else Forecast - Baseline (null without a baseline)
  flag          = DONE if Actual is set; NO DATE without a due date; OVERDUE before as_of;
                  DUE SOON within due_soon_days; else OK
One deliberate addition: a Cancelled deliverable without an Actual date is CANCELLED, not
OVERDUE, so it stops showing as late.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

FLAGS = ("DONE", "CANCELLED", "OVERDUE", "DUE SOON", "OK", "NO DATE")


@dataclass(frozen=True)
class DeliverableInput:
    id: str
    row: int
    code: str | None
    name: str | None
    kind: str | None
    nature: str | None
    task_id: str | None
    baseline: date | None
    forecast: date | None
    actual: date | None
    status: str | None
    pct: float | None
    responsible: str | None


@dataclass(frozen=True)
class EventInput:
    id: str
    row: int
    start: date | None
    end: date | None
    type: str | None
    title: str | None
    location: str | None
    mode: str | None
    owner: str | None
    linked_deliverable: str | None
    status: str | None


def due_date(d: DeliverableInput) -> date | None:
    return d.forecast or d.baseline


def variance_days(d: DeliverableInput) -> int | None:
    if d.baseline is None:
        return None
    other = d.actual or d.forecast
    return None if other is None else (other - d.baseline).days


def days_to(d: date | None, as_of: date | None) -> int | None:
    return None if d is None or as_of is None else (d - as_of).days


def flag(d: DeliverableInput, as_of: date | None, due_soon_days: int = 30) -> str | None:
    if d.actual is not None:
        return "DONE"
    if d.status == "Cancelled":
        return "CANCELLED"
    due = due_date(d)
    if due is None:
        return "NO DATE"
    if as_of is None:
        return None
    if due < as_of:
        return "OVERDUE"
    if due <= as_of + timedelta(days=due_soon_days):
        return "DUE SOON"
    return "OK"


@dataclass(frozen=True)
class CalendarEntry:
    source: str                  # "deliverable" | "event"
    id: str
    date: date | None
    end_date: date | None
    type: str | None             # Kind for deliverables (Deliverable / Milestone), Event Type
    title: str | None
    status: str | None
    flag: str | None             # deliverables only


def calendar(deliverables: list[DeliverableInput], events: list[EventInput], as_of: date | None,
             due_soon_days: int = 30) -> list[CalendarEntry]:
    """One timeline, sorted by date; undated items last, in sheet order."""
    out = []
    for d in deliverables:
        title = " - ".join(x for x in (d.code, d.name) if x) or None
        out.append(CalendarEntry("deliverable", d.id, d.actual or due_date(d), None, d.kind,
                                 title, d.status, flag(d, as_of, due_soon_days)))
    for e in events:
        out.append(CalendarEntry("event", e.id, e.start, e.end, e.type, e.title, e.status, None))
    return sorted(out, key=lambda c: (c.date is None, c.date or date.min))
