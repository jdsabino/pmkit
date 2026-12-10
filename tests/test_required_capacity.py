"""Phase 7, exercise 3: capacity needed to spend the budget at the planned blended rate."""

from datetime import date

import pytest

from pmkit.calc.plan import Allocation
from pmkit.calc.required_capacity import required_capacity
from pmkit.io.loader import load_project
from pmkit.report.project import project_document


def rc(path, as_of=None):
    return project_document(load_project(path, as_of=as_of), as_of)["required_capacity"]


def test_blended_rates(template_copy):
    r = rc(template_copy)
    assert r["blended_rate"] == 44.12                 # 15,000 / 340 h, people and equipment
    assert r["blended_rate_people"] == 50             # 12,000 / 240 h
    assert r["blended_rate_other"] == 30              # Test Rig
    assert (r["planned_lumpsum"], r["period_hours"]) == (15000, 160)


def test_whole_project(template_copy):
    w = rc(template_copy)["whole_project"]
    assert w["envelope"] == 45000                     # 60,000 - 15,000 lumpsum
    assert w["required_hours"] == 1020                # 45,000 / (15,000 / 340)
    assert (w["required_people_hours"], w["required_other_hours"]) == (720, 300)
    assert w["required_people_fte"] == 0.375          # 720 / (12 x 160)
    assert 720 * 50 + 300 * 30 == 45000               # the split spends exactly the envelope


def test_to_go_and_team(template_copy):
    r = rc(template_copy)
    g = r["to_go"]
    assert r["lumpsum_to_come"] == 0                  # Acme's PO is already committed
    assert g["envelope"] == 37425 and g["periods"] == 6
    assert g["required_hours"] == pytest.approx(37425 * 340 / 15000, abs=0.01)
    assert g["required_people_fte"] == pytest.approx(37425 * 240 / 15000 / 960, abs=1e-3)
    assert (r["team_max_fte"], r["planned_people_fte"]) == (1.5, 0.125)


def test_lumpsum_still_to_come_before_po(template_copy):
    d = date(2026, 2, 28)                             # before the Acme PO (2026-03-15)
    r = rc(template_copy, d)
    assert r["lumpsum_to_come"] == 15000
    assert r["to_go"]["envelope"] == 60000 - 7575 - 15000


def test_blocked_with_budget(anonymous_copy):
    r = rc(anonymous_copy)
    assert r["available"] is False and r["blocking_findings"] and r["to_go"] is None


def _alloc(res, mode, rate, t):
    return Allocation(res, res, "T", mode, rate, t)


def test_no_hourly_plan():
    r = required_capacity(1000, 0, [_alloc("Sub", "Lumpsum", None, {1: 500})], {}, {}, {},
                          10, 2, 160)
    assert r.blended_rate is None and r.whole.reason == "NO_PLANNED_HOURS"


def test_after_end_and_no_as_of():
    a = [_alloc("Ana", "Hourly", 50, {1: 10})]
    t = {"Ana": "People"}
    assert required_capacity(1000, 0, a, t, {"Ana": 1}, {}, 10, 10, 160).to_go.reason == \
        "NO_REMAINING_PERIODS"
    assert required_capacity(1000, 0, a, t, {"Ana": 1}, {}, 10, None, 160).to_go.reason == \
        "NO_AS_OF"


def test_team_unknown_when_a_max_fte_is_blank():
    a = [_alloc("Ana", "Hourly", 50, {1: 10}), _alloc("Rui", "Hourly", 50, {1: 10})]
    r = required_capacity(1000, 0, a, {"Ana": "People", "Rui": "People"},
                          {"Ana": 1, "Rui": None}, {}, 10, 0, 160)
    assert r.team_max_fte is None
