"""Mapping between T-column indices and calendar dates.

T1 is period 1 and starts on the workbook's ``T1 start date``. Periods are
calendar months, weeks (7 days) or years, per the ``Period type`` on Overview.
A date before T1 maps to period 0 or below; callers decide whether to flag it.

Capacity is deliberately flat (brief 4.4): this module only answers "which
period", never "how many working hours".
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, timedelta
from enum import Enum


class PeriodType(str, Enum):
    MONTH = "Month"
    WEEK = "Week"
    YEAR = "Year"

    @classmethod
    def parse(cls, value: str) -> "PeriodType":
        for member in cls:
            if member.value.lower() == str(value).strip().lower():
                return member
        raise ValueError(f"Unknown period type: {value!r}")


def add_months(d: date, months: int) -> date:
    """Shift ``d`` by whole months, clamping the day to the target month's length."""
    index = d.year * 12 + (d.month - 1) + months
    year, month0 = divmod(index, 12)
    month = month0 + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


@dataclass(frozen=True)
class PeriodCalendar:
    period_type: PeriodType
    t1_start: date

    def start(self, n: int) -> date:
        """First day of period ``n`` (n may be <= 0 for dates before T1)."""
        k = n - 1
        if self.period_type is PeriodType.MONTH:
            return add_months(self.t1_start, k)
        if self.period_type is PeriodType.WEEK:
            return self.t1_start + timedelta(weeks=k)
        return add_months(self.t1_start, 12 * k)

    def end(self, n: int) -> date:
        """Last day of period ``n``, inclusive."""
        return self.start(n + 1) - timedelta(days=1)

    def period_of(self, d: date) -> int:
        """Period number containing ``d``. Returns <= 0 for dates before T1."""
        if self.period_type is PeriodType.WEEK:
            return (d - self.t1_start).days // 7 + 1
        step = 1 if self.period_type is PeriodType.MONTH else 12
        # Estimate from calendar months, then correct for day-of-month boundaries.
        months = (d.year - self.t1_start.year) * 12 + (d.month - self.t1_start.month)
        n = months // step + 1
        while self.start(n) > d:
            n -= 1
        while self.start(n + 1) <= d:
            n += 1
        return n

    def elapsed(self, as_of: date) -> int:
        """Number of whole periods ending on or before ``as_of`` (never negative)."""
        n = self.period_of(as_of)
        if self.end(n) > as_of:
            n -= 1
        return max(n, 0)

    def periods_until(self, end_date: date) -> int:
        """Number of the period containing ``end_date`` (the project's last period)."""
        return self.period_of(end_date)
