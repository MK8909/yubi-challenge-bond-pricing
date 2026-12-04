"""Yield-based pricing: accrued interest, dirty/clean price and YTM solver.

Convention: street (ISMA) convention, compounding at the coupon frequency.

    Dirty = sum_i CF_i / (1 + y/f) ** t_i ,   t_i = w + (i - 1)

where ``w`` is the fraction of the current coupon period still to run
(measured with the bond's own day count), so the first discount exponent
can be fractional. Clean = Dirty - Accrued Interest.

All arithmetic is ``Decimal`` (34 significant digits); rounding to a
quoting precision happens only at the reporting layer (``quote``).
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_EVEN
from typing import List, Tuple

from .daycount import DayCount, year_fraction
from .schedule import Bond, CashFlow, CouponPeriod, _icma_fraction, build_schedule

ZERO, ONE = Decimal(0), Decimal(1)
PRICE_TOL = Decimal("1e-20")
MAX_ITER = 200


class PricingError(ValueError):
    pass


@dataclass(frozen=True)
class PriceResult:
    bond_id: str
    settlement: date
    yield_: Decimal
    dirty_price: Decimal
    accrued_interest: Decimal
    clean_price: Decimal


# ---------------------------------------------------------------- helpers
def _fraction(bond: Bond, p: CouponPeriod, a: date, b: date) -> Decimal:
    """Year fraction of [a, b] inside period ``p`` under the bond's day count."""
    if bond.day_count is DayCount.ACT_ACT_ICMA:
        return _icma_fraction(a, b, p, bond.frequency, bond.end_of_month)
    return year_fraction(a, b, bond.day_count)


def _current_period(bond: Bond, schedule: List[CouponPeriod], settle: date) -> int:
    if settle < bond.issue_date:
        raise PricingError(f"{bond.bond_id}: settlement {settle} is before issue {bond.issue_date}")
    if settle >= bond.maturity_date:
        raise PricingError(f"{bond.bond_id}: settlement {settle} is on/after maturity")
    for i, p in enumerate(schedule):
        if p.accrual_start <= settle < p.accrual_end:
            return i
    raise PricingError("settlement not inside any period")  # pragma: no cover


def _flows_and_times(bond: Bond, settle: date) -> Tuple[List[CashFlow], List[Decimal], int]:
    """Remaining cash flows and their discount exponents (in coupon periods)."""
    schedule = build_schedule(bond)
    idx = _current_period(bond, schedule, settle)
    cur = schedule[idx]
    w = _fraction(bond, cur, settle, cur.accrual_end) * bond.frequency
    flows, times = [], []
    last = len(schedule) - 1
    for j, p in enumerate(schedule[idx:]):
        coupon = bond.face_value * bond.coupon_rate * _fraction(bond, p, p.accrual_start, p.accrual_end)
        principal = bond.face_value if idx + j == last else ZERO
        flows.append(CashFlow(p.payment_date, coupon, principal))
        times.append(w + j)
    return flows, times, idx


# ---------------------------------------------------------------- public API
def accrued_interest(bond: Bond, settle: date) -> Decimal:
    schedule = build_schedule(bond)
    p = schedule[_current_period(bond, schedule, settle)]
    return bond.face_value * bond.coupon_rate * _fraction(bond, p, p.accrual_start, settle)


def dirty_price(bond: Bond, settle: date, ytm: Decimal) -> Decimal:
    flows, times, _ = _flows_and_times(bond, settle)
    return _pv(flows, times, ytm, bond.frequency)


def _discounts(base: Decimal, times: List[Decimal]) -> List[Decimal]:
    """Discount factors base**-t for t = w, w+1, w+2, ...

    Only ONE fractional power is evaluated; every later factor is the previous
    one times v = 1/base. This turns n transcendental Decimal operations into
    one plus n multiplications (the hot path for long monthly-pay bonds).
    """
    if not times:
        return []
    v = ONE / base
    d = base ** -times[0]
    out = [d]
    for _ in range(len(times) - 1):
        d *= v
        out.append(d)
    return out


def _pv(flows: List[CashFlow], times: List[Decimal], y: Decimal, f: int) -> Decimal:
    base = ONE + y / f
    if base <= 0:
        raise PricingError(f"yield {y} implies non-positive discount base")
    return sum((cf.amount * d for cf, d in zip(flows, _discounts(base, times))), ZERO)


def _pv_and_derivative(flows, times, y: Decimal, f: int) -> Tuple[Decimal, Decimal]:
    base = ONE + y / f
    pv, weighted = ZERO, ZERO
    for cf, t, disc in zip(flows, times, _discounts(base, times)):
        v = cf.amount * disc
        pv += v
        weighted += t * v
    return pv, -weighted / (base * f)


def price(bond: Bond, settle: date, ytm: Decimal) -> PriceResult:
    dirty = dirty_price(bond, settle, ytm)
    ai = accrued_interest(bond, settle)
    return PriceResult(bond.bond_id, settle, ytm, dirty, ai, dirty - ai)


def yield_from_price(bond: Bond, settle: date, clean: Decimal, *, guess: Decimal = Decimal("0.05")) -> Decimal:
    """Solve for YTM given a clean price.

    Newton-Raphson with an always-maintained bisection bracket: Newton gives
    quadratic convergence, the bracket guarantees termination even for
    pathological inputs (deep discount, very short stubs, zero coupons).
    Price is strictly decreasing in yield for non-negative cash flows,
    so the root is unique.
    """
    if clean <= 0:
        raise PricingError(f"{bond.bond_id}: clean price must be positive, got {clean}")
    flows, times, _ = _flows_and_times(bond, settle)
    target = clean + accrued_interest(bond, settle)
    f = bond.frequency

    lo, hi = Decimal("-0.99") * f, Decimal("0.5")
    while _pv(flows, times, hi, f) > target:          # expand upper bracket
        hi *= 2
        if hi > 10_000:
            raise PricingError(f"{bond.bond_id}: price {clean} too low to bracket a yield")
    if _pv(flows, times, lo, f) < target:
        raise PricingError(f"{bond.bond_id}: price {clean} too high to bracket a yield")

    y = min(max(guess, lo), hi)
    for _ in range(MAX_ITER):
        pv, dpv = _pv_and_derivative(flows, times, y, f)
        err = pv - target
        if abs(err) <= PRICE_TOL:
            return y
        if err > 0:
            lo = y
        else:
            hi = y
        step_ok = dpv != 0
        if step_ok:
            y_new = y - err / dpv
            step_ok = lo < y_new < hi
        y = y_new if step_ok else (lo + hi) / 2
        if hi - lo < Decimal("1e-30"):
            return y
    raise PricingError(f"{bond.bond_id}: YTM solver did not converge")  # pragma: no cover


def quote(value: Decimal, places: int = 6) -> Decimal:
    """Round for display/reporting only (banker's rounding)."""
    return value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_EVEN)
