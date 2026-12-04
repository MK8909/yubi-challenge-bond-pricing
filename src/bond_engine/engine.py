"""Batch pricing engine.

Each quote is an independent, pure computation (immutable inputs, no shared
state), so the batch is embarrassingly parallel. Work is split into chunks
across a process pool; results are re-assembled in input order, which makes
the output byte-identical for any worker count (determinism invariant).
"""
from __future__ import annotations

import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

from .curve import ZeroCurve, price_from_curve, z_spread
from .loaders import InputError, Quote
from .pricing import PricingError, price, quote as q, yield_from_price
from .risk import risk
from .schedule import Bond

RESULT_COLUMNS = ["bond_id", "settlement_date", "ytm", "clean_price", "dirty_price",
                  "accrued_interest", "macaulay_duration", "modified_duration", "convexity",
                  "dv01", "yield_elasticity", "curve_dirty_price", "z_spread_bps"]


@dataclass(frozen=True)
class Job:
    quote: Quote
    bond: Optional[Bond]


def price_job(job: Job, curve: Optional[ZeroCurve]) -> Tuple[Optional[Dict[str, str]], Optional[InputError], float]:
    t0 = time.perf_counter()
    qt = job.quote
    try:
        if job.bond is None:
            raise PricingError(f"unknown bond_id {qt.bond_id!r}")
        b = job.bond
        ytm = qt.value if qt.quote_type == "YIELD" else yield_from_price(b, qt.settlement, qt.value)
        pr = price(b, qt.settlement, ytm)
        rk = risk(b, qt.settlement, ytm)
        # Report internally consistent figures: dirty = rounded clean + rounded AI
        clean_r, ai_r = q(pr.clean_price, 8), q(pr.accrued_interest, 8)
        row = {
            "bond_id": b.bond_id,
            "settlement_date": qt.settlement.isoformat(),
            "ytm": str(q(ytm, 10)),
            "clean_price": str(clean_r),
            "dirty_price": str(clean_r + ai_r),
            "accrued_interest": str(ai_r),
            "macaulay_duration": str(q(rk.macaulay_duration, 8)),
            "modified_duration": str(q(rk.modified_duration, 8)),
            "convexity": str(q(rk.convexity, 8)),
            "dv01": str(q(rk.dv01, 10)),
            "yield_elasticity": str(q(rk.yield_elasticity, 8)),
            "curve_dirty_price": "",
            "z_spread_bps": "",
        }
        if curve is not None:
            row["curve_dirty_price"] = str(q(price_from_curve(b, qt.settlement, curve), 8))
            row["z_spread_bps"] = str(q(z_spread(b, qt.settlement, curve, pr.dirty_price) * 10000, 6))
        return row, None, time.perf_counter() - t0
    except (PricingError, ValueError, ArithmeticError) as exc:
        err = InputError("pricing", qt.row, qt.bond_id, str(exc))
        return None, err, time.perf_counter() - t0


def _run_chunk(args):
    jobs, curve = args
    return [price_job(j, curve) for j in jobs]


@dataclass
class BatchResult:
    rows: List[Dict[str, str]]
    errors: List[InputError]
    latencies: List[float]
    wall_seconds: float


def run_batch(bonds: Dict[str, Bond], quotes: Sequence[Quote], curve: Optional[ZeroCurve],
              workers: int = 1, chunk_size: int = 64) -> BatchResult:
    jobs = [Job(qt, bonds.get(qt.bond_id)) for qt in quotes]
    chunks = [jobs[i:i + chunk_size] for i in range(0, len(jobs), chunk_size)]
    start = time.perf_counter()
    if workers <= 1:
        outputs = [_run_chunk((c, curve)) for c in chunks]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            outputs = list(pool.map(_run_chunk, [(c, curve) for c in chunks]))  # map keeps order
    wall = time.perf_counter() - start
    rows, errors, lat = [], [], []
    for chunk_out in outputs:
        for row, err, dt in chunk_out:
            lat.append(dt)
            if row is not None:
                rows.append(row)
            else:
                errors.append(err)
    return BatchResult(rows, errors, lat, wall)


def percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    k = (len(s) - 1) * pct / 100
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)
