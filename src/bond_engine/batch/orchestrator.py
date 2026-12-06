from __future__ import annotations

import time
from dataclasses import dataclass

from bond_engine.bond.models import Bond
from bond_engine.calendar.business_day import BusinessDayCalendar
from bond_engine.market_data.models import ValuationContext
from bond_engine.pricing.engine import (
    DiscountedCashFlowPricer,
    DiscountFactorCache,
    PricingResult,
    YieldOrCurve,
)
from bond_engine.schedule.generator import ScheduleGenerator


@dataclass(frozen=True)
class BatchTimingMetrics:
    total_time_ms: float
    per_bond_avg_ms: float
    bonds_processed: int
    cache_hits: int
    cache_misses: int


@dataclass(frozen=True)
class BatchPricingResult:
    results: list[PricingResult]
    errors: list[tuple[str, str]]
    timing: BatchTimingMetrics


class BatchOrchestrator:
    def __init__(self) -> None:
        self._generator = ScheduleGenerator()
        self._pricer = DiscountedCashFlowPricer()

    def price_batch(
        self,
        bonds: list[Bond],
        ctx: ValuationContext,
        yield_or_curve: YieldOrCurve,
        calendar: BusinessDayCalendar,
        use_cache: bool = True,
    ) -> BatchPricingResult:
        """Price every bond against one shared market snapshot (ctx + yield_or_curve).

        The discount-factor cache is only valid because every bond here shares the
        same settlement date and the same yield/curve object -- never pass bonds
        from different market snapshots into a single call with the same cache.
        """
        cache = DiscountFactorCache() if use_cache else None
        results: list[PricingResult] = []
        errors: list[tuple[str, str]] = []

        start = time.perf_counter()
        for bond in bonds:
            try:
                cash_flows = self._generator.generate(bond, calendar)
                result = self._pricer.price(bond, cash_flows, ctx, yield_or_curve, cache=cache)
                results.append(result)
            except Exception as exc:
                # Deliberately broad: this is a per-item isolation boundary for a
                # batch of otherwise-independent bonds -- a ValueError-only catch
                # missed non-ValueError failures (e.g. an AssertionError from a
                # DiscountCurve edge case), aborting the whole batch for one bond.
                errors.append((bond.bond_id, str(exc)))
        elapsed_ms = (time.perf_counter() - start) * 1000

        bonds_processed = len(results)
        timing = BatchTimingMetrics(
            total_time_ms=elapsed_ms,
            per_bond_avg_ms=elapsed_ms / len(bonds) if bonds else 0.0,
            bonds_processed=bonds_processed,
            cache_hits=cache.hits if cache is not None else 0,
            cache_misses=cache.misses if cache is not None else 0,
        )
        return BatchPricingResult(results=results, errors=errors, timing=timing)
