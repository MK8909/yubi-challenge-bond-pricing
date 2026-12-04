"""Price elasticity of demand for a bond issue.

Given observed (price, quantity demanded) points -- e.g. bids in a primary
auction or order-book snapshots on a debt marketplace -- we fit a
constant-elasticity demand curve

        Q = A * P ** e      <=>      ln Q = ln A + e * ln P

by ordinary least squares in log-log space. ``e`` is the price elasticity of
demand (expected negative for normal demand: cheaper bond -> more demand).

This is a statistical estimate, so it uses float math; the pricing core stays
in Decimal.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Sequence, Tuple


@dataclass(frozen=True)
class DemandFit:
    elasticity: float
    scale: float          # A
    r_squared: float
    n: int

    def quantity_at(self, price: float) -> float:
        if price <= 0:
            raise ValueError("price must be positive")
        return self.scale * price ** self.elasticity

    def price_for_quantity(self, quantity: float) -> float:
        """Price at which the market absorbs ``quantity`` (issue-size -> clearing price)."""
        if quantity <= 0:
            raise ValueError("quantity must be positive")
        if self.elasticity == 0:
            raise ValueError("perfectly inelastic demand has no unique clearing price")
        return (quantity / self.scale) ** (1 / self.elasticity)

    @property
    def is_elastic(self) -> bool:
        return abs(self.elasticity) > 1


def fit_demand(points: Sequence[Tuple[float, float]]) -> DemandFit:
    clean = [(p, q) for p, q in points if p > 0 and q > 0]
    if len(clean) < 3:
        raise ValueError("need at least 3 positive (price, quantity) observations")
    xs = [math.log(p) for p, _ in clean]
    ys = [math.log(q) for _, q in clean]
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    sxx = sum((x - mx) ** 2 for x in xs)
    if sxx == 0:
        raise ValueError("prices must vary to estimate elasticity")
    sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    slope = sxy / sxx
    intercept = my - slope * mx
    ss_tot = sum((y - my) ** 2 for y in ys)
    ss_res = sum((y - (intercept + slope * x)) ** 2 for x, y in zip(xs, ys))
    r2 = 1.0 if ss_tot == 0 else 1 - ss_res / ss_tot
    return DemandFit(slope, math.exp(intercept), r2, n)


def arc_elasticity(p1: float, q1: float, p2: float, q2: float) -> float:
    """Midpoint (arc) elasticity between two observations."""
    if p1 == p2:
        raise ValueError("prices must differ")
    return ((q2 - q1) / ((q1 + q2) / 2)) / ((p2 - p1) / ((p1 + p2) / 2))
