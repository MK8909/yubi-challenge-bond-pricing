"""Generate a reproducible sample/stress dataset.

    python scripts/generate_sample_data.py --n 1000 --seed 7 --out data

Different seeds give out-of-sample datasets; --n scales the stress workload.
A handful of deliberately malformed rows are injected to exercise validation.
"""
from __future__ import annotations

import argparse
import csv
import math
import random
from datetime import date, timedelta
from pathlib import Path

DAY_COUNTS = ["30/360", "30E/360", "ACT/360", "ACT/365F", "ACT/ACT ISDA", "ACT/ACT ICMA"]
BDCS = ["FOLLOWING", "MODIFIED_FOLLOWING", "PRECEDING", "UNADJUSTED"]
HOLIDAYS = ["2024-01-26", "2024-03-25", "2024-08-15", "2024-10-02", "2024-11-01", "2024-12-25",
            "2025-01-26", "2025-03-14", "2025-08-15", "2025-10-02", "2025-10-21", "2025-12-25",
            "2026-01-26", "2026-03-04", "2026-08-15", "2026-10-02", "2026-11-09", "2026-12-25"]


def write(path: Path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", type=Path, default=Path("data"))
    a = ap.parse_args()
    rng = random.Random(a.seed)
    a.out.mkdir(parents=True, exist_ok=True)
    valuation = date(2026, 12, 4)

    bonds, quotes = [], []
    for i in range(a.n):
        bid = f"BOND{i:06d}"
        issue = valuation - timedelta(days=rng.randint(30, 12 * 365))
        maturity = valuation + timedelta(days=rng.randint(30, 30 * 365))
        freq = rng.choice([1, 2, 2, 2, 4, 12])
        eom = rng.random() < 0.1
        first = ""
        if rng.random() < 0.05:   # explicit long first coupon
            first = (issue + timedelta(days=rng.randint(200, 500))).isoformat()
            if first >= maturity.isoformat():
                first = ""
        bonds.append([bid, issue.isoformat(), maturity.isoformat(),
                      f"{rng.uniform(0, 0.14):.4f}", freq, rng.choice([100, 1000]),
                      rng.choice(DAY_COUNTS), rng.choice(BDCS), int(eom), first])
        if rng.random() < 0.5:
            quotes.append([bid, valuation.isoformat(), "YIELD", f"{rng.uniform(0.04, 0.16):.6f}"])
        else:
            quotes.append([bid, valuation.isoformat(), "CLEAN_PRICE",
                           f"{rng.uniform(0.80, 1.15) * float(bonds[-1][5]):.4f}"])

    # adversarial / malformed rows -- must be reported, never crash the batch
    bonds += [
        ["BAD_DATE", "2024-02-30", "2030-01-01", "0.07", 2, 100, "30/360", "FOLLOWING", 0, ""],
        ["BAD_MAT", "2030-01-01", "2025-01-01", "0.07", 2, 100, "30/360", "FOLLOWING", 0, ""],
        ["BAD_DC", "2020-01-01", "2030-01-01", "0.07", 2, 100, "BUS/252", "FOLLOWING", 0, ""],
        ["BAD_FREQ", "2020-01-01", "2030-01-01", "0.07", 3, 100, "30/360", "FOLLOWING", 0, ""],
        [bonds[0][0]] + bonds[0][1:],                                    # duplicate id
    ]
    quotes += [
        ["UNKNOWN_BOND", valuation.isoformat(), "YIELD", "0.07"],
        [bonds[1][0], valuation.isoformat(), "CLEAN_PRICE", "-5"],
        [bonds[2][0], valuation.isoformat(), "SPREAD", "0.01"],
        [bonds[3][0], "2099-01-01", "YIELD", "0.07"],                    # after maturity
        [bonds[4][0], valuation.isoformat(), "YIELD", "abc"],
    ]

    tenors = [0.25, 0.5, 1, 2, 3, 5, 7, 10, 15, 20, 30]
    level, slope = rng.uniform(0.055, 0.07), rng.uniform(0.002, 0.012)
    curve = [[valuation.isoformat(), t, f"{level + slope * (1 - math.exp(-t / 4)):.6f}"]
             for t in tenors]

    elasticity = -rng.uniform(0.5, 3.0)
    bids = []
    for _ in range(300):
        p = rng.uniform(94, 106)
        bids.append([f"{p:.4f}", f"{5e7 * (p / 100) ** elasticity * math.exp(rng.gauss(0, 0.08)):.2f}"])

    write(a.out / "bonds.csv", ["bond_id", "issue_date", "maturity_date", "coupon_rate", "frequency",
                                "face_value", "day_count", "business_day_convention",
                                "end_of_month", "first_coupon_date"], bonds)
    write(a.out / "quotes.csv", ["bond_id", "settlement_date", "quote_type", "quote_value"], quotes)
    write(a.out / "curve.csv", ["curve_date", "tenor_years", "zero_rate"], curve)
    write(a.out / "holidays.csv", ["date"], [[h] for h in HOLIDAYS])
    write(a.out / "bids.csv", ["price", "quantity"], bids)
    print(f"wrote {len(bonds)} bonds, {len(quotes)} quotes to {a.out} "
          f"(true demand elasticity {elasticity:.4f})")


if __name__ == "__main__":
    main()
