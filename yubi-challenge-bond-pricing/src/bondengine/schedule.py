"""Coupon schedule generation with explicit stub handling.

Dates are always generated from a fixed anchor as ``anchor + k * months`` so a
31st (or month-end) never drifts after passing through a short month.
"""
from __future__ import annotations

import calendar as _cal
from dataclasses import dataclass
from datetime import date

from .daycount import DayCount, is_month_end, year_fraction
from .errors import TermSheetError

FREQUENCIES = (1, 2, 4, 12)


@dataclass(frozen=True)
class Period:
    """One accrual period plus the notional regular periods that cover it."""

    start: date
    end: date
    refs: tuple[tuple[date, date], ...]


def add_months(anchor: date, months: int, end_of_month: bool) -> date:
    y, m = divmod(anchor.month - 1 + months, 12)
    year, month = anchor.year + y, m + 1
    last = _cal.monthrange(year, month)[1]
    day = last if (end_of_month and is_month_end(anchor)) else min(anchor.day, last)
    return date(year, month, day)


def build_schedule(issue: date, maturity: date, frequency: int, *,
                   end_of_month: bool = True,
                   first_coupon: date | None = None) -> list[Period]:
    """Roll backward from maturity. ``first_coupon`` creates a long/short front stub."""
    if frequency not in FREQUENCIES:
        raise TermSheetError(f"frequency must be one of {FREQUENCIES}, got {frequency}")
    if maturity <= issue:
        raise TermSheetError("maturity must be after issue date")
    step = 12 // frequency

    def grid(k: int) -> date:  # k periods before maturity
        return add_months(maturity, -step * k, end_of_month)

    # grid[k] is the regular date k periods before maturity; computed once each.
    grid = [maturity]

    def extend_to(k: int) -> date:
        while len(grid) <= k:
            grid.append(add_months(maturity, -step * len(grid), end_of_month))
        return grid[k]

    stop = first_coupon or issue
    k = 1
    while extend_to(k) > stop:
        k += 1
    ends = list(range(k))  # grid indices of the regular period end dates
    if first_coupon is not None:
        if not issue < first_coupon <= maturity:
            raise TermSheetError("first_coupon must lie in (issue, maturity]")
        if first_coupon != maturity:
            if grid[k] != first_coupon:
                raise TermSheetError("first_coupon is not on the schedule rolled from maturity")
            ends.append(k)

    periods: list[Period] = []
    start = issue
    for k_end in reversed(ends):
        end = grid[k_end]
        j = k_end
        while extend_to(j + 1) > start:
            j += 1
        refs = tuple((grid[i + 1], grid[i]) for i in range(j, k_end - 1, -1))
        periods.append(Period(start, end, refs))
        start = end
    return periods


def accrual_fraction(period: Period, upto: date, convention: DayCount,
                     frequency: int, maturity: date) -> float:
    """Year fraction from period start to ``upto`` (<= period end)."""
    if convention is DayCount.ACT_ACT_ICMA:
        total = 0.0
        for ref_start, ref_end in period.refs:
            lo, hi = max(period.start, ref_start), min(upto, ref_end)
            if hi > lo:
                total += year_fraction(lo, hi, convention, ref_start=ref_start,
                                       ref_end=ref_end, frequency=frequency)
        return total
    return year_fraction(period.start, upto, convention, termination=maturity)


def period_length(period: Period) -> float:
    """Length of the period in regular coupon periods (exactly 1.0 if regular)."""
    total = 0.0
    for ref_start, ref_end in period.refs:
        lo, hi = max(period.start, ref_start), min(period.end, ref_end)
        if hi > lo:
            total += (hi - lo).days / (ref_end - ref_start).days
    return total
