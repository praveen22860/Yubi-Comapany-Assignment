"""Seeded random portfolios for benchmarks and stress tests (not market data)."""
from __future__ import annotations

import random
from datetime import date, timedelta

from .bond import Bond, BondSpec
from .daycount import DayCount
from .schedule import add_months


def random_bonds(n: int, seed: int, settlement: date) -> list[Bond]:
    rng = random.Random(seed)
    bonds = []
    for i in range(n):
        frequency = rng.choice((1, 2, 4, 12))
        maturity = settlement + timedelta(days=rng.randint(30, 365 * 30))
        issue = add_months(maturity, -12 * ((maturity - settlement).days // 365 + 1
                                            + rng.randint(0, 3)), False)
        bonds.append(Bond.build(BondSpec(
            isin=f"SYN{i:07d}", issue_date=issue, maturity_date=maturity,
            coupon_rate=rng.randint(0, 1400) / 10_000, frequency=frequency,
            day_count=rng.choice(list(DayCount)))))
    return bonds
