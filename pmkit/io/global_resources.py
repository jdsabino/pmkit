"""The shared resources file at the portfolio root (decision 4.3).

A workbook with a table named tblGlobalResources:
  Resource Name | Type | Available FTE | From | To | Notes
Available FTE is the resource's total availability across all projects (1 = a full working
week); for instruments it is the share of working time the instrument can be used. Several
rows for one resource give availability over time; From and To are optional and inclusive.
Read-only, like every workbook pmkit opens.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from pmkit.io.findings import Finding, Severity
from pmkit.io.workbook import as_date, as_number, is_blank, open_workbook

TABLE = "tblGlobalResources"
COLUMNS = ("Resource Name", "Type", "Available FTE", "From", "To", "Notes")
DEFAULT_NAME = "resources.xlsx"


@dataclass(frozen=True)
class AvailabilityWindow:
    fte: float
    start: date | None
    end: date | None

    def covers(self, d: date) -> bool:
        return (self.start is None or self.start <= d) and (self.end is None or d <= self.end)


@dataclass
class GlobalResource:
    name: str
    type: str | None
    windows: list[AvailabilityWindow] = field(default_factory=list)

    def fte_on(self, d: date) -> float | None:
        """Availability on a date; None when no row covers it."""
        for w in self.windows:
            if w.covers(d):
                return w.fte
        return None


@dataclass
class GlobalResources:
    path: Path | None
    resources: dict[str, GlobalResource] = field(default_factory=dict)
    findings: list[Finding] = field(default_factory=list)


def read_global_resources(path: Path | None) -> GlobalResources:
    out = GlobalResources(path)
    if path is None or not path.exists():
        out.findings.append(Finding(
            Severity.WARNING, "GLOBAL_RESOURCES_MISSING", "(portfolio)", None, None,
            str(path) if path else None,
            "No shared resources file, so cross-project load is shown without availability."))
        return out
    wb = open_workbook(path)
    t = wb.find_table(TABLE)
    if t is None:
        out.findings.append(Finding(Severity.ERROR, "MISSING_TABLE", path.name, None, None, TABLE,
                                    f"{path.name} has no table named {TABLE}."))
        return out
    for col in ("Resource Name", "Available FTE"):
        if col not in t.headers:
            out.findings.append(Finding(Severity.ERROR, "MISSING_COLUMN", t.sheet, None, col,
                                        None, f"{TABLE} has no '{col}' column."))
    if out.findings:
        return out
    for row, v in t.rows:
        if is_blank(v.get("Resource Name")):
            continue
        name = str(v["Resource Name"]).strip()
        fte = as_number(v.get("Available FTE"))
        if fte is None or fte < 0:
            out.findings.append(Finding(Severity.ERROR, "NON_NUMERIC", t.sheet, row,
                                        "Available FTE", v.get("Available FTE"),
                                        f"Available FTE for {name} is not a number >= 0."))
            continue
        bad = [c for c in ("From", "To") if not is_blank(v.get(c)) and as_date(v.get(c)) is None]
        for c in bad:
            out.findings.append(Finding(Severity.ERROR, "BAD_DATE", t.sheet, row, c, v.get(c),
                                        f"{c} is not a date."))
        if bad:
            continue
        w = AvailabilityWindow(fte, as_date(v.get("From")), as_date(v.get("To")))
        if w.start and w.end and w.end < w.start:
            out.findings.append(Finding(Severity.ERROR, "END_BEFORE_START", t.sheet, row, "To",
                                        w.end, f"{name}: To is before From."))
            continue
        r = out.resources.setdefault(name, GlobalResource(
            name, None if is_blank(v.get("Type")) else str(v["Type"])))
        for other in r.windows:
            lo = max(other.start or date.min, w.start or date.min)
            hi = min(other.end or date.max, w.end or date.max)
            if lo <= hi:
                out.findings.append(Finding(
                    Severity.ERROR, "AVAILABILITY_OVERLAP", t.sheet, row, "From", w.start,
                    f"{name} has two availability rows covering {lo}; the first one is used."))
                break
        r.windows.append(w)
    return out
