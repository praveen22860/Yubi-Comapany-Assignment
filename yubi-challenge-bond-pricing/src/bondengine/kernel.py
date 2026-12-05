"""Vectorised pricing kernel over a struct-of-arrays cash-flow tape.

Layout (compressed sparse row): all flows of all bonds are contiguous in
``times``/``amounts``; ``owner[i]`` is the bond index of flow i and
``offsets[b]:offsets[b+1]`` is the slice of bond b.

Determinism: reductions use ``np.bincount``, which accumulates strictly in array
order, and each bond's solver state depends only on that bond. A bond therefore
prices bit-identically alone, inside any batch, or on any number of threads.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Sequence

import numpy as np

from .bond import PricingFlows

PRICE_TOL = 1e-10        # per 100 face
CHUNK = 2_500            # bonds per solver chunk; keeps working arrays in cache
MAX_ITER = 100
Y_MIN, Y_MAX = -0.95, 10.0


@dataclass(frozen=True)
class FlowTape:
    times: np.ndarray    # float64, coupon periods
    amounts: np.ndarray  # float64, per 100
    offsets: np.ndarray  # int64, len n+1
    freq: np.ndarray     # float64, len n

    @property
    def n(self) -> int:
        return len(self.freq)

    @property
    def owner(self) -> np.ndarray:
        return np.repeat(np.arange(self.n), np.diff(self.offsets))

    @classmethod
    def from_flows(cls, flows: Sequence[PricingFlows]) -> "FlowTape":
        lengths = np.fromiter((len(f.times) for f in flows), np.int64, len(flows))
        offsets = np.concatenate(([0], np.cumsum(lengths)))
        total = int(offsets[-1])
        return cls(
            np.fromiter((t for f in flows for t in f.times), np.float64, total),
            np.fromiter((a for f in flows for a in f.amounts), np.float64, total),
            offsets,
            np.fromiter((f.frequency for f in flows), np.float64, len(flows)),
        )

    def slice(self, lo: int, hi: int) -> "FlowTape":
        a, b = int(self.offsets[lo]), int(self.offsets[hi])
        return FlowTape(self.times[a:b], self.amounts[a:b],
                        self.offsets[lo:hi + 1] - a, self.freq[lo:hi])


def dirty_price(tape: FlowTape, yields: np.ndarray) -> np.ndarray:
    owner = tape.owner
    log_growth = np.log1p(yields / tape.freq)
    pv = tape.amounts * np.exp(-tape.times * log_growth[owner])
    return np.bincount(owner, weights=pv, minlength=tape.n)


def price_and_risk(tape: FlowTape, yields: np.ndarray) -> dict[str, np.ndarray]:
    """Dirty price, Macaulay and modified duration (years), convexity, DV01."""
    owner = tape.owner
    base = 1.0 + yields / tape.freq
    pv = tape.amounts * np.exp(-tape.times * np.log1p(yields / tape.freq)[owner])
    price = np.bincount(owner, weights=pv, minlength=tape.n)
    first = np.bincount(owner, weights=tape.times * pv, minlength=tape.n)
    second = np.bincount(owner, weights=tape.times * (tape.times + 1.0) * pv, minlength=tape.n)
    macaulay = first / (price * tape.freq)
    modified = macaulay / base
    return {
        "dirty": price,
        "macaulay_duration": macaulay,
        "modified_duration": modified,
        "convexity": second / (price * (tape.freq * base) ** 2),
        "dv01": modified * price * 1e-4,
    }


def solve_yield(tape: FlowTape, dirty_targets: np.ndarray) -> np.ndarray:
    """Safeguarded Newton (bisection fallback) for every bond at once.

    Returns NaN for any bond whose target has no yield inside [Y_MIN, Y_MAX].
    Converged bonds are frozen so batch composition cannot change a result.
    """
    owner = tape.owner
    freq = tape.freq
    n = tape.n
    targets = np.asarray(dirty_targets, dtype=np.float64)
    lo = np.maximum(Y_MIN, -0.95 * freq)
    hi = np.full(n, Y_MAX)

    # Price is strictly decreasing in yield, so the bracket test is exact.
    with np.errstate(over="ignore", invalid="ignore"):
        feasible = (np.isfinite(targets) & (targets > 0)
                    & (dirty_price(tape, lo) >= targets) & (dirty_price(tape, hi) <= targets))

    y = np.full(n, 0.07)
    active = feasible.copy()
    for _ in range(MAX_ITER):
        if not active.any():
            break
        log_growth = np.log1p(y / freq)
        with np.errstate(over="ignore", invalid="ignore"):
            pv = tape.amounts * np.exp(-tape.times * log_growth[owner])
            price = np.bincount(owner, weights=pv, minlength=n)
            slope = -np.bincount(owner, weights=tape.times * pv, minlength=n) / (freq + y)
        diff = price - targets
        active &= np.abs(diff) > PRICE_TOL
        lo = np.where(active & (diff > 0), y, lo)
        hi = np.where(active & (diff <= 0), y, hi)
        with np.errstate(divide="ignore", invalid="ignore"):
            newton = y - diff / slope
        inside = np.isfinite(newton) & (newton > lo) & (newton < hi)
        proposal = np.where(inside, newton, 0.5 * (lo + hi))
        # Stop when the bracket has collapsed to floating-point resolution.
        active &= (hi - lo) > 4e-16 * np.maximum(1.0, np.abs(y))
        y = np.where(active, proposal, y)
    return np.where(feasible & ~active, y, np.nan)


def parallel_solve_yield(tape: FlowTape, dirty_targets: np.ndarray,
                         workers: int, chunk: int = CHUNK) -> np.ndarray:
    """Same result as ``solve_yield`` bit for bit, computed in independent chunks."""
    bounds = list(range(0, tape.n, chunk)) + [tape.n]
    jobs = list(zip(bounds, bounds[1:]))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        parts = pool.map(
            lambda j: solve_yield(tape.slice(*j), dirty_targets[j[0]:j[1]]), jobs)
        return np.concatenate(list(parts))
