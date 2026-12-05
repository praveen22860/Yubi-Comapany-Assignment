"""JSON-in / JSON-out use cases shared by the CLI and the HTTP server."""
from __future__ import annotations

from datetime import date
from typing import Any

from .bond import Bond, BondSpec
from .calendars import Calendar
from .curve import ZeroCurve
from .demand import Order, arc_elasticities, build_book, fit_elasticity
from .errors import EngineError, SolverError
from .pricing import (curve_dirty_price, curve_risk, price_from_yield, settlement_amount,
                      yield_from_price, yield_to_worst, z_spread)


def price_request(payload: dict[str, Any], calendar: Calendar,
                  curve: ZeroCurve | None) -> dict[str, Any]:
    """Price one term sheet from a yield or a clean price."""
    try:
        bond = Bond.build(BondSpec.from_dict(payload["bond"]), calendar)
        settlement = date.fromisoformat(payload["settlement"])
        has_yield = payload.get("yield") is not None
        if has_yield == (payload.get("clean_price") is not None):
            raise EngineError("provide exactly one of 'yield' or 'clean_price'")
        quantity = payload.get("quantity", 1)
        given = float(payload["yield"] if has_yield else payload["clean_price"])
    except EngineError:
        raise
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        raise EngineError(f"invalid request: {exc}") from exc

    projection = curve if bond.spec.floating else None
    candidates = []
    if has_yield:
        quote = price_from_yield(bond, settlement, given, projection=projection)
        worst = None
    else:
        quote = yield_from_price(bond, settlement, given, projection=projection)
        worst, candidates = yield_to_worst(bond, settlement, given, projection=projection)

    schedule = bond.cashflows(settlement, projection)
    current = next(f for f in schedule if f.period_end > settlement)
    response: dict[str, Any] = {
        "quote": quote.to_dict(),
        "settlement_amount": str(settlement_amount(
            bond, quantity, quote.dirty_price, current.outstanding)),
        "quantity": quantity,
        "cashflows": [
            {"payment_date": f.payment_date.isoformat(), "rate": f.rate,
             "interest": f.interest, "principal": f.principal}
            for f in schedule if f.period_end > settlement],
        "price_yield_curve": [
            {"yield": y, "clean": price_from_yield(
                bond, settlement, y, projection=projection).clean_price}
            # Chart points are clipped to the supported yield range.
            for y in (min(10.0, max(-0.5, quote.yield_rate + k * 0.0025))
                      for k in range(-12, 13))],
    }
    if worst is not None and len(candidates) > 1:
        response["yield_to_worst"] = {"yield": worst.yield_rate,
                                      "redemption_date": worst.redemption_date.isoformat()}
    if curve is not None and settlement >= curve.curve_date:
        try:
            spread = z_spread(bond, settlement, curve, quote.clean_price)
            response["curve"] = {
                "curve_date": curve.curve_date.isoformat(),
                "model_clean_price": (curve_dirty_price(bond, settlement, curve)
                                      - quote.accrued_interest),
                "z_spread": spread,
                **curve_risk(bond, settlement, curve, spread),
            }
        except SolverError as exc:  # the yield result is still valid; say why
            response["curve_error"] = str(exc)
    return response


def elasticity_request(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        prices = [float(v) for v in payload["prices"]]
        quantities = [float(v) for v in payload["quantities"]]
        target = payload.get("target_quantity")
        target = None if target is None else float(target)
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        raise EngineError(f"invalid request: {exc}") from exc
    if len(prices) > 5000:
        raise EngineError("at most 5000 observations per request")
    fit = fit_elasticity(prices, quantities)
    out: dict[str, Any] = {
        "elasticity": fit.elasticity, "std_error": fit.std_error,
        "ci95": [fit.ci_low, fit.ci_high], "r_squared": fit.r_squared,
        "n": fit.n, "warnings": list(fit.warnings),
    }
    if target is not None:
        price, extrapolated = fit.price_for_quantity(target)
        out["target"] = {"quantity": target, "price": price, "extrapolated": extrapolated}
    return out


def book_request(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        orders = [Order(str(o["order_id"]), float(o["price"]), o["lots"])
                  for o in payload["orders"]]
        issue = payload["issue_lots"]
        reserve = float(payload.get("reserve_price", 0.0))
    except (KeyError, TypeError, ValueError, ArithmeticError) as exc:
        raise EngineError(f"invalid request: {exc}") from exc
    result = build_book(orders, issue, reserve)
    return {
        "clearing_price": result.clearing_price,
        "demand_lots": result.demand_lots,
        "issue_lots": result.issue_lots,
        "allocated_lots": result.allocated_lots,
        "cover_ratio": result.cover_ratio,
        "allocations": result.allocations,
        "demand_curve": [{"price": p, "cumulative_lots": q} for p, q in result.curve],
        "arc_elasticities": arc_elasticities(result.curve),
    }
