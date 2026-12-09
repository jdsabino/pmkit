"""Data-quality report. Runs before any calculation (brief 7, Phase 1).

Every finding names sheet, Excel row and field. Errors block dependent
calculations later on; warnings and info never block.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from pmkit.calc.plan import Allocation, plan_by_task, total_planned_cost
from pmkit.io.aux_lists import read_aux
from pmkit.io.findings import Finding, Severity
from pmkit.io.overview import read_overview
from pmkit.io.workbook import (RawTable, RawWorkbook, as_date, as_number, is_blank,
                               is_excel_error)
from pmkit.model.cost_class import class_for_costs_row, needs_task
from pmkit.model.periods import PeriodCalendar, PeriodType
from pmkit.model.schema import (COSTS, DELIVERABLES, EVENTS, RESOURCE_MAP, RESOURCES, T_COL,
                                TABLES, WBS, BUDGET_LOG, YES_NO, Kind, TableSpec)

PLAN_BELOW_ENVELOPE_RATIO = 0.75


@dataclass
class ValidationResult:
    findings: list[Finding]
    overview: dict[str, Any]
    aux: dict[str, tuple[str, ...]]
    tables: dict[str, RawTable]                 # kept rows only (non-blank ID)
    t_columns: dict[int, str] = field(default_factory=dict)   # period -> header
    calendar: PeriodCalendar | None = None
    allocations: list[Allocation] = field(default_factory=list)


class _Collector:
    def __init__(self) -> None:
        self.items: list[Finding] = []

    def add(self, sev: Severity, code: str, sheet: str | None, row: int | None,
            fld: str | None, value: Any, message: str) -> None:
        self.items.append(Finding(sev, code, sheet, row, fld, value, message))


def validate(wb: RawWorkbook, as_of: date | None = None,
             commitment_stale_days: int = 90) -> ValidationResult:
    out = _Collector()
    overview, ov_findings = read_overview(wb)
    out.items.extend(ov_findings)
    aux = read_aux(wb)
    for note in wb.load_warnings:
        out.add(Severity.INFO, "OPENPYXL_NOTICE", None, None, None, note,
                f"openpyxl: {note}. pmkit never saves the workbook, so nothing is lost.")

    tables: dict[str, RawTable] = {}
    t_columns: dict[int, str] = {}
    for spec in TABLES:
        table = wb.find_table(spec.table)
        if table is None:
            if not spec.optional:
                out.add(Severity.ERROR, "MISSING_TABLE", spec.sheet, None, None, spec.table,
                        f"Excel Table '{spec.table}' not found.")
            continue
        missing = [c.name for c in spec.inputs if c.name not in table.headers]
        for c in spec.inputs:
            if c.name not in missing:
                continue
            if c.optional_column:
                out.add(Severity.INFO, "COLUMN_ABSENT", table.sheet, None, c.name, None,
                        f"Optional column '{c.name}' is not in {spec.table}; pmkit derives it.")
            else:
                out.add(Severity.ERROR, "MISSING_COLUMN", table.sheet, None, c.name, None,
                        f"Column '{c.name}' is missing from {spec.table}.")
        if spec.t_columns:
            t_columns = {int(m.group(1)): h for h in table.headers if (m := T_COL.match(h))}
            if not t_columns:
                out.add(Severity.ERROR, "MISSING_COLUMN", table.sheet, None, "T1", None,
                        f"{spec.table} has no T1..Tn phasing columns.")
        if spec.optional:
            tables[spec.table] = table      # row rules for the export live in the importer
            continue
        kept = _filter_rows(spec, table, out)
        if spec.id_col not in missing:
            _check_cells(spec, kept, aux, out, missing)
            _check_duplicates(spec, kept, out)
        tables[spec.table] = RawTable(table.name, table.sheet, table.headers, kept)

    result = ValidationResult(out.items, overview, aux, tables, t_columns)
    _project_checks(result, out, as_of or overview.get("report_date"), commitment_stale_days)
    result.findings = sorted(out.items, key=lambda f: (f.severity.rank, f.sheet or "", f.row or 0))
    return result


# --- generic row and cell rules --------------------------------------------------------------

def _filter_rows(spec: TableSpec, table: RawTable, out: _Collector):
    """Drop pre-sized blank rows (brief 5.2). Typed data without an ID is reported."""
    kept = []
    input_names = [c.name for c in spec.inputs if c.name != spec.id_col]
    if spec.t_columns:
        input_names += [h for h in table.headers if T_COL.match(h)]
    for row, values in table.rows:
        if not is_blank(values.get(spec.id_col)):
            kept.append((row, values))
            continue
        typed = [n for n in input_names if not is_blank(values.get(n))]
        if typed:
            out.add(Severity.WARNING, "ROW_WITHOUT_ID", table.sheet, row, spec.id_col, None,
                    f"Row has data in {', '.join(typed[:3])} but no {spec.id_col}; ignored.")
    return kept


def _check_cells(spec: TableSpec, rows, aux, out: _Collector, missing: list[str]) -> None:
    for row, values in rows:
        for header, value in values.items():
            if is_excel_error(value):
                is_input = any(c.name == header for c in spec.inputs) or bool(T_COL.match(header))
                out.add(Severity.ERROR if is_input else Severity.WARNING, "EXCEL_ERROR_VALUE",
                        spec.sheet, row, header, value,
                        f"{header} holds {value}." + ("" if is_input else
                        " Derived column; pmkit recomputes it, but the workbook view is broken."))
        for col in spec.inputs:
            if col.name in missing:
                continue
            value = values.get(col.name)
            if is_excel_error(value):
                continue
            if is_blank(value):
                if col.required:
                    out.add(Severity.ERROR, "MISSING_VALUE", spec.sheet, row, col.name, None,
                            f"{col.name} is required.")
                continue
            if col.kind is Kind.DATE and as_date(value) is None:
                out.add(Severity.ERROR, "BAD_DATE", spec.sheet, row, col.name, value,
                        f"{col.name} is not a date.")
            elif col.kind is Kind.NUMBER and as_number(value) is None:
                out.add(Severity.ERROR, "NON_NUMERIC", spec.sheet, row, col.name, value,
                        f"{col.name} is not a number.")
            elif col.kind is Kind.PCT:
                n = as_number(value)
                if n is None:
                    out.add(Severity.ERROR, "NON_NUMERIC", spec.sheet, row, col.name, value,
                            f"{col.name} is not a number.")
                elif not 0 <= n <= 1:
                    out.add(Severity.ERROR, "PCT_OUT_OF_RANGE", spec.sheet, row, col.name, value,
                            f"{col.name} must be a fraction between 0 and 1 (0.25 = 25%).")
            elif col.kind is Kind.ENUM and col.aux_list:
                allowed = aux.get(col.aux_list)
                if allowed is None:
                    continue
                if str(value) not in allowed:
                    out.add(Severity.ERROR, "INVALID_ENUM", spec.sheet, row, col.name, value,
                            f"{value!r} is not in the Aux list '{col.aux_list}'.")
            elif col.kind is Kind.YESNO and str(value) not in YES_NO:
                out.add(Severity.ERROR, "INVALID_ENUM", spec.sheet, row, col.name, value,
                        f"{col.name} must be Yes or No.")
        if spec.t_columns:
            for header, value in values.items():
                if T_COL.match(header) and not is_blank(value) and not is_excel_error(value):
                    n = as_number(value)
                    if n is None:
                        out.add(Severity.ERROR, "NON_NUMERIC", spec.sheet, row, header, value,
                                f"{header} is not a number.")
                    elif n < 0:
                        out.add(Severity.WARNING, "NEGATIVE_VALUE", spec.sheet, row, header, value,
                                f"{header} is negative.")


def _check_duplicates(spec: TableSpec, rows, out: _Collector) -> None:
    seen: dict[str, int] = {}
    for row, values in rows:
        key = str(values[spec.id_col])
        if key in seen:
            out.add(Severity.ERROR, "DUPLICATE_ID", spec.sheet, row, spec.id_col, key,
                    f"{spec.id_col} {key} is already used on row {seen[key]}.")
        else:
            seen[key] = row


# --- cross-table and project-level rules ----------------------------------------------------

def _project_checks(result: ValidationResult, out: _Collector, as_of: date | None,
                    stale_days: int) -> None:
    ov = result.overview
    t = result.tables
    res_rows = t.get(RESOURCES.table)
    wbs_rows = t.get(WBS.table)
    map_rows = t.get(RESOURCE_MAP.table)
    cost_rows = t.get(COSTS.table)

    resources = {str(v["Resource Name"]): (r, v) for r, v in (res_rows.rows if res_rows else [])
                 if not is_blank(v.get("Resource Name"))}
    tasks = {str(v["Task ID"]): (r, v) for r, v in (wbs_rows.rows if wbs_rows else [])}
    start, end = ov.get("start_date"), ov.get("end_date")
    sap = ov.get("sap_code")

    # Calendar for period-based checks.
    cal = None
    if ov.get("period_type") and ov.get("t1_start"):
        try:
            cal = PeriodCalendar(PeriodType.parse(ov["period_type"]), ov["t1_start"])
        except ValueError:
            out.add(Severity.ERROR, "INVALID_ENUM", "Overview", None, "Period type",
                    ov["period_type"], "Period type must be Month, Week or Year.")
    result.calendar = cal

    # Resources
    for name, (row, v) in resources.items():
        if v.get("Cost Mode") == "Hourly" and as_number(v.get("Rate")) is None:
            out.add(Severity.ERROR, "HOURLY_WITHOUT_RATE", RESOURCES.sheet, row, "Rate", None,
                    f"{name} is Hourly but has no Rate; its planned cost would be 0.")

    # WBS
    if wbs_rows:
        for tid, (row, v) in tasks.items():
            s, e = as_date(v.get("Start Date")), as_date(v.get("End Date"))
            if s and e and e < s:
                out.add(Severity.ERROR, "END_BEFORE_START", WBS.sheet, row, "End Date", e,
                        f"Task {tid} ends before it starts.")
            if start and end and ((s and s < start) or (e and e > end)):
                out.add(Severity.WARNING, "TASK_OUTSIDE_PROJECT", WBS.sheet, row, "Start Date",
                        s.isoformat() if s else None,
                        f"Task {tid} runs {s} to {e}, outside the project's {start} to {end}.")
            if is_blank(v.get("% Complete")):
                out.add(Severity.WARNING, "PCT_BLANK", WBS.sheet, row, "% Complete", None,
                        f"Task {tid} has no % Complete; treated as not assessed, not 0%.")
            pred = v.get("Predecessor")
            if not is_blank(pred) and str(pred) not in tasks:
                out.add(Severity.WARNING, "ORPHAN_PREDECESSOR", WBS.sheet, row, "Predecessor",
                        pred, f"Predecessor {pred} is not a Task ID in WBS.")
            if sap and not tid.startswith(f"{sap}-"):
                out.add(Severity.WARNING, "TASK_ID_PREFIX", WBS.sheet, row, "Task ID", tid,
                        f"Task ID does not start with the SAP code '{sap}-'.")

    # Resource map -> allocations
    allocations: list[Allocation] = []
    if map_rows:
        for row, v in map_rows.rows:
            tid, rname = str(v.get("Task ID") or ""), str(v.get("Resource Name") or "")
            if tid and tasks and tid not in tasks:
                out.add(Severity.ERROR, "ORPHAN_TASK_ID", RESOURCE_MAP.sheet, row, "Task ID", tid,
                        f"Allocation {v['Alloc ID']} points to a task that is not in WBS.")
            if rname and rname not in resources:
                out.add(Severity.ERROR, "UNKNOWN_RESOURCE", RESOURCE_MAP.sheet, row,
                        "Resource Name", rname, f"{rname} is not in Resources.")
                continue
            if not rname:
                continue
            rv = resources[rname][1]
            t_values = {p: as_number(v.get(h)) for p, h in result.t_columns.items()}
            t_values = {p: x for p, x in t_values.items() if x}
            alloc = Allocation(str(v["Alloc ID"]), rname, tid, str(rv.get("Cost Mode")),
                               as_number(rv.get("Rate")), t_values)
            allocations.append(alloc)
            if rv.get("Active") == "No" and alloc.t_values:
                out.add(Severity.WARNING, "INACTIVE_RESOURCE_ALLOCATED", RESOURCE_MAP.sheet, row,
                        "Resource Name", rname, f"{rname} is marked inactive but has planned work.")
            if cal and tid in tasks:
                s = as_date(tasks[tid][1].get("Start Date"))
                e = as_date(tasks[tid][1].get("End Date"))
                outside = [p for p in alloc.t_values if s and e and
                           (cal.end(p) < s or cal.start(p) > e)]
                if outside:
                    out.add(Severity.WARNING, "ALLOCATION_OUTSIDE_TASK_WINDOW", RESOURCE_MAP.sheet,
                            row, f"T{outside[0]}", alloc.t_values[outside[0]],
                            f"Allocation {alloc.alloc_id} has work in "
                            f"{', '.join('T%d' % p for p in outside[:6])}, outside task {tid} "
                            f"({s} to {e}).")
    result.allocations = allocations

    # Hourly resources with planned work but no ceiling: utilisation cannot be judged.
    planned_hours_by_res: dict[str, float] = {}
    for a in allocations:
        planned_hours_by_res[a.resource] = planned_hours_by_res.get(a.resource, 0.0) + a.planned_hours
    for name, (row, v) in resources.items():
        if planned_hours_by_res.get(name) and as_number(v.get("Max FTE")) is None:
            out.add(Severity.WARNING, "NO_AVAILABILITY", RESOURCES.sheet, row, "Max FTE", None,
                    f"{name} has planned hours but no Max FTE, so its over-allocation cannot be "
                    f"checked. For instruments, Max FTE is their availability (1 = a full week).")

    # Plan window vs project dates
    if cal and start and end and result.t_columns:
        last_t = max(result.t_columns)
        first_needed, last_needed = cal.period_of(start), cal.period_of(end)
        if last_needed > last_t or first_needed < 1:
            out.add(Severity.WARNING, "PLAN_WINDOW_SHORT", RESOURCE_MAP.sheet, None, "T columns",
                    f"T1..T{last_t}",
                    f"The project runs {start} to {end}, i.e. periods {first_needed}..{last_needed} "
                    f"from T1 = {cal.t1_start}, but the Resource map has T1..T{last_t}. "
                    f"Work after {cal.end(last_t)} cannot be planned.")
        if first_needed > 1:
            out.add(Severity.WARNING, "PLAN_WINDOW_SHORT", "Overview", None, "T1 start date",
                    cal.t1_start.isoformat(),
                    f"T1 starts {cal.t1_start}, {first_needed - 1} period(s) before the project "
                    f"start {start}; those T columns are wasted.")

    # Zero-cost tasks (invisible to Value progress, brief 6f)
    if wbs_rows:
        by_task = plan_by_task(allocations)
        for tid, (row, _) in tasks.items():
            if by_task.get(tid) is None or by_task[tid].planned_cost == 0:
                out.add(Severity.WARNING, "ZERO_COST_TASK", WBS.sheet, row, "Task ID", tid,
                        f"Task {tid} has no planned cost, so it carries no weight in Value progress.")

    # Costs
    actual = committed = 0.0
    open_commitments: dict[str, list[tuple[int, date | None, float]]] = defaultdict(list)
    if cost_rows:
        for row, v in cost_rows.rows:
            tid, rname = v.get("Task ID"), str(v.get("Resource Name") or "")
            amount = as_number(v.get("Amount")) or 0.0
            status = v.get("Status")
            d = as_date(v.get("Date"))
            if not is_blank(tid) and tasks and str(tid) not in tasks:
                out.add(Severity.ERROR, "ORPHAN_TASK_ID", COSTS.sheet, row, "Task ID", tid,
                        f"Cost {v['Cost ID']} points to a task that is not in WBS.")
            hours = as_number(v.get("Hours"))
            rv = resources[rname][1] if rname in resources else {}
            cost_class = class_for_costs_row(v.get("Cost Class"), rv.get("Cost Mode"), hours)
            if needs_task(cost_class):
                if not rname:
                    out.add(Severity.ERROR, "MISSING_VALUE", COSTS.sheet, row, "Resource Name", None,
                            f"{cost_class} lines need a Resource Name.")
                if hours is None:
                    out.add(Severity.WARNING, "HOURS_LINE_WITHOUT_HOURS", COSTS.sheet, row, "Hours",
                            None, f"Cost {v['Cost ID']} is class {cost_class} but has no Hours.")
            if rname and rname not in resources:
                out.add(Severity.ERROR, "UNKNOWN_RESOURCE", COSTS.sheet, row, "Resource Name",
                        rname, f"{rname} is not in Resources.")
            elif rname:
                if rv.get("Cost Mode") == "Lumpsum" and hours:
                    out.add(Severity.WARNING, "LUMPSUM_WITH_HOURS", COSTS.sheet, row, "Hours", hours,
                            f"{rname} is Lumpsum; hours on its cost rows are ignored.")
                rate = as_number(rv.get("Rate"))
                if (needs_task(cost_class) and rv.get("Cost Mode") == "Hourly"
                        and hours is not None and rate is not None):
                    if round(hours * rate - amount, 2) != 0:
                        out.add(Severity.WARNING, "CHECK_FLAG", COSTS.sheet, row, "Amount", amount,
                                f"Hours x Rate = {hours:g} x {rate:g} = {hours * rate:,.2f}, "
                                f"but Amount is {amount:,.2f}.")
            if d and start and end and not (start <= d <= end):
                out.add(Severity.WARNING, "COST_OUTSIDE_PROJECT_DATES", COSTS.sheet, row, "Date",
                        d.isoformat(), f"Cost dated {d}, outside the project's {start} to {end}.")
            if status == "Actual":
                actual += amount
            elif status == "Committed":
                committed += amount
                key = str(v.get("Reference") or f"row {row}")
                open_commitments[key].append((row, d, amount))
    if as_of:
        for ref, entries in open_commitments.items():
            net = sum(a for _, _, a in entries)
            dates = [d for _, d, _ in entries if d]
            if net > 0.005 and dates and min(dates) < as_of - timedelta(days=stale_days):
                row = entries[0][0]
                out.add(Severity.WARNING, "COMMITMENT_STALE", COSTS.sheet, row, "Reference", ref,
                        f"Commitment {ref} ({net:,.2f}) has been open since {min(dates)}. If it has "
                        f"been invoiced, add a Committed row with the same Reference and "
                        f"-{net:,.2f} so it is not counted twice.")

    # Budget
    budget = ov.get("total_budget")
    bl = t.get(BUDGET_LOG.table)
    if bl is not None:
        types = Counter(v.get("Entry Type") for _, v in bl.rows)
        if not types.get("Baseline"):
            out.add(Severity.ERROR, "NO_BASELINE", BUDGET_LOG.sheet, None, "Entry Type", None,
                    "Budget Log has no Baseline entry.")
        elif budget is not None:
            envelope = sum(as_number(v.get("Amount")) or 0.0 for _, v in bl.rows
                           if v.get("Entry Type") in ("Baseline", "Revision"))
            if round(envelope - budget, 2) != 0:
                out.add(Severity.WARNING, "BUDGET_ENVELOPE_MISMATCH", "Overview", None,
                        "Total budget", budget,
                        f"Overview total budget is {budget:,.2f}; Budget Log Baseline + Revisions "
                        f"sum to {envelope:,.2f}.")
    if budget:
        planned = total_planned_cost(allocations)
        contingency = ov.get("contingency_pct") or 0.0
        if planned * (1 + contingency) > budget:
            out.add(Severity.WARNING, "PLAN_OVER_BUDGET", "Overview", None, "Total budget", budget,
                    f"Planned cost plus contingency ({planned * (1 + contingency):,.2f}) exceeds "
                    f"the budget ({budget:,.2f}).")
        elif planned < PLAN_BELOW_ENVELOPE_RATIO * budget:
            out.add(Severity.WARNING, "PLAN_BELOW_ENVELOPE", "Overview", None, "Total budget",
                    budget, f"Only {planned:,.2f} of the {budget:,.2f} budget is planned "
                    f"({planned / budget:.1%}). Budget progress and Value progress then use very "
                    f"different denominators.")
        if actual + committed > budget:
            out.add(Severity.WARNING, "CONSUMED_OVER_BUDGET", COSTS.sheet, None, "Amount",
                    actual + committed, f"Actual + committed ({actual + committed:,.2f}) exceeds "
                    f"the budget ({budget:,.2f}).")

    # Deliverables and events
    dl = t.get(DELIVERABLES.table)
    deliverable_ids = set()
    if dl is not None:
        for row, v in dl.rows:
            deliverable_ids.add(str(v["Deliverable ID"]))
            tid = v.get("Task ID")
            if not is_blank(tid) and tasks and str(tid) not in tasks:
                out.add(Severity.ERROR, "ORPHAN_TASK_ID", DELIVERABLES.sheet, row, "Task ID", tid,
                        f"Deliverable {v['Deliverable ID']} points to a task that is not in WBS.")
            if is_blank(v.get("Baseline Date")):
                out.add(Severity.WARNING, "DELIVERABLE_NO_BASELINE", DELIVERABLES.sheet, row,
                        "Baseline Date", None,
                        f"Deliverable {v['Deliverable ID']} has no Baseline Date.")
    ev = t.get(EVENTS.table)
    if ev is not None:
        for row, v in ev.rows:
            s, e = as_date(v.get("Start Date")), as_date(v.get("End Date"))
            if s and e and e < s:
                out.add(Severity.ERROR, "END_BEFORE_START", EVENTS.sheet, row, "End Date", e,
                        f"Event {v['Event ID']} ends before it starts.")
            link = v.get("Linked Deliverable")
            if not is_blank(link) and str(link) not in deliverable_ids:
                out.add(Severity.WARNING, "UNKNOWN_DELIVERABLE", EVENTS.sheet, row,
                        "Linked Deliverable", link, f"{link} is not a Deliverable ID.")
