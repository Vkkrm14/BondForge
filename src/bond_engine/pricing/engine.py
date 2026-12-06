from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Callable

from bond_engine.bond.models import Bond, CouponFrequency, DayCountConvention
from bond_engine.conventions.day_count import get_calculator
from bond_engine.market_data.models import DiscountCurve, FlatYield, ValuationContext
from bond_engine.schedule.generator import CashFlow

YieldOrCurve = FlatYield | DiscountCurve


@dataclass
class DiscountFactorCache:
    """Memoizes discount factors across bonds that share one market snapshot.

    Keyed on the yield/curve object's identity (not value) -- this cache must
    never be reused across two different market snapshots, since that would
    silently mix discounting assumptions and break determinism.
    """

    _store: dict[tuple, Decimal] = field(default_factory=dict)
    hits: int = 0
    misses: int = 0

    def get_or_compute(self, key: tuple, compute: Callable[[], Decimal]) -> Decimal:
        if key in self._store:
            self.hits += 1
            return self._store[key]
        value = compute()
        self._store[key] = value
        self.misses += 1
        return value


@dataclass(frozen=True)
class PricingResult:
    bond_id: str
    valuation_date: date
    settlement_date: date
    dirty_price: Decimal
    clean_price: Decimal
    accrued_interest: Decimal
    accrued_fraction: Decimal
    discount_factors: dict[date, Decimal]
    cash_flows_pv: list[tuple[date, Decimal]]
    settlement_value: Decimal
    currency: str
    methodology_notes: list[str]


def year_fraction_from_settlement(
    bond: Bond, settlement: date, target: date, cash_flows: list[CashFlow]
) -> Decimal:
    calc = get_calculator(bond.day_count_convention)
    if bond.day_count_convention != DayCountConvention.ACT_ACT_ICMA:
        return calc.year_fraction(settlement, target)

    # ACT/ACT ICMA's year fraction is only meaningful *within* one coupon
    # reference period. Discounting a cash flow `n` periods away from settlement
    # is the fractional stub remaining in the current period, plus `n-1` whole
    # periods (each worth exactly 1/frequency by the convention's own definition).
    # Passing (settlement, target) as both the measurement AND the period context
    # (as this function used to) makes period_days == accrual_days always, which
    # collapses the result to exactly 1.0 regardless of the cash flow's real date.
    m = int(bond.coupon_frequency) if bond.coupon_frequency else 1
    current_index = next(
        (i for i, cf in enumerate(cash_flows) if cf.payment_date > settlement), None
    )
    if current_index is None:
        raise ValueError(
            f"settlement_date ({settlement}) is on or after the bond's final "
            f"cash flow; cannot compute an ACT/ACT ICMA year fraction"
        )
    target_index = next(
        (i for i, cf in enumerate(cash_flows) if cf.payment_date == target), None
    )
    if target_index is None:
        raise ValueError(
            f"target date ({target}) does not match any cash flow's payment_date; "
            f"ACT/ACT ICMA year fractions must be computed per scheduled cash flow"
        )
    current_period = cash_flows[current_index]
    stub_fraction = calc.year_fraction(
        settlement,
        current_period.accrual_end,
        period_start=current_period.accrual_start,
        period_end=current_period.accrual_end,
        frequency=m,
    )
    whole_periods = target_index - current_index
    return stub_fraction + Decimal(whole_periods) / Decimal(m)


def compounding_frequency_for(bond: Bond, ctx: ValuationContext) -> int:
    if ctx.compounding_frequency is not None:
        return ctx.compounding_frequency
    if bond.coupon_frequency == CouponFrequency.ZERO_COUPON:
        return 1
    return int(bond.coupon_frequency)


def _discount_factor(
    yield_or_curve: YieldOrCurve,
    t: Decimal,
    compounding: int,
    payment_date: date,
    cache: DiscountFactorCache | None = None,
) -> Decimal:
    # `payment_date` is the cash flow's own date -- a DiscountCurve must sample
    # its zero rate there, not at settlement, or every cash flow on the bond
    # would be discounted at the curve's short-end rate regardless of tenor.
    def compute() -> Decimal:
        if isinstance(yield_or_curve, DiscountCurve):
            return yield_or_curve.discount_factor(t, compounding, as_of=payment_date)
        return yield_or_curve.discount_factor(t, compounding)

    if cache is None:
        return compute()
    key = (id(yield_or_curve), compounding, payment_date, t)
    return cache.get_or_compute(key, compute)


def _accrued_interest(
    bond: Bond, cash_flows: list[CashFlow], settlement: date
) -> tuple[Decimal, Decimal]:
    # Select the "current" accruing period by the same criterion the pricing
    # loop uses to decide a cash flow is still outstanding (payment_date, not
    # the unadjusted accrual_end). Under PRECEDING/MODIFIED_FOLLOWING a coupon's
    # payment_date can roll before its accrual_end; picking the period by
    # accrual_end alone could select a period whose cash flow was already paid
    # and excluded from dirty_price, double-counting or omitting its accrual.
    current_period = next(
        (cf for cf in cash_flows if cf.payment_date > settlement), None
    )
    if current_period is None:
        raise ValueError(
            f"settlement_date ({settlement}) is on or after the bond's final "
            f"cash flow ({cash_flows[-1].accrual_end}); cannot price a matured bond"
        )
    calc = get_calculator(bond.day_count_convention)
    if bond.day_count_convention == DayCountConvention.ACT_ACT_ICMA:
        elapsed = calc.year_fraction(
            current_period.accrual_start,
            settlement,
            period_start=current_period.accrual_start,
            period_end=current_period.accrual_end,
            frequency=int(bond.coupon_frequency) if bond.coupon_frequency else 1,
        )
    else:
        elapsed = calc.year_fraction(current_period.accrual_start, settlement)
    # A business-day roll can, in rare cases, select a period whose scheduled
    # accrual_start is still after settlement (settlement sits in the gap
    # between an adjusted-early payment and its own unadjusted accrual_end) --
    # floor at zero rather than report negative accrued interest.
    elapsed = max(elapsed, Decimal(0))
    full_period = current_period.period_fraction
    if full_period == 0:
        accrued_fraction = Decimal(0)
    else:
        accrued_fraction = elapsed / full_period
    accrued_interest = current_period.coupon_amount * accrued_fraction
    return accrued_interest, accrued_fraction


class DiscountedCashFlowPricer:
    def price(
        self,
        bond: Bond,
        cash_flows: list[CashFlow],
        ctx: ValuationContext,
        yield_or_curve: YieldOrCurve,
        cache: DiscountFactorCache | None = None,
    ) -> PricingResult:
        notes = list(ctx.warnings)
        compounding = compounding_frequency_for(bond, ctx)
        notes.append(f"compounding_frequency used: {compounding}")
        notes.append(f"day_count_convention: {bond.day_count_convention.value}")

        discount_factors: dict[date, Decimal] = {}
        cash_flows_pv: list[tuple[date, Decimal]] = []
        dirty_price = Decimal(0)
        for cf in cash_flows:
            if cf.payment_date <= ctx.settlement_date:
                continue
            t = year_fraction_from_settlement(
                bond, ctx.settlement_date, cf.payment_date, cash_flows
            )
            df = _discount_factor(yield_or_curve, t, compounding, cf.payment_date, cache)
            discount_factors[cf.payment_date] = df
            pv = cf.total_amount * df
            cash_flows_pv.append((cf.payment_date, pv))
            dirty_price += pv

        if not cash_flows_pv:
            raise ValueError(
                f"No cash flow has a payment_date after settlement_date "
                f"({ctx.settlement_date}); there is nothing left to price. This can "
                f"happen for a near-matured bond, or when a business-day adjustment "
                f"moves the final payment date on or before settlement."
            )

        accrued_interest, accrued_fraction = _accrued_interest(
            bond, cash_flows, ctx.settlement_date
        )
        clean_price = dirty_price - accrued_interest
        notes.append(
            "prices are expressed in absolute currency units for this bond's "
            "actual face_value, not a per-100-face market quote"
        )

        return PricingResult(
            bond_id=bond.bond_id,
            valuation_date=ctx.valuation_date,
            settlement_date=ctx.settlement_date,
            dirty_price=dirty_price,
            clean_price=clean_price,
            accrued_interest=accrued_interest,
            accrued_fraction=accrued_fraction,
            discount_factors=discount_factors,
            cash_flows_pv=cash_flows_pv,
            settlement_value=dirty_price,
            currency=bond.currency,
            methodology_notes=notes,
        )
