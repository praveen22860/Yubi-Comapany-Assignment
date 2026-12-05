"""Instrument-level pricing API.

Scalar calls go through the same kernel as batch calls (a tape of length one),
so there is only one implementation of the price formula to audit.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import numpy as np

from .bond import Bond, PricingFlows
from .curve import ZeroCurve
from .errors import SolverError, TermSheetError
from .kernel import FlowTape, price_and_risk, solve_yield


MAX_QUANTITY = 10**12


@dataclass(frozen=True)
class Quote:
    isin: str
    settlement: date
    redemption_date: date
    yield_rate: float
    clean_price: float
    accrued_interest: float
    dirty_price: float
    macaulay_duration: float
    modified_duration: float
    convexity: float
    dv01: float
    ex_coupon: bool

    def to_dict(self) -> dict[str, Any]:
        out = asdict(self)
        out["settlement"] = self.settlement.isoformat()
        out["redemption_date"] = self.redemption_date.isoformat()
        return out


def _quote(bond: Bond, flows: PricingFlows, y: float) -> Quote:
    risk = {k: float(v[0]) for k, v in
            price_and_risk(FlowTape.from_flows([flows]), np.array([y])).items()}
    if not all(math.isfinite(v) for v in risk.values()):
        raise SolverError("pricing produced a non-finite value")
    return Quote(bond.spec.isin, flows.settlement, flows.redemption_date, y,
                 risk["dirty"] - flows.accrued, flows.accrued, risk["dirty"],
                 risk["macaulay_duration"], risk["modified_duration"],
                 risk["convexity"], risk["dv01"], flows.ex_coupon)


def price_from_yield(bond: Bond, settlement: date, yield_rate: float, *,
                     projection: ZeroCurve | None = None) -> Quote:
    if not (math.isfinite(yield_rate) and -0.95 <= yield_rate <= 10):
        raise SolverError("yield must be a finite decimal in [-0.95, 10]")
    return _quote(bond, bond.pricing_flows(settlement, projection=projection), yield_rate)


def _solve(flows: PricingFlows, dirty: float) -> float:
    y = float(solve_yield(FlowTape.from_flows([flows]), np.array([dirty]))[0])
    if not math.isfinite(y):
        raise SolverError(f"no yield in the supported range reproduces dirty price {dirty}")
    return y


def yield_from_price(bond: Bond, settlement: date, clean_price: float, *,
                     projection: ZeroCurve | None = None,
                     redeem_on: date | None = None,
                     redemption_price: float = 100.0) -> Quote:
    if not (math.isfinite(clean_price) and clean_price > 0):
        raise SolverError("clean price must be positive and finite")
    flows = bond.pricing_flows(settlement, projection=projection, redeem_on=redeem_on,
                               redemption_price=redemption_price)
    return _quote(bond, flows, _solve(flows, clean_price + flows.accrued))


def yield_to_worst(bond: Bond, settlement: date, clean_price: float, *,
                   projection: ZeroCurve | None = None) -> tuple[Quote, list[Quote]]:
    """(worst quote, all candidates). Option value is NOT modelled (no OAS)."""
    candidates = [yield_from_price(bond, settlement, clean_price, projection=projection)]
    for call_date, call_price in bond.spec.call_schedule:
        if call_date > settlement and call_date < bond.spec.maturity_date:
            candidates.append(yield_from_price(
                bond, settlement, clean_price, projection=projection,
                redeem_on=call_date, redemption_price=call_price))
    return min(candidates, key=lambda q: (q.yield_rate, q.redemption_date)), candidates


def curve_dirty_price(bond: Bond, settlement: date, curve: ZeroCurve,
                      z_spread: float = 0.0, *,
                      projection: ZeroCurve | None = None) -> float:
    """PV at settlement off the curve plus a continuously compounded spread."""
    flows = bond.pricing_flows(settlement, projection=projection or curve)
    t_settle = curve.time(settlement)
    log_df_settle = curve.log_df(t_settle)
    total = 0.0
    for pay, amount in zip(flows.payment_dates, flows.amounts):
        t = curve.time(pay)
        total += amount * math.exp(curve.log_df(t) - log_df_settle - z_spread * (t - t_settle))
    return total


def z_spread(bond: Bond, settlement: date, curve: ZeroCurve, clean_price: float) -> float:
    """Spread over the curve that reproduces the market price (discount margin for FRNs)."""
    flows = bond.pricing_flows(settlement, projection=curve)
    target = clean_price + flows.accrued
    lo, hi = -0.5, 5.0

    def error(s: float) -> float:
        return curve_dirty_price(bond, settlement, curve, s) - target

    if not (math.isfinite(target) and error(lo) >= 0 >= error(hi)):
        raise SolverError("price implies a z-spread outside [-50%, 500%]")
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if mid in (lo, hi):
            break
        if error(mid) > 0:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def curve_risk(bond: Bond, settlement: date, curve: ZeroCurve, spread: float = 0.0,
               bump: float = 1e-4) -> dict[str, Any]:
    """Effective duration and key-rate durations by central differences.

    Floaters re-project their coupons on each bumped curve.
    """
    base = curve_dirty_price(bond, settlement, curve, spread)

    def duration(pillar: int | None) -> float:
        up = curve_dirty_price(bond, settlement, curve.bumped(bump, pillar), spread)
        down = curve_dirty_price(bond, settlement, curve.bumped(-bump, pillar), spread)
        return (down - up) / (2 * bump * base)

    return {
        "dirty_price": base,
        "effective_duration": duration(None),
        "key_rate_durations": [
            {"years": t, "duration": duration(i)} for i, t in enumerate(curve.times)],
    }


def settlement_amount(bond: Bond, quantity: int, dirty_price: float,
                      outstanding_pct: float = 100.0) -> Decimal:
    """Cash due, rounded once, half-up, to 0.01 using exact decimal arithmetic.

    ``dirty_price`` is per 100 of outstanding principal.
    """
    if (not isinstance(quantity, int) or isinstance(quantity, bool)
            or not 0 < quantity <= MAX_QUANTITY):
        raise TermSheetError(f"quantity must be a whole number in [1, {MAX_QUANTITY}]")
    if not math.isfinite(dirty_price) or abs(dirty_price) > 1e9:
        raise SolverError("dirty price too large to settle")
    amount = (Decimal(quantity) * Decimal(str(bond.spec.face_value))
              * Decimal(str(outstanding_pct)) / 100
              * Decimal(f"{dirty_price:.10f}") / 100)
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
