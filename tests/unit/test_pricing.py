from datetime import date
from decimal import Decimal

import pytest

from bond_engine.bond.models import BusinessDayConvention, CouponFrequency, DayCountConvention
from bond_engine.calendar.business_day import BusinessDayCalendar
from bond_engine.market_data.models import DiscountCurve, FlatYield, ValuationContext
from bond_engine.pricing.engine import DiscountedCashFlowPricer
from bond_engine.schedule.generator import ScheduleGenerator

from .conftest import make_bond

CAL = BusinessDayCalendar()
GEN = ScheduleGenerator()
PRICER = DiscountedCashFlowPricer()


def test_par_bond_prices_at_par_on_a_coupon_date():
    """A bond priced at a flat yield exactly equal to its coupon rate, valued on a
    coupon payment date (zero accrued), trades at par -- a standard bond-math identity."""
    bond = make_bond()
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    result = PRICER.price(bond, flows, ctx, FlatYield(Decimal("0.06")))
    assert result.accrued_interest == Decimal(0)
    assert abs(result.dirty_price - Decimal(100)) < Decimal("0.0001")
    assert result.clean_price == result.dirty_price


def test_accrued_interest_mid_period():
    bond = make_bond()
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(
        valuation_date=date(2024, 4, 1), settlement_date=date(2024, 4, 1)
    )
    result = PRICER.price(bond, flows, ctx, FlatYield(Decimal("0.06")))
    # 30/360: Jan1->Apr1 = 90/360 = 0.25 elapsed of a 0.5 full period -> fraction 0.5
    assert result.accrued_fraction == Decimal("0.5")
    # coupon per period = 100 * 0.06 * 0.5 = 3.00; accrued = 3.00 * 0.5 = 1.50
    assert result.accrued_interest == Decimal("1.50")
    assert result.clean_price == result.dirty_price - result.accrued_interest


def test_zero_coupon_bond_prices_below_par_at_positive_yield():
    bond = make_bond(
        coupon_frequency=CouponFrequency.ZERO_COUPON,
        coupon_rate=Decimal(0),
        maturity_date=date(2026, 1, 1),
    )
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    result = PRICER.price(bond, flows, ctx, FlatYield(Decimal("0.05")))
    assert Decimal(0) < result.dirty_price < bond.redemption_value
    assert result.accrued_interest == Decimal(0)


def test_pricing_a_matured_bond_raises():
    bond = make_bond(maturity_date=date(2024, 7, 1))
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=date(2024, 7, 1))
    with pytest.raises(ValueError, match="matured"):
        PRICER.price(bond, flows, ctx, FlatYield(Decimal("0.06")))


def test_business_day_adjustment_pushing_only_payment_onto_settlement_raises():
    """Hypothesis found this: a 1-day bond whose only cash flow's payment date is a
    Saturday, rolled back by PRECEDING to coincide with settlement, leaves zero
    future cash flows. Silently returning a 0 price would be wrong; this must raise."""
    bond = make_bond(
        coupon_rate=Decimal(0),
        issue_date=date(2014, 8, 1),  # Friday
        maturity_date=date(2014, 8, 2),  # Saturday
        business_day_convention=BusinessDayConvention.PRECEDING,
    )
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    with pytest.raises(ValueError, match="nothing left to price"):
        PRICER.price(bond, flows, ctx, FlatYield(Decimal("0.05")))


def test_act_act_icma_par_bond_prices_at_par_like_other_conventions():
    """Regression test: year_fraction_from_settlement used to pass (settlement,
    target) as both the measurement AND the period context for ACT_ACT_ICMA,
    which collapsed every cash flow's time-to-payment to exactly 1.0 regardless
    of its real date. A 10-year par-priced bond on a non-stub schedule must price
    to par just like the 30/360 case does -- the old bug priced this near 150.8
    (all cash flows wrongly discounted as if each were exactly 1 year away)."""
    bond = make_bond(
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        maturity_date=date(2034, 1, 1),  # 10 years, semiannual, no stub
    )
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    result = PRICER.price(bond, flows, ctx, FlatYield(Decimal("0.06")))
    assert abs(result.dirty_price - Decimal(100)) < Decimal("0.0001")


def test_act_act_icma_discount_factors_strictly_decrease_with_time():
    """Companion to the above: confirms t actually varies per cash flow now,
    rather than every discount factor being identical (the old bug's symptom)."""
    bond = make_bond(
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        maturity_date=date(2034, 1, 1),
    )
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    result = PRICER.price(bond, flows, ctx, FlatYield(Decimal("0.06")))
    dfs = [result.discount_factors[cf.payment_date] for cf in flows]
    assert dfs == sorted(dfs, reverse=True)
    assert len(set(dfs)) == len(dfs)


def test_discount_curve_uses_each_cash_flows_own_tenor_not_settlement():
    """Regression test: _discount_factor used to always look up a DiscountCurve's
    zero rate as_of=settlement_date for every cash flow, collapsing any multi-point
    curve into a flat rate equal to whatever sits at settlement. With a curve that
    is 0% at settlement and 10% at maturity, the old bug priced every cash flow with
    DF=1.0 (0% rate); the fix must make the far cash flow meaningfully discounted."""
    bond = make_bond()  # 5y semiannual, 2024-01-01 -> 2029-01-01
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    curve = DiscountCurve(
        tenor_dates=[bond.issue_date, bond.maturity_date],
        zero_rates=[Decimal(0), Decimal("0.10")],
    )
    result = PRICER.price(bond, flows, ctx, curve)
    last_payment_date = flows[-1].payment_date
    assert result.discount_factors[last_payment_date] < Decimal("0.9")


def test_accrued_interest_does_not_double_count_a_business_day_adjusted_payment():
    """Regression test: _accrued_interest used to pick the "current" period by
    accrual_end, while the main pricing loop excludes paid cash flows by
    payment_date. Under PRECEDING, a coupon's payment_date can roll before its
    accrual_end -- settling exactly on that rolled payment date used to make the
    pricer both exclude the coupon's PV from dirty_price AND compute non-zero
    accrued interest for the same, already-paid coupon."""
    bond = make_bond(
        issue_date=date(2023, 12, 1),
        maturity_date=date(2024, 12, 1),  # two 6-month periods
        business_day_convention=BusinessDayConvention.PRECEDING,
    )
    flows = GEN.generate(bond, CAL)
    assert flows[0].accrual_end == date(2024, 6, 1)  # a Saturday
    assert flows[0].payment_date == date(2024, 5, 31)  # rolled back to Friday

    ctx = ValuationContext.create(valuation_date=date(2024, 5, 31))
    result = PRICER.price(bond, flows, ctx, FlatYield(Decimal("0.06")))
    assert result.accrued_interest == Decimal(0)


def test_higher_yield_than_coupon_prices_below_par():
    bond = make_bond()
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    result = PRICER.price(bond, flows, ctx, FlatYield(Decimal("0.08")))
    assert result.dirty_price < Decimal(100)


def test_lower_yield_than_coupon_prices_above_par():
    bond = make_bond()
    flows = GEN.generate(bond, CAL)
    ctx = ValuationContext.create(valuation_date=bond.issue_date)
    result = PRICER.price(bond, flows, ctx, FlatYield(Decimal("0.04")))
    assert result.dirty_price > Decimal(100)
