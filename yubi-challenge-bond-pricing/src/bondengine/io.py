"""File and payload loading with validation."""
from __future__ import annotations

import csv
import json
from datetime import date
from pathlib import Path
from typing import Any

from .bond import Bond, BondSpec
from .calendars import Calendar
from .curve import ZeroCurve
from .demand import Order
from .errors import EngineError, MarketDataError, TermSheetError


def _reject_constant(name: str) -> float:
    raise MarketDataError(f"non-finite JSON number {name} is not allowed")


def parse_json(text: str) -> Any:
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except json.JSONDecodeError as exc:
        raise MarketDataError(f"malformed JSON: {exc}") from exc


def read_json(path: Path) -> Any:
    try:
        return parse_json(Path(path).read_text(encoding="utf-8"))
    except OSError as exc:
        raise EngineError(f"cannot read {path}: {exc}") from exc


def load_calendar(path: Path | None) -> Calendar:
    if path is None:
        return Calendar()
    raw = read_json(path)
    try:
        return Calendar(frozenset(date.fromisoformat(d) for d in raw["holidays"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise MarketDataError(f"invalid calendar file: {exc}") from exc


def load_bonds(path: Path, calendar: Calendar) -> dict[str, Bond]:
    bonds: dict[str, Bond] = {}
    for raw in read_json(path):
        spec = BondSpec.from_dict(raw)
        if spec.isin in bonds:
            raise TermSheetError(f"duplicate isin {spec.isin}")
        bonds[spec.isin] = Bond.build(spec, calendar)
    return bonds


def load_curve(path: Path, as_of: date | None = None) -> ZeroCurve:
    return ZeroCurve.from_dict(read_json(path), as_of=as_of)


def _rows(path: Path) -> list[dict[str, str]]:
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            return list(csv.DictReader(fh))
    except OSError as exc:
        raise EngineError(f"cannot read {path}: {exc}") from exc


def load_demand(path: Path) -> tuple[list[float], list[float]]:
    try:
        rows = _rows(path)
        return [float(r["price"]) for r in rows], [float(r["quantity"]) for r in rows]
    except (KeyError, TypeError, ValueError) as exc:
        raise MarketDataError(f"invalid demand file: {exc}") from exc


def load_orders(path: Path) -> list[Order]:
    try:
        return [Order(r["order_id"], float(r["price"]), int(r["lots"])) for r in _rows(path)]
    except (KeyError, TypeError, ValueError) as exc:
        raise MarketDataError(f"invalid order book: {exc}") from exc
