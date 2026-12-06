from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

Interpretation = Literal["elastic", "inelastic", "unit_elastic"]


@dataclass(frozen=True)
class DemandPoint:
    price: Decimal
    quantity: Decimal
    label: Literal["synthetic"] = "synthetic"

    def __post_init__(self) -> None:
        if self.label != "synthetic":
            raise ValueError(
                "DemandPoint.label must be 'synthetic'; this module never "
                "represents real observed market demand"
            )
        if self.price <= 0:
            raise ValueError(f"price must be positive, got {self.price}")
        if self.quantity < 0:
            raise ValueError(f"quantity must be non-negative, got {self.quantity}")


@dataclass(frozen=True)
class ElasticityResult:
    price_elasticity: Decimal
    method: Literal["arc_midpoint"]
    initial_price: Decimal
    final_price: Decimal
    initial_quantity: Decimal
    final_quantity: Decimal
    interpretation: Interpretation
    data_source: Literal["synthetic_demo_data"] = "synthetic_demo_data"


def generate_synthetic_demand_curve(
    base_price: Decimal,
    base_quantity: Decimal,
    price_points: list[Decimal],
    elasticity_hint: Decimal = Decimal("-1.5"),
) -> list[DemandPoint]:
    """Constant-elasticity synthetic demand curve: Q = base_quantity * (P/base_price)^hint.

    This is explicitly synthetic demonstration data (CLAUDE.md 4G) -- never observed
    market demand -- generated so compute_price_elasticity has something concrete to
    recover elasticity_hint from.
    """
    if base_price <= 0:
        raise ValueError(f"base_price must be positive, got {base_price}")
    if base_quantity < 0:
        raise ValueError(f"base_quantity must be non-negative, got {base_quantity}")
    points: list[DemandPoint] = []
    for price in price_points:
        if price <= 0:
            raise ValueError(f"price points must be positive, got {price}")
        ratio = price / base_price
        quantity = base_quantity * ratio**elasticity_hint
        points.append(DemandPoint(price=price, quantity=quantity))
    return points


def compute_price_elasticity(initial: DemandPoint, final: DemandPoint) -> ElasticityResult:
    """Arc (midpoint) elasticity -- avoids the direction-asymmetry of point elasticity."""
    delta_q = final.quantity - initial.quantity
    avg_q = (initial.quantity + final.quantity) / 2
    delta_p = final.price - initial.price
    avg_p = (initial.price + final.price) / 2

    if delta_p == 0:
        raise ValueError("initial and final price must differ to compute elasticity")
    if avg_q == 0:
        raise ValueError("average quantity is zero; elasticity is undefined")

    pct_change_quantity = delta_q / avg_q
    pct_change_price = delta_p / avg_p
    elasticity = pct_change_quantity / pct_change_price

    magnitude = abs(elasticity)
    if magnitude > 1:
        interpretation: Interpretation = "elastic"
    elif magnitude < 1:
        interpretation = "inelastic"
    else:
        interpretation = "unit_elastic"

    return ElasticityResult(
        price_elasticity=elasticity,
        method="arc_midpoint",
        initial_price=initial.price,
        final_price=final.price,
        initial_quantity=initial.quantity,
        final_quantity=final.quantity,
        interpretation=interpretation,
    )
