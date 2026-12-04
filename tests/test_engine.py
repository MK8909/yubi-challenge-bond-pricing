import csv
import json
import subprocess
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from bond_engine.cli import main
from bond_engine.engine import percentile, run_batch
from bond_engine.loaders import Quote, load_bonds, load_curve, load_quotes, load_calendar

ROOT = Path(__file__).resolve().parents[1]
D = Decimal


@pytest.fixture(scope="module")
def dataset(tmp_path_factory):
    """Fresh out-of-sample dataset (different seed from the committed sample)."""
    out = tmp_path_factory.mktemp("data")
    subprocess.run([sys.executable, str(ROOT / "scripts" / "generate_sample_data.py"),
                    "--n", "120", "--seed", "31337", "--out", str(out)], check=True,
                   capture_output=True)
    cal = load_calendar(out / "holidays.csv")
    bonds, bond_errs = load_bonds(out / "bonds.csv", cal)
    quotes, quote_errs = load_quotes(out / "quotes.csv")
    return out, bonds, quotes, load_curve(out / "curve.csv"), bond_errs + quote_errs


def test_malformed_rows_are_isolated_not_fatal(dataset):
    _, bonds, quotes, curve, input_errs = dataset
    reasons = " | ".join(e.reason for e in input_errs)
    for expected in ("YYYY-MM-DD", "maturity must be after", "BUS/252", "frequency",
                     "duplicate", "quote_type", "not a number"):
        assert expected in reasons
    res = run_batch(bonds, quotes, curve)
    pricing_reasons = " | ".join(e.reason for e in res.errors)
    assert "unknown bond_id" in pricing_reasons
    assert "must be positive" in pricing_reasons
    assert "after maturity" in pricing_reasons
    assert len(res.rows) == 120                      # every valid bond priced


def test_invariant_parallel_equals_serial(dataset):
    _, bonds, quotes, curve, _ = dataset
    serial = run_batch(bonds, quotes, curve, workers=1)
    parallel = run_batch(bonds, quotes, curve, workers=2, chunk_size=7)
    assert serial.rows == parallel.rows               # same values AND same order
    assert [e.row for e in serial.errors] == [e.row for e in parallel.errors]


def test_invariant_no_quote_lost_or_duplicated(dataset):
    _, bonds, quotes, curve, _ = dataset
    res = run_batch(bonds, quotes, curve, workers=2, chunk_size=5)
    assert len(res.rows) + len(res.errors) == len(quotes)
    assert len(res.latencies) == len(quotes)


def test_invariant_quoted_price_reproduced(dataset):
    """For CLEAN_PRICE quotes the solved yield must reprice to the quote (8 dp)."""
    _, bonds, quotes, curve, _ = dataset
    res = run_batch(bonds, quotes, curve)
    by_id = {r["bond_id"]: r for r in res.rows}
    checked = 0
    for qt in quotes:
        if qt.quote_type == "CLEAN_PRICE" and qt.bond_id in by_id and qt.value > 0:
            assert D(by_id[qt.bond_id]["clean_price"]) == qt.value.quantize(D("1e-8"))
            checked += 1
    assert checked > 20


def test_cli_end_to_end(dataset, tmp_path):
    data, *_ = dataset
    assert main(["--data", str(data), "--out", str(tmp_path), "--workers", "2", "--benchmark"]) == 0
    summary = json.loads((tmp_path / "summary.json").read_text())
    assert summary["benchmark"]["identical_output"] is True
    assert summary["counts"]["priced"] == 120
    assert abs(summary["demand"]["price_elasticity"]) > 0
    with open(tmp_path / "results.csv") as fh:
        rows = list(csv.DictReader(fh))
    assert all(D(r["dirty_price"]) == D(r["clean_price"]) + D(r["accrued_interest"]) for r in rows)


def test_missing_column_is_rejected(tmp_path):
    p = tmp_path / "bonds.csv"
    p.write_text("bond_id,issue_date\nX,2020-01-01\n")
    with pytest.raises(ValueError, match="missing columns"):
        load_bonds(p, load_calendar(None))


def test_percentile():
    assert percentile([], 50) == 0.0
    assert percentile([1.0, 2.0, 3.0, 4.0], 50) == 2.5
    assert percentile([5.0], 99) == 5.0
