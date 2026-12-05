"""Pricing identities and term-sheet features."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from bondengine.calendars import Roll
from bondengine.daycount import DayCount
from bondengine.errors import SolverError, TermSheetError
from bondengine.pricing import (curve_dirty_price, curve_risk, price_from_yield,
                                settlement_amount, yield_from_price, yield_to_worst, z_spread)

from conftest import make_bond

ISSUE = date(2026, 1, 15)


def test_par_bond_prices_at_par_on_coupon_date():
    assert price_from_yield(make_bond(), ISSUE, 0.07).clean_price == pytest.approx(100, abs=1e-11)


def test_closed_form_annuity():
    y, c, f, n = 0.083, 0.07, 2, 20
    v = 1 / (1 + y / f)
    expected = 100 * (c / f) * (1 - v ** n) / (y / f) + 100 * v ** n
    assert price_from_yield(make_bond(), ISSUE, y).dirty_price == pytest.approx(expected, abs=1e-10)


def test_zero_coupon():
    quote = price_from_yield(make_bond(coupon_rate=0.0), ISSUE, 0.08)
    assert quote.dirty_price == pytest.approx(100 / 1.04 ** 20, abs=1e-11)
    assert quote.macaulay_duration == pytest.approx(10)
    assert quote.accrued_interest == 0


def test_accrued_midperiod_30_360():
    quote = price_from_yield(make_bond(), date(2026, 4, 15), 0.07)
    assert quote.accrued_interest == pytest.approx(7 * 90 / 360)


def test_analytic_risk_matches_finite_differences():
    bond, settle, y, h = make_bond(), date(2026, 5, 3), 0.081, 1e-5
    q = price_from_yield(bond, settle, y)
    up = price_from_yield(bond, settle, y + h).dirty_price
    down = price_from_yield(bond, settle, y - h).dirty_price
    assert q.modified_duration == pytest.approx((down - up) / (2 * h * q.dirty_price), rel=1e-7)
    assert q.convexity == pytest.approx((up - 2 * q.dirty_price + down) / (h * h * q.dirty_price),
                                        rel=1e-4)


def test_ex_coupon_gives_negative_accrued_and_drops_the_coupon():
    bond = make_bond(ex_coupon_days=7)
    before, inside = date(2026, 7, 2), date(2026, 7, 13)
    assert not price_from_yield(bond, before, 0.07).ex_coupon
    quote = price_from_yield(bond, inside, 0.07)
    assert quote.ex_coupon and quote.accrued_interest < 0
    assert len(bond.pricing_flows(inside).times) == 20
    assert bond.pricing_flows(inside).amounts[0] == 0


def test_amortizer_repays_exactly_face_and_prices_per_outstanding():
    bond = make_bond(amortization=((date(2030, 1, 15), 40.0), (date(2033, 1, 15), 35.0)))
    flows = bond.cashflows()
    assert sum(f.principal for f in flows) == pytest.approx(100, abs=1e-12)
    # After the first repayment a par-coupon bond is still par per outstanding unit.
    assert price_from_yield(bond, date(2030, 1, 15), 0.07).clean_price == pytest.approx(100)


def test_full_early_repayment_ends_the_schedule():
    bond = make_bond(amortization=((date(2028, 1, 15), 100.0),))
    assert bond.cashflows()[-1].period_end == date(2028, 1, 15)


def test_step_up_rates_apply_from_their_effective_period():
    bond = make_bond(step_coupons=((date(2031, 1, 15), 0.09),))
    rates = {f.period_start: f.rate for f in bond.cashflows()}
    assert rates[date(2030, 7, 15)] == 0.07 and rates[date(2031, 1, 15)] == 0.09


def test_yield_to_worst_premium_vs_discount_callable():
    bond = make_bond(call_schedule=((date(2029, 1, 15), 100.0),))
    premium, all_candidates = yield_to_worst(bond, ISSUE, 106.0)
    assert premium.redemption_date == date(2029, 1, 15) and len(all_candidates) == 2
    discount, _ = yield_to_worst(bond, ISSUE, 94.0)
    assert discount.redemption_date == date(2036, 1, 15)


def test_floater_resets_at_par_when_spread_matches_discounting(curve):
    start = date(2026, 12, 4)
    terms = dict(issue_date=start, maturity_date=date(2030, 12, 4), floating=True,
                 coupon_rate=0.0, day_count=DayCount.ACT_365F,
                 business_day_roll=Roll.UNADJUSTED)
    fixing = curve.simple_forward(start, make_bond(**terms).periods[0].end)
    bond = make_bond(**terms, current_fixing=fixing)
    assert curve_dirty_price(bond, start, curve) == pytest.approx(100, abs=1e-9)


def test_floater_floor_and_cap(curve):
    for kwargs, expected in ((dict(rate_floor=0.2), 0.2), (dict(rate_cap=0.01), 0.01)):
        bond = make_bond(floating=True, coupon_rate=0.0, current_fixing=0.05, **kwargs)
        flows = bond.cashflows(date(2026, 12, 4), curve)
        assert all(f.rate == expected for f in flows)


def test_z_spread_round_trip_and_key_rate_additivity(curve):
    bond, settle = make_bond(), date(2026, 12, 4)
    price = curve_dirty_price(bond, settle, curve, 0.0150)
    clean = price - bond.pricing_flows(settle).accrued
    assert z_spread(bond, settle, curve, clean) == pytest.approx(0.0150, abs=1e-11)
    risk = curve_risk(bond, settle, curve, 0.015)
    total = sum(k["duration"] for k in risk["key_rate_durations"])
    assert total == pytest.approx(risk["effective_duration"], rel=1e-6)


def test_settlement_amount_is_half_up_decimal():
    bond = make_bond(face_value=100.0)
    assert settlement_amount(bond, 1, 100.005) == Decimal("100.01")
    assert settlement_amount(bond, 3, 99.123456, 40.0) == Decimal("118.95")
    for bad in (0, -1, 1.5):
        with pytest.raises(TermSheetError):
            settlement_amount(bond, bad, 100.0)


@pytest.mark.parametrize("settle", [ISSUE - timedelta(days=1), date(2036, 1, 15)])
def test_settlement_outside_life_rejected(settle):
    with pytest.raises(TermSheetError):
        price_from_yield(make_bond(), settle, 0.07)


@pytest.mark.parametrize("price", [0.0, -5.0, float("nan"), float("inf"), 1e12])
def test_impossible_prices_raise_instead_of_returning_a_number(price):
    with pytest.raises(SolverError):
        yield_from_price(make_bond(), ISSUE, price)


def test_one_day_before_maturity_and_century_bond():
    q = price_from_yield(make_bond(), date(2036, 1, 14), 0.07)
    assert 99.9 < q.clean_price < 100.1
    century = make_bond(maturity_date=date(2126, 1, 15), frequency=12)
    solved = yield_from_price(century, ISSUE, 80.0)
    assert price_from_yield(century, ISSUE, solved.yield_rate).clean_price == pytest.approx(80)


def test_negative_yields_supported():
    q = price_from_yield(make_bond(), ISSUE, -0.01)
    assert yield_from_price(make_bond(), ISSUE, q.clean_price).yield_rate == pytest.approx(-0.01)


def test_zero_day_30_360_stub_does_not_divide_by_zero():
    """Regression (found by fuzzing): 30 Jan -> 31 Jan counts as 0 days."""
    bond = make_bond(issue_date=date(2032, 1, 30), maturity_date=date(2040, 11, 30),
                     frequency=12, day_count=DayCount.THIRTY_E_360_ISDA)
    quote = price_from_yield(bond, date(2032, 1, 30), 0.07)
    assert quote.accrued_interest == 0 and 90 < quote.clean_price < 110


def test_call_on_amortiser_pays_premium_only_on_the_remaining_balance():
    call = date(2030, 1, 15)
    bond = make_bond(amortization=((call, 40.0),), call_schedule=((call, 102.0),))
    flows = bond.pricing_flows(ISSUE, redeem_on=call, redemption_price=102.0)
    assert flows.amounts[-1] == pytest.approx(3.5 + 40 + 60 * 1.02)


def test_shut_period_before_principal_repayment_is_refused():
    bond = make_bond(ex_coupon_days=7, amortization=((date(2027, 1, 15), 40.0),))
    with pytest.raises(TermSheetError):
        price_from_yield(bond, date(2027, 1, 12), 0.07)
