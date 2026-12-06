from datetime import date
from decimal import Decimal

from hypothesis import assume, given, settings

from bond_engine.analytics.sensitivity import ScenarioAnalyzer, SensitivityAnalyzer
from bond_engine.bond.models import CouponFrequency, DayCountConvention
from bond_engine.calendar.business_day import BusinessDayCalendar
from bond_engine.market_data.models import ValuationContext
from bond_engine.schedule.generator import ScheduleGenerator

from .conftest import make_bond, valid_bonds

CAL = BusinessDayCalendar()
GEN = ScheduleGenerator()
ANALYZER = SensitivityAnalyzer()
SCENARIO = ScenarioAnalyzer()


def test_zero_coupon_macaulay_duration_equals_maturity_in_years():
    bond = make_bond(
        coupon_frequency=CouponFrequency.ZERO_COUPON,
        coupon_rate=Decimal(0),
        issue_date=date(2024, 1, 1),
        maturity_date=date(2029, 1, 1),  # exactly 5 years, ACT/365F
        day_count_convention=DayCountConvention.ACT_365F,
    )
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    result = ANALYZER.analyze(bond, flows, ctx, yield_value=Decimal("0.05"))
    # 2029 is not a leap year boundary issue here; 5*365=1825 actual days / 365 = 5.0 exactly
    assert abs(result.macaulay_duration - Decimal(5)) < Decimal("0.01")
    assert result.modified_duration < result.macaulay_duration


def test_two_year_annual_par_bond_hand_computed_sensitivity():
    """2-year annual 5% coupon bond priced at y=5% (par): hand-derived via exact
    fractions (see test module docstring in the PR/commit for derivation)."""
    bond = make_bond(
        coupon_rate=Decimal("0.05"),
        coupon_frequency=CouponFrequency.ANNUAL,
        issue_date=date(2024, 1, 1),
        maturity_date=date(2026, 1, 1),
        day_count_convention=DayCountConvention.THIRTY_360_BOND,
    )
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    result = ANALYZER.analyze(bond, flows, ctx, yield_value=Decimal("0.05"))

    expected_macaulay = Decimal(41) / Decimal(21)
    expected_modified = Decimal(820) / Decimal(441)
    expected_convexity = Decimal(48800) / Decimal(9261)

    assert abs(result.price_used - Decimal(100)) < Decimal("1e-6")
    assert abs(result.macaulay_duration - expected_macaulay) < Decimal("1e-12")
    assert abs(result.modified_duration - expected_modified) < Decimal("1e-12")
    assert abs(result.convexity - expected_convexity) < Decimal("1e-8")


def test_dv01_finite_difference_matches_analytic_cross_check_closely():
    bond = make_bond()
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    result = ANALYZER.analyze(bond, flows, ctx, yield_value=Decimal("0.06"))
    assert result.dv01 > 0
    assert result.dv01_cross_check > 0
    assert abs(result.dv01 - result.dv01_cross_check) < Decimal("0.0005")


def test_scenario_table_is_symmetric_shaped_and_price_decreases_with_higher_yield():
    bond = make_bond()
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    points = SCENARIO.run(bond, flows, ctx, base_yield=Decimal("0.06"))

    by_bp = {p.shock_bp: p for p in points}
    assert by_bp[0].price_change == Decimal(0)
    assert by_bp[0].pct_change == Decimal(0)

    # Price must be strictly decreasing as the shock moves from most-negative
    # to most-positive -- this is the same monotonicity invariant pricing.py's
    # property tests assert, just sampled at the scenario ladder's points.
    ordered_prices = [by_bp[bp].price for bp in sorted(by_bp)]
    assert all(a > b for a, b in zip(ordered_prices, ordered_prices[1:]))

    # A downward shock must help price, an upward shock must hurt it.
    assert by_bp[-200].price_change > 0
    assert by_bp[200].price_change < 0


def test_scenario_custom_ladder_is_honored():
    bond = make_bond()
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    points = SCENARIO.run(bond, flows, ctx, base_yield=Decimal("0.06"), shocks_bp=(-10, 0, 10))
    assert [p.shock_bp for p in points] == [-10, 0, 10]


# --- Property-based invariants ---


@settings(deadline=None, max_examples=40)
@given(bond=valid_bonds())
def test_convexity_is_always_non_negative(bond):
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    try:
        result = ANALYZER.analyze(bond, flows, ctx, yield_value=Decimal("0.04"))
    except ValueError:
        # A business-day adjustment can push a bond's only cash flow onto or before
        # settlement (e.g. a 1-day bond) -- pricing correctly rejects this rather
        # than silently dividing by a zero price; not a case this invariant covers.
        assume(False)
        return
    assert result.convexity >= 0


@settings(deadline=None, max_examples=40)
@given(bond=valid_bonds())
def test_modified_duration_is_always_positive_for_future_cash_flows(bond):
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    try:
        result = ANALYZER.analyze(bond, flows, ctx, yield_value=Decimal("0.04"))
    except ValueError:
        assume(False)
        return
    assert result.modified_duration > 0
