"""One actuals ledger from two sources: the pasted company export and the Costs table.

Rule (plan, "The actuals export"): while the Export table holds lines, it is the
complete record of imported actuals, so Costs rows with Source = Import are set
aside and reported. Costs keeps manual actuals, commitments and forecasts.
Nothing is written anywhere.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from pmkit.calc.assign import ROUTES, assign
from pmkit.io.findings import Finding, Severity
from pmkit.io.importers.base import ActualLine
from pmkit.io.importers.company_export import CompanyExportAdapter
from pmkit.io.validate import ValidationResult
from pmkit.io.workbook import as_date, as_number
from pmkit.model.cost_class import class_for_costs_row, needs_task
from pmkit.model.schema import COSTS, EXPORT, RESOURCES, WBS


@dataclass(frozen=True)
class AssignedLine:
    line: ActualLine
    period: int | None
    task_id: str | None
    fraction: float
    route: str

    @property
    def amount(self) -> float:
        return self.line.amount * self.fraction

    @property
    def hours(self) -> float | None:
        return None if self.line.hours is None else self.line.hours * self.fraction


@dataclass
class Actuals:
    lines: list[AssignedLine] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)
    export_present: bool = False
    control_total: float | None = None
    superseded_rows: list[int] = field(default_factory=list)

    def by_class(self, status: str = "Actual") -> dict[str, float]:
        out: dict[str, float] = {}
        for a in self.lines:
            if a.line.status == status:
                out[a.line.cost_class] = out.get(a.line.cost_class, 0.0) + a.amount
        return out

    def assignment_summary(self, status: str = "Actual") -> dict[str, float]:
        out = {r: 0.0 for r in ROUTES}
        for a in self.lines:
            if a.line.status == status:
                out[a.route] += a.amount
        return out


def collect_actuals(result: ValidationResult) -> Actuals:
    resources = {str(v["Resource Name"]): v for _, v in result.tables[RESOURCES.table].rows} \
        if RESOURCES.table in result.tables else {}
    tasks = {str(v["Task ID"]) for _, v in result.tables[WBS.table].rows} \
        if WBS.table in result.tables else set()
    classes = result.aux["Cost Class"]
    imported = CompanyExportAdapter().read(result.tables.get(EXPORT.table), result.overview,
                                           resources, classes)
    actuals = Actuals(findings=list(imported.findings), export_present=imported.present,
                      control_total=imported.control_total)
    lines: list[ActualLine] = list(imported.lines)

    costs = result.tables.get(COSTS.table)
    if costs is not None:
        for row, v in costs.rows:
            amount = as_number(v.get("Amount"))
            status = v.get("Status")
            if amount is None or status not in ("Actual", "Committed", "Forecast"):
                continue        # already reported by the validator
            source = v.get("Source") or "Manual"
            if imported.present and source == "Import" and status == "Actual":
                actuals.superseded_rows.append(row)
                continue
            tid = v.get("Task ID")
            rname = str(v["Resource Name"]) if v.get("Resource Name") else None
            hours = as_number(v.get("Hours"))
            cost_class = class_for_costs_row(v.get("Cost Class"),
                                             resources.get(rname or "", {}).get("Cost Mode"), hours)
            lines.append(ActualLine(
                "costs", COSTS.sheet, row, as_date(v.get("Date")), rname,
                str(tid) if tid and str(tid) in tasks else None,
                hours, amount, status, source,
                str(v["Reference"]) if v.get("Reference") else None, v.get("Notes"), cost_class))
    if actuals.superseded_rows:
        actuals.findings.append(Finding(
            Severity.WARNING, "IMPORT_ROWS_SUPERSEDED", COSTS.sheet, actuals.superseded_rows[0],
            "Source", len(actuals.superseded_rows),
            f"{len(actuals.superseded_rows)} Costs row(s) marked Source = Import are ignored because "
            f"the raw-actuals export is present and is read in full."))

    # Only allocations on real tasks can receive cost.
    allocations = [a for a in result.allocations if a.task_id in tasks]
    cal = result.calendar
    unallocated = 0
    for line in lines:
        period = cal.period_of(line.date) if (cal and line.date) else None
        for share in assign(line.resource, period, line.task_id, allocations,
                            task_work=needs_task(line.cost_class)):
            actuals.lines.append(AssignedLine(line, period, share.task_id, share.fraction,
                                              share.route))
            if share.route == "unallocated" and line.status == "Actual":
                unallocated += 1
    if unallocated:
        total = actuals.assignment_summary()["unallocated"]
        actuals.findings.append(Finding(
            Severity.WARNING, "UNALLOCATED_ACTUALS", None, None, None, round(total, 2),
            f"{unallocated} Hours line(s) totalling {total:,.2f} could not be tied to a task "
            f"(no Task ID and no matching allocation). They count in project totals only."))
    return actuals
