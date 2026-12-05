"""Properties that must hold for any input, plus determinism guarantees."""
from datetime import date, timedelta

import numpy as np
from hypothesis import given, strategies as st

from bondengine.curve import bootstrap
from bondengine.daycount import DayCount
from bondengine.kernel import (FlowTape, dirty_price, parallel_solve_yield, price_and_risk,
                               solve_yield)
from bondengine.pricing import price_from_yield, yield_from_price
from bondengine.reference import reference_dirty_price
from bondengine.synthetic import random_bonds

from conftest import make_bond

SETTLE = date(2026, 12, 4)

bonds = st.builds(
    lambda days, coupon, freq, dc: make_bond(
        issue_date=SETTLE - timedelta(days=400), maturity_date=SETTLE + timedelta(days=days),
        coupon_rate=coupon / 10_000, frequency=freq, day_count=dc),
    st.integers(40, 365 * 40), st.integers(0, 2000), st.sampled_from([1, 2, 4, 12]),
    st.sampled_from(list(DayCount)))
yields = st.floats(-0.02, 0.40, allow_nan=False)


@given(bonds, yields)
def test_yield_price_round_trip(bond, y):
    quote = price_from_yield(bond, SETTLE, y)
    solved = yield_from_price(bond, SETTLE, quote.clean_price)
    again = price_from_yield(bond, SETTLE, solved.yield_rate)
    assert abs(again.clean_price - quote.clean_price) < 1e-8


@given(bonds, yields)
def test_price_decreases_and_is_convex_in_yield(bond, y):
    low, mid, high = (price_from_yield(bond, SETTLE, y + d).dirty_price for d in (-0.01, 0, 0.01))
    assert low > mid > high
    assert low + high - 2 * mid > 0


@given(bonds, yields)
def test_clean_plus_accrued_is_dirty_and_duration_bounded(bond, y):
    q = price_from_yield(bond, SETTLE, y)
    assert abs(q.clean_price + q.accrued_interest - q.dirty_price) < 1e-9
    life = (bond.spec.maturity_date - SETTLE).days / 365
    assert 0 <= q.macaulay_duration <= life * 1.03 + 0.02
    assert q.dv01 > 0


def _tape(n=600, seed=3):
    flows = [b.pricing_flows(SETTLE) for b in random_bonds(n, seed, SETTLE)]
    return flows, FlowTape.from_flows(flows), np.random.default_rng(seed).uniform(0.0, 0.2, n)


def test_batch_equals_one_at_a_time_bit_for_bit():
    flows, tape, y = _tape()
    prices = dirty_price(tape, y)
    solved = solve_yield(tape, prices)
    for i in range(0, tape.n, 7):
        solo = FlowTape.from_flows([flows[i]])
        assert dirty_price(solo, y[i:i + 1])[0] == prices[i]
        assert solve_yield(solo, prices[i:i + 1])[0] == solved[i]


def test_thread_count_and_chunking_do_not_change_results():
    _, tape, y = _tape()
    prices = dirty_price(tape, y)
    expected = solve_yield(tape, prices)
    for workers, chunk in ((1, 1000), (2, 17), (8, 101)):
        got = parallel_solve_yield(tape, prices, workers, chunk)
        assert np.array_equal(got, expected)


def test_one_infeasible_target_does_not_poison_the_batch():
    _, tape, y = _tape(50)
    prices = dirty_price(tape, y)
    bad = prices.copy()
    bad[[3, 11, 20]] = [np.nan, -1.0, 1e300]
    out = solve_yield(tape, bad)
    assert np.isnan(out[[3, 11, 20]]).all()
    keep = np.ones(50, bool)
    keep[[3, 11, 20]] = False
    assert np.array_equal(out[keep], solve_yield(tape, prices)[keep])


def test_float_kernel_matches_40_digit_decimal_oracle():
    flows, tape, y = _tape(120, seed=9)
    prices = dirty_price(tape, y)
    assert np.array_equal(price_and_risk(tape, y)["dirty"], prices)
    for i, f in enumerate(flows):
        assert abs(float(reference_dirty_price(f, float(y[i]))) - prices[i]) < 1e-9


def test_bootstrap_reprices_every_input_instrument_to_par():
    deposits = [(3, 0.055), (6, 0.056)]
    pars = [(12, 0.058), (36, 0.062), (120, 0.0685), (360, 0.072)]
    curve = bootstrap(SETTLE, deposits, pars)
    for months, rate in pars:
        from bondengine.schedule import add_months
        dates = [add_months(SETTLE, m, False) for m in range(6, months + 1, 6)]
        pv = sum(rate / 2 * curve.df(d) for d in dates) + curve.df(dates[-1])
        assert abs(pv - 1) < 1e-12
