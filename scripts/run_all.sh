#!/bin/sh
# End-to-end run: invariant test suite, then the pricing engine on sample data
# with a serial-vs-parallel benchmark and determinism check.
set -e
cd "$(dirname "$0")/.."
export PYTHONPATH="$(pwd)/src${PYTHONPATH:+:$PYTHONPATH}"
echo "==> [1/2] Running test suite (unit, edge-case, invariant)"
python -m pytest
echo "==> [2/2] Pricing sample dataset (data/) -> output/"
python -m bond_engine.cli --data data --out output --benchmark
echo "==> Done. Results: output/results.csv  Errors: output/errors.csv  Summary: output/summary.json"
