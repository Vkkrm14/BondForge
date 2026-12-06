from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Literal

Interpolation = Literal["LINEAR_ON_ZERO"]


@dataclass(frozen=True)
class ValuationContext:
    valuation_date: date
    settlement_date: date
    compounding_frequency: int | None = None
    warnings: list[str] = field(default_factory=list)

    @classmethod
    def create(
        cls,
        valuation_date: date,
        settlement_date: date | None = None,
        compounding_frequency: int | None = None,
    ) -> "ValuationContext":
        warnings: list[str] = []
        if settlement_date is None:
            settlement_date = valuation_date
            warnings.append("settlement_date not provided; defaulted to valuation_date")
        return cls(
            valuation_date=valuation_date,
            settlement_date=settlement_date,
            compounding_frequency=compounding_frequency,
            warnings=warnings,
        )


@dataclass(frozen=True)
class FlatYield:
    annual_yield: Decimal

    def discount_factor(self, t: Decimal, compounding: int) -> Decimal:
        base = Decimal(1) + self.annual_yield / Decimal(compounding)
        if base <= 0:
            raise ValueError(
                f"1 + yield/compounding must be positive to discount; got {base}"
            )
        exponent = -(Decimal(compounding) * t)
        return base ** exponent


@dataclass(frozen=True)
class DiscountCurve:
    tenor_dates: list[date]
    zero_rates: list[Decimal]
    interpolation: Interpolation = "LINEAR_ON_ZERO"

    def __post_init__(self) -> None:
        if len(self.tenor_dates) != len(self.zero_rates):
            raise ValueError("tenor_dates and zero_rates must be the same length")
        if len(self.tenor_dates) == 0:
            raise ValueError("DiscountCurve requires at least one tenor point")
        if list(self.tenor_dates) != sorted(self.tenor_dates):
            raise ValueError("tenor_dates must be sorted ascending")

    def zero_rate_for(self, as_of: date) -> Decimal:
        if as_of <= self.tenor_dates[0]:
            return self.zero_rates[0]
        if as_of >= self.tenor_dates[-1]:
            return self.zero_rates[-1]
        for i in range(len(self.tenor_dates) - 1):
            left_date, right_date = self.tenor_dates[i], self.tenor_dates[i + 1]
            if left_date <= as_of <= right_date:
                left_rate, right_rate = self.zero_rates[i], self.zero_rates[i + 1]
                span = (right_date - left_date).days
                if span == 0:
                    return left_rate
                weight = Decimal((as_of - left_date).days) / Decimal(span)
                return left_rate + weight * (right_rate - left_rate)
        raise AssertionError("unreachable: tenor_dates is sorted and bounds were checked")

    def discount_factor(self, t: Decimal, compounding: int, as_of: date) -> Decimal:
        rate = self.zero_rate_for(as_of)
        return FlatYield(rate).discount_factor(t, compounding)
