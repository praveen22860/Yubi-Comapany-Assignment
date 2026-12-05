"""Price elasticity of demand and uniform-price book building.

Quantities are whole lots (int), so allocation conservation is exact.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence

import numpy as np

from .errors import MarketDataError

MIN_OBSERVATIONS = 8
MAX_LOTS = 10**19


@dataclass(frozen=True)
class ElasticityFit:
    elasticity: float          # d ln Q / d ln P
    intercept: float
    std_error: float           # HC1 heteroskedasticity-robust
    ci_low: float              # 95% pairs bootstrap, fixed seed
    ci_high: float
    r_squared: float
    n: int
    price_min: float
    price_max: float
    warnings: tuple[str, ...]

    def quantity_at(self, price: float) -> float:
        return _safe_exp(self.intercept + self.elasticity * math.log(price))

    def price_for_quantity(self, quantity: float) -> tuple[float, bool]:
        """(price clearing ``quantity``, True if that is outside the observed range)."""
        if not (math.isfinite(quantity) and quantity > 0):
            raise MarketDataError("target quantity must be positive and finite")
        if self.elasticity >= 0:
            raise MarketDataError("demand is not downward sloping; no clearing price")
        price = _safe_exp((math.log(quantity) - self.intercept) / self.elasticity)
        return price, not self.price_min <= price <= self.price_max


def _safe_exp(x: float) -> float:
    if not -700 < x < 700:
        raise MarketDataError("result is outside the representable range")
    return math.exp(x)


def _ols(x: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    xc = x - x.mean()
    slope = float(np.dot(xc, y - y.mean()) / np.dot(xc, xc))
    return slope, float(y.mean() - slope * x.mean())


def fit_elasticity(prices: Sequence[float], quantities: Sequence[float], *,
                   bootstrap: int = 2000, seed: int = 7) -> ElasticityFit:
    """Constant-elasticity fit ln Q = a + e ln P.

    This is a descriptive regression. If prices were set in response to demand,
    the slope is biased (simultaneity); an instrument is needed for causal use.
    """
    p = np.asarray(prices, dtype=np.float64)
    q = np.asarray(quantities, dtype=np.float64)
    if p.shape != q.shape or p.ndim != 1 or len(p) < 3:
        raise MarketDataError("need at least 3 matching price/quantity observations")
    if not (np.isfinite(p).all() and np.isfinite(q).all() and (p > 0).all() and (q > 0).all()):
        raise MarketDataError("prices and quantities must be positive and finite")
    order = np.lexsort((q, p))              # result independent of input row order
    x, y = np.log(p[order]), np.log(q[order])
    if np.ptp(x) < 1e-6:
        raise MarketDataError("prices do not vary; elasticity is not identifiable")

    n = len(x)
    slope, intercept = _ols(x, y)
    resid = y - intercept - slope * x
    xc = x - x.mean()
    sxx = float(np.dot(xc, xc))
    std_error = math.sqrt(n / (n - 2) * float(np.sum((xc * resid) ** 2))) / sxx
    sst = float(np.sum((y - y.mean()) ** 2))
    r2 = 1.0 - float(np.sum(resid ** 2)) / sst if sst > 0 else 0.0

    rng = np.random.default_rng(seed)
    block = max(1, 200_000 // n)  # bounds memory for large inputs
    parts = []
    for done in range(0, bootstrap, block):
        samples = rng.integers(0, n, size=(min(block, bootstrap - done), n))
        bx, by = x[samples], y[samples]
        bxc = bx - bx.mean(axis=1, keepdims=True)
        den = (bxc ** 2).sum(axis=1)
        ok = den > 1e-12
        parts.append((bxc[ok] * by[ok]).sum(axis=1) / den[ok])
    slopes = np.concatenate(parts)
    ci_low, ci_high = (float(v) for v in np.percentile(slopes, [2.5, 97.5]))

    warnings = []
    if n < MIN_OBSERVATIONS:
        warnings.append(f"only {n} observations; interval is unreliable")
    if slope >= 0:
        warnings.append("estimated elasticity is non-negative (check for confounding)")
    elif ci_high >= 0:
        warnings.append("95% interval includes zero")
    if r2 < 0.5:
        warnings.append(f"weak fit (R^2 = {r2:.2f})")
    return ElasticityFit(slope, intercept, std_error, ci_low, ci_high, r2, n,
                         float(p.min()), float(p.max()), tuple(warnings))


@dataclass(frozen=True)
class Order:
    order_id: str
    price: float     # highest price the investor will pay
    lots: int


@dataclass(frozen=True)
class BookResult:
    clearing_price: float | None
    demand_lots: int                       # demand at or above reserve
    allocated_lots: int
    issue_lots: int
    allocations: dict[str, int]
    curve: tuple[tuple[float, int], ...]   # (price, cumulative lots), price descending

    @property
    def cover_ratio(self) -> float:
        return self.demand_lots / self.issue_lots


def build_book(orders: Sequence[Order], issue_lots: int,
               reserve_price: float = 0.0) -> BookResult:
    """Uniform-price auction with pro-rata (largest remainder) at the margin."""
    if (not isinstance(issue_lots, int) or isinstance(issue_lots, bool)
            or not 0 < issue_lots <= MAX_LOTS):
        raise MarketDataError(f"issue_lots must be an integer in [1, {MAX_LOTS}]")
    if not (math.isfinite(reserve_price) and reserve_price >= 0):
        raise MarketDataError("reserve_price must be finite and non-negative")
    seen: set[str] = set()
    for o in orders:
        if o.order_id in seen:
            raise MarketDataError(f"duplicate order id {o.order_id!r}")
        seen.add(o.order_id)
        if not (math.isfinite(o.price) and o.price > 0):
            raise MarketDataError(f"order {o.order_id}: invalid price")
        if (not isinstance(o.lots, int) or isinstance(o.lots, bool)
                or not 0 < o.lots <= MAX_LOTS):
            raise MarketDataError(f"order {o.order_id}: lots must be an integer in [1, {MAX_LOTS}]")

    eligible = sorted((o for o in orders if o.price >= reserve_price),
                      key=lambda o: (-o.price, o.order_id))
    curve: list[tuple[float, int]] = []
    running = 0
    for o in eligible:
        running += o.lots
        if curve and curve[-1][0] == o.price:
            curve[-1] = (o.price, running)
        else:
            curve.append((o.price, running))

    allocations = {o.order_id: 0 for o in orders}
    if not eligible:
        return BookResult(None, 0, 0, issue_lots, allocations, ())
    clearing = next((price for price, cum in curve if cum >= issue_lots), curve[-1][0])
    above = [o for o in eligible if o.price > clearing]
    margin = [o for o in eligible if o.price == clearing]
    for o in above:
        allocations[o.order_id] = o.lots
    remaining = issue_lots - sum(o.lots for o in above)
    margin_demand = sum(o.lots for o in margin)
    fill = min(remaining, margin_demand)
    for o in margin:
        allocations[o.order_id] = o.lots * fill // margin_demand
    leftover = fill - sum(allocations[o.order_id] for o in margin)
    by_remainder = sorted(margin, key=lambda o: (-(o.lots * fill % margin_demand), o.order_id))
    for o in by_remainder[:leftover]:
        allocations[o.order_id] += 1
    return BookResult(clearing, running, sum(allocations.values()), issue_lots,
                      allocations, tuple(curve))


def arc_elasticities(curve: Sequence[tuple[float, int]]) -> list[dict[str, float]]:
    """Midpoint (arc) elasticity between adjacent price levels of a book."""
    out = []
    for (p_hi, q_hi), (p_lo, q_lo) in zip(curve, curve[1:]):
        dq = (q_hi - q_lo) / ((q_hi + q_lo) / 2)
        dp = (p_hi - p_lo) / ((p_hi + p_lo) / 2)
        out.append({"from_price": p_lo, "to_price": p_hi, "elasticity": dq / dp})
    return out
