from datetime import date

import pytest
from hypothesis import given, strategies as st

from bond_engine.bond.models import BusinessDayConvention
from bond_engine.calendar.business_day import BusinessDayCalendar


def test_weekday_with_no_holidays_is_business_day():
    cal = BusinessDayCalendar()
    assert cal.is_business_day(date(2024, 3, 4))  # Monday


def test_saturday_is_not_business_day():
    cal = BusinessDayCalendar()
    assert not cal.is_business_day(date(2024, 3, 2))  # Saturday


def test_sunday_is_not_business_day():
    cal = BusinessDayCalendar()
    assert not cal.is_business_day(date(2024, 3, 3))  # Sunday


def test_explicit_holiday_is_not_business_day():
    cal = BusinessDayCalendar(holidays=frozenset({date(2024, 3, 4)}))
    assert not cal.is_business_day(date(2024, 3, 4))  # Monday, but a holiday


def test_adjust_none_returns_unchanged():
    cal = BusinessDayCalendar()
    saturday = date(2024, 3, 2)
    assert cal.adjust(saturday, BusinessDayConvention.NONE) == saturday


def test_adjust_following_rolls_saturday_to_monday():
    cal = BusinessDayCalendar()
    saturday = date(2024, 3, 2)
    assert cal.adjust(saturday, BusinessDayConvention.FOLLOWING) == date(2024, 3, 4)


def test_adjust_preceding_rolls_saturday_to_friday():
    cal = BusinessDayCalendar()
    saturday = date(2024, 3, 2)
    assert cal.adjust(saturday, BusinessDayConvention.PRECEDING) == date(2024, 3, 1)


def test_adjust_following_skips_consecutive_holidays():
    cal = BusinessDayCalendar(holidays=frozenset({date(2024, 3, 4)}))  # Monday holiday
    saturday = date(2024, 3, 2)
    assert cal.adjust(saturday, BusinessDayConvention.FOLLOWING) == date(2024, 3, 5)


def test_modified_following_normal_case_matches_following():
    cal = BusinessDayCalendar()
    # Saturday Mar 9 2024 -> following Monday Mar 11, same month -> no override needed.
    saturday = date(2024, 3, 9)
    assert cal.adjust(saturday, BusinessDayConvention.MODIFIED_FOLLOWING) == date(2024, 3, 11)


def test_modified_following_crosses_month_boundary_rolls_back():
    cal = BusinessDayCalendar()
    # May 31 2025 is a Saturday; FOLLOWING would land on Jun 2 (different month),
    # so MODIFIED_FOLLOWING must instead roll back to Friday May 30.
    may_31 = date(2025, 5, 31)
    assert cal.adjust(may_31, BusinessDayConvention.FOLLOWING) == date(2025, 6, 2)
    assert cal.adjust(may_31, BusinessDayConvention.MODIFIED_FOLLOWING) == date(2025, 5, 30)


# --- Property-based invariants ---


@given(d=st.dates(min_value=date(2000, 1, 1), max_value=date(2100, 1, 1)))
def test_following_always_yields_a_business_day_on_or_after(d):
    cal = BusinessDayCalendar()
    adjusted = cal.adjust(d, BusinessDayConvention.FOLLOWING)
    assert cal.is_business_day(adjusted)
    assert adjusted >= d


@given(d=st.dates(min_value=date(2000, 1, 1), max_value=date(2100, 1, 1)))
def test_preceding_always_yields_a_business_day_on_or_before(d):
    cal = BusinessDayCalendar()
    adjusted = cal.adjust(d, BusinessDayConvention.PRECEDING)
    assert cal.is_business_day(adjusted)
    assert adjusted <= d


@given(d=st.dates(min_value=date(2000, 1, 1), max_value=date(2100, 1, 1)))
def test_modified_following_always_yields_a_business_day_in_same_month(d):
    cal = BusinessDayCalendar()
    adjusted = cal.adjust(d, BusinessDayConvention.MODIFIED_FOLLOWING)
    assert cal.is_business_day(adjusted)
    assert adjusted.month == d.month
    assert adjusted.year == d.year


@given(d=st.dates(min_value=date(2000, 1, 1), max_value=date(2100, 1, 1)))
def test_adjust_is_idempotent_on_business_days(d):
    cal = BusinessDayCalendar()
    if cal.is_business_day(d):
        for convention in (
            BusinessDayConvention.FOLLOWING,
            BusinessDayConvention.PRECEDING,
            BusinessDayConvention.MODIFIED_FOLLOWING,
        ):
            assert cal.adjust(d, convention) == d
