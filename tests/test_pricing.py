from datetime import date, timedelta
from decimal import Decimal
import random

import pytest

from bond_engine.calendar import BusinessDayConvention as BDC
from bond_engine.daycount import DayCount
from bond_engine.pricing import (PricingError, accrued_interest, dirty_price, price,
                                 quote, yield_from_price)
from bond_engine.schedule import Bond

D = Decimal


def bond(**kw):
    base = dict(bond_id="T", issue_date=date(2020, 1, 15), maturity_date=date(2030, 1, 15),
                coupon_rate=D("0.05"), frequency=2, day_count=DayCount.THIRTY_360_US,
                business_day_convention=BDC.UNADJUSTED)
    base.update(kw)
    return Bond(**base)


# ---------------------------------------------------------------- known values
def test_textbook_price_10y_5pct_at_6pct():
    # 20 semi-annual periods, coupon 2.5, y/2 = 3%  ->  92.561263...
    r = price(bond(), date(2020, 1, 15), D("0.06"))
    assert quote(r.clean_price, 4) == D("92.5613")
    assert r.accrued_interest == 0


def test_par_bond_prices_at_par_on_coupon_date():
    for settle in (date(2020, 1, 15), date(2024, 7, 15), date(2029, 7, 15)):
        r = price(bond(), settle, D("0.05"))
        assert abs(r.clean_price - D(100)) < D("1e-25")


def test_zero_coupon_closed_form():
    b = bond(coupon_rate=D(0))
    expected = D(100) / (D("1.03") ** 20)
    assert abs(dirty_price(b, date(2020, 1, 15), D("0.06")) - expected) < D("1e-25")


def test_accrued_interest_30_360():
    # 90 days (30/360) into a 5% semi-annual period: 100 * 0.05 * 90/360 = 1.25
    assert accrued_interest(bond(), date(2020, 4, 15)) == D("1.25")


def test_accrued_interest_icma():
    b = bond(day_count=DayCount.ACT_ACT_ICMA)
    # 15-Jan-2020 -> 15-Jul-2020 = 182 days; 31 days accrued
    expected = D(100) * D("0.05") * D(31) / (D(2) * D(182))
    assert accrued_interest(b, date(2020, 2, 15)) == expected


def test_dirty_equals_clean_plus_accrued():
    r = price(bond(), date(2023, 5, 3), D("0.071"))
    assert r.dirty_price == r.clean_price + r.accrued_interest


# ---------------------------------------------------------------- edge cases
def test_settlement_bounds():
    with pytest.raises(PricingError):
        price(bond(), date(2019, 12, 31), D("0.05"))
    with pytest.raises(PricingError):
        price(bond(), date(2030, 1, 15), D("0.05"))


def test_one_day_before_maturity():
    r = price(bond(), date(2030, 1, 14), D("0.05"))
    assert D(100) < r.dirty_price < D("102.5")


def test_negative_yield_supported():
    assert price(bond(), date(2021, 1, 15), D("-0.005")).clean_price > 100


def test_solver_rejects_bad_prices():
    with pytest.raises(PricingError):
        yield_from_price(bond(), date(2021, 1, 15), D(0))
    with pytest.raises(PricingError):
        yield_from_price(bond(), date(2021, 1, 15), D(-5))


def test_solver_deep_discount_and_premium():
    b = bond()
    for y in (D("-0.02"), D("0.0001"), D("0.25"), D("0.80")):
        p = price(b, date(2022, 3, 1), y).clean_price
        assert abs(yield_from_price(b, date(2022, 3, 1), p) - y) < D("1e-15")


# ---------------------------------------------------------------- invariants
def _random_case(rng, i):
    issue = date(2015, 1, 1) + timedelta(days=rng.randint(0, 3000))
    b = bond(bond_id=f"R{i}", issue_date=issue,
             maturity_date=issue + timedelta(days=rng.randint(60, 30 * 365)),
             coupon_rate=D(rng.randint(0, 1500)) / D(10000),
             frequency=rng.choice([1, 2, 4, 12]),
             day_count=rng.choice(list(DayCount)),
             end_of_month=rng.choice([True, False]))
    settle = issue + timedelta(days=rng.randint(0, (b.maturity_date - issue).days - 1))
    y = D(rng.randint(-100, 2500)) / D(10000)
    return b, settle, y


def test_invariant_price_yield_round_trip():
    rng = random.Random(99)
    for i in range(300):
        b, settle, y = _random_case(rng, i)
        clean = price(b, settle, y).clean_price
        assert abs(yield_from_price(b, settle, clean) - y) < D("1e-14"), (b, settle, y)


def test_invariant_price_strictly_decreasing_in_yield():
    rng = random.Random(5)
    for i in range(300):
        b, settle, y = _random_case(rng, i)
        p0 = dirty_price(b, settle, y)
        p1 = dirty_price(b, settle, y + D("0.0001"))
        assert p1 < p0


def test_invariant_accrued_bounded_by_period_coupon():
    rng = random.Random(11)
    for i in range(300):
        b, settle, _ = _random_case(rng, i)
        ai = accrued_interest(b, settle)
        assert ai >= 0
        # can never exceed one full (possibly long-stub) coupon: rate * face * 2/f
        assert ai <= b.face_value * b.coupon_rate * 2 / b.frequency + D("1e-20")


def test_invariant_determinism():
    b = bond(day_count=DayCount.ACT_ACT_ICMA)
    results = {price(b, date(2025, 2, 27), D("0.0733")) for _ in range(50)}
    assert len(results) == 1


def test_recursive_discounting_matches_direct_powers():
    """Optimised v**(w+j) by repeated multiplication must equal direct powers
    to ~1e-30 even for 50y monthly (600 periods) at extreme yields."""
    from bond_engine.pricing import _discounts
    for y in (D("-0.05"), D("0.0001"), D("0.07"), D("0.6")):
        base = 1 + y / 12
        times = [D("0.3141592653") + j for j in range(600)]
        for fast, t in zip(_discounts(base, times), times):
            assert abs(fast - base ** -t) <= D("1e-28") * (base ** -t)
