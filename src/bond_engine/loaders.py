"""CSV input parsing with strict, row-level validation.

A malformed row never aborts the batch: it is reported in ``errors`` with its
row number and reason, and the remaining rows are still priced.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .calendar import BusinessDayConvention, Calendar
from .curve import ZeroCurve
from .daycount import DayCount
from .schedule import Bond

BOND_COLUMNS = ["bond_id", "issue_date", "maturity_date", "coupon_rate", "frequency",
                "face_value", "day_count", "business_day_convention", "end_of_month",
                "first_coupon_date"]
QUOTE_COLUMNS = ["bond_id", "settlement_date", "quote_type", "quote_value"]
QUOTE_TYPES = {"YIELD", "CLEAN_PRICE"}


@dataclass(frozen=True)
class Quote:
    row: int
    bond_id: str
    settlement: date
    quote_type: str
    value: Decimal


@dataclass(frozen=True)
class InputError:
    source: str
    row: int
    bond_id: str
    reason: str


def _read(path: Path, required: List[str]) -> List[Dict[str, str]]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in required if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"{path.name}: missing columns {missing}")
        return [{k: (v or "").strip() for k, v in r.items() if k} for r in reader]


def _dec(text: str, name: str) -> Decimal:
    try:
        v = Decimal(text)
    except InvalidOperation:
        raise ValueError(f"{name} is not a number: {text!r}") from None
    if not v.is_finite():
        raise ValueError(f"{name} must be finite")
    return v


def _date(text: str, name: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"{name} must be YYYY-MM-DD, got {text!r}") from None


def _bool(text: str) -> bool:
    return text.strip().lower() in {"1", "true", "yes", "y"}


def load_calendar(path: Optional[Path]) -> Calendar:
    if path is None or not path.exists():
        return Calendar()
    rows = _read(path, ["date"])
    return Calendar.from_dates(path.stem.upper(), [_date(r["date"], "holiday") for r in rows])


def load_bonds(path: Path, calendar: Calendar) -> Tuple[Dict[str, Bond], List[InputError]]:
    bonds: Dict[str, Bond] = {}
    errors: List[InputError] = []
    for i, r in enumerate(_read(path, BOND_COLUMNS), start=2):
        bid = r.get("bond_id", "")
        try:
            if not bid:
                raise ValueError("bond_id is empty")
            if bid in bonds:
                raise ValueError("duplicate bond_id")
            bonds[bid] = Bond(
                bond_id=bid,
                issue_date=_date(r["issue_date"], "issue_date"),
                maturity_date=_date(r["maturity_date"], "maturity_date"),
                coupon_rate=_dec(r["coupon_rate"], "coupon_rate"),
                frequency=int(r["frequency"]),
                face_value=_dec(r["face_value"] or "100", "face_value"),
                day_count=DayCount.parse(r["day_count"]),
                business_day_convention=BusinessDayConvention.parse(
                    r["business_day_convention"] or "FOLLOWING"),
                calendar=calendar,
                end_of_month=_bool(r["end_of_month"]),
                first_coupon_date=_date(r["first_coupon_date"], "first_coupon_date")
                if r["first_coupon_date"] else None,
            )
        except (ValueError, KeyError) as exc:
            errors.append(InputError("bonds", i, bid, str(exc)))
    return bonds, errors


def load_quotes(path: Path) -> Tuple[List[Quote], List[InputError]]:
    quotes: List[Quote] = []
    errors: List[InputError] = []
    for i, r in enumerate(_read(path, QUOTE_COLUMNS), start=2):
        try:
            qt = r["quote_type"].upper()
            if qt not in QUOTE_TYPES:
                raise ValueError(f"quote_type must be one of {sorted(QUOTE_TYPES)}")
            quotes.append(Quote(i, r["bond_id"], _date(r["settlement_date"], "settlement_date"),
                                qt, _dec(r["quote_value"], "quote_value")))
        except ValueError as exc:
            errors.append(InputError("quotes", i, r.get("bond_id", ""), str(exc)))
    return quotes, errors


def load_curve(path: Path) -> ZeroCurve:
    rows = _read(path, ["curve_date", "tenor_years", "zero_rate"])
    if not rows:
        raise ValueError("curve file is empty")
    dates = {r["curve_date"] for r in rows}
    if len(dates) != 1:
        raise ValueError("curve file must contain exactly one curve_date")
    return ZeroCurve.build(_date(dates.pop(), "curve_date"),
                           [(_dec(r["tenor_years"], "tenor_years"), _dec(r["zero_rate"], "zero_rate"))
                            for r in rows])


def load_bids(path: Optional[Path]) -> List[Tuple[float, float]]:
    if path is None or not path.exists():
        return []
    return [(float(r["price"]), float(r["quantity"])) for r in _read(path, ["price", "quantity"])]
