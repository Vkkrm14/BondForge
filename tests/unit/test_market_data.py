from datetime import date
from decimal import Decimal

import pytest

from bond_engine.market_data.models import DiscountCurve, FlatYield, ValuationContext


def test_valuation_context_create_without_settlement_warns():
    ctx = ValuationContext.create(valuation_date=date(2024, 1, 1))
    assert ctx.settlement_date == date(2024, 1, 1)
    assert "settlement_date not provided" in ctx.warnings[0]


def test_valuation_context_create_with_settlement_has_no_warning():
    ctx = ValuationContext.create(
        valuation_date=date(2024, 1, 1), settlement_date=date(2024, 1, 3)
    )
    assert ctx.settlement_date == date(2024, 1, 3)
    assert ctx.warnings == []


def test_flat_yield_discount_factor_at_zero_time_is_one():
    fy = FlatYield(Decimal("0.05"))
    assert fy.discount_factor(Decimal(0), compounding=2) == Decimal(1)


def test_flat_yield_discount_factor_known_value():
    # DF = (1 + 0.04/2)^(-2*1) = 1.02^-2
    fy = FlatYield(Decimal("0.04"))
    df = fy.discount_factor(Decimal(1), compounding=2)
    expected = (Decimal(1) + Decimal("0.02")) ** Decimal(-2)
    assert df == expected


def test_flat_yield_rejects_non_positive_base():
    fy = FlatYield(Decimal("-10"))
    with pytest.raises(ValueError, match="positive"):
        fy.discount_factor(Decimal(1), compounding=1)


def test_discount_curve_rejects_mismatched_lengths():
    with pytest.raises(ValueError, match="same length"):
        DiscountCurve(tenor_dates=[date(2024, 1, 1)], zero_rates=[Decimal("0.01"), Decimal("0.02")])


def test_discount_curve_rejects_unsorted_dates():
    with pytest.raises(ValueError, match="sorted"):
        DiscountCurve(
            tenor_dates=[date(2025, 1, 1), date(2024, 1, 1)],
            zero_rates=[Decimal("0.01"), Decimal("0.02")],
        )


def test_discount_curve_linear_interpolation_midpoint():
    curve = DiscountCurve(
        tenor_dates=[date(2024, 1, 1), date(2026, 1, 1)],
        zero_rates=[Decimal("0.02"), Decimal("0.04")],
    )
    mid_rate = curve.zero_rate_for(date(2025, 1, 1))
    assert abs(mid_rate - Decimal("0.03")) < Decimal("0.001")


def test_discount_curve_flat_extrapolation_before_first_tenor():
    curve = DiscountCurve(
        tenor_dates=[date(2024, 1, 1), date(2026, 1, 1)],
        zero_rates=[Decimal("0.02"), Decimal("0.04")],
    )
    assert curve.zero_rate_for(date(2020, 1, 1)) == Decimal("0.02")


def test_discount_curve_flat_extrapolation_after_last_tenor():
    curve = DiscountCurve(
        tenor_dates=[date(2024, 1, 1), date(2026, 1, 1)],
        zero_rates=[Decimal("0.02"), Decimal("0.04")],
    )
    assert curve.zero_rate_for(date(2030, 1, 1)) == Decimal("0.04")
