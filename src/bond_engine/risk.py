"""Interest-rate risk measures, computed analytically from the same cash flows
and discount exponents used for pricing (single source of truth).

With v = 1 / (1 + y/f) and exponents t_i (in coupon periods):
    P            = sum CF_i v^t_i
    Macaulay D   = (1/P) sum (t_i / f) CF_i v^t_i                  [years]
    Modified D   = Macaulay / (1 + y/f)       = -(1/P) dP/dy
    Convexity    = (1/P) sum CF_i t_i (t_i + 1) v^(t_i + 2) / f^2  =  (1/P) d2P/dy2
    DV01         = -dP/dy * 0.0001            [price change per 1 bp, per 100 face]
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from .pricing import _discounts, _flows_and_times, dirty_price
from .schedule import Bond

ONE_BP = Decimal("0.0001")


@dataclass(frozen=True)
class RiskResult:
    macaulay_duration: Decimal
    modified_duration: Decimal
    convexity: Decimal
    dv01: Decimal
    yield_elasticity: Decimal   # (dP/P) / (dy/y) = -ModDur * y


def risk(bond: Bond, settle: date, ytm: Decimal) -> RiskResult:
    flows, times, _ = _flows_and_times(bond, settle)
    f = bond.frequency
    base = 1 + ytm / f
    pv = s1 = s2 = Decimal(0)
    for cf, t, disc in zip(flows, times, _discounts(base, times)):
        pv += cf.amount * disc
        s1 += t * cf.amount * disc
        s2 += t * (t + 1) * cf.amount * disc
    macaulay = s1 / (pv * f)
    modified = macaulay / base
    convexity = s2 / (pv * f * f * base * base)
    dv01 = modified * pv * ONE_BP
    return RiskResult(macaulay, modified, convexity, dv01, -modified * ytm)


def effective_duration(bond: Bond, settle: date, ytm: Decimal, bump: Decimal = ONE_BP) -> Decimal:
    """Finite-difference (bump-and-reprice) duration; used to cross-check the analytic one."""
    up = dirty_price(bond, settle, ytm + bump)
    down = dirty_price(bond, settle, ytm - bump)
    mid = dirty_price(bond, settle, ytm)
    return (down - up) / (2 * mid * bump)
