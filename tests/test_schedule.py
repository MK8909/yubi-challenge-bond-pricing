from datetime import date, timedelta
from decimal import Decimal
import random

import pytest

from bond_engine.calendar import BusinessDayConvention as BDC, Calendar
from bond_engine.daycount import DayCount
from bond_engine.schedule import Bond, build_schedule, generate_cashflows

D = Decimal


def make_bond(**kw):
    base = dict(bond_id="B1", issue_date=date(2024, 1, 15), maturity_date=date(2029, 1, 15),
                coupon_rate=D("0.075"), frequency=2)
    base.update(kw)
    return Bond(**base)


def test_regular_semiannual_bond():
    bond = make_bond()
    sched = build_schedule(bond)
    assert len(sched) == 10
    assert not any(p.is_stub for p in sched)
    flows = generate_cashflows(bond)
    assert all(cf.coupon == D("3.75") for cf in flows)       # 100 * 7.5% / 2
    assert flows[-1].principal == D(100)
    assert sum(cf.principal for cf in flows) == D(100)


def test_short_front_stub():
    bond = make_bond(issue_date=date(2024, 3, 1))           # first coupon 15-Jul-2024
    sched = build_schedule(bond)
    assert sched[0].is_stub and sched[0].accrual_end == date(2024, 7, 15)
    assert not any(p.is_stub for p in sched[1:])
    stub_coupon = generate_cashflows(bond)[0].coupon
    assert D(0) < stub_coupon < D("3.75")


def test_long_front_stub_icma():
    bond = make_bond(issue_date=date(2024, 1, 15), first_coupon_date=date(2025, 1, 15),
                     day_count=DayCount.ACT_ACT_ICMA)
    sched = build_schedule(bond)
    assert sched[0].is_stub
    # one year long stub = exactly two regular coupons under ICMA
    assert generate_cashflows(bond)[0].coupon == D("7.5")


def test_icma_regular_coupon_exact():
    bond = make_bond(day_count=DayCount.ACT_ACT_ICMA)
    assert all(cf.coupon == D("3.75") for cf in generate_cashflows(bond))


def test_end_of_month_rule():
    bond = make_bond(issue_date=date(2024, 2, 29), maturity_date=date(2026, 8, 31),
                     end_of_month=True)
    ends = [p.accrual_end for p in build_schedule(bond)]
    assert ends == [date(2024, 8, 31), date(2025, 2, 28), date(2025, 8, 31),
                    date(2026, 2, 28), date(2026, 8, 31)]


def test_payment_dates_adjusted_but_accrual_unadjusted():
    bond = make_bond(issue_date=date(2024, 2, 17), maturity_date=date(2025, 8, 17),
                     business_day_convention=BDC.FOLLOWING, calendar=Calendar())
    sched = build_schedule(bond)
    assert sched[0].accrual_end == date(2024, 8, 17)         # Saturday
    assert sched[0].payment_date == date(2024, 8, 19)        # Monday


def test_zero_coupon_bond():
    flows = generate_cashflows(make_bond(coupon_rate=D(0)))
    assert all(cf.coupon == 0 for cf in flows)
    assert flows[-1].amount == D(100)


@pytest.mark.parametrize("kw", [
    dict(maturity_date=date(2023, 1, 1)),
    dict(frequency=3),
    dict(coupon_rate=D("-0.01")),
    dict(face_value=D(0)),
    dict(first_coupon_date=date(2030, 1, 1)),
])
def test_invalid_bonds_rejected(kw):
    with pytest.raises(ValueError):
        make_bond(**kw)


# ---------- invariants on randomly generated bonds ----------
def _random_bond(rng, i):
    issue = date(2015, 1, 1) + timedelta(days=rng.randint(0, 3000))
    maturity = issue + timedelta(days=rng.randint(40, 30 * 365))
    return make_bond(
        bond_id=f"R{i}", issue_date=issue, maturity_date=maturity,
        coupon_rate=D(rng.randint(0, 1500)) / D(10000),
        frequency=rng.choice([1, 2, 4, 12]),
        day_count=rng.choice(list(DayCount)),
        business_day_convention=rng.choice(list(BDC)),
        end_of_month=rng.choice([True, False]),
    )


def test_invariants_random_bonds():
    rng = random.Random(2024)
    for i in range(1500):
        bond = _random_bond(rng, i)
        sched = build_schedule(bond)
        flows = generate_cashflows(bond)
        # periods are contiguous and cover [issue, maturity] exactly
        assert sched[0].accrual_start == bond.issue_date
        assert sched[-1].accrual_end == bond.maturity_date
        for a, b in zip(sched, sched[1:]):
            assert a.accrual_end == b.accrual_start
            assert a.accrual_start < a.accrual_end
        # only the first period may be a stub (backward generation)
        assert not any(p.is_stub for p in sched[1:])
        # principal repaid exactly once, at the end
        assert sum(cf.principal for cf in flows) == bond.face_value
        assert flows[-1].principal == bond.face_value
        # coupons are non-negative
        assert all(cf.coupon >= 0 for cf in flows)
        # adjusted payment dates are business days (unless UNADJUSTED)
        if bond.business_day_convention is not BDC.UNADJUSTED:
            assert all(bond.calendar.is_business_day(cf.payment_date) for cf in flows)
