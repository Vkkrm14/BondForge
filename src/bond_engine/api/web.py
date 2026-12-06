"""FastAPI backend for the bond pricing engine's web UI.

This module is deliberately thin: every route parses a request, calls the
same engine functions the CLI calls (via api/common.py's shared helpers), and
serializes the result. No pricing/scheduling/solver logic lives here -- it is
a presentation layer on top of the engine, per CLAUDE.md's "keep financial
logic independent of UI/API code."
"""

from __future__ import annotations

import decimal
import json
from decimal import Decimal
from functools import wraps
from pathlib import Path
from typing import Any, Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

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
from bond_engine.bond.models import BusinessDayConvention, CouponFrequency, DayCountConvention
from bond_engine.demand.elasticity import compute_price_elasticity, generate_synthetic_demand_curve
from bond_engine.pricing.engine import DiscountedCashFlowPricer
from bond_engine.schedule.generator import ScheduleGenerator
from bond_engine.yield_.solver import YieldSolver

_PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent.parent
_EXAMPLES_DIR = _PROJECT_ROOT / "examples"
_STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="Bond Pricing Engine")


def _api_route(
    func: Callable[[Request], Awaitable[Any]]
) -> Callable[[Request], Awaitable[JSONResponse]]:
    """Runs a route handler, sanitizes its return value into JSON, and turns
    a user-input error (bad bond/market JSON, invalid Decimal, unknown enum
    value) into a 400 with a message instead of a raw traceback -- the same
    error contract the CLI exposes via main()'s except clause."""

    @wraps(func)
    async def wrapper(request: Request) -> JSONResponse:
        try:
            payload = await func(request)
        except (ValueError, KeyError, decimal.DecimalException) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)
        return JSONResponse(sanitize(payload))

    return wrapper


@app.get("/api/meta")
@_api_route
async def api_meta(request: Request) -> dict[str, Any]:
    return {
        "day_count_conventions": [c.value for c in DayCountConvention],
        "business_day_conventions": [c.value for c in BusinessDayConvention],
        "coupon_frequencies": [{"name": c.name, "value": int(c)} for c in CouponFrequency],
    }


@app.get("/api/examples")
@_api_route
async def api_examples(request: Request) -> dict[str, Any]:
    return {
        "bond": json.loads((_EXAMPLES_DIR / "sample_bond.json").read_text()),
        "market": json.loads((_EXAMPLES_DIR / "sample_market.json").read_text()),
        "bonds_batch": json.loads((_EXAMPLES_DIR / "sample_bonds_batch.json").read_text()),
    }


@app.post("/api/price")
@_api_route
async def api_price(request: Request) -> dict[str, Any]:
    payload = await request.json()
    bond = bond_from_dict(payload["bond"])
    ctx, flat_yield = market_context_from_dict(payload["market"])
    calendar = calendar_from_dict(payload["market"], [bond])
    cash_flows = ScheduleGenerator().generate(bond, calendar)
    result = DiscountedCashFlowPricer().price(bond, cash_flows, ctx, flat_yield)
    pv_by_date = dict(result.cash_flows_pv)
    ledger = [
        {
            "payment_date": cf.payment_date,
            "accrual_start": cf.accrual_start,
            "accrual_end": cf.accrual_end,
            "coupon_amount": cf.coupon_amount,
            "principal_amount": cf.principal_amount,
            "total_amount": cf.total_amount,
            "discount_factor": result.discount_factors[cf.payment_date],
            "present_value": pv_by_date[cf.payment_date],
            "is_stub": cf.is_stub,
        }
        for cf in cash_flows
        if cf.payment_date in result.discount_factors
    ]
    return {"pricing": result, "ledger": ledger}


@app.post("/api/yield")
@_api_route
async def api_yield(request: Request) -> Any:
    payload = await request.json()
    bond = bond_from_dict(payload["bond"])
    ctx, _ = market_context_from_dict(payload["market"])
    calendar = calendar_from_dict(payload["market"], [bond])
    cash_flows = ScheduleGenerator().generate(bond, calendar)
    target_price = Decimal(str(payload["target_price"]))
    return YieldSolver().solve_for_yield(bond, cash_flows, target_price, ctx)


@app.post("/api/analytics")
@_api_route
async def api_analytics(request: Request) -> Any:
    payload = await request.json()
    bond = bond_from_dict(payload["bond"])
    ctx, flat_yield = market_context_from_dict(payload["market"])
    calendar = calendar_from_dict(payload["market"], [bond])
    cash_flows = ScheduleGenerator().generate(bond, calendar)
    return SensitivityAnalyzer().analyze(bond, cash_flows, ctx, flat_yield.annual_yield)


@app.post("/api/scenario")
@_api_route
async def api_scenario(request: Request) -> dict[str, Any]:
    payload = await request.json()
    bond = bond_from_dict(payload["bond"])
    ctx, flat_yield = market_context_from_dict(payload["market"])
    calendar = calendar_from_dict(payload["market"], [bond])
    cash_flows = ScheduleGenerator().generate(bond, calendar)
    shocks_raw = payload.get("shocks_bp")
    shocks = tuple(int(s) for s in shocks_raw) if shocks_raw else DEFAULT_SCENARIO_SHOCKS_BP
    points = ScenarioAnalyzer().run(bond, cash_flows, ctx, flat_yield.annual_yield, shocks)
    return {"bond_id": bond.bond_id, "base_yield": flat_yield.annual_yield, "scenarios": points}


@app.post("/api/batch")
@_api_route
async def api_batch(request: Request) -> dict[str, Any]:
    payload = await request.json()
    bonds = [bond_from_dict(entry) for entry in payload["bonds"]]
    ctx, flat_yield = market_context_from_dict(payload["market"])
    calendar = calendar_from_dict(payload["market"], bonds)
    use_cache = payload.get("use_cache", True)
    result = BatchOrchestrator().price_batch(
        bonds, ctx, flat_yield, calendar, use_cache=use_cache
    )
    return {
        "bonds_processed": result.timing.bonds_processed,
        "errors": result.errors,
        "timing": result.timing,
        "results": result.results,
    }


@app.get("/api/elasticity")
@_api_route
async def api_elasticity(request: Request) -> dict[str, Any]:
    q = request.query_params
    base_price = Decimal(q.get("base_price", "100"))
    base_quantity = Decimal(q.get("base_quantity", "1000"))
    elasticity_hint = Decimal(q.get("elasticity_hint", "-1.5"))
    price_points_raw = q.get("price_points", "90,95,100,105,110")
    price_points = [Decimal(p.strip()) for p in price_points_raw.split(",")]
    curve = generate_synthetic_demand_curve(
        base_price, base_quantity, price_points, elasticity_hint
    )
    result = compute_price_elasticity(curve[0], curve[-1])
    return {"demand_curve": curve, "elasticity": result}


# Mounted last: an explicit /api/* route registered above always wins over this
# catch-all, which serves the static frontend (index.html for "/").
app.mount("/", StaticFiles(directory=str(_STATIC_DIR), html=True), name="static")
