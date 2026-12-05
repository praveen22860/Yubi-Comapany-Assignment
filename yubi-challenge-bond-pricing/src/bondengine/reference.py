"""Slow, 40-digit Decimal oracle used to verify the float64 kernel."""
from __future__ import annotations

from decimal import Decimal, localcontext

from .bond import PricingFlows


def reference_dirty_price(flows: PricingFlows, yield_rate: float) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 40
        base = 1 + Decimal(yield_rate) / Decimal(flows.frequency)
        log_base = base.ln()
        return sum((Decimal(a) * (-Decimal(t) * log_base).exp()
                    for t, a in zip(flows.times, flows.amounts)), Decimal(0))
