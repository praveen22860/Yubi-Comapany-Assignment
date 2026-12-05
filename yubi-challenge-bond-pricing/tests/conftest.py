from datetime import date
from pathlib import Path

import pytest
from hypothesis import settings

from bondengine.bond import Bond, BondSpec
from bondengine.curve import ZeroCurve

# Derandomised: the same examples run on every machine and every CI job.
settings.register_profile("repro", derandomize=True, deadline=None, max_examples=150)
settings.load_profile("repro")

DATA = Path(__file__).resolve().parents[1] / "data"


def make_bond(**overrides):
    base = dict(isin="T", issue_date=date(2026, 1, 15), maturity_date=date(2036, 1, 15),
                coupon_rate=0.07, frequency=2)
    base.update(overrides)
    return Bond.build(BondSpec(**base))


@pytest.fixture
def curve():
    return ZeroCurve(date(2026, 12, 4), (0.25, 1.0, 3.0, 5.0, 10.0, 30.0),
                     (0.054, 0.057, 0.061, 0.064, 0.068, 0.071))
