"""Phase 4, exercise 2: required linear and to-go burn rates."""

from datetime import date

import pytest

from pmkit.calc.burn import required_burn
from pmkit.io.loader import load_project
from pmkit.report.project import project_document


def test_worked_example(template_copy):
    b = project_document(load_project(template_copy), None)["burn"]
    assert b["available"] is True
    assert b["required_linear_per_period"] == 5000            # 60,000 / 12
    assert b["required_to_go_per_period"] == 6237.5           # (60,000 - 22,575) / 6
    assert (b["periods_total"], b["periods_elapsed"], b["periods_remaining"]) == (12, 6, 6)


def test_to_go_moves_with_as_of(template_copy):
    d = date(2026, 2, 28)       # 2 periods elapsed; the PO (2026-03-15) is not yet committed
    b = project_document(load_project(template_copy, as_of=d), d)["burn"]
    assert b["required_to_go_per_period"] == pytest.approx((60000 - 7575) / 10, abs=0.005)


def test_after_project_end_to_go_is_null_with_reason():
    r = required_burn(60000, 50000, 12, 12)
    assert r.required_to_go_per_period is None
    assert r.required_to_go_reason == "NO_REMAINING_PERIODS"
    assert r.required_linear_per_period == 5000


def test_no_periods():
    r = required_burn(60000, 0, None, None)
    assert (r.required_linear_per_period, r.required_linear_reason) == (None, "NO_PERIODS")


def test_overspent_gives_negative_to_go():
    # Consumed beyond the envelope: the honest answer is negative, not zero.
    assert required_burn(100, 130, 10, 5).required_to_go_per_period == -6


def test_blocked_budget_blocks_burn(anonymous_copy):
    b = project_document(load_project(anonymous_copy), None)["burn"]
    assert b["available"] is False and b["required_linear_per_period"] is None
    assert [f["code"] for f in b["blocking_findings"]] == ["PROJECT_CODE_MISMATCH"]
