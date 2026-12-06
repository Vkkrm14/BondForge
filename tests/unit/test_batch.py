from datetime import date
from decimal import Decimal

from bond_engine.batch.orchestrator import BatchOrchestrator
from bond_engine.calendar.business_day import BusinessDayCalendar
from bond_engine.market_data.models import FlatYield, ValuationContext

from .conftest import make_bond

CAL = BusinessDayCalendar()
ORCHESTRATOR = BatchOrchestrator()


def test_batch_prices_all_bonds_sharing_one_snapshot():
    bonds = [make_bond(bond_id=f"BOND-{i}") for i in range(5)]
    ctx = ValuationContext.create(valuation_date=date(2024, 1, 1))
    result = ORCHESTRATOR.price_batch(bonds, ctx, FlatYield(Decimal("0.06")), CAL)
    assert len(result.results) == 5
    assert result.errors == []
    assert result.timing.bonds_processed == 5
    assert result.timing.total_time_ms >= 0


def test_batch_isolates_a_failing_bond_without_aborting_the_batch():
    good = make_bond(bond_id="GOOD")
    matured = make_bond(bond_id="MATURED", maturity_date=date(2024, 7, 1))
    ctx = ValuationContext.create(valuation_date=date(2024, 7, 1))
    result = ORCHESTRATOR.price_batch([good, matured], ctx, FlatYield(Decimal("0.06")), CAL)
    assert len(result.results) == 1
    assert result.results[0].bond_id == "GOOD"
    assert len(result.errors) == 1
    assert result.errors[0][0] == "MATURED"
    assert "matured" in result.errors[0][1]


class _BrokenBond:
    """Stands in for a bond that fails with a non-ValueError exception, to
    regression-test that price_batch isolates it rather than aborting the batch."""

    bond_id = "BROKEN"


def test_batch_isolates_a_non_value_error_failure_too():
    """Regression test: price_batch used to catch only ValueError, so a bond that
    failed with any other exception type (e.g. AttributeError, ArithmeticError)
    would abort the entire batch instead of being recorded per-bond."""
    good = make_bond(bond_id="GOOD")
    ctx = ValuationContext.create(valuation_date=date(2024, 1, 1))
    result = ORCHESTRATOR.price_batch(
        [good, _BrokenBond()], ctx, FlatYield(Decimal("0.06")), CAL
    )
    assert len(result.results) == 1
    assert result.results[0].bond_id == "GOOD"
    assert len(result.errors) == 1
    assert result.errors[0][0] == "BROKEN"


def test_cache_produces_hits_for_identical_bonds_sharing_a_snapshot():
    bonds = [make_bond(bond_id=f"IDENTICAL-{i}") for i in range(10)]
    ctx = ValuationContext.create(valuation_date=date(2024, 1, 1))
    result = ORCHESTRATOR.price_batch(
        bonds, ctx, FlatYield(Decimal("0.06")), CAL, use_cache=True
    )
    assert result.timing.cache_hits > 0
    assert result.timing.cache_misses > 0
    # All 10 identical bonds should price identically.
    prices = {r.dirty_price for r in result.results}
    assert len(prices) == 1


def test_disabling_cache_still_prices_correctly():
    bonds = [make_bond(bond_id=f"NOCACHE-{i}") for i in range(3)]
    ctx = ValuationContext.create(valuation_date=date(2024, 1, 1))
    result = ORCHESTRATOR.price_batch(
        bonds, ctx, FlatYield(Decimal("0.06")), CAL, use_cache=False
    )
    assert len(result.results) == 3
    assert result.timing.cache_hits == 0
    assert result.timing.cache_misses == 0
