# Problem 1: High-Precision Bond Pricing Engine

**Candidate Name:** Setty Praveen Kumar
**Institution & Roll Identifier:** VIT-AP University, 23BCE20016
**GitHub Repository Link:** https://github.com/praveen22860/Yubi-Comapany-Assignment/tree/main
**Target Commit Hash:** https://github.com/praveen22860/Yubi-Comapany-Assignment.git

## 1. Problem Definition
A bond's price depends on its contract, settlement date and market rates; a one-day convention error changes cash owed. It must be exact, repeatable, fast, and refuse bad input. "Price elasticity of demand" is read as the primary-issuance question: how does investor demand change with price, and who gets what?

## 2. Solution Approach and Use Cases
1. A dealer enters or selects a term sheet and settlement date.
2. Gives a price (gets yield) or a yield (gets price).
3. Reads accrued interest, cash due, duration, convexity, DV01, yield-to-worst, z-spread and key-rate durations.
4. An issuer fits demand elasticity from price/quantity history.
5. Runs a uniform-price book to find the clearing price and allocations.

**Trade-offs.** Python with NumPy over C++/Rust: auditable, but lower peak speed. float64 for analytics; `Decimal` only for cash rounding and as a test oracle.

## 3. User Interface
CLI, JSON API and a three-tab dashboard; screenshots in `docs/`.

## 4. Architecture and Technical Approach
**Formulation.** Dirty = Σ CFᵢ (1 + y/f)^(−tᵢ), tᵢ in coupon periods; Clean = Dirty − Accrued. Curves use log-linear discount factors; z-spread is a continuous shift. Demand: ln Q = a + ε ln P with HC1 error and seeded bootstrap interval. Book: highest price covering the issue; marginal orders pro-rata by largest remainder.

**Structures.** Immutable contracts. Cash flows are flattened into contiguous arrays with offsets; `bincount` reduces them per bond. The yield solver is Newton inside a bracket with bisection fallback, so steps stay bounded. Chunks of 2,500 bonds keep arrays in cache and run on threads.

## 5. Invariants and Edge Conditions
- A bond gives bit-identical prices and yields alone, batched or multi-threaded (same machine and NumPy build).
- Price falls and is convex in yield (tested domain); price→yield→price within 1e-8.
- Clean + accrued = dirty; principal sums to 100%.
- Allocations never exceed orders or issue size, respect price priority and ignore arrival order.
- Unsolvable or non-finite inputs raise typed errors (HTTP 400).

Edge cases: month-end drift, February under 30/360, zero-day stubs, ex-coupon negative accrued, one day to maturity, 100-year monthly bonds, negative yields, stale curves, overflow payloads, and one infeasible bond inside a batch. Latency is not guaranteed.

## 6. Benchmarks
2-vCPU Intel Xeon 2.30 GHz, Python 3.13, NumPy 2.3.5; seeded synthetic portfolio of 20,000 bonds, 1.42M cash flows; median of three runs.

| Metric | Result |
|---|---|
| Price from yield (prebuilt arrays) | ~2.1M bonds/s |
| Price and risk | ~0.94M bonds/s |
| Yield solve: unchunked / chunked / 2 threads | ~113k / 136k / 209k bonds/s |
| Schedule and cash-flow build | ~2,100 bonds/s |
| Single quote latency p50 / p99 | 0.33 / 1.45 ms |
| Max error vs 40-digit oracle (sample) | 1.7e-13 per 100 |
| Max solver repricing error | 1.0e-10 per 100 |

QuantLib parity tests cover regular and irregular schedules. Elasticity interval coverage over 1,000 simulations (nominal 95%): 89.7% (n=10), 93.0% (n=40), 94.7% (n=160), so small samples are over-confident.

## 7. Trade-offs and Scaling Limits
- Memory for speed: flat arrays plus temporaries.
- Street convention differs from QuantLib for 30/360 month-end/stub prices (up to 0.21 per 100 observed).
- No OAS, default model or cap/floor time value. Elasticity may suffer simultaneity bias.

**At 10×:** the main bottleneck is Python schedule generation (about 100 s for 200k bonds, extrapolated), not solving. Remedy: cache schedules and tapes by term-sheet hash, rebuilding only on settlement or contract change; build in worker processes; then move generation to Rust/Numba. A 200k-bond tape is about 230 MB, so stream chunks or shard by ISIN. Replace the stdlib server with an authenticated production one.

## 8. AI Assistance Audit Log
**Tool:** Claude (Anthropic, `claude-sonnet-5-5`) generated the code, tests, benchmarks and the draft of this report.

**Flaws in AI-generated code, diagnosis and fix:**
1. **Quadratic schedule builder.** It rescanned from maturity for every period; the benchmark showed ~100 bonds/s. Fix: cache grid dates and walk once. Output hashes on 1,500 random schedules matched before and after; that test ran 18× faster.
2. **Divide-by-zero.** A 30th→31st stub counts zero days under 30/360. All 93 tests then passed; fuzzing found it. Fix: fall back to actual days; regression test added.
3. **HTTP 500s** from huge integers and null dates, also found by fuzzing. Fix: type, range and overflow checks.
4. **Call premium** was applied to the instalment due on the call date; code review found it. Fix: instalment at par, premium on the balance; test added.
