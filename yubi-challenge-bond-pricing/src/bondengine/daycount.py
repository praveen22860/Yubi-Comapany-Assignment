"""Day-count fractions (ISDA 2006 s.4.16, ICMA Rule 251, SIA 30/360 US).

All functions are pure and use integer date arithmetic; the only floating point
operation is the final division, so results are reproducible bit for bit.
"""
from __future__ import annotations

import calendar as _cal
from datetime import date
from enum import Enum

from .errors import TermSheetError


class DayCount(str, Enum):
    THIRTY_360_BOND = "30/360"        # ISDA 2006 "Bond Basis"
    THIRTY_360_US = "30/360-US"       # SIA, with end-of-February rule
    THIRTY_E_360 = "30E/360"          # Eurobond basis
    THIRTY_E_360_ISDA = "30E/360-ISDA"
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    ACT_ACT_ISDA = "ACT/ACT-ISDA"
    ACT_ACT_ICMA = "ACT/ACT-ICMA"


def is_month_end(d: date) -> bool:
    return d.day == _cal.monthrange(d.year, d.month)[1]


def _is_feb_end(d: date) -> bool:
    return d.month == 2 and is_month_end(d)


def _days_30_360(y1: int, m1: int, d1: int, y2: int, m2: int, d2: int) -> int:
    return 360 * (y2 - y1) + 30 * (m2 - m1) + (d2 - d1)


def day_count(start: date, end: date, convention: DayCount,
              termination: date | None = None) -> int:
    """Number of days between two dates (the numerator of the fraction)."""
    d1, d2 = start.day, end.day
    if convention is DayCount.THIRTY_360_BOND:
        d1 = min(d1, 30)
        if d2 == 31 and d1 == 30:
            d2 = 30
    elif convention is DayCount.THIRTY_360_US:
        if _is_feb_end(start) and _is_feb_end(end):
            d2 = 30
        if _is_feb_end(start):
            d1 = 30
        if d2 == 31 and d1 >= 30:
            d2 = 30
        d1 = min(d1, 30)
    elif convention is DayCount.THIRTY_E_360:
        d1, d2 = min(d1, 30), min(d2, 30)
    elif convention is DayCount.THIRTY_E_360_ISDA:
        if is_month_end(start):
            d1 = 30
        if is_month_end(end) and not (end == termination and end.month == 2):
            d2 = 30
    else:
        return (end - start).days
    return _days_30_360(start.year, start.month, d1, end.year, end.month, d2)


def year_fraction(start: date, end: date, convention: DayCount, *,
                  ref_start: date | None = None, ref_end: date | None = None,
                  frequency: int | None = None,
                  termination: date | None = None) -> float:
    """Year fraction for [start, end).

    ACT/ACT-ICMA needs the reference (regular) coupon period and frequency;
    stubs are handled by the caller splitting across notional periods.
    """
    if end < start:
        return -year_fraction(end, start, convention, ref_start=ref_start,
                              ref_end=ref_end, frequency=frequency,
                              termination=termination)
    if convention is DayCount.ACT_360:
        return (end - start).days / 360
    if convention is DayCount.ACT_365F:
        return (end - start).days / 365
    if convention is DayCount.ACT_ACT_ISDA:
        return _act_act_isda(start, end)
    if convention is DayCount.ACT_ACT_ICMA:
        if ref_start is None or ref_end is None or not frequency:
            raise TermSheetError("ACT/ACT-ICMA requires a reference period and frequency")
        return (end - start).days / (frequency * (ref_end - ref_start).days)
    return day_count(start, end, convention, termination) / 360


def _act_act_isda(start: date, end: date) -> float:
    if start.year == end.year:
        return (end - start).days / (366 if _cal.isleap(start.year) else 365)
    first = (date(start.year + 1, 1, 1) - start).days / (366 if _cal.isleap(start.year) else 365)
    last = (end - date(end.year, 1, 1)).days / (366 if _cal.isleap(end.year) else 365)
    return first + (end.year - start.year - 1) + last
