"""Day-count conventions.

Every function returns an exact ``Decimal`` year fraction so that downstream
pricing is deterministic (no binary floating-point drift).

Supported conventions
---------------------
ACT/360, ACT/365F, ACT/ACT ISDA, ACT/ACT ICMA, 30/360 (US Bond Basis), 30E/360.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, getcontext
from enum import Enum
from typing import Optional

getcontext().prec = 34  # IEEE 754 decimal128 precision


class DayCount(str, Enum):
    ACT_360 = "ACT/360"
    ACT_365F = "ACT/365F"
    ACT_ACT_ISDA = "ACT/ACT ISDA"
    ACT_ACT_ICMA = "ACT/ACT ICMA"
    THIRTY_360_US = "30/360"
    THIRTY_E_360 = "30E/360"

    @classmethod
    def parse(cls, text: str) -> "DayCount":
        key = text.strip().upper()
        for dc in cls:
            if dc.value == key:
                return dc
        raise ValueError(f"Unsupported day-count convention: {text!r}")


def _is_leap(year: int) -> bool:
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def _is_last_day_of_feb(d: date) -> bool:
    return d.month == 2 and d.day == (29 if _is_leap(d.year) else 28)


def _thirty_360_us(start: date, end: date) -> Decimal:
    d1, d2 = start.day, end.day
    if _is_last_day_of_feb(start):
        if _is_last_day_of_feb(end):
            d2 = 30
        d1 = 30
    if d2 == 31 and d1 >= 30:
        d2 = 30
    if d1 == 31:
        d1 = 30
    days = 360 * (end.year - start.year) + 30 * (end.month - start.month) + (d2 - d1)
    return Decimal(days) / Decimal(360)


def _thirty_e_360(start: date, end: date) -> Decimal:
    d1 = min(start.day, 30)
    d2 = min(end.day, 30)
    days = 360 * (end.year - start.year) + 30 * (end.month - start.month) + (d2 - d1)
    return Decimal(days) / Decimal(360)


def _act_act_isda(start: date, end: date) -> Decimal:
    if start.year == end.year:
        return Decimal((end - start).days) / Decimal(366 if _is_leap(start.year) else 365)
    first = Decimal((date(start.year + 1, 1, 1) - start).days) / Decimal(
        366 if _is_leap(start.year) else 365
    )
    middle = Decimal(end.year - start.year - 1)
    last = Decimal((end - date(end.year, 1, 1)).days) / Decimal(
        366 if _is_leap(end.year) else 365
    )
    return first + middle + last


def _act_act_icma(
    start: date,
    end: date,
    period_start: Optional[date],
    period_end: Optional[date],
    frequency: Optional[int],
) -> Decimal:
    if period_start is None or period_end is None or not frequency:
        raise ValueError("ACT/ACT ICMA needs period_start, period_end and frequency")
    period_days = (period_end - period_start).days
    if period_days <= 0:
        raise ValueError("Coupon period must have positive length")
    return Decimal((end - start).days) / (Decimal(frequency) * Decimal(period_days))


def year_fraction(
    start: date,
    end: date,
    convention: DayCount | str,
    *,
    period_start: Optional[date] = None,
    period_end: Optional[date] = None,
    frequency: Optional[int] = None,
) -> Decimal:
    """Year fraction between ``start`` and ``end`` under ``convention``.

    For ACT/ACT ICMA the surrounding regular coupon period and the coupon
    frequency are required (ICMA Rule 251).
    """
    if isinstance(convention, str):
        convention = DayCount.parse(convention)
    if end < start:
        return -year_fraction(
            end, start, convention,
            period_start=period_start, period_end=period_end, frequency=frequency,
        )
    if end == start:
        return Decimal(0)

    if convention is DayCount.ACT_360:
        return Decimal((end - start).days) / Decimal(360)
    if convention is DayCount.ACT_365F:
        return Decimal((end - start).days) / Decimal(365)
    if convention is DayCount.ACT_ACT_ISDA:
        return _act_act_isda(start, end)
    if convention is DayCount.ACT_ACT_ICMA:
        return _act_act_icma(start, end, period_start, period_end, frequency)
    if convention is DayCount.THIRTY_360_US:
        return _thirty_360_us(start, end)
    if convention is DayCount.THIRTY_E_360:
        return _thirty_e_360(start, end)
    raise ValueError(f"Unhandled convention {convention}")  # pragma: no cover
