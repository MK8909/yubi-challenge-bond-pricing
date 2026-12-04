"""Command-line entry point.

    python -m bond_engine.cli --data data --out output [--workers N] [--benchmark]

Reads   <data>/bonds.csv, quotes.csv, curve.csv, [holidays.csv], [bids.csv]
Writes  <out>/results.csv, errors.csv, summary.json
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import platform
import sys
from dataclasses import asdict
from pathlib import Path

from .demand import fit_demand
from .engine import RESULT_COLUMNS, percentile, run_batch
from .loaders import load_bids, load_bonds, load_calendar, load_curve, load_quotes


def _write_csv(path: Path, columns, rows) -> None:
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Deterministic bond pricing engine")
    ap.add_argument("--data", type=Path, default=Path("data"))
    ap.add_argument("--out", type=Path, default=Path("output"))
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--benchmark", action="store_true",
                    help="also time 1 worker vs N workers and check identical output")
    args = ap.parse_args(argv)
    args.out.mkdir(parents=True, exist_ok=True)

    calendar = load_calendar(args.data / "holidays.csv")
    bonds, bond_errors = load_bonds(args.data / "bonds.csv", calendar)
    quotes, quote_errors = load_quotes(args.data / "quotes.csv")
    curve = load_curve(args.data / "curve.csv")

    result = run_batch(bonds, quotes, curve, workers=args.workers)
    errors = bond_errors + quote_errors + result.errors

    _write_csv(args.out / "results.csv", RESULT_COLUMNS, result.rows)
    _write_csv(args.out / "errors.csv", ["source", "row", "bond_id", "reason"],
               [asdict(e) for e in errors])
    digest = hashlib.sha256((args.out / "results.csv").read_bytes()).hexdigest()

    lat_ms = [x * 1000 for x in result.latencies]
    summary = {
        "environment": {"python": platform.python_version(), "machine": platform.machine(),
                        "cpu_count": os.cpu_count(), "workers": args.workers},
        "counts": {"bonds_loaded": len(bonds), "quotes": len(quotes),
                   "priced": len(result.rows), "errors": len(errors)},
        "latency_ms_per_quote": {"p50": round(percentile(lat_ms, 50), 3),
                                 "p95": round(percentile(lat_ms, 95), 3),
                                 "p99": round(percentile(lat_ms, 99), 3),
                                 "max": round(max(lat_ms, default=0), 3)},
        "wall_seconds": round(result.wall_seconds, 3),
        "throughput_quotes_per_sec": round(len(quotes) / result.wall_seconds, 1)
        if result.wall_seconds else None,
        "results_sha256": digest,
    }

    bids = load_bids(args.data / "bids.csv")
    if bids:
        fit = fit_demand(bids)
        summary["demand"] = {"price_elasticity": round(fit.elasticity, 6),
                             "r_squared": round(fit.r_squared, 6), "observations": fit.n,
                             "elastic": fit.is_elastic}

    if args.benchmark and args.workers > 1:
        serial = run_batch(bonds, quotes, curve, workers=1)
        summary["benchmark"] = {
            "serial_seconds": round(serial.wall_seconds, 3),
            "parallel_seconds": round(result.wall_seconds, 3),
            "speedup": round(serial.wall_seconds / result.wall_seconds, 2),
            "identical_output": serial.rows == result.rows,
        }

    (args.out / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))
    if args.benchmark and not summary.get("benchmark", {}).get("identical_output", True):
        print("DETERMINISM VIOLATION: serial and parallel outputs differ", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
