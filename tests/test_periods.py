from datetime import date

import pytest

from pmkit.model.periods import PeriodCalendar, PeriodType, add_months

MONTH = PeriodCalendar(PeriodType.MONTH, date(2026, 1, 1))
WEEK = PeriodCalendar(PeriodType.WEEK, date(2026, 1, 5))
YEAR = PeriodCalendar(PeriodType.YEAR, date(2026, 1, 1))


def test_t1_is_period_one():
    assert MONTH.period_of(date(2026, 1, 1)) == 1
    assert MONTH.start(1) == date(2026, 1, 1)


def test_month_boundaries_follow_calendar_months():
    assert MONTH.end(1) == date(2026, 1, 31)
    assert MONTH.end(2) == date(2026, 2, 28)
    assert MONTH.period_of(date(2026, 3, 15)) == 3
    assert MONTH.period_of(date(2026, 12, 31)) == 12


def test_dates_before_t1_are_period_zero_or_below():
    assert MONTH.period_of(date(2025, 12, 31)) == 0
    assert MONTH.period_of(date(2025, 1, 19)) == -11


def test_week_periods_are_seven_days():
    assert WEEK.period_of(date(2026, 1, 11)) == 1
    assert WEEK.period_of(date(2026, 1, 12)) == 2
    assert WEEK.end(2) == date(2026, 1, 18)


def test_year_periods():
    assert YEAR.period_of(date(2027, 6, 1)) == 2
    assert YEAR.end(1) == date(2026, 12, 31)


def test_elapsed_counts_completed_periods_only():
    # Brief section 8 sketch: report date 2026-06-30 -> 6 periods elapsed.
    assert MONTH.elapsed(date(2026, 6, 30)) == 6
    assert MONTH.elapsed(date(2026, 6, 29)) == 5
    assert MONTH.elapsed(date(2025, 6, 1)) == 0


def test_periods_until_project_end():
    assert MONTH.periods_until(date(2026, 12, 31)) == 12
    # Anonymised workbook: 2027-2031 project against T1 = 2026-01-01.
    assert MONTH.periods_until(date(2031, 12, 31)) == 72


def test_mid_month_anchor_clamps_day():
    cal = PeriodCalendar(PeriodType.MONTH, date(2026, 1, 31))
    assert cal.start(2) == date(2026, 2, 28)
    assert cal.period_of(date(2026, 2, 27)) == 1
    assert cal.period_of(date(2026, 2, 28)) == 2


def test_add_months_negative():
    assert add_months(date(2026, 3, 31), -1) == date(2026, 2, 28)


def test_parse_period_type():
    assert PeriodType.parse(" month ") is PeriodType.MONTH
    with pytest.raises(ValueError):
        PeriodType.parse("Quarter")
