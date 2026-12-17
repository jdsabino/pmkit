"""Phase 10, exercise 5: actual burn, linear and non-linear, against required."""

from datetime import date

import pytest

from pmkit.calc.actual_burn import BurnLine, actual_burn, variance
from pmkit.cli import main
from pmkit.io.loader import load_project
from pmkit.report.project import project_document


def ab(path, as_of=None, **kw):
    return project_document(load_project(path, as_of=as_of), as_of, **kw)["actual_burn"]


def test_template_rates(template_copy):
    b = ab(template_copy)                              # as_of = Report date 2026-06-30
    assert (b["actual_to_date"], b["committed_to_date"], b["consumed_to_date"]) == (7575, 15000, 22575)
    assert b["actual_linear_per_period"] == 1262.5     # 7,575 / 6, the PO does not count
    assert b["actual_trailing_per_period"] == 0        # April to June: nothing booked
    v = b["vs_required_linear"]
    assert (v["required_per_period"], v["difference"], v["state"]) == (5000, -3737.5, "under")
    assert b["vs_required_to_go"]["required_per_period"] == 6237.5


def test_template_series(template_copy):
    s = ab(template_copy)["series"]
    assert len(s) == 12
    assert [r["actual"] for r in s[:3]] == [5100, 2475, 0]
    assert [r["committed"] for r in s[:3]] == [0, 0, 15000]
    assert [r["planned"] for r in s[:3]] == [5100, 6600, 18300]
    assert s[2]["cum_actual"] == 7575 and s[2]["cum_consumed"] == 22575 and s[2]["cum_planned"] == 30000
    assert s[1]["actual_change"] == -2625 and s[1]["actual_change_pct"] == pytest.approx(-0.514706)
    assert (s[5]["complete"], s[5]["in_future"]) == (True, False)
    assert (s[6]["in_future"], s[6]["actual_change"]) == (True, None)


def test_trailing_window(template_copy):
    b = ab(template_copy, trailing_n=6)
    assert b["actual_trailing_per_period"] == pytest.approx(7575 / 6, abs=0.01)


def test_insufficient_history(template_copy):
    b = ab(template_copy, date(2026, 2, 28))           # 2 periods ended, trailing needs 3
    assert b["actual_trailing_per_period"] is None
    assert b["actual_trailing_reason"] == "INSUFFICIENT_HISTORY"
    assert b["actual_linear_per_period"] == pytest.approx(7575 / 2)


def test_empty_ledger_is_null_with_reason():
    r = actual_burn([], {1: 100}, 3, 3, 6, date(2026, 3, 31))
    assert (r.linear_rate, r.linear_reason, r.trailing_reason) == (None, "NO_ACTUALS", "NO_ACTUALS")
    assert len(r.series) == 6


def test_before_start_undated_and_after_as_of():
    lines = [BurnLine(date(2025, 12, 20), 0, "Actual", 100),
             BurnLine(None, None, "Actual", 50),
             BurnLine(date(2026, 1, 10), 1, "Actual", 200),
             BurnLine(date(2026, 5, 1), 5, "Actual", 999)]
    r = actual_burn(lines, {}, 2, 2, 3, date(2026, 2, 28))
    assert (r.before_start, r.undated, r.actual_to_date, r.lines_after_as_of) == (100, 50, 350, 1)
    assert r.series[0].cum_actual == 300               # before the first row enters the first cumulative
    assert r.linear_rate == 175


def test_forecast_lines_ignored():
    r = actual_burn([BurnLine(date(2026, 1, 5), 1, "Forecast", 500)], {}, 1, 1, 1, date(2026, 1, 31))
    assert r.actual_to_date == 0 and r.linear_reason == "NO_ACTUALS"


def test_variance():
    assert variance(120, 100) == (20, pytest.approx(0.2), "over")
    assert variance(80, 100)[2] == "under"
    assert variance(None, 100) == (None, None, None)
    assert variance(5, 0) == (5, None, "over")


def test_blocked_with_budget(anonymous_copy):
    b = ab(anonymous_copy)
    assert b["available"] is False and b["series"] is None


def test_cli_trailing_flag(template_copy, tmp_path):
    assert main(["project", str(template_copy), "--out", str(tmp_path / "o"),
                 "--trailing-periods", "2"]) in (0, 1)
