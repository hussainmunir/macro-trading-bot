"""Unit tests for MultiAgentResearchWorkflow and specialist agents."""

import pytest

from trading_platform.agents.llm.client import MockLLMClient
from trading_platform.agents.workflow import MultiAgentResearchWorkflow
from trading_platform.common.models import (
    FeatureSnapshot,
    Instrument,
    MarketType,
    OrderSide,
    TradeProposal,
    utc_now,
)


def make_test_snapshot() -> FeatureSnapshot:
    return FeatureSnapshot(
        instrument_id="BTC-USDT",
        as_of=utc_now(),
        values={"close": 65000.0, "sma_9": 65100.0, "sma_21": 64800.0, "rsi_14": 58.0},
    )


def make_test_proposal() -> TradeProposal:
    now = utc_now()
    return TradeProposal(
        strategy_id="baseline_momentum",
        instrument_id="BTC-USDT",
        side=OrderSide.BUY,
        suggested_price=65000.0,
        suggested_quantity=0.01,
        entry_condition="sma_cross",
        invalidation_condition="stop",
        stop_policy={"stop_price": 64000.0},
        exit_policy={"target_price": 67000.0},
        expected_edge_after_costs=20.0,
        expires_at=now,
    )


@pytest.mark.asyncio
async def test_multi_agent_workflow_supports_valid_proposal() -> None:
    """Test workflow runs regime, technical, and critic agents and passes candidate."""
    mock_client = MockLLMClient()
    workflow = MultiAgentResearchWorkflow(llm_client=mock_client)

    snapshot = make_test_snapshot()
    proposal = make_test_proposal()
    inst = Instrument(
        instrument_id="BTC-USDT",
        venue="paper",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.0001,
    )

    assessments, approved = await workflow.run_workflow(snapshot, inst, proposal, run_id="run-001")

    assert len(assessments) == 3  # Regime, Technical, Critic
    assert approved is not None
    assert approved.proposal_id == proposal.proposal_id


@pytest.mark.asyncio
async def test_critic_agent_veto_fails_closed() -> None:
    """Test adversarial critic veto cancels proposal into NO_TRADE (None)."""
    # Configure mock client to oppose trade
    mock_client = MockLLMClient(
        predefined_responses={
            "Adversarially critique": {
                "verdict": "oppose",
                "objections": ["RSI divergence detected", "Spread is elevated"],
            }
        }
    )
    workflow = MultiAgentResearchWorkflow(llm_client=mock_client)

    snapshot = make_test_snapshot()
    proposal = make_test_proposal()
    inst = Instrument(
        instrument_id="BTC-USDT",
        venue="paper",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.0001,
    )

    assessments, approved = await workflow.run_workflow(snapshot, inst, proposal, run_id="run-002")

    assert len(assessments) == 3
    # Critic opposed -> proposal returned is None (NO_TRADE)
    assert approved is None
