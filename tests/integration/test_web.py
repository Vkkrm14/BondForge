from decimal import Decimal

from fastapi.testclient import TestClient

from bond_engine.api.web import app

client = TestClient(app)

BOND_JSON = {
    "bond_id": "WEB-TEST-BOND",
    "issuer": "Example Issuer",
    "currency": "USD",
    "face_value": "100",
    "coupon_rate": "0.05",
    "coupon_frequency": "SEMI_ANNUAL",
    "issue_date": "2024-01-01",
    "maturity_date": "2029-01-01",
    "day_count_convention": "THIRTY_360_BOND",
    "business_day_convention": "MODIFIED_FOLLOWING",
}

MARKET_JSON = {
    "valuation_date": "2024-04-01",
    "settlement_date": "2024-04-01",
    "flat_yield": "0.045",
}


def test_meta_lists_every_enum_the_frontend_needs():
    resp = client.get("/api/meta")
    assert resp.status_code == 200
    payload = resp.json()
    assert "THIRTY_360_BOND" in payload["day_count_conventions"]
    assert "MODIFIED_FOLLOWING" in payload["business_day_conventions"]
    assert {"name": "SEMI_ANNUAL", "value": 2} in payload["coupon_frequencies"]


def test_examples_returns_the_same_files_the_cli_uses():
    resp = client.get("/api/examples")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["bond"]["bond_id"] == "US-TREASURY-5Y-DEMO"
    assert payload["market"]["flat_yield"] == "0.045"
    assert isinstance(payload["bonds_batch"], list)


def test_price_round_trips_through_the_web_api():
    resp = client.post("/api/price", json={"bond": BOND_JSON, "market": MARKET_JSON})
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["pricing"]["bond_id"] == "WEB-TEST-BOND"
    assert "dirty_price" in payload["pricing"]
    assert len(payload["ledger"]) == 10
    assert payload["ledger"][0]["discount_factor"] is not None


def test_yield_recovers_the_flat_yield_used_to_price():
    price_resp = client.post("/api/price", json={"bond": BOND_JSON, "market": MARKET_JSON})
    dirty_price = price_resp.json()["pricing"]["dirty_price"]

    yield_resp = client.post(
        "/api/yield",
        json={"bond": BOND_JSON, "market": MARKET_JSON, "target_price": dirty_price},
    )
    assert yield_resp.status_code == 200
    payload = yield_resp.json()
    assert payload["converged"] is True
    assert abs(Decimal(payload["yield_value"]) - Decimal("0.045")) < Decimal("1e-6")


def test_analytics_runs():
    resp = client.post("/api/analytics", json={"bond": BOND_JSON, "market": MARKET_JSON})
    assert resp.status_code == 200
    payload = resp.json()
    assert "modified_duration" in payload
    assert "dv01" in payload


def test_scenario_default_ladder():
    resp = client.post("/api/scenario", json={"bond": BOND_JSON, "market": MARKET_JSON})
    assert resp.status_code == 200
    payload = resp.json()
    assert len(payload["scenarios"]) == 9
    zero = next(s for s in payload["scenarios"] if s["shock_bp"] == 0)
    assert Decimal(zero["price_change"]) == Decimal(0)


def test_scenario_custom_shocks_bp():
    resp = client.post(
        "/api/scenario",
        json={"bond": BOND_JSON, "market": MARKET_JSON, "shocks_bp": [-50, 0, 50]},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert [s["shock_bp"] for s in payload["scenarios"]] == [-50, 0, 50]


def test_batch_prices_every_bond_and_reports_cache_timing():
    bonds = [BOND_JSON, dict(BOND_JSON, bond_id="WEB-TEST-BOND-2")]
    resp = client.post("/api/batch", json={"bonds": bonds, "market": MARKET_JSON})
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["bonds_processed"] == 2
    assert payload["errors"] == []
    assert len(payload["results"]) == 2
    assert payload["timing"]["cache_hits"] >= 1


def test_batch_preserves_first_coupon_date_like_the_cli_does():
    bond_with_stub = dict(BOND_JSON, first_coupon_date="2024-05-01")
    single = client.post("/api/price", json={"bond": bond_with_stub, "market": MARKET_JSON})
    batch = client.post("/api/batch", json={"bonds": [bond_with_stub], "market": MARKET_JSON})
    assert single.json()["pricing"]["dirty_price"] == batch.json()["results"][0]["dirty_price"]


def test_elasticity_defaults_to_synthetic_demo_data():
    resp = client.get("/api/elasticity")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["elasticity"]["data_source"] == "synthetic_demo_data"
    assert len(payload["demand_curve"]) == 5


def test_elasticity_honors_custom_price_points():
    resp = client.get("/api/elasticity?price_points=80,100,120")
    assert resp.status_code == 200
    payload = resp.json()
    assert len(payload["demand_curve"]) == 3


def test_price_with_holiday_market_shifts_a_holiday_payment_date():
    """Mirrors the equivalent CLI test: a zero-coupon bond maturing on the
    Friday 2025-07-04 (US Independence Day) under FOLLOWING must roll to the
    next business day, Monday 2025-07-07, only when holiday_market="US" is
    requested -- otherwise the web API and CLI would silently diverge on
    what "the same market.json" prices to."""
    bond = dict(
        BOND_JSON,
        bond_id="WEB-HOLIDAY-TEST",
        coupon_rate="0",
        coupon_frequency="ZERO_COUPON",
        maturity_date="2025-07-04",
        day_count_convention="ACT_365F",
        business_day_convention="FOLLOWING",
    )
    plain_market = dict(MARKET_JSON, valuation_date="2024-01-01", settlement_date="2024-01-01")

    plain_resp = client.post("/api/price", json={"bond": bond, "market": plain_market})
    assert plain_resp.status_code == 200
    assert "2025-07-04" in plain_resp.json()["pricing"]["discount_factors"]

    holiday_market = dict(plain_market, holiday_market="US")
    holiday_resp = client.post("/api/price", json={"bond": bond, "market": holiday_market})
    assert holiday_resp.status_code == 200
    discount_factors = holiday_resp.json()["pricing"]["discount_factors"]
    assert "2025-07-04" not in discount_factors
    assert "2025-07-07" in discount_factors


def test_price_with_unsupported_holiday_market_returns_400_json_error():
    market = dict(MARKET_JSON, holiday_market="MARS")
    resp = client.post("/api/price", json={"bond": BOND_JSON, "market": market})
    assert resp.status_code == 400
    assert "Unsupported market" in resp.json()["error"]


def test_malformed_decimal_field_returns_400_json_error_not_a_traceback():
    broken = dict(BOND_JSON, face_value="not-a-number")
    resp = client.post("/api/price", json={"bond": broken, "market": MARKET_JSON})
    assert resp.status_code == 400
    assert "error" in resp.json()


def test_invalid_bond_returns_400_json_error():
    broken = dict(BOND_JSON, maturity_date="2020-01-01")  # before issue_date
    resp = client.post("/api/price", json={"bond": broken, "market": MARKET_JSON})
    assert resp.status_code == 400
    assert "error" in resp.json()


def test_frontend_index_is_served_at_root():
    resp = client.get("/")
    assert resp.status_code == 200
    assert "Bond Ledger" in resp.text
