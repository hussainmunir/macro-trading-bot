"""Unit tests for OrderManager idempotency and paper adapter reconciliation."""

import pytest

from trading_platform.common.exceptions import ExecutionError, ReconciliationError
from trading_platform.common.models import (
    Instrument,
    MarketType,
    OrderIntent,
    OrderSide,
    OrderState,
    OrderType,
    RiskDecision,
    RiskDecisionType,
)
from trading_platform.execution.order_manager import OrderManager
from trading_platform.execution.paper_adapter import PaperVenueAdapter


def make_test_intent(client_order_id: str = "ord-001", risk_id: str = "risk-001") -> OrderIntent:
    return OrderIntent(
        client_order_id=client_order_id,
        risk_decision_id=risk_id,
        proposal_id="prop-001",
        instrument_id="BTC-USDT",
        venue="paper",
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        quantity=0.002,
        price=50000.0,
    )


def make_test_instrument() -> Instrument:
    return Instrument(
        instrument_id="BTC-USDT",
        venue="paper",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.0001,
        min_notional=10.0,
    )


@pytest.mark.asyncio
async def test_order_manager_execution_and_idempotency() -> None:
    """Test order execution state transitions and duplicate intent blocking."""
    adapter = PaperVenueAdapter(initial_cash=1000.0)
    adapter.set_market_price("BTC-USDT", 50000.0)
    manager = OrderManager(venue_adapter=adapter)

    intent = make_test_intent("client-id-001", "risk-approved-001")
    risk_decision = RiskDecision(
        risk_decision_id="risk-approved-001",
        proposal_id="prop-001",
        decision=RiskDecisionType.APPROVED,
        reason_codes=["WITHIN_LIMITS"],
    )
    inst = make_test_instrument()

    # 1. First execution -> FILLED
    order = await manager.execute_intent(intent, risk_decision, inst)
    assert order.state == OrderState.FILLED
    assert order.client_order_id == "client-id-001"
    assert order.filled_quantity == intent.quantity

    # 2. Resubmitting with exact same client_order_id returns existing order (idempotent)
    dup_order = await manager.execute_intent(intent, risk_decision, inst)
    assert dup_order.order_id == order.order_id
    assert dup_order.state == OrderState.FILLED


@pytest.mark.asyncio
async def test_order_manager_blocks_unapproved_intent() -> None:
    """Test execution error if risk decision was rejected."""
    manager = OrderManager(venue_adapter=PaperVenueAdapter())
    intent = make_test_intent("client-id-002", "risk-rejected-001")
    risk_decision = RiskDecision(
        risk_decision_id="risk-rejected-001",
        proposal_id="prop-001",
        decision=RiskDecisionType.REJECTED,
        reason_codes=["DAILY_LOSS_LIMIT"],
    )

    with pytest.raises(ExecutionError, match="without APPROVED risk decision"):
        await manager.execute_intent(intent, risk_decision, make_test_instrument())


@pytest.mark.asyncio
async def test_order_manager_reconciliation() -> None:
    """Test reconciliation detects position discrepancies and raises ReconciliationError."""
    adapter = PaperVenueAdapter(initial_cash=1000.0)
    adapter.positions["BTC-USDT"] = 0.5
    manager = OrderManager(venue_adapter=adapter)

    # Matching state passes
    assert await manager.reconcile("BTC-USDT", expected_position_qty=0.5, expected_cash=1000.0)

    # Mismatched position fails closed
    with pytest.raises(ReconciliationError, match="Position mismatch"):
        await manager.reconcile("BTC-USDT", expected_position_qty=0.0, expected_cash=1000.0)
