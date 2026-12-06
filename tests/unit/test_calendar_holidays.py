from datetime import date

import pytest
from hypothesis import given, settings, strategies as st

from bond_engine.calendar.business_day import BusinessDayCalendar
from bond_engine.calendar.holidays import holidays_for_market, us_federal_holidays


def test_fixed_holidays_present_in_a_year_with_no_weekend_shifts():
    # 2025: Jan 1 is a Wednesday, Jul 4 a Friday, Nov 11 a Tuesday, Dec 25 a
    # Thursday, Jun 19 a Thursday -- none need the Sat/Sun "observed" shift,
    # so the calendar date itself must be the holiday, verified independently
    # of the implementation via each date's own .weekday().
    holidays = us_federal_holidays(2025)
    for d in (date(2025, 1, 1), date(2025, 6, 19), date(2025, 7, 4), date(2025, 11, 11), date(2025, 12, 25)):
        assert d.weekday() not in (5, 6), f"{d} is a weekend in this fixture; pick another year"
        assert d in holidays


def test_no_us_federal_holiday_ever_falls_on_a_weekend():
    # The defining purpose of the "observed" shift and of using Monday-/
    # Thursday-based floating rules: every member of the generated set must
    # be a weekday, for any year.
    for year in range(2000, 2101):
        for d in us_federal_holidays(year):
            assert d.weekday() not in (5, 6), f"{d} ({year}) falls on a weekend"


@given(year=st.integers(min_value=1900, max_value=2200))
@settings(max_examples=200)
def test_no_us_federal_holiday_falls_on_a_weekend_property(year):
    for d in us_federal_holidays(year):
        assert d.weekday() not in (5, 6)


@given(year=st.integers(min_value=1900, max_value=2200))
@settings(max_examples=200)
def test_floating_holidays_fall_within_their_mathematically_guaranteed_day_range(year):
    # These day-of-month ranges are a general fact about "nth weekday of
    # month" / "last weekday of month" arithmetic, independent of this
    # implementation -- a useful external check that doesn't require
    # hardcoding a specific year's date.
    holidays = sorted(us_federal_holidays(year))
    by_month_day = {(d.month, d.day) for d in holidays}

    mlk_days = [d for (m, d) in by_month_day if m == 1 and 15 <= d <= 21]
    assert len(mlk_days) == 1  # 3rd Monday of January
    washington_days = [d for (m, d) in by_month_day if m == 2 and 15 <= d <= 21]
    assert len(washington_days) == 1  # 3rd Monday of February
    memorial_days = [d for (m, d) in by_month_day if m == 5 and 25 <= d <= 31]
    assert len(memorial_days) == 1  # last Monday of May
    labor_days = [d for (m, d) in by_month_day if m == 9 and 1 <= d <= 7]
    assert len(labor_days) == 1  # 1st Monday of September
    columbus_days = [d for (m, d) in by_month_day if m == 10 and 8 <= d <= 14]
    assert len(columbus_days) == 1  # 2nd Monday of October
    thanksgiving_days = [d for (m, d) in by_month_day if m == 11 and 22 <= d <= 28]
    assert len(thanksgiving_days) == 1  # 4th Thursday of November


def test_fixed_holiday_observed_shift_moves_by_at_most_one_day():
    for year in range(2000, 2101):
        for original_month_day, observed in (
            ((1, 1), None),
            ((6, 19), None),
            ((7, 4), None),
            ((11, 11), None),
            ((12, 25), None),
        ):
            month, day = original_month_day
            unshifted = date(year, month, day)
            observed_candidates = [d for d in us_federal_holidays(year) if abs((d - unshifted).days) <= 1]
            assert len(observed_candidates) == 1
            shifted = observed_candidates[0]
            assert shifted.weekday() not in (5, 6)
            if unshifted.weekday() not in (5, 6):
                assert shifted == unshifted


def test_holidays_for_market_rejects_unsupported_market():
    with pytest.raises(ValueError, match="Unsupported market"):
        holidays_for_market("UK", 2024, 2024)  # type: ignore[arg-type]


def test_holidays_for_market_rejects_inverted_year_range():
    with pytest.raises(ValueError, match="start_year"):
        holidays_for_market("US", 2026, 2024)


def test_holidays_for_market_spans_the_full_year_range():
    holidays = holidays_for_market("US", 2024, 2026)
    # Every requested year contributes at least its fixed New Year's Day (observed).
    for year in (2024, 2025, 2026):
        assert any(d.year == year for d in holidays)


def test_business_day_calendar_for_market_blocks_a_known_bundled_holiday():
    cal = BusinessDayCalendar.for_market("US", 2025, 2025)
    assert not cal.is_business_day(date(2025, 7, 4))  # Friday, Independence Day
    assert cal.is_business_day(date(2025, 7, 3))  # the preceding business day


def test_business_day_calendar_for_market_rejects_unsupported_market():
    with pytest.raises(ValueError, match="Unsupported market"):
        BusinessDayCalendar.for_market("EU", 2025, 2025)  # type: ignore[arg-type]
