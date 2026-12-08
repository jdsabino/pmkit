"""The Costs row shape every actuals source is turned into (brief 4.1).

An adapter reads one source and returns ActualLine objects plus findings.
It never writes anywhere.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from pmkit.io.findings import Finding


@dataclass(frozen=True)
class ActualLine:
    origin: str                  # "export" | "costs"
    sheet: str
    row: int
    date: date | None
    resource: str | None
    task_id: str | None          # as given by the source; None when the source has none
    hours: float | None          # None when the line carries no hours (lumpsum, purchases)
    amount: float
    status: str                  # "Actual" | "Committed" | "Forecast"
    source: str                  # "Import" | "Manual"
    reference: str | None = None
    note: str | None = None
    cost_class: str = "Other"    # Hours | Materials | Trips and Accommodation | Adjustments | Other


@dataclass
class ImportResult:
    lines: list[ActualLine] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    control_total: float | None = None
    present: bool = False        # the source exists and holds at least one line


class ActualsAdapter(Protocol):
    name: str

    def read(self, table, overview: dict, resources: dict[str, dict],
             classes: tuple[str, ...]) -> ImportResult: ...
