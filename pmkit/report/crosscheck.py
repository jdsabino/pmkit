"""Cross-check pmkit's figures against the values Excel cached in the workbook (brief 6.3).

Excel's formula results are read, never trusted as inputs: pmkit recomputes every figure from
typed inputs. This module compares the two at the workbook's Report date, the date Excel's
formulas use, and sorts every difference into:

  match         equal within tolerance
  explained     different for a known, documented reason (code + note)
  mismatch      different and not explained: a warning, CROSSCHECK_MISMATCH
  missing_cache Excel holds no value where pmkit computes one

When a table's always-filled formula columns are blank on every row, the workbook was saved
without calculated values (for example by a script), and STALE_OR_MISSING_CACHE is raised once
for that sheet.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, time
from typing import Any, Callable

from pmkit.io.findings import Finding, Severity, _jsonable as _plain
from pmkit.io.loader import LoadedProject
from pmkit.io.workbook import as_date, as_number, is_blank, is_excel_error
from pmkit.model.schema import DELIVERABLES, EVENTS, OVERVIEW_SHEET, RESOURCE_MAP, WBS

EXCEL_DAY_ZERO = date(1899, 12, 30)
MONEY_TOL, FRAC_TOL, HOURS_TOL = 0.01, 1e-6, 0.01

# Explanation codes, documented in docs/json-schema.md.
EXPLANATIONS = {
    "INCLUSIVE_DURATION": "pmkit counts End - Start + 1 days; the workbook omits the + 1 "
                          "(brief 6f)",
    "ACTUALS_FROM_EXPORT": "pmkit reads raw-actuals and assigns its lines to tasks; Excel sums "
                           "the Costs sheet",
    "LINES_AFTER_REPORT_DATE": "Excel sums every Costs row; pmkit leaves out lines dated after "
                               "the Report date",
    "BLANK_PCT_EXCLUDED": "a blank % Complete is not assessed in pmkit; Excel counts the task "
                          "with no earned value",
    "EXCEL_ZERO_DATE": "a deliverable with no Baseline or Forecast date: the workbook's "
                       "formulas read the blank as day 0 (1899-12-30), so Excel shows it "
                       "thousands of days OVERDUE; pmkit shows NO DATE",
    "CANCELLED_FLAG": "pmkit flags a cancelled deliverable CANCELLED; Excel shows OVERDUE",
}

# Formula columns that Excel fills on every row with an ID; all blank = no cached values.
ALWAYS_FILLED = {
    WBS.table: ("Planned Hours", "Planned Cost"),
    RESOURCE_MAP.table: ("Planned Hours", "Planned Cost", "Periods Used"),
    DELIVERABLES.table: ("Flag",),
    EVENTS.table: ("Project",),
}


@dataclass
class Check:
    sheet: str
    row: int | None
    id: str | None
    field: str
    excel: Any
    pmkit: Any
    status: str
    explanation: str | None = None


def _num_equal(a: Any, b: Any, tol: float) -> bool:
    x, y = as_number(a), as_number(b)
    if x is None or y is None:
        return x is None and y is None
    return abs(x - y) <= tol


def _text(v: Any) -> Any:
    """Compare dates by day and codes as text (a numeric SAP code may be cached as a number)."""
    d = as_date(v)
    if d is not None and not isinstance(v, str) or isinstance(v, str) and as_date(v):
        return d.isoformat()
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return None if v is None else str(v)


def _iso(v: Any) -> Any:
    d = as_date(v)
    return d.isoformat() if d else v


def _day_zero(v: Any) -> Any:
    """A date cell holding 0 is Excel's day 0; openpyxl hands it over as the time 00:00."""
    return EXCEL_DAY_ZERO if v == time(0) else v


class Collector:
    def __init__(self) -> None:
        self.checks: list[Check] = []

    def add(self, sheet: str, row: int | None, id_: str | None, field: str, excel: Any,
            pmkit: Any, tol: float | None = None,
            explain: Callable[[Any, Any], str | None] | None = None) -> None:
        if is_blank(excel) or is_excel_error(excel):
            if pmkit in (None, 0, 0.0, ""):
                return                         # nothing on either side
            self.checks.append(Check(sheet, row, id_, field, excel, pmkit, "missing_cache"))
            return
        if tol is None:
            excel = _day_zero(excel)
            same = _text(excel) == _text(pmkit)
        else:
            same = _num_equal(excel, pmkit, tol)
        if same:
            self.checks.append(Check(sheet, row, id_, field, excel, pmkit, "match"))
            return
        code = explain(excel, pmkit) if explain else None
        self.checks.append(Check(sheet, row, id_, field, _iso(excel), _iso(pmkit),
                                 "explained" if code else "mismatch", code))


def _rows(p: LoadedProject, table: str):
    t = p.validation.tables.get(table)
    return t.rows if t else []


def _cache_missing(p: LoadedProject) -> list[Finding]:
    out = []
    for table, cols in ALWAYS_FILLED.items():
        t = p.validation.tables.get(table)
        if not t:
            continue
        id_col = {WBS.table: "Task ID", RESOURCE_MAP.table: "Alloc ID",
                  DELIVERABLES.table: "Deliverable ID", EVENTS.table: "Event ID"}[table]
        rows = [v for _, v in t.rows if not is_blank(v.get(id_col))]
        if rows and all(all(is_blank(v.get(c)) for c in cols) for v in rows):
            out.append(Finding(
                Severity.WARNING, "STALE_OR_MISSING_CACHE", t.sheet, None, ", ".join(cols), None,
                f"The formula columns ({', '.join(cols)}) on {t.sheet} hold no values. The "
                f"workbook was probably saved without recalculating; open it in Excel and save "
                f"it again. pmkit's own figures are not affected."))
    return out


def crosscheck(p: LoadedProject, doc: dict[str, Any]) -> tuple[dict[str, Any], list[Finding]]:
    """``doc``: the project document computed at the Report date."""
    report_date = p.validation.overview.get("report_date")
    if report_date is None:
        return {"available": False, "reason": "NO_REPORT_DATE", "as_of": None, "summary": None,
                "items": None, "explanations": EXPLANATIONS}, []
    c = Collector()
    budget, progress = doc["budget"], doc["progress"]
    export = p.actuals.export_present
    after = budget["available"] and (budget["basis"] or {}).get("lines_after_as_of_excluded")

    def ledger(_e, _p):
        if export:
            return "ACTUALS_FROM_EXPORT"
        if after:
            return "LINES_AFTER_REPORT_DATE"
        return None

    # --- WBS -------------------------------------------------------------------------------
    tasks = {t["task_id"]: t for t in (progress["tasks"] or [])} if progress["available"] else {}
    for row, v in _rows(p, WBS.table):
        tid = None if is_blank(v.get("Task ID")) else str(v["Task ID"])
        t = tasks.get(tid)
        if t is None:
            continue
        dur = t["duration_days"]
        c.add(WBS.sheet, row, tid, "Duration", v.get("Duration"), dur, 0.5,
              lambda e, q: "INCLUSIVE_DURATION" if q is not None and as_number(e) == q - 1 else None)
        c.add(WBS.sheet, row, tid, "Planned Hours", v.get("Planned Hours"), t["planned_hours"], HOURS_TOL)
        c.add(WBS.sheet, row, tid, "Planned Cost", v.get("Planned Cost"), t["planned_cost"], MONEY_TOL)
        c.add(WBS.sheet, row, tid, "Actual Hours", v.get("Actual Hours"), t["actual_hours"], HOURS_TOL, ledger)
        c.add(WBS.sheet, row, tid, "Actual Cost", v.get("Actual Cost"), t["actual_cost"], MONEY_TOL, ledger)
        c.add(WBS.sheet, row, tid, "Committed", v.get("Committed"), t["committed"], MONEY_TOL, ledger)
        c.add(WBS.sheet, row, tid, "Earned Value", v.get("Earned Value"),
              t["earned_value"] if t["earned_value"] is not None else 0.0, MONEY_TOL,
              lambda e, q: "BLANK_PCT_EXCLUDED" if t["pct_complete"] is None else None)

    # --- Resource map ----------------------------------------------------------------------
    ph = doc["capacity"]["period_hours"] if doc["capacity"]["available"] else None
    for a, (row, v) in _alloc_rows(p):
        c.add(RESOURCE_MAP.sheet, row, a.alloc_id, "Planned Hours", v.get("Planned Hours"),
              a.planned_hours, HOURS_TOL)
        c.add(RESOURCE_MAP.sheet, row, a.alloc_id, "Planned Cost", v.get("Planned Cost"),
              a.planned_cost, MONEY_TOL)
        c.add(RESOURCE_MAP.sheet, row, a.alloc_id, "Periods Used", v.get("Periods Used"),
              a.periods_used, 0.5)
        if not a.is_lumpsum and ph and a.periods_used:
            c.add(RESOURCE_MAP.sheet, row, a.alloc_id, "Capacity FTE", v.get("Capacity FTE"),
                  a.planned_hours / (a.periods_used * ph), 1e-4)

    # --- Deliverables and events (recomputed at the Report date) -------------------------
    dels = {d["id"]: d for d in (doc["deliverables"]["items"] or [])}
    zero_dated = 0
    for row, v in _rows(p, DELIVERABLES.table):
        d = dels.get(None if is_blank(v.get("Deliverable ID")) else str(v["Deliverable ID"]))
        if d is None or d["row"] != row:
            continue
        dateless = d["due_date"] is None and not d["actual_date"]
        zero = (lambda e, q: "EXCEL_ZERO_DATE") if dateless else None
        if dateless and v.get("Flag") == "OVERDUE":
            zero_dated += 1
        c.add(DELIVERABLES.sheet, row, d["id"], "Due Date", v.get("Due Date"), d["due_date"],
              explain=zero)
        c.add(DELIVERABLES.sheet, row, d["id"], "Variance (d)", v.get("Variance (d)"),
              d["variance_days"], 0.5, zero)
        c.add(DELIVERABLES.sheet, row, d["id"], "Days to Due", v.get("Days to Due"),
              d["days_to_due"], 0.5, zero)
        c.add(DELIVERABLES.sheet, row, d["id"], "Flag", v.get("Flag"), d["flag"],
              explain=lambda e, q, z=dateless: "EXCEL_ZERO_DATE" if z and e == "OVERDUE" else (
                  "CANCELLED_FLAG" if q == "CANCELLED" and e == "OVERDUE" else None))
    evs = {e["id"]: e for e in (doc["events"]["items"] or [])}
    for row, v in _rows(p, EVENTS.table):
        e = evs.get(None if is_blank(v.get("Event ID")) else str(v["Event ID"]))
        if e is None or e["row"] != row:
            continue
        c.add(EVENTS.sheet, row, e["id"], "Project", v.get("Project"), e["project"])
        c.add(EVENTS.sheet, row, e["id"], "Days to Event", v.get("Days to Event"),
              e["days_to_event"], 0.5)

    # --- Overview computed cells, by label -----------------------------------------------
    ov = _overview_cells(p)
    if budget["available"]:
        for label, value, tol, why in (
                ("Planned cost - resources", budget["planned"], MONEY_TOL, None),
                ("Contingency amount", budget["contingency"], MONEY_TOL, None),
                ("Planned cost + contingency", budget["planned_with_contingency"], MONEY_TOL, None),
                ("Budget headroom", budget["headroom"], MONEY_TOL, None),
                ("Planned hours", budget["planned_hours"], HOURS_TOL, None),
                ("Actual cost", budget["actual"], MONEY_TOL, ledger),
                ("Committed cost", budget["committed"], MONEY_TOL, ledger),
                ("Total consumed", budget["consumed"], MONEY_TOL, ledger),
                ("Remaining budget", budget["remaining"], MONEY_TOL, ledger)):
            if label in ov:
                c.add(OVERVIEW_SHEET, ov[label][0], None, label, ov[label][1], value, tol, why)
    if progress["available"]:
        excluded = bool(progress["excluded_tasks"])
        for label, value, why in (
                ("Actual hours", progress["actual_hours"], ledger),
                ("Budget progress", progress["budget_progress"], ledger),
                ("Value progress", progress["value_progress"],
                 lambda e, q: "BLANK_PCT_EXCLUDED" if excluded else None),
                ("Effort progress", progress["effort_progress"], ledger),
                ("Schedule progress", progress["schedule_progress"],
                 lambda e, q: _schedule_explained(progress, e))):
            if label in ov:
                tol = HOURS_TOL if label == "Actual hours" else FRAC_TOL
                c.add(OVERVIEW_SHEET, ov[label][0], None, label, ov[label][1], value, tol, why)
    if doc["deliverables"]["available"]:
        items = doc["deliverables"]["items"]
        flags = [i["flag"] for i in items]
        due = sorted(i["due_date"] for i in items
                     if i["due_date"] and not i["actual_date"] and i["due_date"] >= report_date.isoformat())
        for label, value, explain in (
                ("Deliverables + milestones", len(items), None),
                ("Accepted", sum(1 for i in items if i["status"] == "Accepted"), None),
                ("Overdue", flags.count("OVERDUE"),
                 lambda e, q: "EXCEL_ZERO_DATE" if zero_dated and as_number(e) == q + zero_dated
                 else ("CANCELLED_FLAG" if "CANCELLED" in flags else None)),
                ("Due within 30 days", flags.count("DUE SOON"), None)):
            if label in ov:
                c.add(OVERVIEW_SHEET, ov[label][0], None, label, ov[label][1], value, 0.5, explain)
        if "Next due date" in ov:
            c.add(OVERVIEW_SHEET, ov["Next due date"][0], None, "Next due date",
                  ov["Next due date"][1], due[0] if due else None)
    if doc["events"]["available"] and "Events in next 30 days" in ov:
        n = sum(1 for e in doc["events"]["items"]
                if e["days_to_event"] is not None and 0 <= e["days_to_event"] <= 30)
        c.add(OVERVIEW_SHEET, ov["Events in next 30 days"][0], None, "Events in next 30 days",
              ov["Events in next 30 days"][1], n, 0.5)

    findings = _cache_missing(p)
    for k in c.checks:
        if k.status == "mismatch":
            findings.append(Finding(
                Severity.WARNING, "CROSSCHECK_MISMATCH", k.sheet, k.row, k.field, k.excel,
                f"{k.field}{' for ' + k.id if k.id else ''}: Excel shows {k.excel!r}, pmkit "
                f"computes {k.pmkit!r} from the typed inputs."))
    counts = {s: sum(1 for k in c.checks if k.status == s)
              for s in ("match", "explained", "mismatch", "missing_cache")}
    block = {
        "available": True, "reason": None, "as_of": report_date.isoformat(),
        "summary": {"checked": len(c.checks), **counts},
        "items": [{"sheet": k.sheet, "row": k.row, "id": k.id, "field": k.field,
                   "excel": _jsonable(k.excel), "pmkit": _jsonable(k.pmkit), "status": k.status,
                   "explanation": k.explanation}
                  for k in c.checks if k.status != "match"],
        "explanations": EXPLANATIONS,
    }
    return block, findings


def _schedule_explained(progress: dict[str, Any], excel: Any) -> str | None:
    rows = [t for t in progress["tasks"] if t["pct_complete"] is not None and t["duration_days"]]
    den = sum(t["duration_days"] - 1 for t in rows)
    if not den:
        return None
    exclusive = sum((t["duration_days"] - 1) * t["pct_complete"] for t in rows) / den
    return "INCLUSIVE_DURATION" if _num_equal(excel, exclusive, 1e-6) else None


def _alloc_rows(p: LoadedProject):
    by_id = {a.alloc_id: a for a in p.validation.allocations}
    for row, v in _rows(p, RESOURCE_MAP.table):
        aid = None if is_blank(v.get("Alloc ID")) else str(v["Alloc ID"])
        if aid in by_id:
            yield by_id[aid], (row, v)


def _overview_cells(p: LoadedProject) -> dict[str, tuple[int, Any]]:
    ws = p.workbook.sheet(OVERVIEW_SHEET)
    out: dict[str, tuple[int, Any]] = {}
    if ws is None:
        return out
    for row in range(1, ws.max_row + 1):
        label = ws.cell(row, 2).value
        if isinstance(label, str) and label.strip():
            out.setdefault(label.strip(), (row, ws.cell(row, 3).value))
    return out


def _jsonable(v: Any) -> Any:
    return round(v, 6) if isinstance(v, float) else _plain(v)
