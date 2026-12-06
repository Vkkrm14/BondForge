from __future__ import annotations

import json
import statistics
import time
from datetime import date
from decimal import Decimal

from bond_engine.bond.models import (
    Bond,
    BusinessDayConvention,
    CouponFrequency,
    DayCountConvention,
)
from bond_engine.calendar.business_day import BusinessDayCalendar
from bond_engine.market_data.models import FlatYield, ValuationContext
from bond_engine.pricing.engine import DiscountedCashFlowPricer
from bond_engine.schedule.generator import ScheduleGenerator

REPETITIONS = 1000


def _sample_bond() -> Bond:
    return Bond(
        bond_id="BENCH-SINGLE",
        issuer="Benchmark Issuer",
        currency="USD",
        face_value=Decimal(100),
        coupon_rate=Decimal("0.05"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2024, 1, 1),
        maturity_date=date(2034, 1, 1),
        day_count_convention=DayCountConvention.THIRTY_360_BOND,
        business_day_convention=BusinessDayConvention.MODIFIED_FOLLOWING,
    )


def run() -> dict:
    calendar = BusinessDayCalendar()
    generator = ScheduleGenerator()
    pricer = DiscountedCashFlowPricer()
    bond = _sample_bond()
    cash_flows = generator.generate(bond, calendar)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    yield_curve = FlatYield(Decimal("0.045"))

    latencies_ms: list[float] = []
    for _ in range(REPETITIONS):
        start = time.perf_counter()
        pricer.price(bond, cash_flows, ctx, yield_curve)
        latencies_ms.append((time.perf_counter() - start) * 1000)

    latencies_ms.sort()
    report = {
        "repetitions": REPETITIONS,
        "p50_ms": latencies_ms[int(REPETITIONS * 0.50)],
        "p95_ms": latencies_ms[int(REPETITIONS * 0.95) - 1],
        "mean_ms": statistics.mean(latencies_ms),
        "min_ms": latencies_ms[0],
        "max_ms": latencies_ms[-1],
    }
    return report


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
