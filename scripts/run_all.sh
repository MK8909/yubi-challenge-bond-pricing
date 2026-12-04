#!/bin/sh
set -e
echo "==> Running test suite (unit, edge-case, invariant)"
python -m pytest
echo "==> All tests passed"
# The pricing run on sample data is added in a later step.
