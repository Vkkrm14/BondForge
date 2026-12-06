from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum, IntEnum


class DayCountConvention(Enum):
    ACT_ACT_ICMA = "ACT_ACT_ICMA"
    ACT_360 = "ACT_360"
    ACT_365F = "ACT_365F"
    THIRTY_360_BOND = "THIRTY_360_BOND"
    THIRTY_E_360 = "THIRTY_E_360"


class BusinessDayConvention(Enum):
    FOLLOWING = "FOLLOWING"
    MODIFIED_FOLLOWING = "MODIFIED_FOLLOWING"
    PRECEDING = "PRECEDING"
    NONE = "NONE"


class CouponFrequency(IntEnum):
    ZERO_COUPON = 0
    ANNUAL = 1
    SEMI_ANNUAL = 2
    QUARTERLY = 4
    MONTHLY = 12


@dataclass(frozen=True)
class Bond:
    bond_id: str
    issuer: str
    currency: str
    face_value: Decimal
    coupon_rate: Decimal
    coupon_frequency: CouponFrequency
    issue_date: date
    maturity_date: date
    day_count_convention: DayCountConvention
    business_day_convention: BusinessDayConvention
    redemption_value: Decimal = field(default=Decimal(100))
    first_coupon_date: date | None = None
    calendar_id: str = "default"

    def __post_init__(self) -> None:
        if not self.bond_id:
            raise ValueError("bond_id must be a non-empty string")
        if len(self.currency) != 3:
            raise ValueError(f"currency must be a 3-letter ISO code, got {self.currency!r}")
        if self.face_value <= 0:
            raise ValueError(f"face_value must be positive, got {self.face_value}")
        if self.coupon_rate < 0:
            raise ValueError(f"coupon_rate must be non-negative, got {self.coupon_rate}")
        if self.redemption_value <= 0:
            raise ValueError(f"redemption_value must be positive, got {self.redemption_value}")
        if self.maturity_date <= self.issue_date:
            raise ValueError(
                f"maturity_date ({self.maturity_date}) must be after issue_date ({self.issue_date})"
            )
        if self.coupon_frequency == CouponFrequency.ZERO_COUPON and self.coupon_rate != 0:
            raise ValueError("ZERO_COUPON frequency requires coupon_rate == 0")
        if self.first_coupon_date is not None:
            if not (self.issue_date < self.first_coupon_date <= self.maturity_date):
                raise ValueError(
                    "first_coupon_date must fall strictly after issue_date "
                    "and on or before maturity_date"
                )
