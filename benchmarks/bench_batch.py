from __future__ import annotations

import json
import time
import tracemalloc
from datetime import date
from decimal import Decimal

from bond_engine.batch.orchestrator import BatchOrchestrator
from bond_engine.bond.models import (
    Bond,
    BusinessDayConvention,
    CouponFrequency,
    DayCountConvention,
)
from bond_engine.calendar.business_day import BusinessDayCalendar
from bond_engine.market_data.models import FlatYield, ValuationContext

BATCH_SIZES = [100, 1_000, 10_000, 100_000]


def _make_bonds(n: int) -> list[Bond]:
    bonds = []
    for i in range(n):
        maturity_year = 2029 + (i % 15)
        bonds.append(
            Bond(
                bond_id=f"BENCH-{i}",
                issuer="Benchmark Issuer",
                currency="USD",
                face_value=Decimal(100),
                coupon_rate=Decimal("0.05"),
                coupon_frequency=CouponFrequency.SEMI_ANNUAL,
                issue_date=date(2024, 1, 1),
                maturity_date=date(maturity_year, 1, 1),
                day_count_convention=DayCountConvention.THIRTY_360_BOND,
                business_day_convention=BusinessDayConvention.MODIFIED_FOLLOWING,
            )
        )
    return bonds


def _run_one_size(n: int, use_cache: bool) -> dict:
    orchestrator = BatchOrchestrator()
    calendar = BusinessDayCalendar()
    ctx = ValuationContext.create(valuation_date=date(2024, 1, 1))
    yield_curve = FlatYield(Decimal("0.045"))
    bonds = _make_bonds(n)

    start = time.perf_counter()
    result = orchestrator.price_batch(bonds, ctx, yield_curve, calendar, use_cache=use_cache)
    elapsed_s = time.perf_counter() - start

    return {
        "bonds": n,
        "use_cache": use_cache,
        "total_time_s": elapsed_s,
        "bonds_per_sec": n / elapsed_s if elapsed_s > 0 else float("inf"),
        "cache_hits": result.timing.cache_hits,
        "cache_misses": result.timing.cache_misses,
        "errors": len(result.errors),
    }


def run() -> dict:
    report = {"with_cache": [], "without_cache": []}
    for n in BATCH_SIZES:
        report["with_cache"].append(_run_one_size(n, use_cache=True))
        report["without_cache"].append(_run_one_size(n, use_cache=False))

    tracemalloc.start()
    largest = BATCH_SIZES[-1]
    orchestrator = BatchOrchestrator()
    calendar = BusinessDayCalendar()
    ctx = ValuationContext.create(valuation_date=date(2024, 1, 1))
    bonds = _make_bonds(largest)
    orchestrator.price_batch(bonds, ctx, FlatYield(Decimal("0.045")), calendar)
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    report["peak_memory_mb_at_largest_batch"] = peak / (1024 * 1024)

    return report


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
