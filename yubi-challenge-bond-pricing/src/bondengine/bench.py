"""Reproducible benchmark. Numbers depend on hardware; the output records it."""
from __future__ import annotations

import os
import platform
import time
from datetime import date

import numpy as np

from .kernel import FlowTape, dirty_price, parallel_solve_yield, price_and_risk, solve_yield
from .pricing import yield_from_price
from .reference import reference_dirty_price
from .synthetic import random_bonds

SETTLEMENT = date(2026, 12, 4)


def _best(fn, repeats: int = 5):
    best, out = float("inf"), None
    for _ in range(repeats):
        start = time.perf_counter()
        out = fn()
        best = min(best, time.perf_counter() - start)
    return best, out


def run(size: int = 20_000, seed: int = 42, latency_samples: int = 2000) -> dict:
    t0 = time.perf_counter()
    bonds = random_bonds(size, seed, SETTLEMENT)
    flows = [b.pricing_flows(SETTLEMENT) for b in bonds]
    build_s = time.perf_counter() - t0
    tape = FlowTape.from_flows(flows)
    truth = np.random.default_rng(seed).uniform(0.01, 0.15, size)

    price_s, prices = _best(lambda: dirty_price(tape, truth))
    risk_s, _ = _best(lambda: price_and_risk(tape, truth))
    solve_s, solved = _best(lambda: solve_yield(tape, prices), 3)
    workers = os.cpu_count() or 1
    chunk_s, solved_chunk = _best(lambda: parallel_solve_yield(tape, prices, 1), 3)
    par_s, solved_par = _best(lambda: parallel_solve_yield(tape, prices, workers), 3)
    repriced = dirty_price(tape, solved)

    lat = []
    for bond, price, f in zip(bonds[:latency_samples], prices, flows):
        start = time.perf_counter()
        yield_from_price(bond, SETTLEMENT, float(price) - f.accrued)
        lat.append((time.perf_counter() - start) * 1e6)

    step = max(1, size // 300)
    parity = max(abs(float(reference_dirty_price(flows[i], float(truth[i]))) - float(prices[i]))
                 for i in range(0, size, step))
    return {
        "env": {"python": platform.python_version(), "numpy": np.__version__,
                "machine": platform.machine(), "cpus": workers},
        "bonds": size,
        "cash_flows": int(tape.offsets[-1]),
        "schedule_build_bonds_per_s": size / build_s,
        "price_bonds_per_s": size / price_s,
        "price_and_risk_bonds_per_s": size / risk_s,
        "yield_solve_unchunked_bonds_per_s": size / solve_s,
        "yield_solve_chunked_1_thread_bonds_per_s": size / chunk_s,
        "yield_solve_chunked_all_cpus_bonds_per_s": size / par_s,
        "chunked_bit_identical": bool(np.array_equal(solved, solved_chunk, equal_nan=True)
                                      and np.array_equal(solved, solved_par, equal_nan=True)),
        "unsolved": int(np.isnan(solved).sum()),
        "max_reprice_error": float(np.nanmax(np.abs(repriced - prices))),
        "max_decimal_parity_error": parity,
        "single_quote_latency_us": {
            "p50": float(np.percentile(lat, 50)),
            "p95": float(np.percentile(lat, 95)),
            "p99": float(np.percentile(lat, 99))},
    }
