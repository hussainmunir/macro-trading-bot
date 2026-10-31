"""Unit tests for deterministic Risk Engine and Kill Switch."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

from trading_platform.common.models import (
    Instrument,
    MarketType,
    OrderSide,
    OrderType,
    RiskDecisionType,
    TradeProposal,
)
from trading_platform.config.settings import PlatformSettings
from trading_platform.risk.engine import RiskEngine, RiskState
from trading_platform.risk.kill_switch import KillSwitch


def make_test_instrument(min_notional: float = 10.0) -> Instrument:
    return Instrument(
        instrument_id="BTC-USDT",
        venue="paper",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.0001,
        min_notional=min_notional,
    )


def make_test_proposal(
    price: float = 50000.0,
    qty: float = 0.002,  # $100 notional
    edge_bps: float = 20.0,
    has_stop: bool = True,
    expires_in_minutes: int = 5,
) -> TradeProposal:
    now = datetime.now(UTC)
    stop = {"type": "fixed", "stop_price": price * 0.98} if has_stop else {}
    return TradeProposal(
        strategy_id="test_strat",
        instrument_id="BTC-USDT",
        side=OrderSide.BUY,
        order_type_candidate=OrderType.LIMIT,
        suggested_price=price,
        suggested_quantity=qty,
        entry_condition="test",
        invalidation_condition="test",
        stop_policy=stop,
        exit_policy={"type": "take_profit", "target_price": price * 1.05},
        expected_edge_after_costs=edge_bps,
        created_at=now,
        expires_at=now + timedelta(minutes=expires_in_minutes),
    )


def test_risk_approves_valid_proposal(tmp_path: Path) -> None:
    """Test risk engine approves proposal within all limits."""
    settings = PlatformSettings()
    kill_switch = KillSwitch(state_file=tmp_path / "test_kill.active")
    engine = RiskEngine(settings=settings, kill_switch=kill_switch)

    proposal = make_test_proposal()
    inst = make_test_instrument()
    state = RiskState(cash_available_usd=1000.0)

    decision = engine.evaluate_proposal(proposal, inst, state)
    assert decision.decision == RiskDecisionType.APPROVED
    assert decision.approved_quantity == proposal.suggested_quantity


def test_risk_blocks_when_kill_switch_active(tmp_path: Path) -> None:
    """Test kill switch activation immediately rejects proposals."""
    kill_switch = KillSwitch(state_file=tmp_path / "test_kill.active")
    kill_switch.activate(reason="Emergency market halt")

    engine = RiskEngine(settings=PlatformSettings(), kill_switch=kill_switch)
    proposal = make_test_proposal()
    decision = engine.evaluate_proposal(proposal, make_test_instrument(), RiskState())

    assert decision.decision == RiskDecisionType.REJECTED
    assert any("KILL_SWITCH_ACTIVE" in r for r in decision.reason_codes)


def test_risk_blocks_exceeding_position_limit() -> None:
    """Test rejection when notional exceeds max_position_notional_usd."""
    settings = PlatformSettings()
    settings.risk.max_position_notional_usd = 150.0

    engine = RiskEngine(settings=settings)
    # $250 notional
    proposal = make_test_proposal(price=50000.0, qty=0.005)
    decision = engine.evaluate_proposal(proposal, make_test_instrument(), RiskState())

    assert decision.decision == RiskDecisionType.REJECTED
    assert any("EXCEEDS_MAX_POSITION_NOTIONAL" in r for r in decision.reason_codes)


def test_risk_blocks_missing_mandatory_stop() -> None:
    """Test rejection when proposal lacks a stop policy."""
    engine = RiskEngine(settings=PlatformSettings())
    proposal = make_test_proposal(has_stop=False)
    decision = engine.evaluate_proposal(proposal, make_test_instrument(), RiskState())

    assert decision.decision == RiskDecisionType.REJECTED
    assert any("MISSING_MANDATORY_STOP_POLICY" in r for r in decision.reason_codes)


def test_risk_blocks_on_daily_loss_limit() -> None:
    """Test rejection when daily realized loss threshold is reached."""
    settings = PlatformSettings()
    settings.risk.max_daily_loss_usd = 20.0

    engine = RiskEngine(settings=settings)
    state = RiskState(daily_realized_loss_usd=25.0)
    decision = engine.evaluate_proposal(make_test_proposal(), make_test_instrument(), state)

    assert decision.decision == RiskDecisionType.REJECTED
    assert any("DAILY_LOSS_LIMIT_REACHED" in r for r in decision.reason_codes)
