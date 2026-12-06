from datetime import date, timedelta
from decimal import Decimal

from hypothesis import strategies as st

from bond_engine.bond.models import (
    Bond,
    BusinessDayConvention,
    CouponFrequency,
    DayCountConvention,
)


def make_bond(**overrides):
    defaults = dict(
        bond_id="BOND-1",
        issuer="Acme Corp",
        currency="USD",
        face_value=Decimal(100),
        coupon_rate=Decimal("0.06"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2024, 1, 1),
        maturity_date=date(2029, 1, 1),
        day_count_convention=DayCountConvention.THIRTY_360_BOND,
        business_day_convention=BusinessDayConvention.NONE,
    )
    defaults.update(overrides)
    return Bond(**defaults)


@st.composite
def valid_bonds(draw):
    issue = draw(st.dates(min_value=date(2000, 1, 1), max_value=date(2040, 1, 1)))
    gap_days = draw(st.integers(min_value=1, max_value=3650))
    maturity = issue + timedelta(days=gap_days)
    frequency = draw(
        st.sampled_from(
            [
                CouponFrequency.ANNUAL,
                CouponFrequency.SEMI_ANNUAL,
                CouponFrequency.QUARTERLY,
                CouponFrequency.MONTHLY,
                CouponFrequency.ZERO_COUPON,
            ]
        )
    )
    coupon_rate = Decimal(0) if frequency == CouponFrequency.ZERO_COUPON else draw(
        st.decimals(min_value="0", max_value="0.20", places=4)
    )
    convention = draw(
        st.sampled_from(
            [
                DayCountConvention.ACT_360,
                DayCountConvention.ACT_365F,
                DayCountConvention.THIRTY_360_BOND,
                DayCountConvention.THIRTY_E_360,
                DayCountConvention.ACT_ACT_ICMA,
            ]
        )
    )
    bd_convention = draw(
        st.sampled_from(
            [
                BusinessDayConvention.NONE,
                BusinessDayConvention.FOLLOWING,
                BusinessDayConvention.MODIFIED_FOLLOWING,
                BusinessDayConvention.PRECEDING,
            ]
        )
    )
    redemption = draw(st.decimals(min_value="50", max_value="150", places=2))
    return Bond(
        bond_id="PROP-BOND",
        issuer="Property Test Issuer",
        currency="USD",
        face_value=Decimal(100),
        coupon_rate=coupon_rate,
        coupon_frequency=frequency,
        issue_date=issue,
        maturity_date=maturity,
        day_count_convention=convention,
        business_day_convention=bd_convention,
        redemption_value=redemption,
    )
