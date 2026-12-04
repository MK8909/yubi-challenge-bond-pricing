from datetime import date, timedelta
import random

import pytest

from bond_engine.calendar import BusinessDayConvention as BDC, Calendar, add_months

CAL = Calendar.from_dates("TEST", [date(2024, 8, 15), date(2024, 10, 2), date(2024, 12, 25)])


def test_weekend_and_holiday():
    assert not CAL.is_business_day(date(2024, 8, 17))  # Saturday
    assert not CAL.is_business_day(date(2024, 8, 15))  # holiday
    assert CAL.is_business_day(date(2024, 8, 16))


@pytest.mark.parametrize("conv,d,expected", [
    (BDC.UNADJUSTED, date(2024, 8, 17), date(2024, 8, 17)),
    (BDC.FOLLOWING, date(2024, 8, 17), date(2024, 8, 19)),
    (BDC.PRECEDING, date(2024, 8, 17), date(2024, 8, 16)),
    # 31-Aug-2024 is Saturday: Following -> 2-Sep, Modified Following stays in August
    (BDC.FOLLOWING, date(2024, 8, 31), date(2024, 9, 2)),
    (BDC.MODIFIED_FOLLOWING, date(2024, 8, 31), date(2024, 8, 30)),
])
def test_adjust(conv, d, expected):
    assert CAL.adjust(d, conv) == expected


def test_add_business_days_skips_holidays():
    assert CAL.add_business_days(date(2024, 8, 14), 1) == date(2024, 8, 16)
    assert CAL.add_business_days(date(2024, 8, 16), -1) == date(2024, 8, 14)


@pytest.mark.parametrize("d,m,eom,expected", [
    (date(2024, 1, 31), 1, False, date(2024, 2, 29)),
    (date(2023, 1, 31), 1, False, date(2023, 2, 28)),
    (date(2024, 4, 30), 1, False, date(2024, 5, 30)),
    (date(2024, 4, 30), 1, True, date(2024, 5, 31)),
    (date(2024, 3, 15), -14, False, date(2023, 1, 15)),
])
def test_add_months(d, m, eom, expected):
    assert add_months(d, m, eom) == expected


def test_parse_convention():
    assert BDC.parse("modified following") is BDC.MODIFIED_FOLLOWING
    with pytest.raises(ValueError):
        BDC.parse("nearest")


def test_invariant_adjusted_dates_are_business_days():
    rng = random.Random(1)
    for _ in range(3000):
        d = date(2020, 1, 1) + timedelta(days=rng.randint(0, 2000))
        for conv in (BDC.FOLLOWING, BDC.PRECEDING, BDC.MODIFIED_FOLLOWING):
            adj = CAL.adjust(d, conv)
            assert CAL.is_business_day(adj)
            assert abs((adj - d).days) <= 7
        mf = CAL.adjust(d, BDC.MODIFIED_FOLLOWING)
        assert mf.month == d.month  # modified following never leaves the month
