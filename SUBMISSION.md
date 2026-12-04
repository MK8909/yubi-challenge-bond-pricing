**Submission Header:** Problem 1 – High-Precision Bond Pricing Engine
**Candidate Name:** Mahargha Kundu
**Institution \& Roll Identifier:** Vellore Institute of Technology | 23BCE5009
**GitHub Repository Link:** https://github.com/MK8909/yubi-challenge-bond-pricing
**Target Commit Hash:** 9a53252e2880ea304b2f88ab1f10a004786313a5

## 1\. Problem Definition

Deterministically price fixed-rate bonds at scale: term sheet plus market data (yield, price or zero curve) in; exact cash flows, price, yield, accrued interest, risk and demand elasticity out.

## 2\. Solution Approach with Use Case

1. A desk supplies `bonds.csv`, `quotes.csv` (yield **or** clean price), `curve.csv`, optional `bids.csv`.
2. `make run` validates every row; malformed rows go to `errors.csv` with a reason; the batch never aborts.
3. Each bond: schedule → cash flows → price ⇄ yield → duration/convexity/DV01 → curve price and z-spread.
4. Bids yield a price-elasticity estimate and a clearing price for any issue size.

**Trade-offs:** `Decimal` (34 digits) over float — exact, reproducible money math at lower speed; processes over threads (bypass the GIL, safe because inputs are immutable); stdlib-only core (zero dependency risk).

## 3\. User Interface

CLI with CSV/JSON outputs that open in Excel or BI tools; the consumer is a pipeline, so no GUI.

## 4\. System Architecture \& Technical Approach

* **Pricing (ISMA):** Dirty = Σ CFᵢ/(1+y/f)^(w+i), where w is the remaining fraction of the current period under the bond's day count; Clean = Dirty − Accrued.
* **Schedule:** generated backwards from maturity; every date derived directly as maturity − k·period (never chained) to avoid month-end drift; ICMA Rule 251 splits long stubs into notional periods.
* **YTM solver:** Newton-Raphson inside a maintained bisection bracket. Price is strictly decreasing in yield, so the root is unique and convergence is guaranteed.
* **Risk:** analytic Macaulay/modified duration, convexity and DV01 from the same cash flows; cross-checked against bump-and-reprice.
* **Curve:** linear interpolation on continuous zero rates, flat extrapolation; z-spread via safeguarded Newton; key-rate DV01 per node.
* **Demand:** OLS on ln Q = ln A + e·ln P gives the elasticity e.
* **Hot path:** one fractional power, then repeated multiplication by 1/(1+y/f): 4× faster, error < 1e-28.

## 5\. Invariants, Concurrency \& Edge Conditions

Guaranteed and tested (84 tests; 6,000+ randomised cases):

* price → yield → price round-trip within 1e-14; price strictly decreasing in yield;
* coupon periods contiguous over \[issue, maturity]; principal repaid exactly once; only the first period can be a stub;
* adjusted payment dates are business days; Modified Following never leaves the month;
* accrued interest ∈ \[0, one coupon]; reported dirty = clean + accrued exactly;
* parallel output byte-identical to serial; no quote lost or duplicated;
* the same results hash on two machines, OSes and Python versions.

Edge cases: zero coupon, negative yields, deep discount/premium, settlement on coupon date or one day before maturity, 29-Feb, month-end, stubs, 600-period bonds, unknown bonds, invalid dates/conventions, duplicates, negative or non-numeric prices.

## 6\. Empirical Benchmarks

Environment: Docker `python:3.12.8-slim`, Windows 11 laptop, 12 logical CPUs; 1,000 bonds (seed 7; all six day counts, frequencies 1/2/4/12, maturities up to 30 years) plus 10 adversarial rows.

|Metric|Value|
|-|-|
|Throughput (12 workers)|380 quotes/s|
|Serial → parallel|13.9 s → 2.6 s (**5.27×**), identical output|
|Latency per quote|p50 13.2 ms · p95 96.9 ms · p99 146 ms|
|Determinism|SHA-256 `e3aa68f5…cfb18ad`, identical on a Linux/Python 3.13 machine|
|Elasticity recovery|−2.45 estimated vs. −2.40 true (R² 0.47, noisy bids)|
|Textbook parity|10y 5% at 6% → 92.5613; par-bond duration equals the closed form to 1e-25|

## 7\. Trade-Off Analysis \& Scalability Limits

* Decimal is roughly 20–50× slower than float64; precision and reproducibility were prioritised for a pricing system of record.
* p95 latency is dominated by 30-year monthly bonds (360 flows) and the z-spread `exp()` calls.
* **At 10× load (\~10k quotes):** about 30 s on 12 cores. Bottlenecks are CPU-bound Decimal maths and single-file CSV I/O.
* **Remediation:** cache schedules per bond across quotes; add a vectorised float64 fast path (NumPy) gated by a Decimal parity check on a sample; stream input; shard across machines behind a queue. Bond-level independence makes horizontal scaling linear.

## 8\. AI Assistance Audit Log

**Tools:** Claude (Anthropic), used for code generation and review; all output was verified by tests.

Flawed AI output, diagnosed and fixed:

1. **Month-end drift:** chained date stepping turned 31-Mar → 30-Sep → 30-Mar, falsely flagging stubs. The 1,500-bond invariant test caught it; every date is now derived directly from maturity.
2. **Wrong "textbook" value:** the AI asserted a modified duration of 7.1059 from memory. The closed form (1 − 1.035⁻²⁰)/0.07 = 7.1062 showed the engine was right; tests now use exact formulas.
3. **Broken pinning:** `pip install --no-deps` with only pytest pinned crashed the container (pluggy missing). Every transitive dependency is now pinned exactly.
4. **Rounding inconsistency:** independently rounded clean, accrued and dirty figures could disagree by 1e-8. Dirty is now reported as rounded clean plus rounded accrued, matching trade settlement.
5. **Decimal exactness:** a test expected exact additivity of Decimal divisions; rounding at 34 digits breaks it. Fixed with a 1e-30 tolerance.

