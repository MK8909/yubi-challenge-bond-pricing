from datetime import date, timedelta
from decimal import Decimal
import math
import random

import pytest

from bond_engine.calendar import BusinessDayConvention as BDC
from bond_engine.curve import ZeroCurve, key_rate_dv01, price_from_curve, z_spread
from bond_engine.daycount import DayCount
from bond_engine.demand import arc_elasticity, fit_demand
from bond_engine.pricing import PricingError, dirty_price
from bond_engine.risk import effective_duration, risk
from bond_engine.schedule import Bond

D = Decimal
SETTLE = date(2024, 1, 15)


def bond(**kw):
    base = dict(bond_id="T", issue_date=date(2024, 1, 15), maturity_date=date(2034, 1, 15),
                coupon_rate=D("0.07"), frequency=2, day_count=DayCount.THIRTY_360_US,
                business_day_convention=BDC.UNADJUSTED)
    base.update(kw)
    return Bond(**base)


def curve():
    return ZeroCurve.build(SETTLE, [(D("0.5"), D("0.065")), (D(1), D("0.066")),
                                    (D(2), D("0.068")), (D(5), D("0.070")),
                                    (D(10), D("0.072")), (D(30), D("0.073"))])


# ================================================================ risk
def test_zero_coupon_macaulay_equals_maturity():
    r = risk(bond(coupon_rate=D(0)), SETTLE, D("0.07"))
    assert abs(r.macaulay_duration - D(10)) < D("1e-25")


def test_textbook_modified_duration():
    # Par bond closed form: ModDur = (1 - (1 + y/2)^-2n) / y  = 7.10620... for 10y 7%
    r = risk(bond(), SETTLE, D("0.07"))
    closed_form = (1 - D("1.035") ** -20) / D("0.07")
    assert abs(r.modified_duration - closed_form) < D("1e-25")
    assert abs(r.dv01 - r.modified_duration * D(100) * D("0.0001")) < D("1e-28")


def test_yield_elasticity_definition():
    r = risk(bond(), SETTLE, D("0.07"))
    assert r.yield_elasticity == -r.modified_duration * D("0.07")


def _random_case(rng, i):
    issue = date(2015, 1, 1) + timedelta(days=rng.randint(0, 3000))
    b = bond(bond_id=f"R{i}", issue_date=issue,
             maturity_date=issue + timedelta(days=rng.randint(90, 30 * 365)),
             coupon_rate=D(rng.randint(0, 1500)) / D(10000),
             frequency=rng.choice([1, 2, 4, 12]), day_count=rng.choice(list(DayCount)))
    settle = issue + timedelta(days=rng.randint(0, (b.maturity_date - issue).days - 1))
    return b, settle, D(rng.randint(1, 2000)) / D(10000)


def test_invariants_risk_random_bonds():
    rng = random.Random(3)
    for i in range(200):
        b, settle, y = _random_case(rng, i)
        r = risk(b, settle, y)
        years_left = D((b.maturity_date - settle).days) / D(365)
        assert D(0) < r.modified_duration <= r.macaulay_duration
        assert r.macaulay_duration <= years_left + D("0.02")    # duration <= maturity
        assert r.convexity > 0
        # analytic duration agrees with bump-and-reprice (central difference
        # error is O(bump^2), so a tiny bump makes the check tight)
        eff = effective_duration(b, settle, y, bump=D("1e-8"))
        assert abs(eff - r.modified_duration) < D("1e-10")


def test_invariant_taylor_expansion():
    """P(y+dy) ~ P(1 - D dy + 0.5 C dy^2); the error must be third order."""
    b, y = bond(), D("0.07")
    p0, r = dirty_price(b, SETTLE, y), risk(b, SETTLE, y)
    for dy in (D("0.0001"), D("0.001"), D("0.01")):
        approx = p0 * (1 - r.modified_duration * dy + r.convexity * dy * dy / 2)
        assert abs(dirty_price(b, SETTLE, y + dy) - approx) / p0 < 2 * dy ** 3 * 100


# ================================================================ curve
def test_curve_interpolation_and_extrapolation():
    c = curve()
    assert c.zero_rate(D(1)) == D("0.066")                 # node hit exactly
    assert c.zero_rate(D("1.5")) == D("0.067")             # linear midpoint
    assert c.zero_rate(D("0.1")) == D("0.065")             # flat left
    assert c.zero_rate(D(50)) == D("0.073")                # flat right


def test_curve_validation():
    with pytest.raises(ValueError):
        ZeroCurve(SETTLE, (D(1), D(1)), (D("0.05"), D("0.06")))
    with pytest.raises(ValueError):
        ZeroCurve(SETTLE, (D(0), D(1)), (D("0.05"), D("0.06")))
    with pytest.raises(ValueError):
        ZeroCurve(SETTLE, (), ())


def test_zero_rate_curve_price_is_undiscounted_sum():
    flat0 = ZeroCurve.build(SETTLE, [(D(1), D(0)), (D(10), D(0))])
    assert price_from_curve(bond(), SETTLE, flat0) == D(100) + D(20) * D("3.5")


def test_discount_factors_monotone_for_positive_rates():
    c = curve()
    dfs = [c.discount_factor(D(t) / 4) for t in range(1, 160)]
    assert all(b < a for a, b in zip(dfs, dfs[1:]))
    assert all(D(0) < df < D(1) for df in dfs)


def test_z_spread_round_trip():
    b, c = bond(), curve()
    for s in (D("-0.01"), D(0), D("0.0125"), D("0.05")):
        p = price_from_curve(b, date(2025, 3, 3), c, s)
        assert abs(z_spread(b, date(2025, 3, 3), c, p) - s) < D("1e-15")


def test_z_spread_rejects_impossible_price():
    with pytest.raises(PricingError):
        z_spread(bond(), SETTLE, curve(), D("100000"))


def test_key_rate_dv01_sums_to_parallel_dv01():
    b, c = bond(), curve()
    krd = key_rate_dv01(b, SETTLE, c)
    parallel = price_from_curve(b, SETTLE, c) - price_from_curve(b, SETTLE, c.shifted(D("0.0001")))
    assert all(v >= 0 for v in krd.values())
    assert abs(sum(krd.values()) - parallel) / parallel < D("0.001")


# ================================================================ demand
def test_fit_recovers_exact_elasticity():
    pts = [(p, 5000 * p ** -2.5) for p in (95, 97, 99, 100, 101, 103)]
    fit = fit_demand(pts)
    assert math.isclose(fit.elasticity, -2.5, rel_tol=1e-12)
    assert math.isclose(fit.r_squared, 1.0, rel_tol=1e-12)
    assert fit.is_elastic


def test_fit_with_noise_out_of_sample():
    rng = random.Random(8)
    for true_e in (-0.4, -1.0, -3.0):
        pts = []
        for _ in range(400):
            p = rng.uniform(90, 110)
            pts.append((p, 1e6 * p ** true_e * math.exp(rng.gauss(0, 0.05))))
        fit = fit_demand(pts)
        assert abs(fit.elasticity - true_e) < 0.15
        # clearing price inverts demand
        q = fit.quantity_at(100.0)
        assert math.isclose(fit.price_for_quantity(q), 100.0, rel_tol=1e-9)


def test_demand_edge_cases():
    with pytest.raises(ValueError):
        fit_demand([(100, 10), (101, 9)])                  # too few points
    with pytest.raises(ValueError):
        fit_demand([(100, 10), (100, 9), (100, 8)])        # no price variation
    assert fit_demand([(100, 10), (101, 9), (0, 5), (-1, 3), (102, 8)]).n == 3  # bad rows dropped
    assert arc_elasticity(100, 10, 110, 8) < 0
