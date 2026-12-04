"""Zero-coupon yield curve and curve-based pricing (market-data driven).

Curve: continuously-compounded zero rates at tenor nodes (in years, ACT/365F
from the curve date). Linear interpolation on zero rates, flat extrapolation.
Discount factor: DF(t) = exp(-(z(t) + s) * t), where s is a z-spread.
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Sequence, Tuple

from .daycount import DayCount, year_fraction
from .pricing import PricingError, _flows_and_times
from .schedule import Bond

ZERO = Decimal(0)


@dataclass(frozen=True)
class ZeroCurve:
    curve_date: date
    tenors: Tuple[Decimal, ...]
    rates: Tuple[Decimal, ...]

    def __post_init__(self) -> None:
        if not self.tenors or len(self.tenors) != len(self.rates):
            raise ValueError("curve needs equal, non-empty tenor and rate lists")
        if any(t <= 0 for t in self.tenors):
            raise ValueError("curve tenors must be positive")
        if any(b <= a for a, b in zip(self.tenors, self.tenors[1:])):
            raise ValueError("curve tenors must be strictly increasing")

    @classmethod
    def build(cls, curve_date: date, points: Sequence[Tuple[Decimal, Decimal]]) -> "ZeroCurve":
        pts = sorted(points)
        return cls(curve_date, tuple(p[0] for p in pts), tuple(p[1] for p in pts))

    def zero_rate(self, t: Decimal) -> Decimal:
        ts, rs = self.tenors, self.rates
        if t <= ts[0]:
            return rs[0]
        if t >= ts[-1]:
            return rs[-1]
        i = bisect_left(ts, t)
        if ts[i] == t:
            return rs[i]
        w = (t - ts[i - 1]) / (ts[i] - ts[i - 1])
        return rs[i - 1] + w * (rs[i] - rs[i - 1])

    def discount_factor(self, t: Decimal, spread: Decimal = ZERO) -> Decimal:
        if t <= 0:
            return Decimal(1)
        return (-(self.zero_rate(t) + spread) * t).exp()

    def shifted(self, bump: Decimal) -> "ZeroCurve":
        return ZeroCurve(self.curve_date, self.tenors, tuple(r + bump for r in self.rates))


def price_from_curve(bond: Bond, settle: date, curve: ZeroCurve, spread: Decimal = ZERO) -> Decimal:
    """Dirty price: each remaining cash flow discounted on the curve (+ z-spread)."""
    flows, _, _ = _flows_and_times(bond, settle)
    total = ZERO
    for cf in flows:
        if cf.payment_date <= settle:      # already paid (date rolled before settlement)
            continue
        t = year_fraction(curve.curve_date, cf.payment_date, DayCount.ACT_365F)
        t0 = year_fraction(curve.curve_date, settle, DayCount.ACT_365F)
        # forward-value to settlement so curve date and settlement can differ
        total += cf.amount * curve.discount_factor(t, spread) / curve.discount_factor(t0, spread)
    return total


def _curve_terms(bond: Bond, settle: date, curve: ZeroCurve):
    """(amount, t_pay, t_settle, zero(t_pay), zero(t_settle)) for each remaining flow."""
    flows, _, _ = _flows_and_times(bond, settle)
    t0 = year_fraction(curve.curve_date, settle, DayCount.ACT_365F)
    z0 = curve.zero_rate(t0) if t0 > 0 else ZERO
    out = []
    for cf in flows:
        if cf.payment_date <= settle:
            continue
        t = year_fraction(curve.curve_date, cf.payment_date, DayCount.ACT_365F)
        out.append((cf.amount, t, t0, curve.zero_rate(t), z0))
    return out


def z_spread(bond: Bond, settle: date, curve: ZeroCurve, dirty: Decimal) -> Decimal:
    """Constant spread over the zero curve that reproduces a market dirty price.

    Safeguarded Newton: PV(s) = sum A_i exp(-(z_i + s) t_i + (z0 + s) t0) is strictly
    decreasing in s, so a bracket [lo, hi] is kept and Newton steps that leave it
    fall back to bisection.
    """
    if dirty <= 0:
        raise PricingError("dirty price must be positive")
    terms = _curve_terms(bond, settle, curve)

    def pv_and_slope(s: Decimal):
        pv = slope = ZERO
        for amt, t, t0, z, z0 in terms:
            v = amt * (-(z + s) * t + ((z0 + s) * t0 if t0 > 0 else ZERO)).exp()
            pv += v
            slope -= v * (t - (t0 if t0 > 0 else ZERO))
        return pv, slope

    lo, hi = Decimal("-0.5"), Decimal("2")
    if pv_and_slope(lo)[0] < dirty or pv_and_slope(hi)[0] > dirty:
        raise PricingError(f"{bond.bond_id}: price {dirty} outside solvable z-spread range")
    s = ZERO
    for _ in range(200):
        pv, slope = pv_and_slope(s)
        err = pv - dirty
        if abs(err) <= Decimal("1e-20"):
            return s
        if err > 0:
            lo = s
        else:
            hi = s
        nxt = s - err / slope if slope != 0 else None
        s = nxt if nxt is not None and lo < nxt < hi else (lo + hi) / 2
        if hi - lo < Decimal("1e-28"):
            return s
    raise PricingError(f"{bond.bond_id}: z-spread solver did not converge")  # pragma: no cover


def key_rate_dv01(bond: Bond, settle: date, curve: ZeroCurve, bump: Decimal = Decimal("0.0001")):
    """Price sensitivity to a 1bp bump of each curve node separately."""
    base = price_from_curve(bond, settle, curve)
    out = {}
    for i, tenor in enumerate(curve.tenors):
        rates = list(curve.rates)
        rates[i] += bump
        bumped = ZeroCurve(curve.curve_date, curve.tenors, tuple(rates))
        out[tenor] = base - price_from_curve(bond, settle, bumped)
    return out
