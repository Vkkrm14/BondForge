from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Literal

from bond_engine.bond.models import Bond
from bond_engine.market_data.models import FlatYield, ValuationContext
from bond_engine.pricing.engine import compounding_frequency_for, year_fraction_from_settlement
from bond_engine.schedule.generator import CashFlow

SolverMethod = Literal["newton_raphson", "bisection_fallback"]

_BISECTION_LOW_MULTIPLE = Decimal("-0.99")
_BISECTION_HIGH = Decimal(10)
_DERIVATIVE_EPSILON = Decimal("1e-12")


@dataclass(frozen=True)
class YieldSolverResult:
    converged: bool
    yield_value: Decimal | None
    iterations: int
    final_price_error: Decimal
    tolerance: Decimal
    method: SolverMethod
    messages: list[str] = field(default_factory=list)


def _price_and_derivative(
    bond: Bond,
    cash_flows: list[CashFlow],
    ctx: ValuationContext,
    y: Decimal,
    compounding: int,
) -> tuple[Decimal, Decimal]:
    base = Decimal(1) + y / Decimal(compounding)
    if base <= 0:
        raise ValueError(f"domain violation: 1 + y/m = {base} is not positive")
    price = Decimal(0)
    derivative = Decimal(0)
    m = Decimal(compounding)
    included = 0
    for cf in cash_flows:
        if cf.payment_date <= ctx.settlement_date:
            continue
        included += 1
        t = year_fraction_from_settlement(bond, ctx.settlement_date, cf.payment_date, cash_flows)
        df = base ** (-(m * t))
        pv = cf.total_amount * df
        price += pv
        derivative += -t * pv / base
    if included == 0:
        # Mirrors DiscountedCashFlowPricer.price's guard -- without it, price and
        # derivative silently stay 0 for every y, which drives bisection into a
        # misleading "no sign change found" rather than reporting the real cause.
        raise ValueError(
            f"No cash flow has a payment_date after settlement_date "
            f"({ctx.settlement_date}); there is nothing left to price."
        )
    return price, derivative


def _price_only(
    bond: Bond, cash_flows: list[CashFlow], ctx: ValuationContext, y: Decimal, compounding: int
) -> Decimal:
    price, _ = _price_and_derivative(bond, cash_flows, ctx, y, compounding)
    return price


class YieldSolver:
    def solve_for_yield(
        self,
        bond: Bond,
        cash_flows: list[CashFlow],
        target_price: Decimal,
        ctx: ValuationContext,
        tolerance: Decimal = Decimal("1e-8"),
        max_iterations: int = 100,
    ) -> YieldSolverResult:
        compounding = compounding_frequency_for(bond, ctx)
        messages: list[str] = []

        y = bond.coupon_rate if bond.coupon_rate > 0 else Decimal("0.05")
        for iteration in range(1, max_iterations + 1):
            try:
                price, derivative = _price_and_derivative(bond, cash_flows, ctx, y, compounding)
            except ValueError as exc:
                messages.append(f"Newton-Raphson hit a domain violation: {exc}")
                break
            error = price - target_price
            if abs(error) < tolerance:
                return YieldSolverResult(
                    converged=True,
                    yield_value=y,
                    iterations=iteration,
                    final_price_error=error,
                    tolerance=tolerance,
                    method="newton_raphson",
                    messages=messages,
                )
            if abs(derivative) < _DERIVATIVE_EPSILON:
                messages.append("Newton-Raphson derivative too small; falling back to bisection")
                break
            y = y - error / derivative
        else:
            messages.append(
                f"Newton-Raphson did not converge within {max_iterations} iterations; "
                "falling back to bisection"
            )

        return self._bisection(bond, cash_flows, target_price, ctx, compounding, tolerance, messages)

    def _bisection(
        self,
        bond: Bond,
        cash_flows: list[CashFlow],
        target_price: Decimal,
        ctx: ValuationContext,
        compounding: int,
        tolerance: Decimal,
        messages: list[str],
    ) -> YieldSolverResult:
        lo = _BISECTION_LOW_MULTIPLE * Decimal(compounding)
        hi = _BISECTION_HIGH
        max_bisection_iterations = 200

        try:
            f_lo = _price_only(bond, cash_flows, ctx, lo, compounding) - target_price
            f_hi = _price_only(bond, cash_flows, ctx, hi, compounding) - target_price
        except ValueError as exc:
            messages.append(f"Could not evaluate bisection bracket: {exc}")
            return YieldSolverResult(
                converged=False,
                yield_value=None,
                iterations=0,
                final_price_error=Decimal("NaN"),
                tolerance=tolerance,
                method="bisection_fallback",
                messages=messages,
            )

        if f_lo == 0:
            return YieldSolverResult(
                converged=True, yield_value=lo, iterations=0, final_price_error=f_lo,
                tolerance=tolerance, method="bisection_fallback", messages=messages,
            )
        if f_hi == 0:
            return YieldSolverResult(
                converged=True, yield_value=hi, iterations=0, final_price_error=f_hi,
                tolerance=tolerance, method="bisection_fallback", messages=messages,
            )
        if (f_lo > 0) == (f_hi > 0):
            messages.append(
                f"No sign change found in bracket [{lo}, {hi}]; target_price "
                f"{target_price} is outside the bond's feasible price range"
            )
            return YieldSolverResult(
                converged=False,
                yield_value=None,
                iterations=0,
                final_price_error=Decimal("NaN"),
                tolerance=tolerance,
                method="bisection_fallback",
                messages=messages,
            )

        for iteration in range(1, max_bisection_iterations + 1):
            mid = (lo + hi) / 2
            f_mid = _price_only(bond, cash_flows, ctx, mid, compounding) - target_price
            if abs(f_mid) < tolerance:
                return YieldSolverResult(
                    converged=True,
                    yield_value=mid,
                    iterations=iteration,
                    final_price_error=f_mid,
                    tolerance=tolerance,
                    method="bisection_fallback",
                    messages=messages,
                )
            if (f_mid > 0) == (f_lo > 0):
                lo, f_lo = mid, f_mid
            else:
                hi = mid
        messages.append(
            f"Bisection did not converge within {max_bisection_iterations} iterations"
        )
        return YieldSolverResult(
            converged=False,
            yield_value=mid,
            iterations=max_bisection_iterations,
            final_price_error=f_mid,
            tolerance=tolerance,
            method="bisection_fallback",
            messages=messages,
        )
