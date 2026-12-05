"""Independent cross-check against QuantLib (test-only dependency)."""
import random
from datetime import date

import pytest

from bondengine.daycount import DayCount
from bondengine.pricing import price_from_yield
from bondengine.schedule import add_months

from conftest import make_bond

ql = pytest.importorskip("QuantLib")


def _d(d):
    return ql.Date(d.day, d.month, d.year)


def _freq(f):
    return {1: ql.Annual, 2: ql.Semiannual, 4: ql.Quarterly, 12: ql.Monthly}[f]


def _cases(n=200):
    rng = random.Random(2026)
    for _ in range(n):
        freq = rng.choice((1, 2, 4))
        years = rng.randint(1, 30)
        # Day <= 28 keeps both libraries on identical, regular schedules.
        issue = date(2026, rng.randint(1, 12), rng.randint(1, 28))
        maturity = add_months(issue, 12 * years, False)
        settle = date.fromordinal(rng.randint(issue.toordinal(), maturity.toordinal() - 40))
        yield issue, maturity, settle, freq, rng.randint(0, 1500) / 1e4, rng.uniform(0.001, 0.18)


@pytest.mark.parametrize("convention", [DayCount.THIRTY_360_BOND, DayCount.ACT_ACT_ICMA])
def test_price_accrued_duration_convexity_parity(convention):
    for issue, maturity, settle, freq, coupon, y in _cases():
        ql.Settings.instance().evaluationDate = _d(settle)
        schedule = ql.Schedule(_d(issue), _d(maturity), ql.Period(_freq(freq)), ql.NullCalendar(),
                               ql.Unadjusted, ql.Unadjusted, ql.DateGeneration.Backward, False)
        counter = (ql.Thirty360(ql.Thirty360.BondBasis)
                   if convention is DayCount.THIRTY_360_BOND
                   else ql.ActualActual(ql.ActualActual.ISMA, schedule))
        reference = ql.FixedRateBond(0, 100.0, schedule, [coupon], counter, ql.Unadjusted)
        rate = ql.InterestRate(y, counter, ql.Compounded, _freq(freq))
        ours = price_from_yield(make_bond(
            issue_date=issue, maturity_date=maturity, coupon_rate=coupon, frequency=freq,
            day_count=convention, end_of_month=False), settle, y)

        context = f"{issue} {maturity} {settle} f={freq} c={coupon} y={y}"
        clean = ql.BondFunctions.cleanPrice(reference, rate, _d(settle))
        accrued = ql.BondFunctions.accruedAmount(reference, _d(settle))
        assert ours.accrued_interest == pytest.approx(accrued, abs=1e-9), context
        assert ours.clean_price == pytest.approx(clean, abs=1e-7), context
        modified = ql.BondFunctions.duration(reference, rate, ql.Duration.Modified, _d(settle))
        assert ours.modified_duration == pytest.approx(modified, rel=1e-7), context
        convexity = ql.BondFunctions.convexity(reference, rate, _d(settle))
        assert ours.convexity == pytest.approx(convexity, rel=1e-7), context


def test_day_count_parity_on_random_date_pairs():
    from bondengine.daycount import year_fraction
    pairs = {
        DayCount.THIRTY_360_BOND: ql.Thirty360(ql.Thirty360.BondBasis),
        DayCount.THIRTY_E_360: ql.Thirty360(ql.Thirty360.European),
        DayCount.THIRTY_360_US: ql.Thirty360(ql.Thirty360.USA),
        DayCount.ACT_360: ql.Actual360(),
        DayCount.ACT_365F: ql.Actual365Fixed(),
        DayCount.ACT_ACT_ISDA: ql.ActualActual(ql.ActualActual.ISDA),
    }
    rng = random.Random(1)
    lo, hi = date(2000, 1, 1).toordinal(), date(2060, 1, 1).toordinal()
    month_ends = [date(y, m, 1).toordinal() - 1 for y in range(2001, 2040) for m in range(1, 13)]
    for i in range(6000):
        a, b = sorted(rng.choice(month_ends) if i % 2 else rng.randint(lo, hi) for _ in range(2))
        start, end = date.fromordinal(a), date.fromordinal(b)
        for convention, reference in pairs.items():
            expected = reference.yearFraction(_d(start), _d(end))
            assert year_fraction(start, end, convention) == pytest.approx(expected, abs=1e-12), (
                convention, start, end)


@pytest.mark.parametrize("kind", ["month_end", "front_stub"])
def test_irregular_schedules_accrued_parity_and_icma_price_parity(kind):
    """Month-end rolls and stubs.

    Accrued matches for both conventions. Price is compared for ACT/ACT-ICMA
    only: for 30/360 QuantLib spaces discounting by year fraction while this
    engine counts each regular period as exactly one (street convention).
    """
    rng = random.Random(8)
    for _ in range(300):
        freq = rng.choice((1, 2, 4))
        if kind == "month_end":
            first = date(rng.randint(2030, 2045), rng.randint(1, 12), 1)
            maturity = date.fromordinal(add_months(first, 1, False).toordinal() - 1)
            issue = add_months(maturity, -12 * rng.randint(1, 15), True)
        else:
            maturity = date(rng.randint(2030, 2045), rng.randint(1, 12), rng.randint(1, 28))
            issue = date.fromordinal(add_months(maturity, -12 * rng.randint(1, 3), False)
                                     .toordinal() - rng.randint(5, 80))
        settle = date.fromordinal(rng.randint(issue.toordinal(), maturity.toordinal() - 40))
        ql.Settings.instance().evaluationDate = _d(settle)
        schedule = ql.Schedule(_d(issue), _d(maturity), ql.Period(_freq(freq)), ql.NullCalendar(),
                               ql.Unadjusted, ql.Unadjusted, ql.DateGeneration.Backward,
                               kind == "month_end")
        for convention in (DayCount.THIRTY_360_BOND, DayCount.ACT_ACT_ICMA):
            counter = (ql.Thirty360(ql.Thirty360.BondBasis)
                       if convention is DayCount.THIRTY_360_BOND
                       else ql.ActualActual(ql.ActualActual.ISMA, schedule))
            reference = ql.FixedRateBond(0, 100.0, schedule, [0.08], counter, ql.Unadjusted)
            ours = price_from_yield(make_bond(
                issue_date=issue, maturity_date=maturity, coupon_rate=0.08, frequency=freq,
                day_count=convention, end_of_month=kind == "month_end"), settle, 0.09)
            context = f"{issue} {maturity} {settle} f={freq} {convention}"
            assert ours.accrued_interest == pytest.approx(
                ql.BondFunctions.accruedAmount(reference, _d(settle)), abs=1e-9), context
            if convention is DayCount.ACT_ACT_ICMA:
                rate = ql.InterestRate(0.09, counter, ql.Compounded, _freq(freq))
                assert ours.clean_price == pytest.approx(
                    ql.BondFunctions.cleanPrice(reference, rate, _d(settle)), abs=1e-7), context


def test_amortising_bond_parity():
    issue, maturity = date(2026, 1, 15), date(2031, 1, 15)
    bond = make_bond(issue_date=issue, maturity_date=maturity, coupon_rate=0.09, frequency=2,
                     day_count=DayCount.THIRTY_360_BOND,
                     amortization=((date(2028, 1, 15), 25.0), (date(2029, 7, 15), 35.0)))
    schedule = ql.Schedule(_d(issue), _d(maturity), ql.Period(ql.Semiannual), ql.NullCalendar(),
                           ql.Unadjusted, ql.Unadjusted, ql.DateGeneration.Backward, False)
    counter = ql.Thirty360(ql.Thirty360.BondBasis)
    notionals = [100.0] * 4 + [75.0] * 3 + [40.0] * 3
    reference = ql.AmortizingFixedRateBond(0, notionals, schedule, [0.09], counter,
                                           ql.Unadjusted)
    rate = ql.InterestRate(0.085, counter, ql.Compounded, ql.Semiannual)
    for settle in (date(2026, 3, 3), date(2028, 5, 20), date(2030, 2, 1)):
        ql.Settings.instance().evaluationDate = _d(settle)
        ours = price_from_yield(bond, settle, 0.085)
        # Both quote per 100 of principal outstanding at settlement.
        assert ours.clean_price == pytest.approx(
            ql.BondFunctions.cleanPrice(reference, rate, _d(settle)), abs=1e-8), settle
        assert ours.accrued_interest == pytest.approx(
            ql.BondFunctions.accruedAmount(reference, _d(settle)), abs=1e-9), settle
