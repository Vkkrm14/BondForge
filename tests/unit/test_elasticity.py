from decimal import Decimal

import pytest

from bond_engine.demand.elasticity import (
    DemandPoint,
    compute_price_elasticity,
    generate_synthetic_demand_curve,
)


def test_demand_point_rejects_non_synthetic_label():
    with pytest.raises(ValueError, match="synthetic"):
        DemandPoint(price=Decimal(10), quantity=Decimal(100), label="real_market_data")


def test_demand_point_rejects_non_positive_price():
    with pytest.raises(ValueError, match="price"):
        DemandPoint(price=Decimal(0), quantity=Decimal(100))


def test_demand_point_rejects_negative_quantity():
    with pytest.raises(ValueError, match="quantity"):
        DemandPoint(price=Decimal(10), quantity=Decimal(-1))


def test_synthetic_curve_is_downward_sloping_for_negative_elasticity_hint():
    curve = generate_synthetic_demand_curve(
        base_price=Decimal(100),
        base_quantity=Decimal(1000),
        price_points=[Decimal(90), Decimal(100), Decimal(110)],
        elasticity_hint=Decimal("-1.5"),
    )
    assert curve[0].quantity > curve[1].quantity > curve[2].quantity
    assert all(p.label == "synthetic" for p in curve)


def test_arc_elasticity_approximates_constant_elasticity_hint_for_small_changes():
    curve = generate_synthetic_demand_curve(
        base_price=Decimal(100),
        base_quantity=Decimal(1000),
        price_points=[Decimal(100), Decimal("100.1")],
        elasticity_hint=Decimal("-1.5"),
    )
    result = compute_price_elasticity(curve[0], curve[1])
    assert abs(result.price_elasticity - Decimal("-1.5")) < Decimal("0.01")
    assert result.interpretation == "elastic"
    assert result.data_source == "synthetic_demo_data"
    assert result.method == "arc_midpoint"


def test_elastic_interpretation():
    initial = DemandPoint(price=Decimal(10), quantity=Decimal(100))
    final = DemandPoint(price=Decimal(11), quantity=Decimal(80))
    result = compute_price_elasticity(initial, final)
    assert result.interpretation == "elastic"
    assert abs(result.price_elasticity) > 1


def test_inelastic_interpretation():
    initial = DemandPoint(price=Decimal(10), quantity=Decimal(100))
    final = DemandPoint(price=Decimal(11), quantity=Decimal(99))
    result = compute_price_elasticity(initial, final)
    assert result.interpretation == "inelastic"
    assert abs(result.price_elasticity) < 1


def test_unit_elastic_interpretation_exact_fraction():
    initial = DemandPoint(price=Decimal(10), quantity=Decimal(100))
    final = DemandPoint(price=Decimal(11), quantity=Decimal(1000) / Decimal(11))
    result = compute_price_elasticity(initial, final)
    assert abs(abs(result.price_elasticity) - Decimal(1)) < Decimal("1e-10")
    assert result.interpretation == "unit_elastic"


def test_zero_price_change_rejected():
    initial = DemandPoint(price=Decimal(10), quantity=Decimal(100))
    final = DemandPoint(price=Decimal(10), quantity=Decimal(90))
    with pytest.raises(ValueError, match="differ"):
        compute_price_elasticity(initial, final)
