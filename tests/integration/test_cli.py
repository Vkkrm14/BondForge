import json
from decimal import Decimal

import pytest

from bond_engine.api.cli import main

BOND_JSON = {
    "bond_id": "CLI-TEST-BOND",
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


@pytest.fixture
def bond_path(tmp_path):
    path = tmp_path / "bond.json"
    path.write_text(json.dumps(BOND_JSON))
    return str(path)


@pytest.fixture
def market_path(tmp_path):
    path = tmp_path / "market.json"
    path.write_text(json.dumps(MARKET_JSON))
    return str(path)


def test_cli_price_round_trips_through_json(capsys, bond_path, market_path):
    exit_code = main(["price", "--bond", bond_path, "--market", market_path])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["bond_id"] == "CLI-TEST-BOND"
    assert "dirty_price" in payload
    assert "discount_factors" in payload


def test_cli_yield_uses_the_same_settlement_context_as_pricing(
    capsys, bond_path, market_path
):
    """Regression test: the yield subcommand must solve against the *same*
    settlement date used to produce the target price, or it recovers the wrong
    yield. Caught by manual CLI testing before this test existed."""
    main(["price", "--bond", bond_path, "--market", market_path])
    price_payload = json.loads(capsys.readouterr().out)
    dirty_price = price_payload["dirty_price"]

    exit_code = main(
        ["yield", "--bond", bond_path, "--market", market_path, "--price", dirty_price]
    )
    assert exit_code == 0
    yield_payload = json.loads(capsys.readouterr().out)
    assert yield_payload["converged"] is True
    assert abs(float(yield_payload["yield_value"]) - 0.045) < 1e-6


def test_cli_analytics_runs(capsys, bond_path, market_path):
    exit_code = main(["analytics", "--bond", bond_path, "--market", market_path])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert "modified_duration" in payload
    assert "dv01" in payload


def test_cli_elasticity_runs(capsys):
    exit_code = main(["elasticity"])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["elasticity"]["data_source"] == "synthetic_demo_data"


def test_cli_scenario_runs_default_ladder(capsys, bond_path, market_path):
    exit_code = main(["scenario", "--bond", bond_path, "--market", market_path])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["scenarios"]) == 9  # DEFAULT_SCENARIO_SHOCKS_BP
    zero_shock = next(s for s in payload["scenarios"] if s["shock_bp"] == 0)
    assert Decimal(zero_shock["price_change"]) == Decimal(0)


def test_cli_scenario_honors_custom_shocks_bp(capsys, bond_path, market_path):
    exit_code = main(
        ["scenario", "--bond", bond_path, "--market", market_path, "--shocks-bp=-50,0,50"]
    )
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert [s["shock_bp"] for s in payload["scenarios"]] == [-50, 0, 50]


def test_cli_batch_runs(capsys, market_path, tmp_path):
    bonds_path = tmp_path / "bonds.json"
    bonds_path.write_text(json.dumps([BOND_JSON]))
    exit_code = main(["batch", "--bonds", str(bonds_path), "--market", market_path])
    assert exit_code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["bonds_processed"] == 1
    assert payload["errors"] == []


def test_cli_batch_preserves_first_coupon_date(capsys, market_path, tmp_path):
    """Regression test: the batch loader used to rebuild Bond objects without
    first_coupon_date/calendar_id, silently dropping them for batch-priced bonds
    even though the single-bond `price` path preserved them. A bond with an
    irregular first coupon must price identically through both paths."""
    bond_with_stub = dict(BOND_JSON, first_coupon_date="2024-05-01")
    bond_path = tmp_path / "stub_bond.json"
    bond_path.write_text(json.dumps(bond_with_stub))

    main(["price", "--bond", str(bond_path), "--market", market_path])
    single_price = json.loads(capsys.readouterr().out)["dirty_price"]

    bonds_path = tmp_path / "bonds.json"
    bonds_path.write_text(json.dumps([bond_with_stub]))
    main(["batch", "--bonds", str(bonds_path), "--market", market_path, "--benchmark"])
    batch_payload = json.loads(capsys.readouterr().out)
    batch_price = batch_payload["results"][0]["dirty_price"]

    assert batch_price == single_price


def test_cli_handles_malformed_decimal_field_as_json_error(capsys, market_path, tmp_path):
    """Regression test: main() used to catch only (ValueError, FileNotFoundError,
    KeyError), but Decimal(str(...)) on a malformed numeric field raises
    decimal.InvalidOperation -- an ArithmeticError, not a ValueError -- which
    crashed with a raw traceback instead of the documented JSON error payload."""
    broken = dict(BOND_JSON, face_value="not-a-number")
    bond_path = tmp_path / "malformed_bond.json"
    bond_path.write_text(json.dumps(broken))

    exit_code = main(["price", "--bond", str(bond_path), "--market", market_path])
    assert exit_code == 1
    payload = json.loads(capsys.readouterr().out)
    assert "error" in payload


def test_cli_price_with_holiday_market_shifts_a_holiday_payment_date(capsys, tmp_path):
    """A zero-coupon bond maturing on 2025-07-04 (a Friday, so the weekend
    rule alone would leave it unadjusted) under FOLLOWING: without a bundled
    calendar it pays on the holiday itself; with holiday_market="US" it must
    roll to the next business day, Monday 2025-07-07 (Sat/Sun in between)."""
    bond = dict(
        BOND_JSON,
        bond_id="HOLIDAY-TEST",
        coupon_rate="0",
        coupon_frequency="ZERO_COUPON",
        maturity_date="2025-07-04",
        day_count_convention="ACT_365F",
        business_day_convention="FOLLOWING",
    )
    bond_path = tmp_path / "holiday_bond.json"
    bond_path.write_text(json.dumps(bond))

    plain_market = dict(MARKET_JSON, valuation_date="2024-01-01", settlement_date="2024-01-01")
    plain_market_path = tmp_path / "market_plain.json"
    plain_market_path.write_text(json.dumps(plain_market))

    exit_code = main(["price", "--bond", str(bond_path), "--market", str(plain_market_path)])
    assert exit_code == 0
    plain_payload = json.loads(capsys.readouterr().out)
    assert "2025-07-04" in plain_payload["discount_factors"]

    holiday_market = dict(plain_market, holiday_market="US")
    holiday_market_path = tmp_path / "market_holiday.json"
    holiday_market_path.write_text(json.dumps(holiday_market))

    exit_code = main(["price", "--bond", str(bond_path), "--market", str(holiday_market_path)])
    assert exit_code == 0
    holiday_payload = json.loads(capsys.readouterr().out)
    assert "2025-07-04" not in holiday_payload["discount_factors"]
    assert "2025-07-07" in holiday_payload["discount_factors"]


def test_cli_price_with_unsupported_holiday_market_is_a_json_error(capsys, bond_path, tmp_path):
    market = dict(MARKET_JSON, holiday_market="MARS")
    market_path = tmp_path / "market_bad_holiday.json"
    market_path.write_text(json.dumps(market))
    exit_code = main(["price", "--bond", bond_path, "--market", str(market_path)])
    assert exit_code == 1
    payload = json.loads(capsys.readouterr().out)
    assert "Unsupported market" in payload["error"]


def test_cli_reports_errors_as_json_with_nonzero_exit(capsys, market_path, tmp_path):
    bad_bond_path = tmp_path / "bad_bond.json"
    broken = dict(BOND_JSON)
    broken["maturity_date"] = "2020-01-01"  # before issue_date -> Bond validation fails
    bad_bond_path.write_text(json.dumps(broken))
    exit_code = main(["price", "--bond", str(bad_bond_path), "--market", market_path])
    assert exit_code == 1
    payload = json.loads(capsys.readouterr().out)
    assert "error" in payload
