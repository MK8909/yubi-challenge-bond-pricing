from datetime import date, timedelta
from decimal import Decimal
import random

import pytest

from bond_engine.daycount import DayCount, year_fraction

D = Decimal


# ---------- known textbook / ISDA values ----------
@pytest.mark.parametrize(
    "conv,start,end,expected",
    [
        (DayCount.ACT_360, date(2024, 1, 1), date(2024, 7, 1), D(182) / D(360)),
        (DayCount.ACT_365F, date(2024, 1, 1), date(2025, 1, 1), D(366) / D(365)),
        (DayCount.THIRTY_360_US, date(2024, 1, 31), date(2024, 3, 31), D(60) / D(360)),
        (DayCount.THIRTY_360_US, date(2023, 2, 28), date(2023, 8, 31), D(180) / D(360)),
        (DayCount.THIRTY_E_360, date(2024, 1, 31), date(2024, 2, 29), D(29) / D(360)),
        (DayCount.ACT_ACT_ISDA, date(2023, 1, 1), date(2024, 1, 1), D(1)),
        # ISDA 2006 example: 2003-11-01 -> 2004-05-01
        (DayCount.ACT_ACT_ISDA, date(2003, 11, 1), date(2004, 5, 1),
         D(61) / D(365) + D(121) / D(366)),
    ],
)
def test_known_values(conv, start, end, expected):
    assert year_fraction(start, end, conv) == expected


def test_icma_full_period_is_one_over_frequency():
    yf = year_fraction(date(2024, 1, 15), date(2024, 7, 15), DayCount.ACT_ACT_ICMA,
                       period_start=date(2024, 1, 15), period_end=date(2024, 7, 15),
                       frequency=2)
    assert yf == D("0.5")


def test_icma_requires_period():
    with pytest.raises(ValueError):
        year_fraction(date(2024, 1, 1), date(2024, 3, 1), DayCount.ACT_ACT_ICMA)


def test_parse_and_unknown():
    assert DayCount.parse(" act/360 ") is DayCount.ACT_360
    with pytest.raises(ValueError):
        DayCount.parse("BUS/252")


# ---------- invariants on random dates ----------
SIMPLE = [DayCount.ACT_360, DayCount.ACT_365F, DayCount.ACT_ACT_ISDA,
          DayCount.THIRTY_360_US, DayCount.THIRTY_E_360]


def _rand_date(rng):
    return date(1990, 1, 1) + timedelta(days=rng.randint(0, 20000))


@pytest.mark.parametrize("conv", SIMPLE)
def test_invariant_zero_antisymmetry_and_sign(conv):
    rng = random.Random(42)
    for _ in range(2000):
        a, b = _rand_date(rng), _rand_date(rng)
        assert year_fraction(a, a, conv) == 0
        assert year_fraction(a, b, conv) == -year_fraction(b, a, conv)
        if b > a:
            assert year_fraction(a, b, conv) >= 0


@pytest.mark.parametrize("conv", [DayCount.ACT_360, DayCount.ACT_365F, DayCount.ACT_ACT_ISDA])
def test_invariant_additivity_actual_conventions(conv):
    """Actual-day conventions are additive: yf(a,c) = yf(a,b) + yf(b,c).

    Decimal division rounds at the 34th significant digit, so equality is
    checked to 1e-30 (far below one paisa on any realistic notional).
    """
    rng = random.Random(7)
    tol = D("1e-30")
    for _ in range(2000):
        a, b, c = sorted(_rand_date(rng) for _ in range(3))
        lhs = year_fraction(a, c, conv)
        rhs = year_fraction(a, b, conv) + year_fraction(b, c, conv)
        assert abs(lhs - rhs) < tol


def test_invariant_determinism():
    args = (date(2021, 3, 17), date(2031, 9, 30), "30/360")
    assert len({year_fraction(*args) for _ in range(100)}) == 1
