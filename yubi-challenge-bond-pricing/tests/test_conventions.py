"""Day counts, calendars and schedules against hand-checked values."""
from datetime import date

import pytest

from bondengine.calendars import Calendar, Roll
from bondengine.daycount import DayCount as DC, day_count, year_fraction
from bondengine.errors import MarketDataError, TermSheetError
from bondengine.schedule import add_months, build_schedule, period_length


@pytest.mark.parametrize("start,end,convention,days", [
    (date(2027, 1, 31), date(2027, 3, 31), DC.THIRTY_360_BOND, 60),
    (date(2027, 1, 30), date(2027, 3, 31), DC.THIRTY_360_BOND, 60),
    (date(2027, 1, 29), date(2027, 3, 31), DC.THIRTY_360_BOND, 62),
    (date(2027, 1, 29), date(2027, 3, 31), DC.THIRTY_E_360, 61),
    (date(2027, 2, 28), date(2027, 3, 31), DC.THIRTY_360_US, 30),
    (date(2027, 2, 28), date(2027, 3, 31), DC.THIRTY_360_BOND, 33),
    (date(2027, 2, 28), date(2027, 8, 31), DC.THIRTY_E_360_ISDA, 180),
])
def test_thirty_360_family(start, end, convention, days):
    assert day_count(start, end, convention) == days


def test_30e_isda_february_maturity_is_not_rolled_to_30():
    start, end = date(2027, 8, 31), date(2028, 2, 29)
    assert day_count(start, end, DC.THIRTY_E_360_ISDA) == 180
    assert day_count(start, end, DC.THIRTY_E_360_ISDA, termination=end) == 179


def test_actual_conventions_isda_example():
    # ISDA "EMU and market conventions" example: 1 Nov 2003 to 1 May 2004.
    start, end = date(2003, 11, 1), date(2004, 5, 1)
    assert year_fraction(start, end, DC.ACT_ACT_ISDA) == pytest.approx(61 / 365 + 121 / 366)
    assert year_fraction(start, end, DC.ACT_365F) == 182 / 365
    assert year_fraction(start, end, DC.ACT_360) == 182 / 360
    assert year_fraction(start, end, DC.ACT_ACT_ICMA, ref_start=start,
                         ref_end=end, frequency=2) == 0.5


def test_icma_without_reference_period_is_refused():
    with pytest.raises(TermSheetError):
        year_fraction(date(2027, 1, 1), date(2027, 2, 1), DC.ACT_ACT_ICMA)


def test_month_end_does_not_drift():
    dates = [add_months(date(2027, 8, 31), 6 * k, True) for k in range(4)]
    assert dates == [date(2027, 8, 31), date(2028, 2, 29), date(2028, 8, 31), date(2029, 2, 28)]


def test_front_stubs_short_and_long():
    short = build_schedule(date(2026, 3, 1), date(2029, 1, 15), 2)
    assert short[0].end == date(2026, 7, 15) and period_length(short[0]) < 1
    long_ = build_schedule(date(2026, 3, 1), date(2029, 1, 15), 2,
                           first_coupon=date(2027, 1, 15))
    assert long_[0].end == date(2027, 1, 15) and 1 < period_length(long_[0]) < 2
    assert all(period_length(p) == 1.0 for p in long_[1:])
    assert all(a.end == b.start for a, b in zip(long_, long_[1:]))


@pytest.mark.parametrize("kwargs", [
    dict(frequency=3),
    dict(first_coupon=date(2027, 2, 2)),
    dict(first_coupon=date(2020, 1, 15)),
])
def test_bad_schedule_inputs_rejected(kwargs):
    args = dict(frequency=2) | kwargs
    with pytest.raises(TermSheetError):
        build_schedule(date(2026, 3, 1), date(2029, 1, 15), **args)


def test_roll_conventions():
    cal = Calendar(frozenset({date(2027, 5, 31)}))
    saturday = date(2027, 5, 29)
    assert cal.adjust(saturday, Roll.FOLLOWING) == date(2027, 6, 1)
    assert cal.adjust(saturday, Roll.MODIFIED_FOLLOWING) == date(2027, 5, 28)
    assert cal.adjust(saturday, Roll.PRECEDING) == date(2027, 5, 28)
    assert cal.adjust(date(2027, 5, 1), Roll.MODIFIED_PRECEDING) == date(2027, 5, 3)
    assert cal.adjust(saturday, Roll.UNADJUSTED) == saturday


def test_calendar_with_no_business_days_cannot_loop_forever():
    with pytest.raises(MarketDataError):
        Calendar(weekend=frozenset(range(7)))
