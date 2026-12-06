from datetime import date
from decimal import Decimal

import pytest
from hypothesis import given, settings, strategies as st

from bond_engine.market_data.curve_bootstrap import CurveBootstrapper, CurveInstrument

VALUATION_DATE = date(2021, 1, 1)  # not a leap year; next two Jan-1s give exact year fractions


def test_single_deposit_bootstraps_to_the_expected_zero_rate():
    # Input: 1Y deposit at 3% simple, ACT/365F (t=365/365=1.0 exactly).
    # Expected (independently, from the money-market convention DF=1/(1+r*t),
    # not from CurveBootstrapper): DF = 1/1.03; at m=1 compounding and t=1,
    # the implied periodic zero rate collapses to exactly the deposit rate.
    bootstrapper = CurveBootstrapper(compounding=1)
    curve = bootstrapper.bootstrap(
        VALUATION_DATE,
        [CurveInstrument(tenor_date=date(2022, 1, 1), rate=Decimal("0.03"), instrument_type="DEPOSIT")],
    )
    assert curve.zero_rates == [Decimal("0.03")]

    expected_df = Decimal(1) / (Decimal(1) + Decimal("0.03") * Decimal(1))
    actual_df = curve.discount_factor(Decimal(1), compounding=1, as_of=date(2022, 1, 1))
    assert abs(actual_df - expected_df) < Decimal("1e-30")


def test_deposit_plus_par_swap_matches_hand_derived_par_equation():
    # Input: 1Y deposit at 3%, then a 2Y annual par swap at 4% (both ACT/365F,
    # m=1 compounding). Expected DF(2Y) computed independently here via the
    # textbook par-bootstrap equation:
    #   100 = coupon*DF(1Y) + (100+coupon)*DF(2Y)  =>  DF(2Y) = (1-c*DF1)/(1+c)
    # using DF(1Y)=1/1.03 from the deposit leg (not from CurveBootstrapper).
    df1 = Decimal(1) / Decimal("1.03")
    coupon = Decimal("0.04")
    expected_df2 = (Decimal(1) - coupon * df1) / (Decimal(1) + coupon)

    bootstrapper = CurveBootstrapper(compounding=1)
    curve = bootstrapper.bootstrap(
        VALUATION_DATE,
        [
            CurveInstrument(tenor_date=date(2022, 1, 1), rate=Decimal("0.03"), instrument_type="DEPOSIT"),
            CurveInstrument(
                tenor_date=date(2023, 1, 1),
                rate=Decimal("0.04"),
                instrument_type="PAR_SWAP",
                frequency=1,
            ),
        ],
    )
    actual_df2 = curve.discount_factor(Decimal(2), compounding=1, as_of=date(2023, 1, 1))
    assert abs(actual_df2 - expected_df2) < Decimal("1e-20")


def test_bootstrap_rejects_empty_instrument_list():
    with pytest.raises(ValueError, match="at least one instrument"):
        CurveBootstrapper().bootstrap(VALUATION_DATE, [])


def test_bootstrap_rejects_tenor_not_after_valuation_date():
    with pytest.raises(ValueError, match="after valuation_date"):
        CurveBootstrapper().bootstrap(
            VALUATION_DATE,
            [CurveInstrument(tenor_date=VALUATION_DATE, rate=Decimal("0.03"), instrument_type="DEPOSIT")],
        )


def test_bootstrap_rejects_duplicate_tenors():
    with pytest.raises(ValueError, match="unique"):
        CurveBootstrapper().bootstrap(
            VALUATION_DATE,
            [
                CurveInstrument(tenor_date=date(2022, 1, 1), rate=Decimal("0.03"), instrument_type="DEPOSIT"),
                CurveInstrument(tenor_date=date(2022, 1, 1), rate=Decimal("0.04"), instrument_type="DEPOSIT"),
            ],
        )


def test_bootstrap_rejects_unsupported_instrument_type():
    with pytest.raises(ValueError, match="Unsupported instrument_type"):
        CurveBootstrapper().bootstrap(
            VALUATION_DATE,
            [CurveInstrument(tenor_date=date(2022, 1, 1), rate=Decimal("0.03"), instrument_type="BOND")],  # type: ignore[arg-type]
        )


def test_par_swap_off_cycle_tenor_is_rejected():
    with pytest.raises(ValueError, match="whole number of coupon periods"):
        CurveBootstrapper().bootstrap(
            VALUATION_DATE,
            [
                CurveInstrument(
                    tenor_date=date(2022, 7, 1),  # 1.5Y, not a whole annual period
                    rate=Decimal("0.03"),
                    instrument_type="PAR_SWAP",
                    frequency=1,
                )
            ],
        )


def test_par_swap_as_first_instrument_with_interior_coupons_needs_an_anchor():
    with pytest.raises(ValueError, match="already-bootstrapped"):
        CurveBootstrapper().bootstrap(
            VALUATION_DATE,
            [
                CurveInstrument(
                    tenor_date=date(2023, 1, 1),  # 2Y, needs a 1Y coupon DF first
                    rate=Decimal("0.04"),
                    instrument_type="PAR_SWAP",
                    frequency=1,
                )
            ],
        )


def test_par_swap_as_sole_single_period_instrument_needs_no_anchor():
    # A 1-period par swap has no interior coupon dates, so it can bootstrap
    # standalone -- equivalent to a par bond maturing at its first coupon.
    curve = CurveBootstrapper(compounding=1).bootstrap(
        VALUATION_DATE,
        [
            CurveInstrument(
                tenor_date=date(2022, 1, 1),
                rate=Decimal("0.05"),
                instrument_type="PAR_SWAP",
                frequency=1,
            )
        ],
    )
    df = curve.discount_factor(Decimal(1), compounding=1, as_of=date(2022, 1, 1))
    expected_df = Decimal(1) / (Decimal(1) + Decimal("0.05"))
    assert abs(df - expected_df) < Decimal("1e-30")


def test_unsupported_frequency_is_rejected():
    with pytest.raises(ValueError, match="frequency must be one of"):
        CurveBootstrapper().bootstrap(
            VALUATION_DATE,
            [
                CurveInstrument(
                    tenor_date=date(2022, 1, 1),
                    rate=Decimal("0.05"),
                    instrument_type="PAR_SWAP",
                    frequency=5,
                )
            ],
        )


# --- Property-based round-trip: the curve must reprice every instrument it was built from ---


@given(
    deposit_rate=st.decimals(min_value="-0.02", max_value="0.15", places=4),
    swap_rate=st.decimals(min_value="-0.02", max_value="0.15", places=4),
)
@settings(max_examples=100)
def test_bootstrapped_curve_reprices_the_par_swap_back_to_par(deposit_rate, swap_rate):
    deposit_rate, swap_rate = Decimal(deposit_rate), Decimal(swap_rate)
    bootstrapper = CurveBootstrapper(compounding=1)
    curve = bootstrapper.bootstrap(
        VALUATION_DATE,
        [
            CurveInstrument(tenor_date=date(2022, 1, 1), rate=deposit_rate, instrument_type="DEPOSIT"),
            CurveInstrument(
                tenor_date=date(2023, 1, 1), rate=swap_rate, instrument_type="PAR_SWAP", frequency=1
            ),
        ],
    )
    df1 = curve.discount_factor(Decimal(1), compounding=1, as_of=date(2022, 1, 1))
    df2 = curve.discount_factor(Decimal(2), compounding=1, as_of=date(2023, 1, 1))
    reprice = swap_rate * Decimal(100) * df1 + (Decimal(1) + swap_rate) * Decimal(100) * df2
    assert abs(reprice - Decimal(100)) < Decimal("1e-15")


@given(deposit_rate=st.decimals(min_value="-0.02", max_value="0.20", places=4))
@settings(max_examples=50)
def test_bootstrapped_deposit_reprices_to_its_own_maturity_value(deposit_rate):
    deposit_rate = Decimal(deposit_rate)
    curve = CurveBootstrapper(compounding=1).bootstrap(
        VALUATION_DATE,
        [CurveInstrument(tenor_date=date(2022, 1, 1), rate=deposit_rate, instrument_type="DEPOSIT")],
    )
    df = curve.discount_factor(Decimal(1), compounding=1, as_of=date(2022, 1, 1))
    maturity_value = Decimal(100) * (Decimal(1) + deposit_rate)
    pv_today = maturity_value * df
    assert abs(pv_today - Decimal(100)) < Decimal("1e-15")
