from __future__ import annotations

import calendar as stdlib_calendar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from bond_engine.bond.models import Bond, CouponFrequency, DayCountConvention
from bond_engine.calendar.business_day import BusinessDayCalendar
from bond_engine.conventions.day_count import get_calculator

CashFlowType = Literal["COUPON", "REDEMPTION", "COUPON_AND_REDEMPTION"]


@dataclass(frozen=True)
class CashFlow:
    payment_date: date
    accrual_start: date
    accrual_end: date
    period_fraction: Decimal
    coupon_amount: Decimal
    principal_amount: Decimal
    total_amount: Decimal
    cash_flow_type: CashFlowType
    is_stub: bool


def _subtract_months(d: date, months: int) -> date:
    total_months = d.year * 12 + (d.month - 1) - months
    year, month0 = divmod(total_months, 12)
    month = month0 + 1
    day = min(d.day, stdlib_calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _period_fraction(
    bond: Bond, start: date, end: date, regular_period_start: date
) -> Decimal:
    calc = get_calculator(bond.day_count_convention)
    if bond.day_count_convention == DayCountConvention.ACT_ACT_ICMA:
        # period_start must be the *regular* (notional) period boundary, not `start`
        # itself -- for a stub period start != regular_period_start, and passing
        # start/end as their own period context would make accrual_days always
        # equal period_days, collapsing every period (stub or not) to exactly
        # 1/frequency regardless of the stub's real, shorter length.
        return calc.year_fraction(
            start,
            end,
            period_start=regular_period_start,
            period_end=end,
            frequency=int(bond.coupon_frequency),
        )
    return calc.year_fraction(start, end)


class ScheduleGenerator:
    def generate(self, bond: Bond, calendar: BusinessDayCalendar) -> list[CashFlow]:
        if bond.coupon_frequency == CouponFrequency.ZERO_COUPON:
            return self._generate_zero_coupon(bond, calendar)
        return self._generate_coupon_bearing(bond, calendar)

    def _generate_zero_coupon(self, bond: Bond, calendar: BusinessDayCalendar) -> list[CashFlow]:
        calc = get_calculator(bond.day_count_convention)
        if bond.day_count_convention == DayCountConvention.ACT_ACT_ICMA:
            period_fraction = calc.year_fraction(
                bond.issue_date,
                bond.maturity_date,
                period_start=bond.issue_date,
                period_end=bond.maturity_date,
                frequency=1,
            )
        else:
            period_fraction = calc.year_fraction(bond.issue_date, bond.maturity_date)
        payment_date = calendar.adjust(bond.maturity_date, bond.business_day_convention)
        return [
            CashFlow(
                payment_date=payment_date,
                accrual_start=bond.issue_date,
                accrual_end=bond.maturity_date,
                period_fraction=period_fraction,
                coupon_amount=Decimal(0),
                principal_amount=bond.redemption_value,
                total_amount=bond.redemption_value,
                cash_flow_type="REDEMPTION",
                is_stub=False,
            )
        ]

    def _generate_coupon_bearing(
        self, bond: Bond, calendar: BusinessDayCalendar
    ) -> list[CashFlow]:
        months_per_period = 12 // int(bond.coupon_frequency)

        unadjusted_ends: list[date] = [bond.maturity_date]
        current = bond.maturity_date
        while True:
            prev = _subtract_months(current, months_per_period)
            if prev <= bond.issue_date:
                break
            unadjusted_ends.append(prev)
            current = prev
        unadjusted_ends.reverse()

        if bond.first_coupon_date is not None:
            unadjusted_ends[0] = bond.first_coupon_date

        accrual_starts = [bond.issue_date] + unadjusted_ends[:-1]

        cash_flows: list[CashFlow] = []
        last_index = len(unadjusted_ends) - 1
        for i, (start, end) in enumerate(zip(accrual_starts, unadjusted_ends)):
            is_last = i == last_index
            regular_start = _subtract_months(end, months_per_period)
            is_stub = start != regular_start

            period_fraction = _period_fraction(bond, start, end, regular_start)
            coupon_amount = bond.face_value * bond.coupon_rate * period_fraction
            principal_amount = bond.redemption_value if is_last else Decimal(0)
            total_amount = coupon_amount + principal_amount
            cash_flow_type: CashFlowType = (
                "COUPON_AND_REDEMPTION" if is_last else "COUPON"
            )
            payment_date = calendar.adjust(end, bond.business_day_convention)

            cash_flows.append(
                CashFlow(
                    payment_date=payment_date,
                    accrual_start=start,
                    accrual_end=end,
                    period_fraction=period_fraction,
                    coupon_amount=coupon_amount,
                    principal_amount=principal_amount,
                    total_amount=total_amount,
                    cash_flow_type=cash_flow_type,
                    is_stub=is_stub,
                )
            )
        return cash_flows
