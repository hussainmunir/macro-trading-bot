"""Unit tests for domain contracts and serialization."""

import pytest
from pydantic import ValidationError

from trading_platform.common.models import (
    Fill,
    Instrument,
    MarketEvent,
    MarketType,
    Order,
    OrderIntent,
    OrderSide,
    OrderState,
    OrderType,
    RiskDecision,
    RiskDecisionType,
    TimeInForce,
    TradeProposal,
    utc_now,
)


def test_instrument_contract_validation() -> None:
    """Test valid and invalid instrument specifications."""
    inst = Instrument(
        instrument_id="BTC-USDT",
        venue="paper",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.0001,
        min_notional=10.0,
    )
    assert inst.instrument_id == "BTC-USDT"
    assert inst.tick_size == 0.01

    with pytest.raises(ValidationError):
        # Tick size cannot be zero or negative
        Instrument(
            instrument_id="BTC-USDT",
            venue="paper",
            market_type=MarketType.CRYPTO_SPOT,
            base_asset="BTC",
            quote_asset="USDT",
            tick_size=0.0,
            lot_size=0.0001,
        )


def test_market_event_serialization() -> None:
    """Test market event creation and immutability."""
    now = utc_now()
    event = MarketEvent(
        venue="binance",
        market_type=MarketType.CRYPTO_SPOT,
        instrument_id="ETH-USDT",
        event_type="trade",
        event_time=now,
        payload={"price": 3500.5, "quantity": 1.2},
    )
    assert event.event_type == "trade"
    assert event.payload["price"] == 3500.5

    # Frozen check
    with pytest.raises(ValidationError):
        setattr(event, "venue", "coinbase")


def test_trade_proposal_and_risk_decision() -> None:
    """Test trade proposal and risk decision linkages."""
    now = utc_now()
    proposal = TradeProposal(
        strategy_id="baseline_momentum",
        instrument_id="BTC-USDT",
        side=OrderSide.BUY,
        suggested_price=65000.0,
        suggested_quantity=0.01,
        entry_condition="sma_cross",
        invalidation_condition="price_below_support",
        stop_policy={"type": "fixed", "price": 64000.0},
        exit_policy={"type": "take_profit", "price": 67000.0},
        expected_edge_after_costs=25.0,
        expires_at=now,
    )
    assert proposal.side == OrderSide.BUY

    decision = RiskDecision(
        proposal_id=proposal.proposal_id,
        decision=RiskDecisionType.APPROVED,
        reason_codes=["WITHIN_LIMITS"],
        approved_quantity=0.01,
        max_notional=650.0,
    )
    assert decision.decision == RiskDecisionType.APPROVED
    assert decision.proposal_id == proposal.proposal_id


def test_order_intent_and_order_lifecycle() -> None:
    """Test order lifecycle models and state transitions."""
    intent = OrderIntent(
        client_order_id="cl-ord-001",
        risk_decision_id="risk-001",
        proposal_id="prop-001",
        instrument_id="BTC-USDT",
        venue="paper",
        side=OrderSide.BUY,
        order_type=OrderType.LIMIT,
        quantity=0.01,
        price=65000.0,
        time_in_force=TimeInForce.GTC,
    )
    assert intent.quantity == 0.01

    order = Order(
        client_order_id=intent.client_order_id,
        venue=intent.venue,
        instrument_id=intent.instrument_id,
        side=intent.side,
        order_type=intent.order_type,
        price=intent.price,
        quantity=intent.quantity,
        remaining_quantity=intent.quantity,
        proposal_id=intent.proposal_id,
        risk_decision_id=intent.risk_decision_id,
        state=OrderState.RISK_APPROVED,
    )
    assert order.state == OrderState.RISK_APPROVED

    # Fill
    fill = Fill(
        order_id=order.order_id,
        client_order_id=order.client_order_id,
        venue=order.venue,
        instrument_id=order.instrument_id,
        side=order.side,
        quantity=0.01,
        price=65000.0,
        fee_amount=0.65,
    )
    assert fill.fee_amount == 0.65
