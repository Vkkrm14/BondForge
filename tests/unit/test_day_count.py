from datetime import date, timedelta
from decimal import Decimal

import pytest
from hypothesis import given, strategies as st

from bond_engine.conventions.day_count import (
    Act360,
    Act365Fixed,
    ActActIcma,
    Thirty360Bond,
    ThirtyE360,
)

ACT_CONVENTIONS = [Act360(), Act365Fixed()]
THIRTY_CONVENTIONS = [Thirty360Bond(), ThirtyE360()]
ALL_SIMPLE_CONVENTIONS = ACT_CONVENTIONS + THIRTY_CONVENTIONS


# --- Reference-value validation (hand-computed, per ISDA 2006 Definitions Section 4.16) ---


def test_thirty_360_bond_basic_semiannual_period():
    """Jan 1 -> Jul 1, no month-end adjustment: 6 full 30-day months == 0.5y."""
    yf = Thirty360Bond().year_fraction(date(2024, 1, 1), date(2024, 7, 1))
    assert yf == Decimal("0.5")


def test_thirty_360_bond_month_end_adjustment():
    """Jan 31 -> Feb 29 (leap): D1 31->30, D2 stays 29 (not 31) -> 29/360."""
    yf = Thirty360Bond().year_fraction(date(2024, 1, 31), date(2024, 2, 29))
    assert yf == Decimal(29) / Decimal(360)


def test_thirty_e_360_unconditional_cap():
    """Jan 31 -> Mar 31: both D1 and D2 capped at 30 unconditionally -> exactly 2 months."""
    yf = ThirtyE360().year_fraction(date(2024, 1, 31), date(2024, 3, 31))
    assert yf == Decimal(60) / Decimal(360)


def test_act_360_known_actual_days():
    """Jan 1 -> Apr 1 2024 (leap year, Feb has 29 days): 31+29+31 = 91 actual days."""
    yf = Act360().year_fraction(date(2024, 1, 1), date(2024, 4, 1))
    assert yf == Decimal(91) / Decimal(360)


def test_act_365_fixed_known_actual_days():
    yf = Act365Fixed().year_fraction(date(2024, 1, 1), date(2024, 4, 1))
    assert yf == Decimal(91) / Decimal(365)


def test_act_act_icma_quarter_of_semiannual_period():
    """Semiannual period Jan1-Jul1 2024 (182 days), accrual Jan1-Apr1 (91 days):
    91 / (182 * 2) == 0.25 exactly."""
    yf = ActActIcma().year_fraction(
        date(2024, 1, 1),
        date(2024, 4, 1),
        period_start=date(2024, 1, 1),
        period_end=date(2024, 7, 1),
        frequency=2,
    )
    assert yf == Decimal("0.25")


def test_act_act_icma_requires_period_context():
    with pytest.raises(ValueError, match="period_start"):
        ActActIcma().year_fraction(date(2024, 1, 1), date(2024, 4, 1))


def test_act_act_icma_rejects_non_positive_frequency():
    with pytest.raises(ValueError, match="frequency"):
        ActActIcma().year_fraction(
            date(2024, 1, 1),
            date(2024, 4, 1),
            period_start=date(2024, 1, 1),
            period_end=date(2024, 7, 1),
            frequency=0,
        )


def test_act_act_icma_rejects_inverted_period():
    with pytest.raises(ValueError, match="period_end"):
        ActActIcma().year_fraction(
            date(2024, 1, 1),
            date(2024, 4, 1),
            period_start=date(2024, 7, 1),
            period_end=date(2024, 1, 1),
            frequency=2,
        )


# --- Property-based invariants (Hypothesis) — the anti-overfitting generalization evidence ---


@pytest.mark.parametrize("convention", ALL_SIMPLE_CONVENTIONS, ids=lambda c: type(c).__name__)
@given(d=st.dates(min_value=date(2000, 1, 1), max_value=date(2100, 1, 1)))
def test_same_date_yields_zero_year_fraction(convention, d):
    assert convention.year_fraction(d, d) == Decimal(0)


@pytest.mark.parametrize("convention", ACT_CONVENTIONS, ids=lambda c: type(c).__name__)
@given(
    start=st.dates(min_value=date(2000, 1, 1), max_value=date(2090, 1, 1)),
    gap1=st.integers(min_value=0, max_value=3650),
    gap2=st.integers(min_value=0, max_value=3650),
)
def test_act_convention_additivity(convention, start, gap1, gap2):
    """yf(a,b) + yf(b,c) == yf(a,c) for actual/X conventions, up to the Decimal
    context's rounding floor. 1/360 and 1/365 are non-terminating in base 10, so a
    sum of two independently-rounded divisions can't be bit-exact to a single
    division at any finite precision — only additive within that precision's floor."""
    mid = start + timedelta(days=gap1)
    end = mid + timedelta(days=gap2)
    left = convention.year_fraction(start, mid) + convention.year_fraction(mid, end)
    whole = convention.year_fraction(start, end)
    assert abs(left - whole) < Decimal("1e-40")


@pytest.mark.parametrize("convention", ACT_CONVENTIONS, ids=lambda c: type(c).__name__)
@given(
    start=st.dates(min_value=date(2000, 1, 1), max_value=date(2090, 1, 1)),
    gap=st.integers(min_value=0, max_value=3650),
    extra=st.integers(min_value=0, max_value=3650),
)
def test_act_convention_monotonic_in_end_date(convention, start, gap, extra):
    earlier_end = start + timedelta(days=gap)
    later_end = earlier_end + timedelta(days=extra)
    assert convention.year_fraction(start, earlier_end) <= convention.year_fraction(
        start, later_end
    )
