from __future__ import annotations

import calendar as stdlib_calendar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from bond_engine.conventions.day_count import Act365Fixed, DayCountCalculator
from bond_engine.market_data.models import DiscountCurve

InstrumentType = Literal["DEPOSIT", "PAR_SWAP"]

_VALID_FREQUENCIES = (1, 2, 3, 4, 6, 12)


@dataclass(frozen=True)
class CurveInstrument:
    """One market quote used to bootstrap a zero curve.

    DEPOSIT: a single zero-coupon cash flow at tenor_date, quoted as a simple
    money-market rate -- DF = 1 / (1 + rate * year_fraction).

    PAR_SWAP: a coupon-bearing instrument priced at par (100), paying `rate`
    annually split across `frequency` coupons per year from valuation_date to
    tenor_date. tenor_date must fall on a whole number of coupon periods from
    valuation_date at that frequency.
    """

    tenor_date: date
    rate: Decimal
    instrument_type: InstrumentType
    frequency: int = 1


def _subtract_months(d: date, months: int) -> date:
    total_months = d.year * 12 + (d.month - 1) - months
    year, month0 = divmod(total_months, 12)
    month = month0 + 1
    day = min(d.day, stdlib_calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _coupon_dates(tenor_date: date, n_periods: int, frequency: int) -> list[date]:
    months_per_period = 12 // frequency
    dates = [tenor_date]
    current = tenor_date
    for _ in range(n_periods - 1):
        current = _subtract_months(current, months_per_period)
        dates.append(current)
    dates.reverse()
    return dates


def _zero_rate_from_discount_factor(df: Decimal, t: Decimal, compounding: int) -> Decimal:
    """Invert FlatYield.discount_factor: DF = (1 + z/m)^(-m*t)."""
    if df <= 0:
        raise ValueError(f"discount factor must be positive to invert to a zero rate; got {df}")
    exponent = Decimal(-1) / (Decimal(compounding) * t)
    return Decimal(compounding) * (df**exponent - Decimal(1))


class CurveBootstrapper:
    """Sequential (step-wise) zero-curve bootstrap from deposit/par-swap market quotes.

    This is the standard practitioner method: instruments are processed in
    ascending tenor order, and each one's single unknown discount factor is
    solved in closed form from the discount factors already bootstrapped for
    its earlier coupon dates (sampled off the partially-built curve, which
    uses `DiscountCurve`'s own linear-on-zero-rate interpolation for any
    coupon date that falls between two already-bootstrapped tenors). There is
    no iterative solver here -- each step is one linear equation in one
    unknown, so there are no convergence or tolerance concerns.

    The resulting `DiscountCurve`'s zero rates are quoted under `compounding`;
    callers must price against this curve using that same compounding
    frequency, consistent with this project's existing rule that compounding
    is a valuation-context setting, not a property stored on the curve.
    """

    def __init__(self, day_count: DayCountCalculator | None = None, compounding: int = 1) -> None:
        if compounding <= 0:
            raise ValueError(f"compounding must be positive, got {compounding}")
        self.day_count = day_count or Act365Fixed()
        self.compounding = compounding

    def bootstrap(
        self, valuation_date: date, instruments: list[CurveInstrument]
    ) -> DiscountCurve:
        if not instruments:
            raise ValueError("CurveBootstrapper.bootstrap requires at least one instrument")
        ordered = sorted(instruments, key=lambda i: i.tenor_date)
        tenors = [i.tenor_date for i in ordered]
        if len(set(tenors)) != len(tenors):
            raise ValueError("CurveInstrument tenor_dates must be unique")
        if any(t <= valuation_date for t in tenors):
            raise ValueError("CurveInstrument tenor_date must be after valuation_date")

        built_dates: list[date] = []
        built_zero_rates: list[Decimal] = []

        for instrument in ordered:
            t_n = self.day_count.year_fraction(valuation_date, instrument.tenor_date)
            if instrument.instrument_type == "DEPOSIT":
                df_n = self._bootstrap_deposit(instrument.rate, t_n)
            elif instrument.instrument_type == "PAR_SWAP":
                df_n = self._bootstrap_par_swap(
                    valuation_date, instrument, t_n, built_dates, built_zero_rates
                )
            else:
                raise ValueError(f"Unsupported instrument_type: {instrument.instrument_type}")

            z_n = _zero_rate_from_discount_factor(df_n, t_n, self.compounding)
            built_dates.append(instrument.tenor_date)
            built_zero_rates.append(z_n)

        return DiscountCurve(tenor_dates=built_dates, zero_rates=built_zero_rates)

    def _bootstrap_deposit(self, rate: Decimal, t: Decimal) -> Decimal:
        base = Decimal(1) + rate * t
        if base <= 0:
            raise ValueError(
                f"1 + rate*year_fraction must be positive for a deposit instrument; got {base}"
            )
        return Decimal(1) / base

    def _bootstrap_par_swap(
        self,
        valuation_date: date,
        instrument: CurveInstrument,
        t_n: Decimal,
        built_dates: list[date],
        built_zero_rates: list[Decimal],
    ) -> Decimal:
        if instrument.frequency not in _VALID_FREQUENCIES:
            raise ValueError(
                f"frequency must be one of {_VALID_FREQUENCIES} (evenly divides 12 "
                f"months), got {instrument.frequency}"
            )
        periods = t_n * Decimal(instrument.frequency)
        n_periods = int(periods.to_integral_value(rounding="ROUND_HALF_UP"))
        if abs(periods - n_periods) > Decimal("0.01") or n_periods < 1:
            raise ValueError(
                "PAR_SWAP tenor_date must fall on a whole number of coupon periods "
                f"from valuation_date at frequency={instrument.frequency}; got "
                f"{periods} periods for tenor {instrument.tenor_date}"
            )
        coupon_dates = _coupon_dates(instrument.tenor_date, n_periods, instrument.frequency)
        coupon_rate_per_period = instrument.rate / Decimal(instrument.frequency)

        curve_so_far = (
            DiscountCurve(tenor_dates=list(built_dates), zero_rates=list(built_zero_rates))
            if built_dates
            else None
        )

        known_pv = Decimal(0)
        for coupon_date in coupon_dates[:-1]:
            if curve_so_far is None:
                raise ValueError(
                    "PAR_SWAP's earlier coupon dates require an already-bootstrapped "
                    "discount factor; provide a shorter-tenor instrument first"
                )
            t_k = self.day_count.year_fraction(valuation_date, coupon_date)
            df_k = curve_so_far.discount_factor(t_k, self.compounding, as_of=coupon_date)
            known_pv += coupon_rate_per_period * df_k

        df_n = (Decimal(1) - known_pv) / (Decimal(1) + coupon_rate_per_period)
        if df_n <= 0:
            raise ValueError(
                "PAR_SWAP bootstrap produced a non-positive discount factor for "
                f"tenor {instrument.tenor_date}; check input rates"
            )
        return df_n
