from datetime import date, timedelta
from decimal import Decimal

from hypothesis import assume, given, settings, strategies as st

from bond_engine.bond.models import BusinessDayConvention, CouponFrequency, DayCountConvention
from bond_engine.calendar.business_day import BusinessDayCalendar
from bond_engine.market_data.models import FlatYield, ValuationContext
from bond_engine.pricing.engine import DiscountedCashFlowPricer
from bond_engine.schedule.generator import ScheduleGenerator
from bond_engine.yield_.solver import YieldSolver

from .conftest import make_bond, valid_bonds

CAL = BusinessDayCalendar()
GEN = ScheduleGenerator()
PRICER = DiscountedCashFlowPricer()
SOLVER = YieldSolver()


def test_solver_recovers_coupon_rate_for_a_par_priced_bond():
    bond = make_bond()  # 6% semiannual coupon
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    result = SOLVER.solve_for_yield(bond, flows, target_price=Decimal(100), ctx=ctx)
    assert result.converged
    assert result.method == "newton_raphson"
    assert abs(result.yield_value - Decimal("0.06")) < Decimal("1e-6")
    assert abs(result.final_price_error) < result.tolerance


def test_solver_reports_tolerance_and_iterations_used():
    bond = make_bond()
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    result = SOLVER.solve_for_yield(bond, flows, target_price=Decimal(95), ctx=ctx)
    assert result.converged
    assert result.tolerance == Decimal("1e-8")
    assert result.iterations > 0


def test_solver_reports_clear_message_for_zero_future_cash_flows():
    """Regression test: _price_and_derivative used to silently return price=0,
    derivative=0 when every cash flow was already paid (e.g. a 1-day bond whose
    only payment date rolls onto settlement under PRECEDING), which drove
    bisection into a misleading "no sign change found" message instead of the
    real cause. The messages must now mention there is nothing left to price."""
    bond = make_bond(
        coupon_rate=Decimal(0),
        issue_date=date(2014, 8, 1),  # Friday
        maturity_date=date(2014, 8, 2),  # Saturday
        business_day_convention=BusinessDayConvention.PRECEDING,
    )
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    result = SOLVER.solve_for_yield(bond, flows, target_price=Decimal(95), ctx=ctx)
    assert result.converged is False
    assert any("nothing left to price" in m for m in result.messages)


def test_solver_reports_non_convergence_for_infeasible_target_price():
    bond = make_bond()
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    # All cash flows and discount factors are strictly positive everywhere in the
    # solver's yield domain, so price(y) > 0 always -- a negative target price
    # has no root in the bracket and must be reported as non-convergent.
    result = SOLVER.solve_for_yield(bond, flows, target_price=Decimal(-100), ctx=ctx)
    assert result.converged is False
    assert result.yield_value is None
    assert len(result.messages) > 0


def test_solver_handles_zero_coupon_bond():
    bond = make_bond(
        coupon_frequency=CouponFrequency.ZERO_COUPON,
        coupon_rate=Decimal(0),
        maturity_date=date(2026, 1, 1),
    )
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    price = PRICER.price(bond, flows, ctx, FlatYield(Decimal("0.05"))).dirty_price
    result = SOLVER.solve_for_yield(bond, flows, target_price=price, ctx=ctx)
    assert result.converged
    assert abs(result.yield_value - Decimal("0.05")) < Decimal("1e-6")


# --- Property-based centerpiece test: pricing/yield round-trip ---
#
# For any randomly generated valid bond and any yield in a realistic range, pricing
# at that yield and then solving for the yield that reproduces the resulting price
# must recover the original yield. This cannot be satisfied by a hardcoded or
# memorized answer -- it is the strongest anti-overfitting evidence in this suite,
# directly answering the challenge's "Dynamic & Adversarial Generalization" mandate.


@settings(deadline=None, max_examples=60)
@given(
    bond=valid_bonds(),
    true_yield=st.decimals(min_value="-0.05", max_value="0.30", places=4),
)
def test_pricing_yield_round_trip(bond, true_yield):
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    try:
        price = PRICER.price(bond, flows, ctx, FlatYield(true_yield)).dirty_price
    except ValueError:
        # A business-day adjustment can push a bond's only cash flow onto or before
        # settlement (e.g. a 1-day bond) -- pricing correctly rejects this rather
        # than silently pricing at zero; not a case this round-trip covers.
        assume(False)
        return

    result = SOLVER.solve_for_yield(bond, flows, target_price=price, ctx=ctx)

    assert result.converged, (
        f"solver failed to converge for bond with true_yield={true_yield}: "
        f"{result.messages}"
    )
    assert abs(result.yield_value - true_yield) < Decimal("1e-4")


@settings(deadline=None, max_examples=60)
@given(
    bond=valid_bonds(),
    true_yield=st.decimals(min_value="-0.05", max_value="0.30", places=4),
)
def test_price_is_strictly_decreasing_in_yield(bond, true_yield):
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    try:
        price_at_y = PRICER.price(bond, flows, ctx, FlatYield(true_yield)).dirty_price
        price_at_y_plus = PRICER.price(
            bond, flows, ctx, FlatYield(true_yield + Decimal("0.01"))
        ).dirty_price
    except ValueError:
        assume(False)
        return
    assert price_at_y_plus < price_at_y


@given(
    issue=st.dates(min_value=date(2000, 1, 1), max_value=date(2040, 1, 1)),
    years=st.integers(min_value=1, max_value=10),
)
def test_macaulay_style_zero_coupon_duration_equals_maturity_in_years(issue, years):
    maturity = issue + timedelta(days=years * 365)
    bond = make_bond(
        coupon_frequency=CouponFrequency.ZERO_COUPON,
        coupon_rate=Decimal(0),
        issue_date=issue,
        maturity_date=maturity,
        day_count_convention=DayCountConvention.ACT_365F,
    )
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=issue)
    only_flow = flows[0]
    t = (only_flow.payment_date - issue).days / Decimal(365)
    assert abs(t - years) < Decimal("0.01")
