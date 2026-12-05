"""Discount curve: log-linear discount factors (piecewise-constant forwards).

Pillar zero rates are continuously compounded, ACT/365F from the curve date.
"""
from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass
from datetime import date
from typing import Any, Sequence

from .errors import MarketDataError
from .schedule import add_months

DAYS_PER_YEAR = 365.0


@dataclass(frozen=True)
class ZeroCurve:
    curve_date: date
    times: tuple[float, ...]
    zeros: tuple[float, ...]

    def __post_init__(self) -> None:
        if not self.times or len(self.times) != len(self.zeros):
            raise MarketDataError("curve needs matching, non-empty pillar times and rates")
        if any(not math.isfinite(x) for x in (*self.times, *self.zeros)):
            raise MarketDataError("curve contains NaN or infinity")
        if self.times[0] <= 0 or any(b <= a for a, b in zip(self.times, self.times[1:])):
            raise MarketDataError("pillar times must be positive and strictly increasing")
        if any(not -0.5 < z < 1.0 for z in self.zeros):
            raise MarketDataError("zero rate outside (-50%, 100%); check units are decimals")

    def time(self, d: date) -> float:
        return (d - self.curve_date).days / DAYS_PER_YEAR

    def log_df(self, t: float) -> float:
        """ln DF(t); linear between pillars, flat forward beyond the last."""
        if t < 0:
            raise MarketDataError("cannot discount to a date before the curve date")
        ts = (0.0, *self.times)
        ls = (0.0, *(-z * x for z, x in zip(self.zeros, self.times)))
        i = min(max(bisect_left(ts, t), 1), len(ts) - 1)
        slope = (ls[i] - ls[i - 1]) / (ts[i] - ts[i - 1])
        return ls[i - 1] + slope * (t - ts[i - 1])

    def df(self, d: date) -> float:
        return math.exp(self.log_df(self.time(d)))

    def simple_forward(self, start: date, end: date) -> float:
        tau = (end - start).days / DAYS_PER_YEAR
        return (self.df(start) / self.df(end) - 1.0) / tau

    def bumped(self, shift: float, pillar: int | None = None) -> "ZeroCurve":
        """Parallel (pillar=None) or single-pillar zero-rate bump."""
        zeros = tuple(z + shift if pillar is None or i == pillar else z
                      for i, z in enumerate(self.zeros))
        return ZeroCurve(self.curve_date, self.times, zeros)

    @classmethod
    def from_dict(cls, raw: dict[str, Any], *, as_of: date | None = None,
                  max_age_days: int = 5) -> "ZeroCurve":
        """Load from JSON (zero pillars or instruments to bootstrap), with staleness check."""
        try:
            curve_date = date.fromisoformat(raw["curve_date"])
            if as_of is not None:
                age = (as_of - curve_date).days
                if not 0 <= age <= max_age_days:
                    raise MarketDataError(
                        f"curve dated {curve_date} is stale or in the future as of {as_of}")
            if "zero_pillars" in raw:
                pillars = [(date.fromisoformat(d), float(z)) for d, z in raw["zero_pillars"]]
                return cls(curve_date,
                           tuple((d - curve_date).days / DAYS_PER_YEAR for d, _ in pillars),
                           tuple(z for _, z in pillars))
            return bootstrap(curve_date,
                             [(int(m), float(r)) for m, r in raw.get("deposits", [])],
                             [(int(m), float(r)) for m, r in raw.get("par_bonds", [])])
        except MarketDataError:
            raise
        except (KeyError, TypeError, ValueError) as exc:
            raise MarketDataError(f"invalid curve: {exc}") from exc


def bootstrap(curve_date: date, deposits: Sequence[tuple[int, float]],
              par_bonds: Sequence[tuple[int, float]], frequency: int = 2) -> ZeroCurve:
    """Sequentially solve pillars so every input instrument reprices to par.

    deposits: (months, simple rate ACT/365). par_bonds: (months, par coupon).
    Par-bond dates are unadjusted and coupons are coupon/frequency.
    """
    tenors = [m for m, _ in deposits] + [m for m, _ in par_bonds]
    if not tenors or tenors[0] <= 0 or any(b <= a for a, b in zip(tenors, tenors[1:])):
        raise MarketDataError("bootstrap tenors must be positive and strictly increasing")
    times: list[float] = []
    zeros: list[float] = []
    for months, rate in deposits:
        t = (add_months(curve_date, months, False) - curve_date).days / DAYS_PER_YEAR
        growth = 1.0 + rate * t
        if not growth > 0:
            raise MarketDataError("deposit rate implies a non-positive discount factor")
        times.append(t)
        zeros.append(math.log(growth) / t)

    step = 12 // frequency
    for months, coupon in par_bonds:
        if months % step:
            raise MarketDataError(f"par bond tenor {months}m is not a multiple of {step}m")
        pay = [(add_months(curve_date, m, False) - curve_date).days / DAYS_PER_YEAR
               for m in range(step, months + 1, step)]

        def error(z: float, pay=pay, coupon=coupon) -> float:
            trial = ZeroCurve(curve_date, (*times, pay[-1]), (*zeros, z))
            pv = sum(coupon / frequency * math.exp(trial.log_df(t)) for t in pay)
            return pv + math.exp(trial.log_df(pay[-1])) - 1.0

        lo, hi = -0.4, 0.9
        if error(lo) * error(hi) > 0:
            raise MarketDataError(f"cannot bootstrap the {months}m par bond")
        for _ in range(100):  # bisection: slow but unconditionally deterministic
            mid = 0.5 * (lo + hi)
            if error(mid) > 0:
                lo = mid
            else:
                hi = mid
        times.append(pay[-1])
        zeros.append(0.5 * (lo + hi))
    return ZeroCurve(curve_date, tuple(times), tuple(zeros))
