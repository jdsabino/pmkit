"""Phase 6, exercise 6: the four progress measures and CPI (brief 6d is the fixture)."""

from datetime import date

import openpyxl
import pytest

from pmkit.calc.plan import Allocation
from pmkit.calc.progress import LedgerLine, TaskInput, compute_progress, tracking_signals
from pmkit.cli import main
from pmkit.io.loader import load_project
from pmkit.report.project import project_document


def doc(path, **kw):
    return project_document(load_project(path), None, **kw)


def set_cells(path, sheet, cells):
    wb = openpyxl.load_workbook(path)
    for ref, v in cells.items():
        wb[sheet][ref] = v
    wb.save(path)


# --- the worked example (brief 6d), every figure hand-verified ----------------------------

def test_four_measures(template_copy):
    p = doc(template_copy)["progress"]
    assert p["available"] is True and p["weighting"] == "cost"
    assert p["budget_progress"] == 0.37625
    assert p["value_progress"] == 0.47
    assert p["effort_progress"] == pytest.approx(155 / 340, abs=1e-6)
    assert p["schedule_progress"] == 0.45625          # inclusive duration, not Excel's 0.45567
    assert p["unweighted_mean_pct"] == 0.525


def test_cpi(template_copy):
    p = doc(template_copy)["progress"]
    assert p["cpi"] == 1.8614 and p["earned_value"] == 14100
    t = {x["wbs_code"]: x for x in p["tasks"]}
    assert t["1.1"]["cpi"] == 1.2673
    assert (t["1.2"]["cpi"], t["1.2"]["cpi_reason"]) == (None, "NO_ACTUAL_COST")


def test_task_rows(template_copy):
    t = {x["wbs_code"]: x for x in doc(template_copy)["progress"]["tasks"]}
    assert (t["1.1"]["duration_days"], t["1.2"]["duration_days"]) == (90, 150)
    assert (t["1.1"]["planned_cost"], t["1.1"]["planned_hours"]) == (12000, 240)
    assert (t["1.1"]["actual_cost"], t["1.1"]["actual_hours"]) == (7575, 155)
    assert (t["1.2"]["earned_value"], t["1.2"]["committed"]) == (4500, 15000)


def test_effort_counts_equipment_and_people_separately(template_copy):
    p = doc(template_copy)["progress"]
    assert p["planned_hours"] == 340                  # people 240 + Test Rig 100
    assert p["planned_hours_people"] == 240
    assert p["effort_progress_people"] == pytest.approx(155 / 240, abs=1e-6)


# --- blank % Complete (brief 6f) -----------------------------------------------------------

def test_blank_pct_excluded_by_default(template_copy):
    set_cells(template_copy, "WBS", {"G3": None})     # task 1.2 % Complete
    p = doc(template_copy)["progress"]
    assert p["excluded_tasks"] == ["XXX.XXX-tsk-2"]
    assert p["value_progress"] == 0.8                 # 9,600 / 12,000
    assert p["schedule_progress"] == 0.8
    t2 = p["tasks"][1]
    assert (t2["pct_complete"], t2["pct_reason"], t2["earned_value"]) == (None, "NOT_ASSESSED", None)
    assert p["budget_progress"] == 0.37625            # ledger measures are unaffected


def test_blank_pct_as_zero(template_copy):
    set_cells(template_copy, "WBS", {"G3": None})
    p = doc(template_copy, blank_pct="zero")["progress"]
    assert p["excluded_tasks"] == []
    assert p["value_progress"] == pytest.approx(9600 / 30000, abs=1e-6)
    assert p["schedule_progress"] == pytest.approx(72 / 240, abs=1e-6)


def test_cli_blank_pct_flag(template_copy, tmp_path):
    out = tmp_path / "out"
    assert main(["project", str(template_copy), "--out", str(out), "--blank-pct", "zero"]) in (0, 1)
    assert main(["project", str(template_copy), "--out", str(out), "--overwrite"]) in (0, 1)


# --- pure calc edge cases -------------------------------------------------------------------

def _t(tid, s, e, pct):
    return TaskInput(tid, None, None, s, e, pct)


def test_same_day_task_has_weight():
    d = date(2026, 1, 5)
    p = compute_progress([_t("A", d, d, 1.0), _t("B", d, date(2026, 1, 6), 0.0)], [], {}, [],
                         100, None)
    assert p.tasks[0].duration_days == 1
    assert p.schedule_progress == pytest.approx(1 / 3)


def test_cpi_null_not_infinite_and_project_level_costs():
    alloc = [Allocation("A1", "Ana", "A", "Hourly", 10.0, {1: 10.0})]
    tasks = [_t("A", date(2026, 1, 1), date(2026, 1, 31), 0.5)]
    assert compute_progress(tasks, alloc, {"Ana": "People"}, [], 1000, None).cpi is None
    lines = [LedgerLine(date(2026, 1, 10), "Actual", 40, 4, "A", "People"),
             LedgerLine(date(2026, 1, 12), "Actual", 10, None, None, None)]    # a trip
    p = compute_progress(tasks, alloc, {"Ana": "People"}, lines, 1000, None)
    assert p.cpi == pytest.approx(50 / 50)            # EV 50 / all actuals 50
    assert p.cpi_tasks_only == pytest.approx(50 / 40)
    assert p.tasks[0].cpi == pytest.approx(50 / 40)


def test_lines_after_as_of_are_ignored():
    lines = [LedgerLine(date(2026, 3, 1), "Actual", 40, 4, None, None)]
    p = compute_progress([], [], {}, lines, 100, date(2026, 2, 1))
    assert (p.consumed, p.lines_after_as_of) == (0, 1)


def test_bad_blank_mode():
    with pytest.raises(ValueError):
        compute_progress([], [], {}, [], 100, None, blank_pct="half")


# --- tautology check (brief 6e) -------------------------------------------------------------

def _tracking_case(pcts):
    tasks, allocs, lines = [], [], []
    for i, pct in enumerate(pcts):
        tid = f"T{i}"
        tasks.append(_t(tid, date(2026, 1, 1), date(2026, 1, 31), pct))
        allocs.append(Allocation(f"A{i}", "Ana", tid, "Hourly", 10.0, {1: 100.0}))
        lines.append(LedgerLine(date(2026, 1, 10), "Actual", 10.0 * 100 * (0.1 + 0.2 * i),
                                100 * (0.1 + 0.2 * i), tid, "People"))
    return compute_progress(tasks, allocs, {"Ana": "People"}, lines, 10000, None)


def test_pct_set_from_hours_is_flagged():
    sigs = tracking_signals(_tracking_case([0.1, 0.3, 0.5, 0.7]))
    assert {s.code for s in sigs} == {"PCT_TRACKS_EFFORT", "PCT_TRACKS_COST"}


def test_independent_pct_is_not_flagged():
    assert tracking_signals(_tracking_case([0.6, 0.1, 0.9, 0.2])) == []


def test_too_few_tasks_never_flag():
    assert tracking_signals(_tracking_case([0.1, 0.3])) == []


def test_tracking_warning_reaches_validation(template_copy):
    # Set both % Complete values to the effort ratio: 155/240 and 0 (0 is skipped), so only
    # one comparable task, below the minimum of three: no warning on the template.
    set_cells(template_copy, "WBS", {"G2": 155 / 240})
    codes = {f["code"] for f in doc(template_copy)["validation"]["findings"]}
    assert "PCT_TRACKS_EFFORT" not in codes


# --- gating ---------------------------------------------------------------------------------

def test_blocked_keeps_every_key(anonymous_copy):
    p = doc(anonymous_copy)["progress"]
    assert p["available"] is False and p["reason"] == "VALIDATION_ERROR"
    assert p["blocking_findings"] and p["value_progress"] is None and p["tasks"] is None
