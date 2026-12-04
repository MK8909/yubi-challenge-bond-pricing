"""Business-day calendars, date rolling and month arithmetic."""
from __future__ import annotations

import calendar as _cal
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum
from typing import FrozenSet, Iterable


class BusinessDayConvention(str, Enum):
    UNADJUSTED = "UNADJUSTED"
    FOLLOWING = "FOLLOWING"
    MODIFIED_FOLLOWING = "MODIFIED_FOLLOWING"
    PRECEDING = "PRECEDING"

    @classmethod
    def parse(cls, text: str) -> "BusinessDayConvention":
        key = text.strip().upper().replace(" ", "_")
        try:
            return cls(key)
        except ValueError:
            raise ValueError(f"Unsupported business-day convention: {text!r}") from None


@dataclass(frozen=True)
class Calendar:
    """Weekend + explicit holiday list. Immutable so it is safe to share across threads."""

    name: str = "WEEKENDS_ONLY"
    holidays: FrozenSet[date] = field(default_factory=frozenset)
    weekend: FrozenSet[int] = frozenset({5, 6})  # Saturday, Sunday

    @classmethod
    def from_dates(cls, name: str, dates: Iterable[date]) -> "Calendar":
        return cls(name=name, holidays=frozenset(dates))

    def is_business_day(self, d: date) -> bool:
        return d.weekday() not in self.weekend and d not in self.holidays

    def _roll(self, d: date, step: int) -> date:
        # A run of non-business days is bounded (weekend + holidays); cap to stay safe.
        for _ in range(366):
            if self.is_business_day(d):
                return d
            d += timedelta(days=step)
        raise ValueError(f"No business day found near {d} in calendar {self.name}")

    def adjust(self, d: date, convention: BusinessDayConvention) -> date:
        if convention is BusinessDayConvention.UNADJUSTED:
            return d
        if convention is BusinessDayConvention.FOLLOWING:
            return self._roll(d, +1)
        if convention is BusinessDayConvention.PRECEDING:
            return self._roll(d, -1)
        if convention is BusinessDayConvention.MODIFIED_FOLLOWING:
            rolled = self._roll(d, +1)
            return rolled if rolled.month == d.month else self._roll(d, -1)
        raise ValueError(f"Unhandled convention {convention}")  # pragma: no cover

    def add_business_days(self, d: date, n: int) -> date:
        step = 1 if n >= 0 else -1
        remaining = abs(n)
        while remaining:
            d += timedelta(days=step)
            if self.is_business_day(d):
                remaining -= 1
        return d


def is_end_of_month(d: date) -> bool:
    return d.day == _cal.monthrange(d.year, d.month)[1]


def add_months(d: date, months: int, end_of_month: bool = False) -> date:
    """Shift by whole months, clamping to the month length.

    With ``end_of_month=True`` a month-end input always maps to a month-end output
    (e.g. 30-Apr + 1M -> 31-May), which is the ISMA end-of-month rule.
    """
    total = d.year * 12 + (d.month - 1) + months
    year, month = divmod(total, 12)
    month += 1
    last = _cal.monthrange(year, month)[1]
    if end_of_month and is_end_of_month(d):
        return date(year, month, last)
    return date(year, month, min(d.day, last))
