from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from bond_engine.bond.models import Bond
from bond_engine.market_data.models import FlatYield, ValuationContext
from bond_engine.pricing.engine import DiscountedCashFlowPricer, compounding_frequency_for, year_fraction_from_settlement
from bond_engine.schedule.generator import CashFlow

_PRICER = DiscountedCashFlowPricer()
_ONE_BP = Decimal("0.0001")
DEFAULT_SCENARIO_SHOCKS_BP: tuple[int, ...] = (-200, -100, -50, -25, 0, 25, 50, 100, 200)


@dataclass(frozen=True)
class SensitivityResult:
    macaulay_duration: Decimal
    modified_duration: Decimal
    convexity: Decimal
    dv01: Decimal
    dv01_cross_check: Decimal
    yield_used: Decimal
    price_used: Decimal


class SensitivityAnalyzer:
    def analyze(
        self,
        bond: Bond,
        cash_flows: list[CashFlow],
        ctx: ValuationContext,
        yield_value: Decimal,
    ) -> SensitivityResult:
        compounding = compounding_frequency_for(bond, ctx)
        m = Decimal(compounding)

        result = _PRICER.price(bond, cash_flows, ctx, FlatYield(yield_value))
        price_used = result.dirty_price
        base = Decimal(1) + yield_value / m

        weighted_time_sum = Decimal(0)
        convexity_sum = Decimal(0)
        for payment_date, pv in result.cash_flows_pv:
            t = year_fraction_from_settlement(
                bond, ctx.settlement_date, payment_date, cash_flows
            )
            weighted_time_sum += t * pv
            convexity_sum += t * (t + Decimal(1) / m) * pv

        macaulay_duration = weighted_time_sum / price_used
        modified_duration = macaulay_duration / base
        convexity = convexity_sum / (price_used * base**2)

        price_up = _PRICER.price(
            bond, cash_flows, ctx, FlatYield(yield_value + _ONE_BP)
        ).dirty_price
        price_down = _PRICER.price(
            bond, cash_flows, ctx, FlatYield(yield_value - _ONE_BP)
        ).dirty_price
        dv01 = (price_down - price_up) / 2
        dv01_cross_check = price_used * modified_duration * _ONE_BP

        return SensitivityResult(
            macaulay_duration=macaulay_duration,
            modified_duration=modified_duration,
            convexity=convexity,
            dv01=dv01,
            dv01_cross_check=dv01_cross_check,
            yield_used=yield_value,
            price_used=price_used,
        )


@dataclass(frozen=True)
class ScenarioPoint:
    shock_bp: int
    yield_value: Decimal
    price: Decimal | None
    price_change: Decimal | None
    pct_change: Decimal | None
    error: str | None = None


class ScenarioAnalyzer:
    """Reprices a bond across a parallel-shift yield shock ladder, reusing the
    same bump-and-reprice mechanics as SensitivityAnalyzer's DV01. A shock that
    pushes the yield outside the pricer's valid domain (e.g. 1+y/m <= 0) is
    recorded as an error on that point rather than aborting the whole table --
    the other shocks are still informative."""

    def run(
        self,
        bond: Bond,
        cash_flows: list[CashFlow],
        ctx: ValuationContext,
        base_yield: Decimal,
        shocks_bp: tuple[int, ...] = DEFAULT_SCENARIO_SHOCKS_BP,
    ) -> list[ScenarioPoint]:
        base_price = _PRICER.price(bond, cash_flows, ctx, FlatYield(base_yield)).dirty_price

        points: list[ScenarioPoint] = []
        for bp in shocks_bp:
            shocked_yield = base_yield + Decimal(bp) / Decimal(10000)
            try:
                price = _PRICER.price(
                    bond, cash_flows, ctx, FlatYield(shocked_yield)
                ).dirty_price
            except ValueError as exc:
                points.append(
                    ScenarioPoint(bp, shocked_yield, None, None, None, str(exc))
                )
                continue
            price_change = price - base_price
            pct_change = price_change / base_price
            points.append(
                ScenarioPoint(bp, shocked_yield, price, price_change, pct_change)
            )
        return points
