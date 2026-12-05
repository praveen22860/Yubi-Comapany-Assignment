# High-Precision Bond Pricing Engine

A fast, exact and repeatable bond pricing engine. Given a term sheet, a settlement date and either a price or a yield, it returns the other, plus accrued interest, cash due and a full set of risk measures. It also fits price elasticity of demand for primary issuance and runs a uniform-price book to find the clearing price and allocations.

**Author:** Setty Praveen Kumar (VIT-AP University, 23BCE20016)
**Repository:** https://github.com/praveen22860/Yubi-Comapany-Assignment

---

## Why this exists

A bond's price depends on its contract, the settlement date and market rates. A one-day convention error changes the cash owed, so the engine has to be exact, repeatable, fast, and willing to refuse bad input.

"Price elasticity of demand" is read here as the primary-issuance question: how does investor demand change with price, and who gets what?

## Features

- **Price ↔ yield:** give a price to get a yield, or a yield to get a price.
- **Cash and accrued:** accrued interest, clean and dirty price, cash due at settlement.
- **Risk measures:** duration, convexity, DV01, yield-to-worst, z-spread and key-rate durations.
- **Demand elasticity:** fit from price/quantity history, with an HC1-robust error and a seeded bootstrap interval.
- **Uniform-price book:** finds the clearing price and allocates orders.
- **Strict input handling:** unsolvable or non-finite inputs raise typed errors (HTTP 400 over the API).

## Typical workflow

1. A dealer enters or selects a term sheet and a settlement date.
2. Gives a price (gets yield) or a yield (gets price).
3. Reads accrued interest, cash due, duration, convexity, DV01, yield-to-worst, z-spread and key-rate durations.
4. An issuer fits demand elasticity from price/quantity history.
5. Runs a uniform-price book to find the clearing price and allocations.

## Interfaces

- **CLI**
- **JSON API**
- **Three-tab dashboard** (screenshots in [`docs/`](docs/))

<!-- Add the exact commands to start the CLI, the API server and the dashboard here. -->

## Getting started

```bash
git clone https://github.com/praveen22860/Yubi-Comapany-Assignment.git
cd Yubi-Comapany-Assignment

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt  # adjust if dependencies are declared elsewhere

pytest
```

Benchmarks below were measured on Python 3.13 with NumPy 2.3.5. QuantLib is used for the parity tests.

## How it works

**Pricing.** Dirty price = Σ CFᵢ · (1 + y/f)^(−tᵢ), with tᵢ measured in coupon periods. Clean = Dirty − Accrued.

**Curves.** Log-linear discount factors. Z-spread is a continuous shift.

**Demand.** ln Q = a + ε · ln P, with an HC1 standard error and a seeded bootstrap interval.

**Book.** The clearing price is the highest price that covers the issue. Marginal orders are filled pro-rata, using largest remainder.

**Data structures.**
- Contracts are immutable.
- Cash flows are flattened into contiguous arrays with offsets, and `bincount` reduces them per bond.
- The yield solver is Newton inside a bracket with a bisection fallback, so steps stay bounded.
- Portfolios are processed in chunks of 2,500 bonds to stay in cache, and chunks run on threads.

**Design choices.** Python with NumPy over C++/Rust: easier to audit, at the cost of peak speed. float64 for analytics; `Decimal` only for cash rounding and as a test oracle.

## Guarantees and edge cases

- A bond gives bit-identical prices and yields alone, batched or multi-threaded (same machine and NumPy build).
- Price falls and is convex in yield (tested domain); price → yield → price round-trips within 1e-8.
- Clean + accrued = dirty; principal sums to 100%.
- Allocations never exceed orders or issue size, respect price priority and ignore arrival order.
- Unsolvable or non-finite inputs raise typed errors (HTTP 400).

Edge cases covered: month-end drift, February under 30/360, zero-day stubs, ex-coupon negative accrued, one day to maturity, 100-year monthly bonds, negative yields, stale curves, overflow payloads, and one infeasible bond inside a batch. Latency is not guaranteed.

## Benchmarks

Setup: 2-vCPU Intel Xeon 2.30 GHz, Python 3.13, NumPy 2.3.5. Seeded synthetic portfolio of 20,000 bonds (1.42M cash flows). Median of three runs.

| Metric | Result |
|---|---|
| Price from yield (prebuilt arrays) | ~2.1M bonds/s |
| Price and risk | ~0.94M bonds/s |
| Yield solve: unchunked / chunked / 2 threads | ~113k / 136k / 209k bonds/s |
| Schedule and cash-flow build | ~2,100 bonds/s |
| Single quote latency p50 / p99 | 0.33 / 1.45 ms |
| Max error vs 40-digit oracle (sample) | 1.7e-13 per 100 |
| Max solver repricing error | 1.0e-10 per 100 |

QuantLib parity tests cover regular and irregular schedules.

Elasticity interval coverage over 1,000 simulations (nominal 95%): 89.7% (n=10), 93.0% (n=40), 94.7% (n=160). Small samples are over-confident.

## Limitations

- Memory is traded for speed: flat arrays plus temporaries.
- Street convention differs from QuantLib for 30/360 month-end and stub prices (up to 0.21 per 100 observed).
- No OAS, default model or cap/floor time value.
- Elasticity estimates may suffer simultaneity bias.

## Scaling to 10×

The main bottleneck at 200k bonds is Python schedule generation (about 100 s, extrapolated), not solving.

1. Cache schedules and tapes by term-sheet hash, rebuilding only on settlement or contract change.
2. Build in worker processes.
3. Move generation to Rust or Numba.

A 200k-bond tape is about 230 MB, so stream chunks or shard by ISIN. The stdlib server should be replaced with an authenticated production one.

## AI assistance disclosure

Claude (Anthropic, `claude-sonnet-5-5`) generated the code, tests, benchmarks and the first draft of the documentation. Flaws found in the generated code and how they were fixed:

1. **Quadratic schedule builder.** It rescanned from maturity for every period (~100 bonds/s). Fixed by caching grid dates and walking once; output hashes on 1,500 random schedules matched before and after, and the test ran 18× faster.
2. **Divide-by-zero.** A 30th→31st stub counts zero days under 30/360. All 93 tests still passed; fuzzing found it. Fixed with a fallback to actual days and a regression test.
3. **HTTP 500s** from huge integers and null dates, also found by fuzzing. Fixed with type, range and overflow checks.
4. **Call premium** was applied to the instalment due on the call date. Found in code review. Fixed by paying the instalment at par and applying the premium to the balance, with a test added.
