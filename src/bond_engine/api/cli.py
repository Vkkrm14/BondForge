from __future__ import annotations

import argparse
import dataclasses
import decimal
import json
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

from bond_engine.analytics.sensitivity import (
    DEFAULT_SCENARIO_SHOCKS_BP,
    ScenarioAnalyzer,
    SensitivityAnalyzer,
)
from bond_engine.api.common import (
    bond_from_dict,
    calendar_from_dict,
    market_context_from_dict,
    sanitize,
)
from bond_engine.batch.orchestrator import BatchOrchestrator
from bond_engine.bond.models import Bond
from bond_engine.demand.elasticity import compute_price_elasticity, generate_synthetic_demand_curve
from bond_engine.pricing.engine import DiscountedCashFlowPricer
from bond_engine.schedule.generator import ScheduleGenerator
from bond_engine.yield_.solver import YieldSolver


def _emit(payload: Any) -> None:
    print(json.dumps(sanitize(payload), indent=2))


def _load_bond(path: str) -> Bond:
    data = json.loads(Path(path).read_text())
    return bond_from_dict(data)


def _load_market_dict(path: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(Path(path).read_text())
    return data


def _cmd_price(args: argparse.Namespace) -> None:
    bond = _load_bond(args.bond)
    market_data = _load_market_dict(args.market)
    ctx, flat_yield = market_context_from_dict(market_data)
    calendar = calendar_from_dict(market_data, [bond])
    cash_flows = ScheduleGenerator().generate(bond, calendar)
    result = DiscountedCashFlowPricer().price(bond, cash_flows, ctx, flat_yield)
    _emit(dataclasses.asdict(result))


def _cmd_yield(args: argparse.Namespace) -> None:
    bond = _load_bond(args.bond)
    market_data = _load_market_dict(args.market)
    ctx, _ = market_context_from_dict(market_data)
    calendar = calendar_from_dict(market_data, [bond])
    cash_flows = ScheduleGenerator().generate(bond, calendar)
    result = YieldSolver().solve_for_yield(
        bond, cash_flows, Decimal(str(args.price)), ctx
    )
    _emit(dataclasses.asdict(result))


def _cmd_analytics(args: argparse.Namespace) -> None:
    bond = _load_bond(args.bond)
    market_data = _load_market_dict(args.market)
    ctx, flat_yield = market_context_from_dict(market_data)
    calendar = calendar_from_dict(market_data, [bond])
    cash_flows = ScheduleGenerator().generate(bond, calendar)
    result = SensitivityAnalyzer().analyze(bond, cash_flows, ctx, flat_yield.annual_yield)
    _emit(dataclasses.asdict(result))


def _cmd_scenario(args: argparse.Namespace) -> None:
    bond = _load_bond(args.bond)
    market_data = _load_market_dict(args.market)
    ctx, flat_yield = market_context_from_dict(market_data)
    calendar = calendar_from_dict(market_data, [bond])
    cash_flows = ScheduleGenerator().generate(bond, calendar)
    shocks = (
        tuple(int(s) for s in args.shocks_bp.split(","))
        if args.shocks_bp
        else DEFAULT_SCENARIO_SHOCKS_BP
    )
    points = ScenarioAnalyzer().run(bond, cash_flows, ctx, flat_yield.annual_yield, shocks)
    _emit(
        {
            "bond_id": bond.bond_id,
            "base_yield": flat_yield.annual_yield,
            "scenarios": [dataclasses.asdict(p) for p in points],
        }
    )


def _cmd_batch(args: argparse.Namespace) -> None:
    bonds_data = json.loads(Path(args.bonds).read_text())
    bonds = [bond_from_dict(entry) for entry in bonds_data]
    market_data = _load_market_dict(args.market)
    ctx, flat_yield = market_context_from_dict(market_data)
    calendar = calendar_from_dict(market_data, bonds)
    result = BatchOrchestrator().price_batch(bonds, ctx, flat_yield, calendar)
    payload = {
        "bonds_processed": result.timing.bonds_processed,
        "errors": result.errors,
        "timing": dataclasses.asdict(result.timing),
    }
    if args.benchmark:
        payload["results"] = [dataclasses.asdict(r) for r in result.results]
    _emit(payload)


def _cmd_elasticity(args: argparse.Namespace) -> None:
    base_price = Decimal("100")
    base_quantity = Decimal("1000")
    price_points = [Decimal(p) for p in ["90", "95", "100", "105", "110"]]
    curve = generate_synthetic_demand_curve(base_price, base_quantity, price_points)
    result = compute_price_elasticity(curve[0], curve[-1])
    _emit(
        {
            "demand_curve": [dataclasses.asdict(p) for p in curve],
            "elasticity": dataclasses.asdict(result),
        }
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="bond-engine")
    subparsers = parser.add_subparsers(dest="command", required=True)

    price_parser = subparsers.add_parser("price", help="Price a bond")
    price_parser.add_argument("--bond", required=True)
    price_parser.add_argument("--market", required=True)
    price_parser.set_defaults(func=_cmd_price)

    yield_parser = subparsers.add_parser("yield", help="Solve for YTM given a target price")
    yield_parser.add_argument("--bond", required=True)
    yield_parser.add_argument("--market", required=True)
    yield_parser.add_argument("--price", required=True, type=str)
    yield_parser.set_defaults(func=_cmd_yield)

    analytics_parser = subparsers.add_parser("analytics", help="Duration/convexity/DV01")
    analytics_parser.add_argument("--bond", required=True)
    analytics_parser.add_argument("--market", required=True)
    analytics_parser.set_defaults(func=_cmd_analytics)

    scenario_parser = subparsers.add_parser(
        "scenario", help="Parallel yield-shock stress table (DV01/convexity context)"
    )
    scenario_parser.add_argument("--bond", required=True)
    scenario_parser.add_argument("--market", required=True)
    scenario_parser.add_argument(
        "--shocks-bp",
        required=False,
        help="Comma-separated bp shocks, e.g. -100,-50,0,50,100 (default: standard ladder)",
    )
    scenario_parser.set_defaults(func=_cmd_scenario)

    batch_parser = subparsers.add_parser("batch", help="Batch-price many bonds")
    batch_parser.add_argument("--bonds", required=True)
    batch_parser.add_argument("--market", required=True)
    batch_parser.add_argument("--benchmark", action="store_true")
    batch_parser.set_defaults(func=_cmd_batch)

    elasticity_parser = subparsers.add_parser(
        "elasticity", help="Synthetic price-elasticity-of-demand demo"
    )
    elasticity_parser.add_argument("--synthetic", action="store_true", default=True)
    elasticity_parser.set_defaults(func=_cmd_elasticity)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv if argv is not None else sys.argv[1:])
    try:
        args.func(args)
    except (ValueError, FileNotFoundError, KeyError, decimal.DecimalException) as exc:
        _emit({"error": str(exc)})
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
