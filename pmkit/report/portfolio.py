"""Many projects -> one portfolio document (phase 9).

Cross-project capacity, roll-ups, one merged calendar and one consolidated validation report.
Project documents are built first and reused, so a figure is never computed two ways.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from pmkit.model.affects import affects_for
from pmkit.calc.portfolio_capacity import PeriodLoadIn, portfolio_capacity
from pmkit.io.findings import Finding, Severity, status_of
from pmkit.io.global_resources import GlobalResources
from pmkit.io.loader import LoadedProject
from pmkit.io.workbook import as_number
from pmkit.model.schema import RESOURCES
from pmkit import SCHEMA_VERSION, __version__
from pmkit.report.project import HOURS_DP, frac, money

DEFAULT_MONTH_HOURS = 160.0      # 4 weeks x 40 h, the template's flat convention (brief 4.4)
SHEET = "(portfolio)"


@dataclass
class PortfolioProject:
    key: str
    folder: str
    loaded: LoadedProject
    doc: dict[str, Any]
    output_file: str | None = None


def safe_name(key: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", key).strip("_") or "project"


Tagged = tuple[Finding, "str | None"]     # a portfolio finding and the project key it concerns


def assign_keys(items: list[tuple[str, LoadedProject, dict[str, Any]]]
                ) -> tuple[list[PortfolioProject], list[Tagged]]:
    """Project key = Overview SAP code; folder name when it is missing; never two alike.

    The findings are tagged with the project they concern, so a run can say which project an
    error belongs to even though it comes from no workbook (``pmkit validate`` cannot see it).
    """
    out, findings, seen = [], [], Counter()
    for folder, lp, doc in items:
        sap = doc["project"]["sap_code"]
        key = str(sap) if sap else folder
        if not sap:
            findings.append((Finding(Severity.WARNING, "NO_SAP_CODE", SHEET, None, None, folder,
                                     f"{folder}: no SAP code on Overview; the folder name is "
                                     f"used as the project key."), key))
        seen[key] += 1
        if seen[key] > 1:
            first = next(p.folder for p in out if p.key == key)
            dup = Finding(Severity.ERROR, "DUPLICATE_PROJECT", SHEET, None, "SAP code", key,
                          f"SAP code {key} is on the Overview of both {first}/ and {folder}/; "
                          f"give each project its own code. This is a portfolio check, so "
                          f"pmkit validate on either workbook does not report it.")
            key = f"{key}@{folder}"
            findings.append((dup, key))
        out.append(PortfolioProject(key, folder, lp, doc))
    return out, findings


def month_hours_for(projects: list[PortfolioProject], override: float | None
                    ) -> tuple[float, str]:
    if override:
        return override, "set on the command line or in pmkit.toml"
    values = {p.doc["capacity"]["period_hours"] for p in projects
              if p.doc["project"]["period_type"] == "Month" and p.doc["capacity"]["available"]}
    if len(values) == 1:
        return values.pop(), "the monthly projects' own weeks per period x hours per week"
    return DEFAULT_MONTH_HOURS, ("default 4 weeks x 40 h: the monthly projects disagree"
                                 if values else "default 4 weeks x 40 h: no monthly project")


def _resource_types(lp: LoadedProject) -> dict[str, str | None]:
    t = lp.validation.tables.get(RESOURCES.table)
    return {str(v["Resource Name"]): v.get("Type") for _, v in (t.rows if t else [])
            if v.get("Resource Name")}


def capacity_section(projects: list[PortfolioProject], gr: GlobalResources,
                     month_hours: float, month_hours_basis: str
                     ) -> tuple[dict[str, Any], list[Finding]]:
    loads, excluded = [], []
    for p in projects:
        cal = p.loaded.validation.calendar
        if not p.doc["capacity"]["available"] or cal is None:
            excluded.append(p.key)
            continue
        types = _resource_types(p.loaded)
        for a in p.loaded.validation.allocations:
            if a.is_lumpsum:
                continue
            for n, h in a.hours_by_period.items():
                if h:
                    loads.append(PeriodLoadIn(p.key, a.resource, types.get(a.resource),
                                              cal.start(n), cal.end(n), h))
    file_present = bool(gr.resources) or (gr.path is not None and gr.path.exists())

    def availability(name: str, day: date) -> float | None:
        r = gr.resources.get(name)
        return r.fte_on(day) if r else None

    res = portfolio_capacity(loads, month_hours, availability,
                             {n: r.type for n, r in gr.resources.items()})
    findings = []
    for r in res:
        if file_present and not r.in_global_file:
            findings.append(Finding(Severity.WARNING, "GLOBAL_RESOURCE_UNKNOWN", SHEET, None,
                                    "Resource Name", r.name,
                                    f"{r.name} is planned in {', '.join(r.projects)} but is not "
                                    f"in the shared resources file; its load has no ceiling."))
        if len(r.types_seen) > 1:
            findings.append(Finding(Severity.WARNING, "RESOURCE_TYPE_MISMATCH", SHEET, None,
                                    "Type", r.name,
                                    f"{r.name} has different Types across projects "
                                    f"({', '.join(r.types_seen)})."))
    f3 = lambda x: None if x is None else round(x, 3)  # noqa: E731

    def month(m):
        return {"month": m.month, "hours": round(m.hours, HOURS_DP),
                "by_project": {k: round(v, HOURS_DP) for k, v in m.by_project.items()},
                "fte": f3(m.fte), "available_fte": m.available_fte,
                "available_hours": None if m.available_hours is None else round(m.available_hours, HOURS_DP),
                "utilisation_pct": frac(m.utilisation), "overallocated": m.over}

    by_resource = []
    for r in res:
        peak = r.peak
        by_resource.append({
            "resource": r.name, "type": r.type, "unit": r.unit, "projects": r.projects,
            "in_global_file": r.in_global_file,
            "availability_reason": None if r.in_global_file else (
                "NOT_IN_GLOBAL_FILE" if file_present else "NO_GLOBAL_FILE"),
            "planned_hours": round(sum(m.hours for m in r.by_month), HOURS_DP),
            "peak_month": peak.month if peak else None,
            "peak_hours": round(peak.hours, HOURS_DP) if peak else None,
            "peak_fte": f3(peak.fte) if peak else None,
            "overallocated": bool(r.overallocated),
            "overallocated_months": [m.month for m in r.overallocated],
            "by_month": [month(m) for m in r.by_month],
        })
    return {
        "month_hours": month_hours,
        "global_resources_file": gr.path.name if gr.path and file_present else None,
        "by_resource": by_resource,
        "overallocated_resources": [r["resource"] for r in by_resource if r["overallocated"]],
        "projects_excluded": excluded,
        "basis": {
            "alignment": "every project's planned periods are spread over calendar months in "
                         "proportion to the days they share, so projects with different period "
                         "types and T1 starts add up",
            "month_hours": month_hours_basis,
            "fte": "hours in the month / month_hours; People only",
            "availability": "Available FTE from the shared resources file on the 15th of the "
                            "month x month_hours; for instruments, the share of working time "
                            "they can be used",
            "overallocation": "judged per month on the sum over all projects, never on an average",
            "lumpsum": "Lumpsum resources consume no capacity",
            "projects_excluded": "projects whose capacity block is unavailable",
        },
    }, findings


ROLLUP_KEYS = ("total_budget", "planned", "actual", "committed", "consumed", "remaining")


def rollups(projects: list[PortfolioProject]) -> dict[str, Any]:
    inc = [p for p in projects if p.doc["budget"]["available"]]
    exc = [p.key for p in projects if not p.doc["budget"]["available"]]
    currencies = sorted({p.doc["project"]["currency"] for p in inc if p.doc["project"]["currency"]})
    budget: dict[str, Any] = {"projects_included": [p.key for p in inc],
                              "projects_excluded": exc,
                              "currency": currencies[0] if len(currencies) == 1 else None,
                              "currency_unknown_projects": [p.key for p in inc
                                                            if not p.doc["project"]["currency"]]}
    if len(currencies) > 1:
        budget.update({k: None for k in ROLLUP_KEYS}, reason="MIXED_CURRENCY")
    else:
        budget.update({k: money(sum(p.doc["budget"][k] for p in inc)) for k in ROLLUP_KEYS},
                      reason=None if inc else "VALIDATION_ERROR")
        if not inc:
            budget.update({k: None for k in ROLLUP_KEYS})
    budget["consumed_pct"] = frac(budget["consumed"] / budget["total_budget"]) \
        if budget.get("total_budget") else None

    binc = [p for p in projects if p.doc["burn"]["available"]]
    types = {p.doc["project"]["period_type"] for p in binc}
    burn: dict[str, Any] = {"projects_included": [p.key for p in binc],
                            "projects_excluded": [p.key for p in projects
                                                  if not p.doc["burn"]["available"]],
                            "period_type": types.pop() if len(types) == 1 else None}
    if len(currencies) > 1:
        reason = "MIXED_CURRENCY"
    elif burn["period_type"] is None and binc:
        reason = "MIXED_PERIOD_TYPE"
    elif not binc:
        reason = "VALIDATION_ERROR"
    else:
        reason = None
    for k in ("required_linear_per_period", "required_to_go_per_period"):
        vals = [p.doc["burn"][k] for p in binc if p.doc["burn"][k] is not None]
        burn[k] = None if reason else money(sum(vals))
    burn["reason"] = reason
    burn["basis"] = ("sum of each project's required rate; only when every included project "
                     "shares a period type and a currency. A project past its end adds nothing "
                     "to the to-go rate")
    budget["basis"] = ("sum over projects whose budget block is available; consumed = Actual + "
                       "Committed; only when every included project shares a currency")
    return {"budget": budget, "burn": burn}


def project_summary(p: PortfolioProject) -> dict[str, Any]:
    d = p.doc
    pj, v, b, bu, pr, rc = (d["project"], d["validation"], d["budget"], d["burn"], d["progress"],
                            d["required_capacity"])
    flags = Counter(i["flag"] for i in (d["deliverables"]["items"] or []))
    return {
        "key": p.key, "folder": p.folder, "source_file": d["source_file"],
        "output_file": p.output_file,
        "sap_code": pj["sap_code"], "name": pj["name"],
        "start_date": pj["start_date"], "end_date": pj["end_date"],
        "period_type": pj["period_type"], "periods_total": pj["periods_total"],
        "periods_elapsed": pj["periods_elapsed"], "currency": pj["currency"],
        "validation_status": v["status"], "validation_counts": v["counts"],
        "budget_available": b["available"],
        "total_budget": b["total_budget"], "consumed": b["consumed"], "remaining": b["remaining"],
        "required_to_go_per_period": bu["required_to_go_per_period"],
        "progress_available": pr["available"],
        "budget_progress": pr["budget_progress"], "value_progress": pr["value_progress"],
        "effort_progress": pr["effort_progress"], "schedule_progress": pr["schedule_progress"],
        "cpi": pr["cpi"],
        "required_people_fte_to_go": (rc["to_go"] or {}).get("required_people_fte"),
        "team_max_fte": rc["team_max_fte"],
        "deliverable_flags": dict(sorted((k, n) for k, n in flags.items() if k)),
        "overallocated_resources": d["capacity"]["overallocated_resources"],
    }


def merged_calendar(projects: list[PortfolioProject]) -> list[dict[str, Any]]:
    items = []
    for p in projects:
        for c in p.doc["calendar"]["items"]:
            items.append({**c, "project": p.key})
    return sorted(items, key=lambda c: (c["date"] is None, c["date"] or "", c["project"]))


def portfolio_header(root: Path, as_of: date | None, as_of_source: str) -> dict[str, Any]:
    from datetime import datetime, timezone
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat()
                        .replace("+00:00", "Z"),
        "as_of": as_of.isoformat() if as_of else None,
        "as_of_source": as_of_source,
        "pmkit_version": __version__,
    }


def portfolio_document(root: Path, projects: list[PortfolioProject], gr: GlobalResources,
                       portfolio_findings: list[Finding | Tagged], as_of: date | None,
                       as_of_source: str, month_hours: float | None = None) -> dict[str, Any]:
    mh, mh_basis = month_hours_for(projects, month_hours)
    capacity, cap_findings = capacity_section(projects, gr, mh, mh_basis)
    tagged = [f if isinstance(f, tuple) else (f, None)
              for f in portfolio_findings + gr.findings + cap_findings]
    own = [f for f, _ in tagged]
    findings = [{**f.to_json(), "affects": affects_for(f.code), "project": key}
                for f, key in tagged]
    for p in projects:
        findings += [{**f, "project": p.key} for f in p.doc["validation"]["findings"]]
    all_f = own + [f for p in projects for f in p.loaded.findings]
    counts = Counter(f["severity"] for f in findings)
    doc = portfolio_header(root, as_of, as_of_source)
    doc.update({
        "root": str(root),
        "project_count": len(projects),
        "projects": [project_summary(p) for p in projects],
        "validation": {
            "status": status_of(all_f),
            "counts": {k: counts.get(k, 0) for k in ("error", "warning", "info")},
            "findings": findings,
        },
        "rollups": rollups(projects),
        "capacity": capacity,
        "calendar": merged_calendar(projects),
    })
    return doc
