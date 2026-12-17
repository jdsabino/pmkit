"""Assemble the per-project JSON document from a loaded project.

This is the only place that maps validation findings to blocked blocks and that
rounds numbers. Calculation lives in pmkit.calc.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pmkit.calc.actual_burn import BurnLine, actual_burn, variance
from pmkit.calc.burn import required_burn
from pmkit.calc.calendar import DeliverableInput, EventInput, calendar, days_to, due_date, \
    flag, variance_days
from pmkit.calc.forecast import CURVE_MIN_PERIODS, MATURE_PERIODS, MATURE_VALUE, \
    ForecastInputs, earned_schedule, forecast_methods
from pmkit.calc.capacity import CapacityResource, compute_capacity
from pmkit.calc.required_capacity import RequiredSlice, required_capacity
from pmkit.calc.progress import COMPARISON_BREACH, COMPARISON_ON_TRACK, COMPARISON_PAIRS, \
    TRACK_TOLERANCE, LedgerLine, TaskInput, compute_progress, gap_status, measure_reasons, \
    tracking_signals
from pmkit.calc.budget import Budget, BudgetEntry, DistributionRow, MoneyLine, Resource, \
    compute_budget
from pmkit.io.findings import Finding, Severity
from pmkit.io.loader import LoadedProject
from pmkit.io.workbook import as_date, as_number
from pmkit.model.schema import BUDGET_LOG, DELIVERABLES, EVENTS, RESOURCES, WBS
from pmkit.model.affects import add_affects
from pmkit.report.emit import header, validation_block

MONEY_DP, PCT_DP, HOURS_DP = 2, 6, 2

# Which inputs each block depends on: sheet -> fields (None = any field on that sheet).
BUDGET_DEPENDS_ON: dict[str, set[str] | None] = {
    "Overview": {"Total budget", "Contingency %", "Period type", "T1 start date", "Report date"},
    "Resources": {"Resource Name", "Type", "Cost Mode", "Rate"},
    "Resource map": {"Alloc ID", "Resource Name"},   # plus T columns; Task ID is not needed
    "Costs": {"Date", "Amount", "Status", "Resource Name", "Cost Class", "Hours"},
    "Budget Log": None,
    "raw-actuals": None,
}


def money(x: float | None) -> float | None:
    return None if x is None else round(x + 0.0, MONEY_DP)


def frac(x: float | None) -> float | None:
    return None if x is None else round(x, PCT_DP)


def blocking(findings: list[Finding], depends_on: dict[str, set[str] | None]) -> list[Finding]:
    out = []
    for f in findings:
        if f.severity is not Severity.ERROR or f.sheet not in depends_on:
            continue
        fields = depends_on[f.sheet]
        if fields is None or f.field is None or f.field in fields or (
                f.field.startswith("T") and f.field[1:].isdigit()):
            out.append(f)
    return out


BUDGET_VALUE_KEYS = (
    "total_budget", "budget_log_envelope", "planned", "planned_hours", "contingency",
    "planned_with_contingency", "headroom", "actual", "committed", "consumed", "remaining",
    "forecast_rows_total", "actual_by_class", "distribution_by_type", "distribution_by_resource",
    "reconciliation", "reconciliation_reason", "planned_pct_of_total",
    "planned_with_contingency_pct_of_total", "planned_pct_reason", "basis")


def _blocked(reason: str, found: list[Finding], keys: tuple[str, ...]) -> dict[str, Any]:
    """A block that cannot be computed keeps every key, valued null (contract: never absent)."""
    d: dict[str, Any] = {"available": False, "reason": reason,
                         "blocking_findings": [{"code": f.code, "sheet": f.sheet, "row": f.row,
                                                "field": f.field} for f in found]}
    d.update({k: None for k in keys})
    return d


def project_block(p: LoadedProject, as_of: date | None, currency: str | None,
                  currency_source: str | None) -> dict[str, Any]:
    ov = p.validation.overview
    cal = p.validation.calendar
    start, end = ov.get("start_date"), ov.get("end_date")
    periods_total = periods_elapsed = None
    if cal and start and end:
        first = cal.period_of(start)
        periods_total = cal.period_of(end) - first + 1
        if as_of:
            periods_elapsed = min(max(cal.elapsed(as_of) - (first - 1), 0), periods_total)
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    return {
        "sap_code": ov.get("sap_code"), "name": ov.get("name"),
        "description": ov.get("description"),
        "start_date": iso(start), "end_date": iso(end), "report_date": iso(ov.get("report_date")),
        "period_type": ov.get("period_type"), "t1_start": iso(ov.get("t1_start")),
        "hours_per_week": ov.get("hours_per_week"), "weeks_per_period": ov.get("weeks_per_period"),
        "periods_total": periods_total, "periods_elapsed": periods_elapsed,
        "total_budget": money(ov.get("total_budget")),
        "contingency_pct": frac(ov.get("contingency_pct")),
        "currency": currency, "currency_source": currency_source,
        "currency_reason": None if currency else "NOT_SET",
        "time_elapsed_pct": frac(_time_elapsed(start, end, as_of)),
        "time_elapsed_pct_periods": frac(periods_elapsed / periods_total)
        if periods_elapsed is not None and periods_total else None,
        "time_elapsed_reason": None if _time_elapsed(start, end, as_of) is not None else (
            "NO_AS_OF" if as_of is None else "NO_PERIODS"),
    }


def _time_elapsed(start: date | None, end: date | None, as_of: date | None) -> float | None:
    """Share of the project's calendar days elapsed at as_of, both ends inclusive, in 0..1."""
    if not (start and end and as_of) or end < start:
        return None
    days = (end - start).days + 1
    return min(max((as_of - start).days + 1, 0), days) / days


def _dist(row: DistributionRow, key_name: str) -> dict[str, Any]:
    d = {key_name: row.key}
    if key_name == "resource":
        d["type"] = row.type
    d.update({
        "cost_mode": row.cost_mode,
        "planned": money(row.planned), "planned_hours": round(row.planned_hours, HOURS_DP),
        "planned_pct": frac(row.planned_pct),
        "actual": money(row.actual), "committed": money(row.committed),
        "actual_hours": round(row.actual_hours, HOURS_DP),
    })
    return d


def budget_inputs(p: LoadedProject) -> tuple[dict[str, Resource], list[MoneyLine], list[BudgetEntry]]:
    t = p.validation.tables
    resources = {}
    if RESOURCES.table in t:
        for _, v in t[RESOURCES.table].rows:
            if v.get("Resource Name"):
                name = str(v["Resource Name"])
                resources[name] = Resource(name, v.get("Type"), v.get("Cost Mode"))
    lines = [MoneyLine(a.line.date, a.line.status, a.amount, a.line.resource, a.line.cost_class,
                       a.hours) for a in p.actuals.lines]
    entries = []
    if BUDGET_LOG.table in t:
        for _, v in t[BUDGET_LOG.table].rows:
            amount = as_number(v.get("Amount"))
            if amount is not None:
                entries.append(BudgetEntry(as_date(v.get("Date")), str(v.get("Entry Type")), amount))
    return resources, lines, entries


def budget_block(p: LoadedProject, as_of: date | None) -> dict[str, Any]:
    found = blocking(p.findings, BUDGET_DEPENDS_ON)
    ov = p.validation.overview
    if found or ov.get("total_budget") is None:
        return _blocked("VALIDATION_ERROR", found, BUDGET_VALUE_KEYS)
    resources, lines, entries = budget_inputs(p)
    b: Budget = compute_budget(ov["total_budget"], ov.get("contingency_pct"),
                               p.validation.allocations, resources, lines, entries, as_of)
    rec = b.reconciliation
    return {
        "available": True, "reason": None, "blocking_findings": [],
        "total_budget": money(b.total_budget),
        "budget_log_envelope": money(b.budget_log_envelope),
        "planned": money(b.planned), "planned_hours": round(b.planned_hours, HOURS_DP),
        "contingency": money(b.contingency),
        "planned_with_contingency": money(b.planned_with_contingency),
        "headroom": money(b.headroom),
        "actual": money(b.actual), "committed": money(b.committed),
        "consumed": money(b.consumed), "remaining": money(b.remaining),
        "forecast_rows_total": money(b.forecast),
        "actual_by_class": {k: money(v) for k, v in b.actual_by_class.items()},
        "distribution_by_type": [_dist(r, "type") for r in b.by_type],
        "distribution_by_resource": [_dist(r, "resource") for r in b.by_resource],
        "reconciliation": None if rec is None else {
            "as_of": rec.entry_date.isoformat(),
            "reported_balance": money(rec.reported_balance),
            "ledger_balance_net_of_commitments": money(rec.ledger_balance_net_of_commitments),
            "drift_net_of_commitments": money(rec.drift_net_of_commitments),
            "ledger_balance_actuals_only": money(rec.ledger_balance_actuals_only),
            "drift_actuals_only": money(rec.drift_actuals_only),
        },
        "reconciliation_reason": None if rec else "NO_REPORTED_BALANCE",
        "planned_pct_of_total": frac(b.planned / b.total_budget) if b.total_budget else None,
        "planned_with_contingency_pct_of_total":
            frac(b.planned_with_contingency / b.total_budget) if b.total_budget else None,
        "planned_pct_reason": None if b.total_budget else "NO_BUDGET",
        "basis": {
            "as_of": as_of.isoformat() if as_of else None,
            "envelope_source": "Overview Total budget",
            "planned_source": "Resource map T columns x Resources rates (lumpsum T cells are currency)",
            "statuses": {"actual": ["Actual"], "committed": ["Committed"],
                         "consumed": ["Actual", "Committed"], "forecast_rows_total": ["Forecast"]},
            "remaining": "total_budget - consumed",
            "headroom": "total_budget - planned - contingency",
            "planned_pct_of_total": "planned / total_budget; "
                                    "planned_with_contingency_pct_of_total adds contingency",
            "lines_after_as_of_excluded": b.lines_after_as_of,
            "no_resource_row": "Actual and committed lines without a known resource "
                               "(project-level classes, unknown employees) are grouped in the row "
                               "whose resource and type are null.",
            "reconciliation": "Latest Reported Balance on or before as_of, against the ledger up "
                              "to that entry's date, with and without commitments.",
        },
    }


BURN_VALUE_KEYS = ("required_linear_per_period", "required_linear_reason",
                   "required_to_go_per_period", "required_to_go_reason", "periods_total",
                   "periods_elapsed", "periods_remaining", "basis")


def burn_block(project: dict[str, Any], budget: dict[str, Any]) -> dict[str, Any]:
    """Exercise 2. Depends on exactly the budget's inputs, so it shares its gating."""
    if not budget["available"]:
        d = {"available": False, "reason": budget["reason"],
             "blocking_findings": budget["blocking_findings"]}
        d.update({k: None for k in BURN_VALUE_KEYS})
        return d
    r = required_burn(budget["total_budget"], budget["consumed"], project["periods_total"],
                      project["periods_elapsed"])
    return {
        "available": True, "reason": None, "blocking_findings": [],
        "required_linear_per_period": money(r.required_linear_per_period),
        "required_linear_reason": r.required_linear_reason,
        "required_to_go_per_period": money(r.required_to_go_per_period),
        "required_to_go_reason": r.required_to_go_reason,
        "periods_total": project["periods_total"],
        "periods_elapsed": project["periods_elapsed"],
        "periods_remaining": r.periods_remaining,
        "basis": {
            "period_type": project["period_type"],
            "required_linear_per_period": "total_budget / periods_total",
            "required_to_go_per_period": "(total_budget - consumed) / (periods_total - periods_elapsed)",
            "consumed_statuses": ["Actual", "Committed"],
            "periods_elapsed": "whole project periods ended on or before as_of",
            "envelope": "Overview Total budget (not planned cost)",
        },
    }


ACTUAL_BURN_KEYS = ("trailing_n", "actual_to_date", "committed_to_date", "consumed_to_date",
                    "actual_before_start", "actual_undated", "periods_elapsed",
                    "actual_linear_per_period", "actual_linear_reason",
                    "actual_trailing_per_period", "actual_trailing_reason",
                    "vs_required_linear", "vs_required_to_go", "series", "basis")


def actual_burn_block(p: LoadedProject, project: dict[str, Any], budget: dict[str, Any],
                      burn: dict[str, Any], as_of: date | None, trailing_n: int = 3,
                      tolerance: float = 0.10) -> dict[str, Any]:
    """Exercise 5. Same inputs as the budget, so the same gating."""
    if not budget["available"]:
        d = {"available": False, "reason": budget["reason"],
             "blocking_findings": budget["blocking_findings"]}
        d.update({k: None for k in ACTUAL_BURN_KEYS})
        return d
    cal = p.validation.calendar
    ov = p.validation.overview
    planned: dict[int, float] = {}
    for a in p.validation.allocations:
        for n, c in a.cost_by_period.items():
            planned[n] = planned.get(n, 0.0) + c
    lines = [BurnLine(a.line.date, a.period, a.line.status, a.amount) for a in p.actuals.lines
             if as_of is None or a.line.date is None or a.line.date <= as_of]
    lines_after = sum(1 for a in p.actuals.lines
                      if as_of is not None and a.line.date is not None and a.line.date > as_of)
    elapsed_t = cal.elapsed(as_of) if cal and as_of else 0
    start_d, end_d = ov.get("start_date"), ov.get("end_date")
    start_p = cal.period_of(start_d) if cal and start_d else 1
    end_p = cal.period_of(end_d) if cal and end_d else None
    dated = [l.period for l in lines if l.period is not None]
    firsts = [start_p, min(planned, default=start_p), min(dated, default=start_p)]
    lasts = [max(planned, default=start_p), max(dated, default=start_p)]
    if end_p is not None:
        lasts.append(end_p)
    if cal and as_of:
        cur = cal.period_of(as_of)
        lasts.append(min(cur, end_p) if end_p is not None else cur)
    ab = actual_burn(lines, planned, elapsed_t, project["periods_elapsed"], max(lasts),
                     as_of, trailing_n, cal.period_of(as_of) if cal and as_of else None,
                     first_period=min(firsts))
    ab.lines_after_as_of = lines_after
    start = lambda n: cal.start(n).isoformat() if cal else None  # noqa: E731
    n_t = max(p.validation.t_columns, default=0)

    def vs(rate, required):
        diff, pct, state = variance(rate, required, tolerance)
        return {"actual_per_period": money(rate), "required_per_period": required,
                "difference": money(diff), "difference_pct": frac(pct), "state": state}

    total, periods_total = budget["total_budget"], project["periods_total"]
    linear = burn["required_linear_per_period"]
    to_go = burn["required_to_go_per_period"]
    elapsed_pp = project["periods_elapsed"]
    consumed = ab.actual_to_date + ab.committed_to_date
    prev = None
    series = []
    cum_req = 0.0
    for r in ab.series:
        pp = r.period - start_p + 1
        in_project = periods_total is not None and 1 <= pp <= periods_total
        req = linear if in_project and linear is not None else 0.0
        cum_req += req
        if (to_go is None or elapsed_pp is None or periods_total is None
                or not elapsed_pp <= pp <= periods_total):
            cum_to_go = None
        else:
            cum_to_go = consumed + to_go * (pp - elapsed_pp)
        change = None if prev is None or r.in_future else r.actual - prev
        series.append({
            "period": r.period, "project_period": pp, "period_start": start(r.period),
            "in_project": in_project, "in_plan": 1 <= r.period <= n_t,
            "complete": r.complete, "in_future": r.in_future,
            "planned": money(r.planned), "actual": money(r.actual),
            "committed": money(r.committed),
            "required": money(req),
            "actual_change": money(change),
            "actual_change_pct": frac(change / prev) if change is not None and prev else None,
            "cum_planned": money(r.cum_planned), "cum_actual": money(r.cum_actual),
            "cum_consumed": money(r.cum_consumed),
            "cum_required": money(cum_req if linear is not None else None),
            "cum_required_to_go": money(cum_to_go),
        })
        if not r.in_future:
            prev = r.actual
    return {
        "available": True, "reason": None, "blocking_findings": [],
        "trailing_n": trailing_n,
        "actual_to_date": money(ab.actual_to_date),
        "committed_to_date": money(ab.committed_to_date),
        "consumed_to_date": money(consumed),
        "actual_before_start": money(ab.before_start), "actual_undated": money(ab.undated),
        "periods_elapsed": ab.periods_elapsed,
        "actual_linear_per_period": money(ab.linear_rate),
        "actual_linear_reason": ab.linear_reason,
        "actual_trailing_per_period": money(ab.trailing_rate),
        "actual_trailing_reason": ab.trailing_reason,
        "vs_required_linear": vs(ab.linear_rate, linear),
        "vs_required_to_go": vs(ab.trailing_rate, to_go),
        "series": series,
        "basis": {
            "as_of": as_of.isoformat() if as_of else None,
            "rates": "Actual lines only: Committed consumes budget but does not raise the rate",
            "actual_linear_per_period": "actual to date / periods elapsed (whole project periods)",
            "actual_trailing_per_period": "actual in the last trailing_n complete periods / "
                                          "trailing_n",
            "vs_required_linear": "actual linear rate against required_linear_per_period",
            "vs_required_to_go": "trailing rate (the current pace) against "
                                 "required_to_go_per_period (the pace needed from now)",
            "state": "on when the actual rate is within state_tolerance of required "
                     "(|actual / required - 1| <= state_tolerance), else over or under; "
                     "difference = actual - required",
            "state_tolerance": tolerance,
            "series": "every period from the project's first to its last, extended to cover "
                      "any plan or actual outside those dates. period = T number (0 or below "
                      "before T1); project_period = 1 for the period holding the Start date "
                      "(the count of periods_elapsed); in_project = between Start and End; "
                      "in_plan = covered by the T columns. planned from the Resource map, "
                      "actual and committed by line date; cum_consumed = cumulative actual + "
                      "committed. complete = ended by as_of; in_future = starts after as_of",
            "required": "required_linear_per_period in every project period, 0 outside; "
                        "cum_required reaches total_budget in the last project period",
            "cum_required_to_go": "from the period at periods_elapsed: consumed to date + "
                                  "required_to_go_per_period x project periods since; null "
                                  "before. Reaches total_budget at the end date",
            "actual_change": "actual minus the previous period's actual; null for the first "
                             "period and future periods",
            "actual_before_start": "dated before the series' first period; included in "
                                   "cum_actual from the first period",
            "actual_undated": "no date; in the totals, not in the series",
            "lines_after_as_of_excluded": ab.lines_after_as_of,
        },
    }


CAPACITY_DEPENDS_ON: dict[str, set[str] | None] = {
    "Overview": {"Hours per week", "Weeks per period", "Period type", "T1 start date"},
    "Resources": {"Resource Name", "Type", "Cost Mode", "Max FTE"},
    "Resource map": {"Alloc ID", "Resource Name"},
}
CAPACITY_VALUE_KEYS = ("period_hours", "by_period", "by_resource", "excluded_lumpsum_resources",
                       "resources_without_availability", "overallocated_resources", "basis")


def capacity_block(p: LoadedProject) -> dict[str, Any]:
    """Exercise 4, per project."""
    ov = p.validation.overview
    found = blocking(p.findings, CAPACITY_DEPENDS_ON)
    if found or ov.get("hours_per_week") is None or ov.get("weeks_per_period") is None:
        return _blocked("VALIDATION_ERROR", found, CAPACITY_VALUE_KEYS)
    resources = {}
    if RESOURCES.table in p.validation.tables:
        for _, v in p.validation.tables[RESOURCES.table].rows:
            if v.get("Resource Name"):
                name = str(v["Resource Name"])
                resources[name] = CapacityResource(name, v.get("Type"), v.get("Cost Mode"),
                                                   as_number(v.get("Max FTE")))
    cap = compute_capacity(p.validation.allocations, resources, ov["hours_per_week"],
                           ov["weeks_per_period"])
    cal = p.validation.calendar
    start = lambda n: cal.start(n).isoformat() if cal else None  # noqa: E731
    f3 = lambda x: None if x is None else round(x, 3)  # noqa: E731

    def load(pl):
        return {"period": pl.period, "period_start": start(pl.period),
                "hours": round(pl.hours, HOURS_DP), "fte": f3(pl.fte),
                "available_hours": None if pl.available_hours is None else round(pl.available_hours, HOURS_DP),
                "utilisation_pct": frac(pl.utilisation), "overallocated": pl.over}

    by_resource = []
    for rc in cap.resources:
        peak = rc.peak
        by_resource.append({
            "resource": rc.resource.name, "type": rc.resource.type,
            "cost_mode": rc.resource.cost_mode, "unit": rc.unit,
            "max_fte": rc.resource.max_fte,
            "max_fte_reason": None if rc.availability_known else "NO_AVAILABILITY",
            "planned_hours": round(rc.planned_hours, HOURS_DP), "periods_used": rc.periods_used,
            "average_fte": f3(rc.average_fte),
            "peak_period": peak.period if peak else None,
            "peak_hours": round(peak.hours, HOURS_DP) if peak else None,
            "peak_fte": f3(peak.fte) if peak else None,
            "peak_utilisation_pct": frac(peak.utilisation) if peak else None,
            "overallocated": bool(rc.overallocated),
            "overallocated_periods": [pl.period for pl in rc.overallocated],
            "by_period": [load(pl) for pl in rc.by_period],
        })
    people = cap.people_by_period()
    instruments = cap.instrument_hours_by_period()
    periods = sorted(set(people) | set(instruments))
    return {
        "available": True, "reason": None, "blocking_findings": [],
        "period_hours": round(cap.period_hours, HOURS_DP),
        "by_period": [{"period": n, "period_start": start(n),
                       "people_hours": round(people.get(n, (0, 0))[0], HOURS_DP),
                       "people_fte": f3(people.get(n, (0, 0))[1]),
                       "instrument_hours": round(instruments.get(n, 0.0), HOURS_DP)}
                      for n in periods],
        "by_resource": by_resource,
        "excluded_lumpsum_resources": cap.excluded_lumpsum,
        "resources_without_availability": [r["resource"] for r in by_resource
                                           if r["max_fte_reason"]],
        "overallocated_resources": [r["resource"] for r in by_resource if r["overallocated"]],
        "basis": {
            "period_hours": "weeks_per_period x hours_per_week (flat; no holidays or part-time)",
            "fte": "planned hours in the period / period_hours; People only",
            "availability": "Max FTE x period_hours. Max FTE is the ceiling on this project; for "
                            "instruments it is read as availability (1 = a full working week)",
            "utilisation_pct": "planned hours / available hours; above 1 is over-allocated",
            "overallocation": "judged per period, never on the average",
            "average_fte": "Excel's Capacity FTE: planned hours / (periods used x period_hours)",
            "lumpsum": "Lumpsum resources consume no capacity and are only listed",
            "scope": "this project only; cross-project load comes with the portfolio",
        },
    }


PROGRESS_DEPENDS_ON: dict[str, set[str] | None] = {
    **BUDGET_DEPENDS_ON,
    "Resource map": {"Alloc ID", "Resource Name", "Task ID"},
    "Costs": BUDGET_DEPENDS_ON["Costs"] | {"Task ID"},
    "WBS": {"Task ID", "Start Date", "End Date", "% Complete"},
}
PROGRESS_VALUE_KEYS = (
    "weighting", "blank_pct", "budget_progress", "value_progress", "effort_progress",
    "effort_progress_people", "schedule_progress", "unweighted_mean_pct", "cpi", "cpi_tasks_only",
    "earned_value", "actual_cost", "actual_cost_on_tasks", "consumed", "planned_hours",
    "actual_hours", "planned_hours_people", "actual_hours_people", "excluded_tasks", "tasks",
    "budget_progress_actual", "budget_progress_committed", "budget_progress_committed_stale",
    "budget_progress_reason", "value_progress_reason", "effort_progress_reason",
    "effort_progress_people_reason", "schedule_progress_reason", "cpi_reason",
    "cpi_tasks_only_reason", "comparisons", "basis")


def _r(x: float | None, dp: int) -> float | None:
    return None if x is None else round(x, dp)


def _stale_committed(p: LoadedProject, as_of: date | None) -> float:
    """Committed amounts on references flagged COMMITMENT_STALE."""
    stale = [f for f in p.findings if f.code == "COMMITMENT_STALE"]
    refs = {str(f.value) for f in stale if f.value is not None}
    rows = {f.row for f in stale}
    total = 0.0
    for a in p.actuals.lines:
        ln = a.line
        if ln.status != "Committed" or (as_of and ln.date and ln.date > as_of):
            continue
        if (ln.reference and str(ln.reference) in refs) or (
                not ln.reference and ln.sheet == "Costs" and ln.row in rows):
            total += a.amount
    return total


def progress_block(p: LoadedProject, as_of: date | None, blank_pct: str = "exclude",
                   on_track: float = COMPARISON_ON_TRACK, breach: float = COMPARISON_BREACH
                   ) -> tuple[dict[str, Any], list[Finding]]:
    """Exercise 6. Returns the block and the tautology-check findings (warnings)."""
    ov = p.validation.overview
    found = blocking(p.findings, PROGRESS_DEPENDS_ON)
    if found or ov.get("total_budget") is None or WBS.table not in p.validation.tables:
        return _blocked("VALIDATION_ERROR", found, PROGRESS_VALUE_KEYS), []
    tasks, rows = [], {}
    for row, v in p.validation.tables[WBS.table].rows:
        if not v.get("Task ID"):
            continue
        tid = str(v["Task ID"])
        rows[tid] = row
        tasks.append(TaskInput(tid, None if v.get("WBS Code") is None else str(v["WBS Code"]),
                               v.get("Task"), as_date(v.get("Start Date")),
                               as_date(v.get("End Date")), as_number(v.get("% Complete"))))
    resources, _, _ = budget_inputs(p)
    types = {name: r.type for name, r in resources.items()}
    lines = [LedgerLine(a.line.date, a.line.status, a.amount, a.hours, a.task_id,
                        types.get(a.line.resource or "")) for a in p.actuals.lines]
    pr = compute_progress(tasks, p.validation.allocations, types, lines, ov["total_budget"],
                          as_of, blank_pct)

    extra = []
    for sig in tracking_signals(pr):
        what = "hours spent / planned hours" if sig.code == "PCT_TRACKS_EFFORT" \
            else "actual cost / planned cost"
        extra.append(Finding(Severity.WARNING, sig.code, WBS.sheet, None, "% Complete",
                             ", ".join(sig.matching),
                             f"% Complete is within {TRACK_TOLERANCE * 100:g} percentage points of {what} on "
                             f"{len(sig.matching)} of {sig.compared} tasks. If it is being set "
                             f"from that ratio, the comparison it feeds is a tautology."))

    def task(t):
        return {
            "task_id": t.task.task_id, "wbs_code": t.task.wbs_code, "name": t.task.name,
            "row": rows[t.task.task_id],
            "start_date": t.task.start.isoformat() if t.task.start else None,
            "end_date": t.task.end.isoformat() if t.task.end else None,
            "duration_days": t.duration_days,
            "pct_complete": frac(t.task.pct),
            "pct_reason": None if t.task.pct is not None else "NOT_ASSESSED",
            "planned_cost": money(t.planned_cost),
            "planned_hours": round(t.planned_hours, HOURS_DP),
            "earned_value": money(t.earned_value),
            "actual_cost": money(t.actual_cost), "committed": money(t.committed),
            "actual_hours": round(t.actual_hours, HOURS_DP),
            "effort_progress": frac(t.effort_progress),
            "cpi": _r(t.cpi, 4),
            "cpi_reason": None if t.cpi is not None else (
                "NOT_ASSESSED" if t.earned_value is None else "NO_ACTUAL_COST"),
            "budget_progress": frac((t.actual_cost + t.committed) / t.planned_cost)
            if t.planned_cost else None,
            "budget_progress_reason": None if t.planned_cost else "NO_PLANNED_COST",
        }

    reasons = measure_reasons(pr)
    measures = {"value": pr.value_progress, "budget": pr.budget_progress,
                "effort": pr.effort_progress, "schedule": pr.schedule_progress}
    comparisons = []
    for a_, b_, independent, meaning in COMPARISON_PAIRS:
        va, vb = measures[a_], measures[b_]
        gap = None if va is None or vb is None else va - vb
        comparisons.append({
            "pair": f"{a_}-{b_}", "a": f"{a_}_progress", "b": f"{b_}_progress",
            "gap_pct": frac(gap), "status": gap_status(gap, on_track, breach),
            "reason": None if gap is not None else (reasons[f"{a_}_progress"]
                                                     or reasons[f"{b_}_progress"]),
            "independent": independent, "meaning": meaning,
        })
    tb = ov["total_budget"]
    committed = pr.consumed - pr.actual_cost
    stale = _stale_committed(p, as_of)

    block = {
        "available": True, "reason": None, "blocking_findings": [],
        "weighting": "cost", "blank_pct": blank_pct,
        "budget_progress": frac(pr.budget_progress),
        "budget_progress_actual": frac(pr.actual_cost / tb) if tb else None,
        "budget_progress_committed": frac(committed / tb) if tb else None,
        "budget_progress_committed_stale": frac(stale / tb) if tb else None,
        "value_progress": frac(pr.value_progress),
        "effort_progress": frac(pr.effort_progress),
        "effort_progress_people": frac(pr.effort_progress_people),
        "schedule_progress": frac(pr.schedule_progress),
        "unweighted_mean_pct": frac(pr.unweighted_mean_pct),
        "cpi": _r(pr.cpi, 4), "cpi_tasks_only": _r(pr.cpi_tasks_only, 4),
        **{f"{k}_reason": v for k, v in reasons.items()},
        "comparisons": comparisons,
        "earned_value": money(pr.earned_value),
        "actual_cost": money(pr.actual_cost),
        "actual_cost_on_tasks": money(pr.actual_cost_on_tasks),
        "consumed": money(pr.consumed),
        "planned_hours": round(pr.planned_hours, HOURS_DP),
        "actual_hours": round(pr.actual_hours, HOURS_DP),
        "planned_hours_people": round(pr.planned_hours_people, HOURS_DP),
        "actual_hours_people": round(pr.actual_hours_people, HOURS_DP),
        "excluded_tasks": pr.excluded_tasks,
        "tasks": [task(t) for t in pr.tasks],
        "basis": {
            "as_of": as_of.isoformat() if as_of else None,
            "independent_inputs": "Only two: the Costs ledger (budget, effort) and the human "
                                  "% Complete in WBS (value, schedule). Value and schedule share "
                                  "an input; their agreement is not corroboration. The "
                                  "informative comparisons are value vs budget and value vs effort.",
            "budget_progress": "(Actual + Committed, all lines) / Overview Total budget; "
                               "budget_progress_actual and _committed split it; "
                               "_committed_stale is the part on commitments flagged "
                               "COMMITMENT_STALE",
            "reasons": "<measure>_reason says why a measure is null; null when it has a value",
            "comparisons": "gap_pct = a - b in fraction points (value - budget < 0: money "
                           "ahead of value). status is symmetric on |gap|: on_track up to "
                           f"{on_track:g}, attention up to {breach:g}, breach above. "
                           "independent = false when both measures rest on % Complete",
            "comparison_thresholds": {"on_track": on_track, "breach": breach},
            "task_budget_progress": "(task actual + committed) / task planned cost; task "
                                    "costs only, project-level classes stay out",
            "value_progress": "sum(pct x planned_cost) / sum(planned_cost), over assessed tasks",
            "effort_progress": "Actual hours, every hourly resource (people and equipment) / "
                               "planned hours from the Resource map; effort_progress_people "
                               "counts People resources only",
            "schedule_progress": "sum(duration x pct) / sum(duration); duration is "
                                 "End - Start + 1 calendar days (inclusive; the workbook omits "
                                 "the + 1)",
            "unweighted_mean_pct": "plain mean of % Complete, shown only to compare; not a measure",
            "cpi": "earned_value / every Actual line (project-level classes included); null "
                   "when actual cost is 0",
            "cpi_tasks_only": "earned_value / Actual lines assigned to a WBS task",
            "task_cpi": "task earned value / Actual lines assigned to that task",
            "blank_pct": "exclude: a blank % Complete is not assessed and the task drops out "
                         "of value, schedule and earned value (its costs still count in budget, "
                         "effort and CPI). zero: blank counts as 0%",
            "lumpsum": "Lumpsum allocations earn value on the task's % Complete",
            "pct_source": "WBS % Complete is authoritative; the Deliverables % is informational",
            "zero_planned_cost": "a task with no planned cost has no weight in value progress "
                                 "(see ZERO_COST_TASK)",
            "lines_after_as_of_excluded": pr.lines_after_as_of,
        },
    }
    return block, extra


REQUIRED_VALUE_KEYS = (
    "blended_rate", "blended_rate_people", "blended_rate_other", "planned_hours",
    "planned_people_hours", "planned_hourly_cost", "planned_lumpsum", "lumpsum_to_come",
    "period_hours", "team_max_fte", "team_max_fte_reason", "planned_people_fte", "whole_project",
    "to_go", "basis")


def required_capacity_block(p: LoadedProject, project: dict[str, Any], budget: dict[str, Any],
                            capacity: dict[str, Any], as_of: date | None) -> dict[str, Any]:
    """Exercise 3. Needs both the budget's and the capacity's inputs."""
    if not budget["available"] or not capacity["available"]:
        seen, found = set(), []
        for f in budget["blocking_findings"] + capacity["blocking_findings"]:
            key = tuple(f.values())
            if key not in seen:
                seen.add(key)
                found.append(f)
        d = {"available": False, "reason": "VALIDATION_ERROR", "blocking_findings": found}
        d.update({k: None for k in REQUIRED_VALUE_KEYS})
        return d
    types, max_fte = {}, {}
    for _, v in p.validation.tables[RESOURCES.table].rows:
        if v.get("Resource Name"):
            types[str(v["Resource Name"])] = v.get("Type")
            max_fte[str(v["Resource Name"])] = as_number(v.get("Max FTE"))
    consumed_by: dict[str, float] = {}
    for a in p.actuals.lines:
        if a.line.status in ("Actual", "Committed") and a.line.resource and (
                as_of is None or a.line.date is None or a.line.date <= as_of):
            consumed_by[a.line.resource] = consumed_by.get(a.line.resource, 0.0) + a.amount
    rc = required_capacity(budget["total_budget"], budget["consumed"], p.validation.allocations,
                           types, max_fte, consumed_by, project["periods_total"],
                           project["periods_elapsed"], capacity["period_hours"])
    h = lambda x: None if x is None else round(x, HOURS_DP)  # noqa: E731
    f3 = lambda x: None if x is None else round(x, 3)  # noqa: E731

    def sl(s: RequiredSlice) -> dict[str, Any]:
        return {"envelope": money(s.envelope), "required_hours": h(s.hours),
                "required_people_hours": h(s.people_hours),
                "required_other_hours": h(s.other_hours),
                "required_people_fte": f3(s.people_fte), "periods": s.periods,
                "reason": s.reason}

    return {
        "available": True, "reason": None, "blocking_findings": [],
        "blended_rate": money(rc.blended_rate),
        "blended_rate_people": money(rc.blended_rate_people),
        "blended_rate_other": money(rc.blended_rate_other),
        "planned_hours": h(rc.planned_hours), "planned_people_hours": h(rc.planned_people_hours),
        "planned_hourly_cost": money(rc.planned_hourly_cost),
        "planned_lumpsum": money(rc.planned_lumpsum),
        "lumpsum_to_come": money(rc.lumpsum_to_come),
        "period_hours": capacity["period_hours"],
        "team_max_fte": f3(rc.team_max_fte),
        "team_max_fte_reason": None if rc.team_max_fte is not None else "NO_AVAILABILITY",
        "planned_people_fte": f3(rc.planned_people_fte),
        "whole_project": sl(rc.whole), "to_go": sl(rc.to_go),
        "basis": {
            "blended_rate": "planned hourly cost / planned hours, hourly resources only (people "
                            "and equipment); _people and _other split it",
            "whole_project.envelope": "total_budget - planned lumpsum cost (fixed-price items "
                                      "buy no hours); contingency is not held back",
            "to_go.envelope": "total_budget - consumed (Actual + Committed) - lumpsum still to "
                              "come (planned lumpsum not yet consumed, per resource)",
            "required_hours": "envelope / blended_rate, split between people and other hourly "
                              "resources in the plan's hour mix",
            "required_people_fte": "required people hours / (periods x period_hours), an "
                                   "average over the slice",
            "team_max_fte": "sum of Max FTE of the People allocated on this project; compare "
                            "with required_people_fte to see whether the budget is deliverable "
                            "with this team",
            "planned_people_fte": "the plan's own average people FTE over the whole project",
        },
    }


DELIVERABLES_DEPENDS_ON: dict[str, set[str] | None] = {
    "Deliverables": {"Kind", "Baseline Date", "Forecast Date", "Actual Date", "Status",
                     "% Complete"},
}
EVENTS_DEPENDS_ON: dict[str, set[str] | None] = {
    "Events": {"Event ID", "Start Date", "End Date", "Event Type", "Status"},
}
LIST_KEYS = ("items", "basis")


def _s(v: Any) -> str | None:
    return None if v is None or v == "" else str(v)


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def deliverable_inputs(p: LoadedProject) -> list[DeliverableInput]:
    t = p.validation.tables.get(DELIVERABLES.table)
    out = []
    for row, v in (t.rows if t else []):
        if v.get("Deliverable ID"):
            out.append(DeliverableInput(
                str(v["Deliverable ID"]), row, _s(v.get("Code")), _s(v.get("Name")),
                _s(v.get("Kind")), _s(v.get("Nature")), _s(v.get("Task ID")),
                as_date(v.get("Baseline Date")), as_date(v.get("Forecast Date")),
                as_date(v.get("Actual Date")), _s(v.get("Status")), as_number(v.get("% Complete")),
                _s(v.get("Responsible"))))
    return out


def event_inputs(p: LoadedProject) -> list[EventInput]:
    t = p.validation.tables.get(EVENTS.table)
    out = []
    for row, v in (t.rows if t else []):
        if v.get("Event ID"):
            out.append(EventInput(
                str(v["Event ID"]), row, as_date(v.get("Start Date")), as_date(v.get("End Date")),
                _s(v.get("Event Type")), _s(v.get("Title")), _s(v.get("Location")),
                _s(v.get("Mode")), _s(v.get("Owner")), _s(v.get("Linked Deliverable")),
                _s(v.get("Status"))))
    return out


def deliverables_block(p: LoadedProject, as_of: date | None, due_soon_days: int = 30
                       ) -> dict[str, Any]:
    found = blocking(p.findings, DELIVERABLES_DEPENDS_ON)
    if found:
        return _blocked("VALIDATION_ERROR", found, LIST_KEYS)
    items = []
    for d in deliverable_inputs(p):
        items.append({
            "id": d.id, "row": d.row, "code": d.code, "name": d.name, "kind": d.kind,
            "nature": d.nature, "task_id": d.task_id,
            "baseline_date": _iso(d.baseline), "forecast_date": _iso(d.forecast),
            "actual_date": _iso(d.actual), "due_date": _iso(due_date(d)),
            "variance_days": variance_days(d), "status": d.status, "pct_complete": frac(d.pct),
            "days_to_due": days_to(due_date(d), as_of),
            "flag": flag(d, as_of, due_soon_days), "responsible": d.responsible,
        })
    return {
        "available": True, "reason": None, "blocking_findings": [], "items": items,
        "basis": {
            "as_of": _iso(as_of), "due_soon_days": due_soon_days,
            "due_date": "Forecast Date if set, else Baseline Date (Baseline is contractual)",
            "variance_days": "Actual - Baseline, else Forecast - Baseline; positive is late",
            "flag": "DONE if Actual Date is set; CANCELLED if Status is Cancelled; NO DATE "
                    "without a due date; OVERDUE before as_of; DUE SOON within due_soon_days; "
                    "else OK. Recomputed against as_of, not Excel's cached Report date. "
                    "CANCELLED is pmkit's addition; Excel would show OVERDUE",
            "pct_complete": "informational; WBS % Complete drives progress",
        },
    }


def events_block(p: LoadedProject, as_of: date | None) -> dict[str, Any]:
    found = blocking(p.findings, EVENTS_DEPENDS_ON)
    if found:
        return _blocked("VALIDATION_ERROR", found, LIST_KEYS)
    sap = p.validation.overview.get("sap_code")
    items = [{
        "id": e.id, "row": e.row, "project": sap, "start_date": _iso(e.start),
        "end_date": _iso(e.end), "type": e.type, "title": e.title, "location": e.location,
        "mode": e.mode, "owner": e.owner, "linked_deliverable": e.linked_deliverable,
        "status": e.status, "days_to_event": days_to(e.start, as_of),
    } for e in event_inputs(p)]
    return {
        "available": True, "reason": None, "blocking_findings": [], "items": items,
        "basis": {"as_of": _iso(as_of),
                  "project": "Overview SAP code (the key for merging events across projects)",
                  "days_to_event": "Start Date - as_of"},
    }


def calendar_block(p: LoadedProject, deliverables: dict[str, Any], events: dict[str, Any],
                   as_of: date | None, due_soon_days: int = 30) -> dict[str, Any]:
    """Deliverables and events on one timeline. A blocked source is left out and named."""
    dels = deliverable_inputs(p) if deliverables["available"] else []
    evs = event_inputs(p) if events["available"] else []
    sap = p.validation.overview.get("sap_code")
    items = [{
        "source": c.source, "project": sap, "id": c.id, "date": _iso(c.date),
        "end_date": _iso(c.end_date), "type": c.type, "title": c.title, "status": c.status,
        "flag": c.flag, "days_to_date": days_to(c.date, as_of),
    } for c in calendar(dels, evs, as_of, due_soon_days)]
    missing = [n for n, b in (("deliverables", deliverables), ("events", events))
               if not b["available"]]
    return {
        "available": True, "reason": None, "blocking_findings": [], "items": items,
        "sources_missing": missing,
        "basis": {"as_of": _iso(as_of),
                  "date": "deliverables: Actual Date if done, else due date; events: Start Date",
                  "order": "by date; undated items last, in sheet order",
                  "sources_missing": "blocks left out because they are unavailable"},
    }


FORECAST_KEYS = ("headline_method", "headline_reason", "confidence", "bac", "total_budget",
                 "actual_cost", "earned_value", "open_commitments", "eac", "etc", "vac",
                 "methods", "earned_schedule", "forecast_completion_date",
                 "completion_reason", "basis")


def _date_at(cal, periods: float):
    """The date ``periods`` (fractional) after the start of T1, as the last day reached."""
    from datetime import timedelta
    import math
    n = math.floor(periods)
    frac_ = periods - n
    if frac_ < 1e-9:
        return cal.end(n) if n >= 1 else cal.start(1)
    start, end = cal.start(n + 1), cal.end(n + 1)
    return start + timedelta(days=round(frac_ * ((end - start).days + 1)) - 1)


def forecast_block(p: LoadedProject, project: dict[str, Any], budget: dict[str, Any],
                   burn: dict[str, Any], progress: dict[str, Any], actual: dict[str, Any],
                   capacity: dict[str, Any], as_of: date | None, trailing_n: int = 3
                   ) -> dict[str, Any]:
    """Exercise 7. Needs the budget, progress and actual burn blocks."""
    if not (budget["available"] and progress["available"] and actual["available"]):
        seen, found = set(), []
        for b in (budget, progress):
            for f in b["blocking_findings"]:
                key = tuple(f.values())
                if key not in seen:
                    seen.add(key)
                    found.append(f)
        d = {"available": False, "reason": "VALIDATION_ERROR", "blocking_findings": found}
        d.update({k: None for k in FORECAST_KEYS})
        return d
    cal = p.validation.calendar
    elapsed_t = cal.elapsed(as_of) if cal and as_of else 0

    earned_hours = 0.0
    for t in progress["tasks"]:
        if t["earned_value"] is not None:
            earned_hours += (t["pct_complete"] or 0.0) * t["planned_hours"]
    hours_by_period: dict[int, float] = {}
    for a in p.actuals.lines:
        if (a.line.status == "Actual" and a.period and a.hours
                and (as_of is None or a.line.date is None or a.line.date <= as_of)):
            hours_by_period[a.period] = hours_by_period.get(a.period, 0.0) + a.hours
    trailing_hours = (sum(h for n, h in hours_by_period.items()
                          if elapsed_t - trailing_n < n <= elapsed_t) / trailing_n
                      if trailing_n > 0 and elapsed_t >= trailing_n else None)
    first = next((r["period"] for r in actual["series"] if r["actual"] > 0), None)
    with_actuals = 0 if first is None else max(elapsed_t - first + 1, 0)
    if actual["actual_before_start"]:
        with_actuals = max(with_actuals, elapsed_t)
    ph = progress["planned_hours"]
    inp = ForecastInputs(
        bac=budget["planned"], total_budget=budget["total_budget"],
        ac=progress["actual_cost"], ev=progress["earned_value"],
        open_commitments=progress["consumed"] - progress["actual_cost"],
        cpi=progress["cpi"], value_progress=progress["value_progress"],
        trailing_rate=actual["actual_trailing_per_period"], periods_with_actuals=with_actuals,
        periods_remaining=burn["periods_remaining"], planned_hours=ph,
        earned_hours=earned_hours, actual_hours=progress["actual_hours"],
        trailing_hours_rate=trailing_hours,
        people_share=progress["planned_hours_people"] / ph if ph else None,
        period_hours=capacity["period_hours"] if capacity["available"] else None)
    methods, headline, confidence = forecast_methods(inp)

    pv: dict[int, float] = {}
    for a in p.validation.allocations:
        for n, c in a.cost_by_period.items():
            pv[n] = pv.get(n, 0.0) + c
    at = None
    if cal and as_of:
        cur = cal.period_of(as_of)
        if cur >= 1:
            s0, e0 = cal.start(cur), cal.end(cur)
            at = (cur - 1) + ((as_of - s0).days + 1) / ((e0 - s0).days + 1)
        else:
            at = 0.0
    es = earned_schedule(pv, inp.ev, at)
    completion = _date_at(cal, es.ieac_t) if cal and es.ieac_t else None

    f2 = lambda x: None if x is None else round(x, 2)  # noqa: E731
    f3 = lambda x: None if x is None else round(x, 3)  # noqa: E731
    by_name = {m.name: m for m in methods}
    head = by_name[headline]
    return {
        "available": True, "reason": None, "blocking_findings": [],
        "headline_method": headline,
        "headline_reason": ("CPI is mature: at least {} periods of actuals and value progress "
                            "of at least {}".format(MATURE_PERIODS, MATURE_VALUE)
                            if headline == "cpi_based" else
                            "CPI is not mature yet (fewer than {} periods of actuals or value "
                            "progress below {}), so the remaining plan is the headline"
                            .format(MATURE_PERIODS, MATURE_VALUE)),
        "confidence": confidence,
        "bac": money(inp.bac), "total_budget": money(inp.total_budget),
        "actual_cost": money(inp.ac), "earned_value": money(inp.ev),
        "open_commitments": money(inp.open_commitments),
        "eac": money(head.eac), "etc": money(head.etc), "vac": money(head.vac),
        "methods": [{
            "method": m.name, "eac": money(m.eac), "etc": money(m.etc),
            "etc_floored_at_commitments": m.etc_floored,
            "vac": money(m.vac), "vac_envelope": money(m.vac_envelope),
            "hours_to_complete": f2(m.hours_to_complete),
            "implied_fte_to_complete": f3(m.implied_fte_to_complete),
            "refused_reason": m.refused_reason, "assumptions": m.assumptions,
            "subjective_inputs": m.subjective_inputs,
        } for m in methods],
        "earned_schedule": {
            "es_periods": f3(es.es), "at_periods": f3(es.at), "spi_t": f3(es.spi_t),
            "planned_duration_periods": es.planned_duration,
            "ieac_t_periods": f3(es.ieac_t), "reason": es.reason,
        },
        "forecast_completion_date": completion.isoformat() if completion else None,
        "completion_reason": None if completion else (es.reason or "NO_AS_OF"),
        "basis": {
            "as_of": as_of.isoformat() if as_of else None,
            "bac": "planned cost from the Resource map (the envelope is total_budget)",
            "actual_cost": "every Actual line, as in progress.cpi",
            "earned_value": "progress.earned_value (cost-weighted % Complete; "
                            "rests on the subjective % Complete)",
            "etc_floor": "every ETC is at least the open commitments: a PO already raised is "
                         "paid whatever the method says",
            "vac": "bac - eac; vac_envelope = total_budget - eac",
            "headline": "remaining_plan until CPI is mature, then cpi_based (decision 4.2); "
                        "the methods are shown side by side and never averaged",
            "curve": f"refused until {CURVE_MIN_PERIODS} periods of actuals",
            "hours_to_complete": "remaining_plan: planned hours - earned hours (pct x planned "
                                 "hours); cpi_based: divided by earned / actual hours; curve: "
                                 "trailing actual hours x periods remaining",
            "implied_fte_to_complete": "hours_to_complete x people share of planned hours / "
                                       "(periods remaining x period_hours)",
            "earned_schedule": "ES from the time-phased planned value (T columns); AT counts "
                               "the current period by days elapsed; IEAC(t) = planned duration "
                               "/ SPI(t), from the start of T1 (Lipke 2003)",
            "confidence": "low until CPI is mature, then medium",
        },
    }


def project_document(p: LoadedProject, as_of_cli: date | None, currency_cfg: str | None = None,
                     blank_pct: str = "exclude", due_soon_days: int = 30,
                     trailing_n: int = 3, with_crosscheck: bool = True,
                     burn_tolerance: float = 0.10,
                     comparison_on_track: float = COMPARISON_ON_TRACK,
                     comparison_breach: float = COMPARISON_BREACH) -> dict[str, Any]:
    ov = p.validation.overview
    as_of = as_of_cli or ov.get("report_date")
    if ov.get("currency"):
        currency, source = ov["currency"], "overview"
    elif currency_cfg:
        currency, source = currency_cfg, "config"
    else:
        currency, source = None, None
    doc = header(p.path, p.workbook.sha256, as_of, "cli" if as_of_cli else "report_date")
    doc["project"] = project_block(p, as_of, currency, source)
    progress, extra = progress_block(p, as_of, blank_pct, comparison_on_track,
                                     comparison_breach)
    doc["validation"] = validation_block(sorted(
        p.findings + extra, key=lambda f: (f.severity.rank, f.sheet or "", f.row or 0)))
    doc["budget"] = budget_block(p, as_of)
    doc["burn"] = burn_block(doc["project"], doc["budget"])
    doc["actual_burn"] = actual_burn_block(p, doc["project"], doc["budget"], doc["burn"], as_of,
                                           trailing_n, burn_tolerance)
    doc["capacity"] = capacity_block(p)
    doc["progress"] = progress
    doc["required_capacity"] = required_capacity_block(p, doc["project"], doc["budget"],
                                                       doc["capacity"], as_of)
    doc["forecast"] = forecast_block(p, doc["project"], doc["budget"], doc["burn"],
                                     doc["progress"], doc["actual_burn"], doc["capacity"], as_of,
                                     trailing_n)
    doc["deliverables"] = deliverables_block(p, as_of, due_soon_days)
    doc["events"] = events_block(p, as_of)
    doc["calendar"] = calendar_block(p, doc["deliverables"], doc["events"], as_of, due_soon_days)
    if with_crosscheck:
        from pmkit.report.crosscheck import crosscheck
        report_date = ov.get("report_date")
        at_report = doc if as_of == report_date else project_document(
            p, report_date, currency_cfg, blank_pct, due_soon_days, trailing_n,
            with_crosscheck=False, burn_tolerance=burn_tolerance,
            comparison_on_track=comparison_on_track, comparison_breach=comparison_breach)
        doc["crosscheck"], cc_findings = crosscheck(p, at_report)
        if cc_findings:
            doc["validation"] = validation_block(sorted(
                p.findings + extra + cc_findings,
                key=lambda f: (f.severity.rank, f.sheet or "", f.row or 0)))
    add_affects(doc)
    return doc
