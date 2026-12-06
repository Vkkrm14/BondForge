from datetime import date
from decimal import Decimal

from hypothesis import given

from bond_engine.bond.models import BusinessDayConvention, CouponFrequency, DayCountConvention
from bond_engine.calendar.business_day import BusinessDayCalendar
from bond_engine.schedule.generator import ScheduleGenerator

from .conftest import make_bond, valid_bonds

CAL = BusinessDayCalendar()
GEN = ScheduleGenerator()


def test_regular_semiannual_schedule_has_no_stubs():
    bond = make_bond()  # 5-year, semiannual -> exactly 10 periods
    flows = GEN.generate(bond, CAL)
    assert len(flows) == 10
    assert all(not f.is_stub for f in flows)
    assert [f.accrual_end for f in flows] == [
        date(2024, 7, 1), date(2025, 1, 1), date(2025, 7, 1), date(2026, 1, 1),
        date(2026, 7, 1), date(2027, 1, 1), date(2027, 7, 1), date(2028, 1, 1),
        date(2028, 7, 1), date(2029, 1, 1),
    ]
    assert flows[-1].accrual_end == bond.maturity_date
    assert flows[-1].cash_flow_type == "COUPON_AND_REDEMPTION"
    assert flows[-1].principal_amount == bond.redemption_value
    for f in flows[:-1]:
        assert f.cash_flow_type == "COUPON"
        assert f.principal_amount == Decimal(0)
    # 30/360 Bond Basis: each regular 6-month period is exactly 0.5
    assert all(f.period_fraction == Decimal("0.5") for f in flows)
    # coupon per period = 100 * 0.06 * 0.5 = 3.00
    assert all(f.coupon_amount == Decimal("3.00") for f in flows)


def test_zero_coupon_bond_has_single_redemption_cash_flow():
    bond = make_bond(
        coupon_frequency=CouponFrequency.ZERO_COUPON,
        coupon_rate=Decimal(0),
        maturity_date=date(2026, 1, 1),
    )
    flows = GEN.generate(bond, CAL)
    assert len(flows) == 1
    flow = flows[0]
    assert flow.cash_flow_type == "REDEMPTION"
    assert flow.coupon_amount == Decimal(0)
    assert flow.principal_amount == bond.redemption_value
    assert flow.accrual_start == bond.issue_date
    assert flow.accrual_end == bond.maturity_date


def test_short_first_stub_when_life_not_a_multiple_of_period():
    # Jan 1 2024 -> Oct 1 2025, semiannual (6-month periods): backward from maturity
    # gives Apr1'24, Oct1'24, Apr1'25, Oct1'25 -> first period Jan1'24-Apr1'24 is a
    # short (3-month) stub since the regular 6-month lookback from Apr1'24 is Oct1'23.
    bond = make_bond(maturity_date=date(2025, 10, 1))
    flows = GEN.generate(bond, CAL)
    ends = [f.accrual_end for f in flows]
    assert ends == [date(2024, 4, 1), date(2024, 10, 1), date(2025, 4, 1), date(2025, 10, 1)]
    assert flows[0].is_stub is True
    assert flows[0].accrual_start == date(2024, 1, 1)
    assert all(not f.is_stub for f in flows[1:])


def test_act_act_icma_short_stub_coupon_is_prorated_below_a_full_period():
    """Regression test: _period_fraction used to pass (start, end) as both the
    measurement AND the period context for ACT_ACT_ICMA, which made every period
    -- including short stubs -- collapse to exactly 1/frequency. A genuine short
    first stub must come out *below* 1/frequency, not equal to it."""
    bond = make_bond(
        day_count_convention=DayCountConvention.ACT_ACT_ICMA,
        maturity_date=date(2025, 10, 1),  # same short-first-stub shape as above
    )
    flows = GEN.generate(bond, CAL)
    assert flows[0].is_stub is True
    full_period_fraction = Decimal(1) / Decimal(2)  # SEMI_ANNUAL
    assert flows[0].period_fraction < full_period_fraction
    # Regular (non-stub) periods are still exactly 1/frequency.
    assert all(f.period_fraction == full_period_fraction for f in flows[1:])
    # The stub coupon must be smaller than a full-period coupon as a result.
    full_period_coupon = bond.face_value * bond.coupon_rate * full_period_fraction
    assert flows[0].coupon_amount < full_period_coupon


def test_explicit_first_coupon_date_overrides_backward_generation():
    bond = make_bond(
        maturity_date=date(2026, 1, 1),  # 2 years, semiannual -> 4 regular periods
        first_coupon_date=date(2024, 5, 1),  # irregular long-ish first coupon
    )
    flows = GEN.generate(bond, CAL)
    assert flows[0].accrual_end == date(2024, 5, 1)
    assert flows[0].is_stub is True
    assert flows[-1].accrual_end == bond.maturity_date


def test_business_day_adjustment_applied_to_payment_date_not_accrual_end():
    # Jan 1 2024 -> Jun 1 2024 is a Saturday; FOLLOWING should push the paid date
    # to Monday Jun 3 while leaving the accrual boundary (schedule date) untouched.
    bond = make_bond(
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        maturity_date=date(2024, 6, 1),
        business_day_convention=BusinessDayConvention.FOLLOWING,
    )
    flows = GEN.generate(bond, CAL)
    assert flows[-1].accrual_end == date(2024, 6, 1)
    assert flows[-1].payment_date == date(2024, 6, 3)


# --- Property-based invariants ---


@given(bond=valid_bonds())
def test_accrual_end_dates_strictly_increasing_and_end_at_maturity(bond):
    flows = GEN.generate(bond, CAL)
    ends = [f.accrual_end for f in flows]
    assert ends == sorted(set(ends))
    assert len(ends) == len(set(ends))
    assert flows[-1].accrual_end == bond.maturity_date


@given(bond=valid_bonds())
def test_sum_of_principal_payments_equals_redemption_value(bond):
    flows = GEN.generate(bond, CAL)
    total_principal = sum((f.principal_amount for f in flows), Decimal(0))
    assert total_principal == bond.redemption_value


@given(bond=valid_bonds())
def test_only_last_cash_flow_carries_principal(bond):
    flows = GEN.generate(bond, CAL)
    for f in flows[:-1]:
        assert f.principal_amount == Decimal(0)
    assert flows[-1].principal_amount == bond.redemption_value
