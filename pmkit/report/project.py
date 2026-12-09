"""Assemble the per-project JSON document from a loaded project.

This is the only place that maps validation findings to blocked blocks and that
rounds numbers. Calculation lives in pmkit.calc.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from pmkit.calc.burn import required_burn
from pmkit.calc.capacity import CapacityResource, compute_capacity
from pmkit.calc.budget import Budget, BudgetEntry, DistributionRow, MoneyLine, Resource, \
    compute_budget
from pmkit.io.findings import Finding, Severity
from pmkit.io.loader import LoadedProject
from pmkit.io.workbook import as_date, as_number
from pmkit.model.schema import BUDGET_LOG, RESOURCES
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
    "reconciliation", "reconciliation_reason", "basis")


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
    }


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
        "basis": {
            "as_of": as_of.isoformat() if as_of else None,
            "envelope_source": "Overview Total budget",
            "planned_source": "Resource map T columns x Resources rates (lumpsum T cells are currency)",
            "statuses": {"actual": ["Actual"], "committed": ["Committed"],
                         "consumed": ["Actual", "Committed"], "forecast_rows_total": ["Forecast"]},
            "remaining": "total_budget - consumed",
            "headroom": "total_budget - planned - contingency",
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


def project_document(p: LoadedProject, as_of_cli: date | None, currency_cfg: str | None = None
                     ) -> dict[str, Any]:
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
    doc["validation"] = validation_block(p.findings)
    doc["budget"] = budget_block(p, as_of)
    doc["burn"] = burn_block(doc["project"], doc["budget"])
    doc["capacity"] = capacity_block(p)
    return doc
