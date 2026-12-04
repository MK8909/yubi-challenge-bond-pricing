# Yubi Challenge — Problem 1: High-Precision Bond Pricing Engine

A deterministic, high-throughput fixed-income pricing engine: term-sheet
conventions, day counts, business-day calendars, cash-flow schedules with
stubs, yield ⇄ price solving, risk measures, curve pricing with z-spreads,
and price elasticity of demand. Exact `Decimal` arithmetic throughout the
pricing core; zero third-party runtime dependencies.

## One-command run

```bash
make run
```

Equivalent without `make` (e.g. Windows):

```bash
docker build -t yubi-bond-engine . && docker run --rm -v "$(pwd)/output:/app/output" yubi-bond-engine
```

This builds the pinned container, runs the full test suite (84 unit, edge-case
and invariant tests), prices the sample dataset in `data/`, benchmarks serial
vs. parallel execution and verifies both outputs are byte-identical.
Typical end-to-end time: **~30 s** (limit: 3 min).

Outputs (in `output/`):

| File | Contents |
|---|---|
| `results.csv` | per quote: YTM, clean/dirty price, accrued interest, Macaulay & modified duration, convexity, DV01, yield elasticity, curve price, z-spread |
| `errors.csv` | every rejected row with source file, row number and reason |
| `summary.json` | counts, latency p50/p95/p99, throughput, speed-up, determinism check, SHA-256 of results, demand-elasticity fit |

## Architectural execution flow

```
data/*.csv ──► loaders.py ──► engine.py (process pool, chunked, order-preserving)
 bonds          strict row-level      │
 quotes         validation            ├─► schedule.py  calendar.py  daycount.py
 curve          (bad rows → errors)   │     coupon dates, stubs, BDC rolling, year fractions
 holidays                             ├─► pricing.py   accrued, dirty/clean, YTM solver
 bids                                 ├─► risk.py      duration, convexity, DV01
                                      ├─► curve.py     zero curve, z-spread, key-rate DV01
                                      └─► demand.py    log-log elasticity fit
                                               │
                          cli.py ──► output/results.csv · errors.csv · summary.json
```

## Repository layout

```
├── README.md            this file
├── SUBMISSION.md        technical write-up
├── Dockerfile           pinned python:3.12.8-slim image
├── Makefile             run / build / test / local / data targets
├── pyproject.toml       project metadata (no runtime dependencies)
├── requirements-dev.txt exact-pinned test dependencies
├── data/                sample dataset (1,000 bonds + adversarial rows)
├── scripts/             run_all.sh, generate_sample_data.py
├── src/bond_engine/     daycount, calendar, schedule, pricing, risk, curve,
│                        demand, loaders, engine, cli
└── tests/               unit, edge-case and invariant suites
```

## Other commands

```bash
make test                     # tests only, no Docker
make local                    # full pipeline without Docker
make data SEED=42 N=20000     # out-of-sample / stress dataset, then `make run`
python -m bond_engine.cli --data <dir> --out <dir> --workers 8 --benchmark
```

## Input formats

| File | Columns |
|---|---|
| `bonds.csv` | `bond_id, issue_date, maturity_date, coupon_rate, frequency, face_value, day_count, business_day_convention, end_of_month, first_coupon_date` |
| `quotes.csv` | `bond_id, settlement_date, quote_type (YIELD \| CLEAN_PRICE), quote_value` |
| `curve.csv` | `curve_date, tenor_years, zero_rate` (continuous compounding) |
| `holidays.csv` | `date` (optional) |
| `bids.csv` | `price, quantity` (optional, for demand elasticity) |

Supported: day counts `30/360`, `30E/360`, `ACT/360`, `ACT/365F`, `ACT/ACT ISDA`,
`ACT/ACT ICMA`; frequencies 1/2/4/12; conventions `FOLLOWING`,
`MODIFIED_FOLLOWING`, `PRECEDING`, `UNADJUSTED`; end-of-month rule; short and
long first-coupon stubs. Dates are ISO `YYYY-MM-DD`.
