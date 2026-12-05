import math
import random

import numpy as np
import pytest
from hypothesis import given, strategies as st

from bondengine.demand import Order, build_book, fit_elasticity
from bondengine.errors import MarketDataError

orders = st.lists(st.tuples(st.sampled_from([98.0, 99.0, 99.5, 100.0, 100.5]),
                            st.integers(1, 10_000)), min_size=0, max_size=40).map(
    lambda rows: [Order(f"O{i:03d}", p, q) for i, (p, q) in enumerate(rows)])


@given(orders, st.integers(1, 50_000), st.sampled_from([0.0, 99.0, 101.0]))
def test_book_invariants(book, issue, reserve):
    res = build_book(book, issue, reserve)
    assert res.allocated_lots == min(issue, res.demand_lots)        # conservation
    for o in book:
        got = res.allocations[o.order_id]
        assert 0 <= got <= o.lots                                    # never over-allocate
        if o.price < reserve or (res.clearing_price and o.price < res.clearing_price):
            assert got == 0                                          # price priority
        if res.clearing_price and o.price > res.clearing_price:
            assert got == o.lots


@given(orders, st.integers(1, 50_000), st.randoms(use_true_random=False))
def test_allocation_is_independent_of_arrival_order(book, issue, rnd):
    shuffled = book[:]
    rnd.shuffle(shuffled)
    assert build_book(book, issue).allocations == build_book(shuffled, issue).allocations


def test_huge_lot_counts_stay_exact():
    res = build_book([Order("a", 100, 10**18), Order("b", 100, 10**18 + 1)], 10**18 + 7)
    assert res.allocated_lots == 10**18 + 7


@pytest.mark.parametrize("bad", [
    [Order("a", 100, 1), Order("a", 99, 1)], [Order("a", float("nan"), 1)],
    [Order("a", 100, 0)], [Order("a", 100, 1.5)]])
def test_bad_orders_rejected(bad):
    with pytest.raises(MarketDataError):
        build_book(bad, 10)


def test_elasticity_recovers_known_value_and_ignores_row_order():
    rng = random.Random(4)
    prices = [98 + 4 * rng.random() for _ in range(200)]
    quantities = [1e4 * (p / 100) ** -25 * math.exp(rng.gauss(0, 0.05)) for p in prices]
    fit = fit_elasticity(prices, quantities)
    assert fit.ci_low < -25 < fit.ci_high
    assert fit.elasticity == pytest.approx(-25, abs=1.5)
    assert fit_elasticity(prices[::-1], quantities[::-1]) == fit
    price, extrapolated = fit.price_for_quantity(fit.quantity_at(100.0))
    assert price == pytest.approx(100.0) and not extrapolated


def test_elasticity_flags_unreliable_data():
    fit = fit_elasticity([99, 100, 101], [10, 11, 12])
    assert fit.warnings
    with pytest.raises(MarketDataError):
        fit.price_for_quantity(10)
    for prices, quantities in (([100, 100, 100], [1, 2, 3]), ([1, 2], [1, 2]),
                               ([99, 100, np.nan], [1, 2, 3]), ([99, 100, 101], [1, 0, 3])):
        with pytest.raises(MarketDataError):
            fit_elasticity(prices, quantities)
