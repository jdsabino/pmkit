"""Fields requested by the design layer (17 Dec 2026)."""

from datetime import date

import pytest

from pmkit.calc.actual_burn import BurnLine, actual_burn, variance
from pmkit.calc.progress import gap_status
from pmkit.io.loader import load_project
from pmkit.report import project as P
from pmkit.report.project import project_document


def doc(path, as_of=None, **kw):
    return project_document(load_project(path, as_of=as_of), as_of, **kw)


# 1. required and cumulative required --------------------------------------------------------

def test_cum_required(template_copy):
    s = doc(template_copy)["actual_burn"]["series"]
    assert [r["required"] for r in s] == [5000] * 12
    assert s[0]["cum_required"] == 5000 and s[-1]["cum_required"] == 60000


def test_cum_required_to_go(template_copy):
    s = doc(template_copy)["actual_burn"]["series"]
    assert [r["cum_required_to_go"] for r in s[:5]] == [None] * 5
    assert s[5]["cum_required_to_go"] == 22575            # consumed at as_of, period 6
    assert s[6]["cum_required_to_go"] == 22575 + 6237.5
    assert s[-1]["cum_required_to_go"] == pytest.approx(60000)


# 2. series over the whole project -----------------------------------------------------------

def test_series_covers_project_before_t1(anonymous_copy):
    p = load_project(anonymous_copy)
    d = project_document(p, None)
    budget = {"available": True, "reason": None, "blocking_findings": [], "total_budget": 6000}
    burn = {"required_linear_per_period": 100, "required_to_go_per_period": 200}
    s = P.actual_burn_block(p, d["project"], budget, burn,
                            p.validation.overview["report_date"])["series"]
    by_t = {r["period"]: r for r in s}
    assert by_t[13]["project_period"] == 1 and by_t[13]["in_project"]   # start 2027-01 = T13
    assert by_t[1]["in_plan"] and not by_t[1]["in_project"] and by_t[1]["required"] == 0
    assert s[-1]["project_period"] == 60 and not s[-1]["in_plan"]
    assert s[-1]["cum_required"] == 6000


def test_rows_before_t1():
    lines = [BurnLine(date(2025, 11, 5), -1, "Actual", 100), BurnLine(date(2026, 1, 5), 1, "Actual", 50)]
    r = actual_burn(lines, {}, 1, 3, 2, date(2026, 1, 31), first_period=-1)
    assert [x.period for x in r.series] == [-1, 0, 1, 2]
    assert r.series[0].actual == 100 and r.before_start == 0
    assert r.series[2].cum_actual == 150


# 4. state tolerance -------------------------------------------------------------------------

def test_state_tolerance():
    assert variance(108, 100)[2] == "on"
    assert variance(111, 100)[2] == "over"
    assert variance(85, 100, 0.2)[2] == "on"


def test_tolerance_in_basis(template_copy):
    assert doc(template_copy, burn_tolerance=0.25)["actual_burn"]["basis"]["state_tolerance"] == 0.25


# 5, 9, 10, 11 -------------------------------------------------------------------------------

def test_planned_pct_of_total(template_copy):
    b = doc(template_copy)["budget"]
    assert (b["planned_pct_of_total"], b["planned_with_contingency_pct_of_total"]) == (0.5, 0.55)


def test_budget_progress_split(template_copy):
    p = doc(template_copy)["progress"]
    assert p["budget_progress_actual"] == pytest.approx(7575 / 60000)
    assert p["budget_progress_committed"] == 0.25
    assert p["budget_progress_actual"] + p["budget_progress_committed"] == \
        pytest.approx(p["budget_progress"])
    assert p["budget_progress_committed_stale"] == 0.25          # the Acme PO is stale at June


def test_time_elapsed(template_copy):
    pj = doc(template_copy)["project"]
    assert pj["time_elapsed_pct"] == pytest.approx(181 / 365, abs=1e-6)
    assert pj["time_elapsed_pct_periods"] == 0.5


def test_task_budget_progress(template_copy):
    t = {x["wbs_code"]: x for x in doc(template_copy)["progress"]["tasks"]}
    assert t["1.1"]["budget_progress"] == pytest.approx(7575 / 12000, abs=1e-6)
    assert t["1.2"]["budget_progress"] == pytest.approx(15000 / 18000, abs=1e-6)


# 7, 8 ---------------------------------------------------------------------------------------

def test_measure_reasons(template_copy):
    import openpyxl
    wb = openpyxl.load_workbook(template_copy)
    wb["WBS"]["G2"] = None
    wb["WBS"]["G3"] = None
    wb.save(template_copy)
    p = doc(template_copy)["progress"]
    assert (p["value_progress"], p["value_progress_reason"]) == (None, "NOT_ASSESSED")
    assert p["schedule_progress_reason"] == "NOT_ASSESSED"
    assert p["budget_progress_reason"] is None
    vb = p["comparisons"][0]
    assert (vb["gap_pct"], vb["status"], vb["reason"]) == (None, None, "NOT_ASSESSED")


def test_comparisons(template_copy):
    c = {x["pair"]: x for x in doc(template_copy)["progress"]["comparisons"]}
    assert c["value-budget"]["gap_pct"] == pytest.approx(0.47 - 0.37625)
    assert c["value-budget"]["status"] == "attention"
    assert c["value-effort"]["status"] == "on_track"
    assert c["value-schedule"]["independent"] is False


def test_gap_status():
    assert [gap_status(g) for g in (0.05, -0.1, 0.2, None)] == ["on_track", "attention", "breach", None]


# 6. affects ---------------------------------------------------------------------------------

def test_affects_warnings(template_copy):
    f = {x["code"]: x for x in doc(template_copy)["validation"]["findings"]}
    assert "progress.budget_progress" in f["COMMITMENT_STALE"]["affects"]
    assert f["COLUMN_ABSENT"]["affects"] == []


def test_affects_errors_from_gating(anonymous_copy):
    f = [x for x in doc(anonymous_copy)["validation"]["findings"]
         if x["code"] == "PROJECT_CODE_MISMATCH"][0]
    assert {"budget", "burn", "actual_burn", "progress", "forecast"} <= set(f["affects"])
