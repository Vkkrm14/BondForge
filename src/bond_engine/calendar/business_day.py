from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from bond_engine.bond.models import BusinessDayConvention
from bond_engine.calendar.holidays import Market, holidays_for_market

_WEEKEND = (5, 6)  # Saturday, Sunday


@dataclass(frozen=True)
class BusinessDayCalendar:
    holidays: frozenset[date] = field(default_factory=frozenset)

    @classmethod
    def for_market(cls, market: Market, start_year: int, end_year: int) -> "BusinessDayCalendar":
        """A calendar pre-populated with a bundled, rule-based holiday set for
        `market` covering [start_year, end_year] -- still fully deterministic
        (no network lookup), just generated instead of hand-typed. Explicit
        holiday sets passed to the constructor directly remain supported for
        markets without a bundled calendar."""
        return cls(holidays=holidays_for_market(market, start_year, end_year))

    def is_business_day(self, d: date) -> bool:
        return d.weekday() not in _WEEKEND and d not in self.holidays

    def adjust(self, d: date, convention: BusinessDayConvention) -> date:
        if convention == BusinessDayConvention.NONE:
            return d
        if convention == BusinessDayConvention.FOLLOWING:
            return self._roll(d, +1)
        if convention == BusinessDayConvention.PRECEDING:
            return self._roll(d, -1)
        if convention == BusinessDayConvention.MODIFIED_FOLLOWING:
            following = self._roll(d, +1)
            if following.month != d.month:
                return self._roll(d, -1)
            return following
        raise ValueError(f"Unsupported business-day convention: {convention}")

    def _roll(self, d: date, step: int) -> date:
        current = d
        while not self.is_business_day(current):
            current = current + timedelta(days=step)
        return current
