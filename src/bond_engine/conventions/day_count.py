from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import date
from decimal import Decimal

from bond_engine.bond.models import DayCountConvention


class DayCountCalculator(ABC):
    @abstractmethod
    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        period_start: date | None = None,
        period_end: date | None = None,
        frequency: int | None = None,
    ) -> Decimal:
        raise NotImplementedError


class Act360(DayCountCalculator):
    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        period_start: date | None = None,
        period_end: date | None = None,
        frequency: int | None = None,
    ) -> Decimal:
        return Decimal((end - start).days) / Decimal(360)


class Act365Fixed(DayCountCalculator):
    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        period_start: date | None = None,
        period_end: date | None = None,
        frequency: int | None = None,
    ) -> Decimal:
        return Decimal((end - start).days) / Decimal(365)


class Thirty360Bond(DayCountCalculator):
    """30/360 Bond Basis (US / NASD / ISDA 30/360)."""

    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        period_start: date | None = None,
        period_end: date | None = None,
        frequency: int | None = None,
    ) -> Decimal:
        y1, m1, d1 = start.year, start.month, start.day
        y2, m2, d2 = end.year, end.month, end.day
        if d1 == 31:
            d1 = 30
        if d2 == 31 and d1 >= 30:
            d2 = 30
        days = 360 * (y2 - y1) + 30 * (m2 - m1) + (d2 - d1)
        return Decimal(days) / Decimal(360)


class ThirtyE360(DayCountCalculator):
    """30E/360 (Eurobond Basis) — D1 and D2 each unconditionally capped at 30."""

    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        period_start: date | None = None,
        period_end: date | None = None,
        frequency: int | None = None,
    ) -> Decimal:
        y1, m1, d1 = start.year, start.month, start.day
        y2, m2, d2 = end.year, end.month, end.day
        d1 = min(d1, 30)
        d2 = min(d2, 30)
        days = 360 * (y2 - y1) + 30 * (m2 - m1) + (d2 - d1)
        return Decimal(days) / Decimal(360)


class ActActIcma(DayCountCalculator):
    """ACT/ACT ICMA — requires the containing coupon reference period and frequency."""

    def year_fraction(
        self,
        start: date,
        end: date,
        *,
        period_start: date | None = None,
        period_end: date | None = None,
        frequency: int | None = None,
    ) -> Decimal:
        if period_start is None or period_end is None or frequency is None:
            raise ValueError(
                "ActActIcma.year_fraction requires period_start, period_end, "
                "and frequency to identify the containing coupon reference period"
            )
        if frequency <= 0:
            raise ValueError(f"frequency must be positive, got {frequency}")
        period_days = (period_end - period_start).days
        if period_days <= 0:
            raise ValueError(
                f"period_end ({period_end}) must be after period_start ({period_start})"
            )
        accrual_days = (end - start).days
        return Decimal(accrual_days) / (Decimal(period_days) * Decimal(frequency))


_CALCULATORS: dict[DayCountConvention, DayCountCalculator] = {
    DayCountConvention.ACT_360: Act360(),
    DayCountConvention.ACT_365F: Act365Fixed(),
    DayCountConvention.THIRTY_360_BOND: Thirty360Bond(),
    DayCountConvention.THIRTY_E_360: ThirtyE360(),
    DayCountConvention.ACT_ACT_ICMA: ActActIcma(),
}


def get_calculator(convention: DayCountConvention) -> DayCountCalculator:
    try:
        return _CALCULATORS[convention]
    except KeyError:
        raise ValueError(f"Unsupported day-count convention: {convention}") from None
