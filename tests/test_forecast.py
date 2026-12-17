"""Phase 11, exercise 7: three forecast methods and an Earned Schedule completion date."""

from datetime import date

import pytest

from pmkit.calc.forecast import ForecastInputs, cpi_based, curve, earned_schedule, \
    forecast_methods, remaining_plan
from pmkit.io.loader import load_project
from pmkit.report.project import project_document


def fc(path, as_of=None):
    return project_document(load_project(path, as_of=as_of), as_of)["forecast"]


def inputs(**kw):
    base = dict(bac=30000, total_budget=60000, ac=7575, ev=14100, open_commitments=15000,
                cpi=14100 / 7575, value_progress=0.47, trailing_rate=0, periods_with_actuals=6,
                periods_remaining=6, planned_hours=340, earned_hours=217, actual_hours=155,
                trailing_hours_rate=0, people_share=240 / 340, period_hours=160)
    base.update(kw)
    return ForecastInputs(**base)


# --- the template, hand-worked ---------------------------------------------------------------

def test_template_headline_is_remaining_plan(template_copy):
    f = fc(template_copy)
    assert f["headline_method"] == "remaining_plan" and f["confidence"] == "low"
    assert (f["eac"], f["etc"], f["vac"]) == (23475, 15900, 6525)   # 7,575 + (30,000 - 14,100)
    assert f["open_commitments"] == 15000


def test_cpi_eac_floored_at_commitments(template_copy):
    m = {x["method"]: x for x in fc(template_copy)["methods"]}
    # Unfloored: 7,575 + 15,900 / 1.8614 = 16,117, below the 22,575 already consumed.
    assert m["cpi_based"]["etc"] == 15000 and m["cpi_based"]["etc_floored_at_commitments"]
    assert m["cpi_based"]["eac"] == 22575
    assert m["cpi_based"]["hours_to_complete"] == pytest.approx(123 / (217 / 155), abs=0.01)


def test_hours_and_fte(template_copy):
    m = {x["method"]: x for x in fc(template_copy)["methods"]}
    rp = m["remaining_plan"]
    assert rp["hours_to_complete"] == 123                             # 340 - (0.8x240 + 0.25x100)
    assert rp["implied_fte_to_complete"] == pytest.approx(123 * 240 / 340 / 960, abs=1e-3)


def test_earned_schedule_template(template_copy):
    f = fc(template_copy)
    es = f["earned_schedule"]
    assert es["es_periods"] == pytest.approx(2 + 2400 / 18300, abs=1e-3)   # PV 5,100 / 11,700 / 30,000
    assert es["at_periods"] == 6 and es["planned_duration_periods"] == 3
    assert es["ieac_t_periods"] == pytest.approx(3 / ((2 + 2400 / 18300) / 6), abs=1e-3)
    assert f["forecast_completion_date"] == "2026-09-13"


def test_blocked_with_budget(anonymous_copy):
    f = fc(anonymous_copy)
    assert f["available"] is False and f["methods"] is None


# --- pure ------------------------------------------------------------------------------------

def test_headline_switches_when_mature():
    methods, head, conf = forecast_methods(inputs(value_progress=0.6))
    assert (head, conf) == ("cpi_based", "medium")
    methods, head, _ = forecast_methods(inputs(value_progress=0.6, periods_with_actuals=2))
    assert head == "remaining_plan"


def test_cpi_refused_without_actual_cost():
    m = cpi_based(inputs(cpi=None, ac=0))
    assert m.refused_reason == "NO_ACTUAL_COST" and m.eac is None
    _, head, _ = forecast_methods(inputs(cpi=None, ac=0, value_progress=0.9))
    assert head == "remaining_plan"


def test_curve_needs_history():
    assert curve(inputs(periods_with_actuals=5)).refused_reason == "INSUFFICIENT_HISTORY"
    m = curve(inputs(trailing_rate=2000, open_commitments=0))
    assert (m.etc, m.eac) == (12000, 19575)


def test_no_floor_needed():
    m = remaining_plan(inputs(open_commitments=0))
    assert m.etc == 15900 and not m.etc_floored


def test_es_on_time_and_late():
    pv = {1: 100, 2: 100, 3: 100, 4: 100}
    on = earned_schedule(pv, 200, 2)
    assert (on.es, on.spi_t, on.ieac_t) == (2, 1, 4)
    late = earned_schedule(pv, 150, 3)
    assert late.es == 1.5 and late.spi_t == 0.5 and late.ieac_t == 8


def test_es_refusals():
    assert earned_schedule({}, 10, 2).reason == "NO_PLANNED_VALUE"
    assert earned_schedule({1: 100}, 0, 2).reason == "NO_EARNED_VALUE"
    assert earned_schedule({1: 100}, 50, 0).reason == "INSUFFICIENT_HISTORY"


def test_es_done():
    es = earned_schedule({1: 100, 2: 100}, 200, 3)
    assert es.es == 2 and es.ieac_t == 3


def test_cpi_refused_when_nothing_earned():
    m = cpi_based(inputs(cpi=0.0, ev=0))
    assert m.refused_reason == "NO_EARNED_VALUE" and m.eac is None
