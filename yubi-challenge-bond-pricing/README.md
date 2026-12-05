# Bond Pricing Engine

Yubi Engineering Campus Challenge, **Problem 1: High-Precision Bond Pricing Engine**.

A deterministic pricing engine for fixed, zero, step-up, amortising, callable and floating-rate bonds, with price elasticity of demand and uniform-price book building. The only runtime dependency is NumPy.

## Run it (one command)

```sh
make run          # needs Python 3.11+ ; installs hash-locked deps, tests, demo, benchmark
make docker-run   # the same inside a container
```

Without `make` (for example on Windows):

```sh
docker build -t bondengine . && docker run --rm bondengine
```

## Other commands

```sh
make serve        # dashboard and JSON API on http://127.0.0.1:8000
make fuzz         # 33,000 random hostile requests (about 2 minutes)
make coverage     # calibration of the elasticity confidence interval
PYTHONPATH=src .venv/bin/python -m bondengine price --request data/request.example.json
docker run --rm -p 127.0.0.1:8000:8000 bondengine python -m bondengine serve --host 0.0.0.0
```

## Execution flow

```
term sheet JSON ─► BondSpec (strict validation)
holiday file    ─► Calendar ─┐
                             ▼
                  Schedule ─► Cash flows ─► PricingFlows (settlement-specific)
                                                 │
curve JSON ─► ZeroCurve (bootstrap) ──► z-spread, key-rate durations
                                                 ▼
                              FlowTape (flat NumPy arrays) ─► kernel: price, risk, yield
                                                 ▼
                              CLI  /  HTTP API  /  dashboard
demand CSV ─► elasticity fit          order book CSV ─► uniform-price allocation
```

| Module (`src/bondengine/`) | Responsibility |
|---|---|
| `daycount`, `calendars`, `schedule` | Conventions, roll rules, stubs |
| `bond` | Term sheet and cash flows |
| `curve` | Log-linear discount factors, bootstrap, staleness check |
| `kernel` | Vectorised price, risk and safeguarded Newton solver |
| `pricing` | Quotes, yield-to-worst, z-spread, key-rate durations, cash due |
| `reference` | 40-digit `Decimal` oracle used by tests |
| `demand` | Elasticity estimate and book building |
| `service`, `cli`, `server`, `io` | Interfaces and input loading |

## Term sheet fields

Rates are decimals (`0.075` is 7.5%). Unknown fields are rejected.

| Field | Meaning |
|---|---|
| `isin`, `issue_date`, `maturity_date` | Required |
| `coupon_rate`, `frequency` | Frequency 1, 2, 4 or 12 |
| `day_count` | `30/360`, `30/360-US`, `30E/360`, `30E/360-ISDA`, `ACT/360`, `ACT/365F`, `ACT/ACT-ISDA`, `ACT/ACT-ICMA` |
| `business_day_roll` | `unadjusted`, `following`, `modified_following`, `preceding`, `modified_preceding` |
| `end_of_month`, `first_coupon_date` | Month-end rule, front stub |
| `ex_coupon_days` | Business days before payment |
| `step_coupons`, `amortization`, `call_schedule` | `[[date, value], ...]` |
| `floating`, `spread`, `current_fixing`, `rate_floor`, `rate_cap` | Floating-rate terms |
| `face_value` | Cash value of one unit |

## HTTP API

`POST /api/price`, `/api/elasticity`, `/api/book` with `Content-Type: application/json`; `GET /api/samples`, `/health`. Bad input returns HTTP 400 with a reason. The server has no authentication and is meant for local use.

## Conventions and limitations

- Prices are per 100 of principal outstanding at settlement.
- Yield uses street convention: compounding at the coupon frequency, each regular period counted as exactly one period. Accrual dates are unadjusted; curve discounting uses adjusted payment dates.
- Accrued interest matches QuantLib in the tested cases. For **30/360 with month-end or stub periods, prices can differ from QuantLib** (up to 0.21 per 100 in an exploratory run) because QuantLib spaces discounting by year fraction. Regular schedules and ACT/ACT-ICMA agree.
- Settlement inside the ex-coupon window of a principal repayment (including final redemption) is refused.
- Callable bonds report yield-to-worst only. Option value (OAS) is not modelled.
- Floating coupons are projected from one curve; caps and floors are valued at intrinsic only. Their yield and yield-based duration treat projections as fixed.
- No money-market (simple-interest) convention for the final coupon period; no default or recovery model.
- Elasticity is a descriptive regression, not a causal estimate.
- All files in `data/` are illustrative. The holiday list and curve are **not** official market data. Confirm local market conventions before real use.
- The Docker base image is pinned to a patch tag, not a digest.

## Screenshots

![Pricing](docs/dashboard-pricing.png)
![Elasticity](docs/dashboard-elasticity.png)
![Book building](docs/dashboard-book.png)
# Yubi-Comapany-Assignment
# Yubi-Comapany-Assignment
# Yubi-Comapany-Assignment
