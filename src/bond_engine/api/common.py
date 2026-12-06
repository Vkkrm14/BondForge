"""Shared request parsing and response serialization for the CLI and the web API.

Both interfaces sit on top of the same engine calls and must accept/produce the
exact same JSON shapes -- this module is the single place that does the
dict-to-domain-object and domain-object-to-JSON conversions, so the two
front ends can never silently drift apart.
"""

from __future__ import annotations

import dataclasses
from datetime import date
from decimal import Decimal
from typing import Any

from bond_engine.bond.models import (
    Bond,
    BusinessDayConvention,
    CouponFrequency,
    DayCountConvention,
)
from bond_engine.calendar.business_day import BusinessDayCalendar
from bond_engine.market_data.models import FlatYield, ValuationContext


def sanitize(obj: Any) -> Any:
    """Recursively convert Decimal/date/dataclasses into JSON-safe values.

    Decimal becomes a string (never a float) so no precision is lost in transit --
    the caller is responsible for parsing it back into a Decimal if it needs to
    compute with it further.
    """
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, date):
        return obj.isoformat()
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        return sanitize(dataclasses.asdict(obj))
    if isinstance(obj, dict):
        return {
            (k if isinstance(k, str) else sanitize(k)): sanitize(v)
            for k, v in obj.items()
        }
    if isinstance(obj, (list, tuple)):
        return [sanitize(v) for v in obj]
    return obj


def bond_from_dict(data: dict[str, Any]) -> Bond:
    return Bond(
        bond_id=data["bond_id"],
        issuer=data["issuer"],
        currency=data["currency"],
        face_value=Decimal(str(data["face_value"])),
        coupon_rate=Decimal(str(data["coupon_rate"])),
        coupon_frequency=CouponFrequency[data["coupon_frequency"]],
        issue_date=date.fromisoformat(data["issue_date"]),
        maturity_date=date.fromisoformat(data["maturity_date"]),
        day_count_convention=DayCountConvention[data["day_count_convention"]],
        business_day_convention=BusinessDayConvention[data["business_day_convention"]],
        redemption_value=Decimal(str(data.get("redemption_value", 100))),
        first_coupon_date=(
            date.fromisoformat(data["first_coupon_date"])
            if data.get("first_coupon_date")
            else None
        ),
        calendar_id=data.get("calendar_id", "default"),
    )


def market_context_from_dict(data: dict[str, Any]) -> tuple[ValuationContext, FlatYield]:
    ctx = ValuationContext.create(
        valuation_date=date.fromisoformat(data["valuation_date"]),
        settlement_date=(
            date.fromisoformat(data["settlement_date"])
            if data.get("settlement_date")
            else None
        ),
        compounding_frequency=data.get("compounding_frequency"),
    )
    flat_yield = FlatYield(Decimal(str(data["flat_yield"])))
    return ctx, flat_yield


def calendar_from_dict(data: dict[str, Any], bonds: list[Bond]) -> BusinessDayCalendar:
    """Build the pricing calendar for a request.

    If the market JSON names a `holiday_market` (currently only `"US"` is
    bundled), returns a rule-based calendar spanning every bond's
    issue-to-maturity range plus the valuation date -- still fully
    deterministic, just generated instead of hand-typed. Otherwise returns
    the explicit-holidays-only default (unchanged behavior: no bundled
    calendar unless one is asked for).
    """
    holiday_market = data.get("holiday_market")
    if holiday_market is None:
        return BusinessDayCalendar()
    years = [date.fromisoformat(data["valuation_date"]).year]
    for bond in bonds:
        years.append(bond.issue_date.year)
        years.append(bond.maturity_date.year)
    return BusinessDayCalendar.for_market(holiday_market, min(years), max(years))
