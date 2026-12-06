from __future__ import annotations

import calendar as stdlib_calendar
from datetime import date, timedelta
from typing import Literal

Market = Literal["US"]

_SATURDAY = 5
_SUNDAY = 6
_MONDAY = 0
_THURSDAY = 3


def _observed(d: date) -> date:
    """US federal 'in lieu of' rule: a holiday that falls on Saturday is
    observed the preceding Friday; one that falls on Sunday is observed the
    following Monday. Deterministic date arithmetic -- no lookup table."""
    if d.weekday() == _SATURDAY:
        return d - timedelta(days=1)
    if d.weekday() == _SUNDAY:
        return d + timedelta(days=1)
    return d


def _nth_weekday_of_month(year: int, month: int, weekday: int, n: int) -> date:
    first_of_month = date(year, month, 1)
    offset = (weekday - first_of_month.weekday()) % 7
    return first_of_month + timedelta(days=offset + 7 * (n - 1))


def _last_weekday_of_month(year: int, month: int, weekday: int) -> date:
    last_day = stdlib_calendar.monthrange(year, month)[1]
    last_of_month = date(year, month, last_day)
    offset = (last_of_month.weekday() - weekday) % 7
    return last_of_month - timedelta(days=offset)


def us_federal_holidays(year: int) -> frozenset[date]:
    """US federal holidays observed in `year`, per the rules published by the
    Office of Personnel Management: fixed-date holidays shift under the
    standard Saturday->Friday / Sunday->Monday 'in lieu of' rule; the rest are
    defined directly as the nth weekday of a month. Rule-based and
    deterministic for any year -- not a hardcoded per-year table, and not a
    network lookup, so it preserves the same determinism guarantee as an
    explicit holiday set."""
    fixed = [
        date(year, 1, 1),  # New Year's Day
        date(year, 6, 19),  # Juneteenth National Independence Day
        date(year, 7, 4),  # Independence Day
        date(year, 11, 11),  # Veterans Day
        date(year, 12, 25),  # Christmas Day
    ]
    floating = [
        _nth_weekday_of_month(year, 1, _MONDAY, 3),  # MLK Day
        _nth_weekday_of_month(year, 2, _MONDAY, 3),  # Washington's Birthday
        _last_weekday_of_month(year, 5, _MONDAY),  # Memorial Day
        _nth_weekday_of_month(year, 9, _MONDAY, 1),  # Labor Day
        _nth_weekday_of_month(year, 10, _MONDAY, 2),  # Columbus Day
        _nth_weekday_of_month(year, 11, _THURSDAY, 4),  # Thanksgiving
    ]
    return frozenset([_observed(d) for d in fixed] + floating)


def holidays_for_market(market: Market, start_year: int, end_year: int) -> frozenset[date]:
    if market != "US":
        raise ValueError(f"Unsupported market for a bundled holiday calendar: {market!r}")
    if start_year > end_year:
        raise ValueError(f"start_year ({start_year}) must be <= end_year ({end_year})")
    days: set[date] = set()
    for year in range(start_year, end_year + 1):
        days |= us_federal_holidays(year)
    return frozenset(days)
