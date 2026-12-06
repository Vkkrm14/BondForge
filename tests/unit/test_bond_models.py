from datetime import date
from decimal import Decimal

import pytest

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
        coupon_rate=Decimal("0.05"),
        coupon_frequency=CouponFrequency.SEMI_ANNUAL,
        issue_date=date(2024, 1, 1),
        maturity_date=date(2029, 1, 1),
        day_count_convention=DayCountConvention.THIRTY_360_BOND,
        business_day_convention=BusinessDayConvention.MODIFIED_FOLLOWING,
    )
    defaults.update(overrides)
    return Bond(**defaults)


def test_valid_bond_constructs():
    bond = make_bond()
    assert bond.bond_id == "BOND-1"
    assert bond.redemption_value == Decimal(100)


def test_bond_is_frozen():
    bond = make_bond()
    with pytest.raises(AttributeError):
        bond.face_value = Decimal(200)


def test_empty_bond_id_rejected():
    with pytest.raises(ValueError, match="bond_id"):
        make_bond(bond_id="")


def test_invalid_currency_code_rejected():
    with pytest.raises(ValueError, match="currency"):
        make_bond(currency="US")


def test_non_positive_face_value_rejected():
    with pytest.raises(ValueError, match="face_value"):
        make_bond(face_value=Decimal(0))


def test_negative_coupon_rate_rejected():
    with pytest.raises(ValueError, match="coupon_rate"):
        make_bond(coupon_rate=Decimal("-0.01"))


def test_maturity_before_issue_rejected():
    with pytest.raises(ValueError, match="maturity_date"):
        make_bond(issue_date=date(2029, 1, 1), maturity_date=date(2024, 1, 1))


def test_maturity_equal_issue_rejected():
    with pytest.raises(ValueError, match="maturity_date"):
        make_bond(issue_date=date(2024, 1, 1), maturity_date=date(2024, 1, 1))


def test_zero_coupon_bond_requires_zero_rate():
    with pytest.raises(ValueError, match="ZERO_COUPON"):
        make_bond(coupon_frequency=CouponFrequency.ZERO_COUPON, coupon_rate=Decimal("0.05"))


def test_zero_coupon_bond_with_zero_rate_is_valid():
    bond = make_bond(coupon_frequency=CouponFrequency.ZERO_COUPON, coupon_rate=Decimal(0))
    assert bond.coupon_frequency == CouponFrequency.ZERO_COUPON


def test_first_coupon_date_out_of_range_rejected():
    with pytest.raises(ValueError, match="first_coupon_date"):
        make_bond(first_coupon_date=date(2023, 6, 1))


def test_first_coupon_date_in_range_is_valid():
    bond = make_bond(first_coupon_date=date(2024, 7, 1))
    assert bond.first_coupon_date == date(2024, 7, 1)
