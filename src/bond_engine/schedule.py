"""Coupon schedule and cash-flow generation for fixed-rate bullet bonds.

Schedules are generated *backwards* from maturity (market standard), so any
irregular period becomes a short front stub between issue and first coupon.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import List, Optional

from .calendar import BusinessDayConvention, Calendar, add_months
from .daycount import DayCount, year_fraction

VALID_FREQUENCIES = {1, 2, 4, 12}


@dataclass(frozen=True)
class Bond:
    bond_id: str
    issue_date: date
    maturity_date: date
    coupon_rate: Decimal                # annual, e.g. Decimal("0.0725") for 7.25 %
    frequency: int = 2                  # coupons per year
    face_value: Decimal = Decimal(100)
    day_count: DayCount = DayCount.THIRTY_360_US
    business_day_convention: BusinessDayConvention = BusinessDayConvention.FOLLOWING
    calendar: Calendar = field(default_factory=Calendar)
    end_of_month: bool = False
    first_coupon_date: Optional[date] = None   # forces a specific (long/short) front stub

    def __post_init__(self) -> None:
        if self.maturity_date <= self.issue_date:
            raise ValueError(f"{self.bond_id}: maturity must be after issue date")
        if self.frequency not in VALID_FREQUENCIES:
            raise ValueError(f"{self.bond_id}: frequency must be one of {sorted(VALID_FREQUENCIES)}")
        if self.coupon_rate < 0:
            raise ValueError(f"{self.bond_id}: coupon rate cannot be negative")
        if self.face_value <= 0:
            raise ValueError(f"{self.bond_id}: face value must be positive")
        if self.first_coupon_date is not None and not (
            self.issue_date < self.first_coupon_date <= self.maturity_date
        ):
            raise ValueError(f"{self.bond_id}: first coupon date must lie in (issue, maturity]")


@dataclass(frozen=True)
class CouponPeriod:
    accrual_start: date      # unadjusted
    accrual_end: date        # unadjusted
    payment_date: date       # business-day adjusted
    ref_start: date          # notional regular period (ACT/ACT ICMA)
    ref_end: date
    is_stub: bool

    def accrual_fraction(self, bond: Bond, upto: Optional[date] = None) -> Decimal:
        end = self.accrual_end if upto is None else upto
        if bond.day_count is DayCount.ACT_ACT_ICMA:
            return _icma_fraction(self.accrual_start, end, self, bond.frequency, bond.end_of_month)
        return year_fraction(self.accrual_start, end, bond.day_count)


@dataclass(frozen=True)
class CashFlow:
    payment_date: date
    coupon: Decimal
    principal: Decimal

    @property
    def amount(self) -> Decimal:
        return self.coupon + self.principal


def _icma_fraction(start: date, end: date, p: CouponPeriod, freq: int, eom: bool) -> Decimal:
    """ICMA Rule 251: a long stub is split into notional regular sub-periods."""
    months = 12 // freq
    total = Decimal(0)
    sub_end = p.ref_end
    sub_start = p.ref_start
    while sub_end > start:
        lo, hi = max(start, sub_start), min(end, sub_end)
        if hi > lo:
            total += year_fraction(lo, hi, DayCount.ACT_ACT_ICMA,
                                   period_start=sub_start, period_end=sub_end, frequency=freq)
        sub_end = sub_start
        sub_start = add_months(sub_start, -months, eom)
    return total


def build_schedule(bond: Bond) -> List[CouponPeriod]:
    months = 12 // bond.frequency
    eom = bond.end_of_month

    def regular(k: int) -> date:
        # Always derived from maturity (never chained) so month-end clamping
        # cannot drift, e.g. 31-Mar -> 30-Sep -> 31-Mar, not 30-Mar.
        return add_months(bond.maturity_date, -months * k, eom)

    # 1) unadjusted coupon dates rolled backwards from maturity, each with its
    #    notional reference-period start (needed for stubs and ACT/ACT ICMA)
    anchor_stop = bond.first_coupon_date or bond.issue_date
    ends = [(bond.maturity_date, regular(1))]
    k = 1
    while regular(k) > anchor_stop:
        ends.append((regular(k), regular(k + 1)))
        k += 1
    if bond.first_coupon_date and ends[-1][0] != bond.first_coupon_date:
        fc = bond.first_coupon_date
        ends.append((fc, add_months(fc, -months, eom)))
    ends.reverse()

    # 2) periods: a period is a stub when its start differs from its reference
    #    start (short stub: start later; long stub: start earlier)
    periods: List[CouponPeriod] = []
    start = bond.issue_date
    for end, ref_start in ends:
        periods.append(CouponPeriod(
            accrual_start=start,
            accrual_end=end,
            payment_date=bond.calendar.adjust(end, bond.business_day_convention),
            ref_start=ref_start,
            ref_end=end,
            is_stub=ref_start != start,
        ))
        start = end
    return periods


def coupon_amount(bond: Bond, period: CouponPeriod) -> Decimal:
    return bond.face_value * bond.coupon_rate * period.accrual_fraction(bond)


def generate_cashflows(bond: Bond) -> List[CashFlow]:
    schedule = build_schedule(bond)
    flows = []
    for i, p in enumerate(schedule):
        principal = bond.face_value if i == len(schedule) - 1 else Decimal(0)
        flows.append(CashFlow(p.payment_date, coupon_amount(bond, p), principal))
    return flows
