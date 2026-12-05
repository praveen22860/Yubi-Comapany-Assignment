"""Command line: demo | price | book | elasticity | bench | serve."""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from . import bench, io, service
from .errors import EngineError
from .server import serve


def _data_dir(value: str | None) -> Path:
    return Path(value) if value else Path("data")


def demo(data: Path) -> None:
    calendar = io.load_calendar(data / "holidays.json")
    curve = io.load_curve(data / "curve.json")
    settlement = curve.curve_date
    market = io.read_json(data / "quotes.json")
    bonds = {raw["isin"]: raw for raw in io.read_json(data / "bonds.json")}

    print(f"\n=== Sample portfolio, settlement {settlement} (all data is illustrative) ===")
    head = (f"{'ISIN':<14}{'Clean':>9}{'Accrued':>9}{'YTM%':>8}{'YTW%':>8}"
            f"{'ModDur':>8}{'Convex':>9}{'DV01':>8}{'Z bp':>8}{'Cash due':>16}")
    print(head)
    for isin, quoted in market.items():
        res = service.price_request(
            {"bond": bonds[isin], "settlement": settlement.isoformat(),
             "clean_price": quoted["clean_price"], "quantity": quoted["quantity"]},
            calendar, curve)
        q = res["quote"]
        worst = res.get("yield_to_worst", {}).get("yield", q["yield_rate"])
        print(f"{isin:<14}{q['clean_price']:>9.4f}{q['accrued_interest']:>9.4f}"
              f"{100 * q['yield_rate']:>8.4f}{100 * worst:>8.4f}{q['modified_duration']:>8.3f}"
              f"{q['convexity']:>9.2f}{q['dv01']:>8.4f}"
              f"{1e4 * res['curve']['z_spread'] if 'curve' in res else float('nan'):>8.1f}"
              f"{res['settlement_amount']:>16}")
    print("(Floater yield/duration treat projected coupons as fixed; "
          "see Z bp and curve risk for the floater.)")

    prices, quantities = io.load_demand(data / "demand.csv")
    fit = service.elasticity_request(
        {"prices": prices, "quantities": quantities, "target_quantity": 5000})
    print("\n=== Price elasticity of demand (synthetic observations) ===")
    print(f"elasticity {fit['elasticity']:.2f}  95% CI [{fit['ci95'][0]:.2f}, "
          f"{fit['ci95'][1]:.2f}]  R^2 {fit['r_squared']:.3f}  n={fit['n']}")
    print(f"price clearing 5000 lots: {fit['target']['price']:.4f}"
          f"{' (EXTRAPOLATED)' if fit['target']['extrapolated'] else ''}")

    orders = io.load_orders(data / "orderbook.csv")
    book = service.book_request({
        "orders": [{"order_id": o.order_id, "price": o.price, "lots": o.lots} for o in orders],
        "issue_lots": 1000, "reserve_price": 99.0})
    print("\n=== Uniform-price book build, 1000 lots, reserve 99.00 ===")
    print(f"clearing price {book['clearing_price']}  demand {book['demand_lots']}  "
          f"allocated {book['allocated_lots']}  cover {book['cover_ratio']:.2f}x")
    for order_id, lots in book["allocations"].items():
        print(f"  {order_id}: {lots}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bondengine", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("demo", "serve", "price", "book", "elasticity"):
        p = sub.add_parser(name)
        p.add_argument("--data", help="data directory (default ./data)")
        if name == "serve":
            p.add_argument("--host", default="127.0.0.1")
            p.add_argument("--port", type=int, default=8000)
        if name in ("price", "book", "elasticity"):
            p.add_argument("--request", required=True, help="JSON request file")
    p = sub.add_parser("bench")
    p.add_argument("--size", type=int, default=20_000)
    p.add_argument("--seed", type=int, default=42)
    args = parser.parse_args(argv)

    try:
        if args.command == "bench":
            if args.size < 1:
                raise EngineError("--size must be positive")
            print("\n=== Benchmark (seeded synthetic portfolio) ===")
            print(json.dumps(bench.run(args.size, args.seed), indent=2))
            return 0
        data = _data_dir(args.data)
        if args.command == "demo":
            demo(data)
        elif args.command == "serve":
            serve(data, args.host, args.port)
        else:
            body = io.read_json(Path(args.request))
            if args.command == "price":
                curve = io.load_curve(data / "curve.json",
                                      as_of=date.fromisoformat(body["settlement"]))
                result = service.price_request(
                    body, io.load_calendar(data / "holidays.json"), curve)
            elif args.command == "book":
                result = service.book_request(body)
            else:
                result = service.elasticity_request(body)
            print(json.dumps(result, indent=2))
    except (EngineError, KeyError, TypeError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0
