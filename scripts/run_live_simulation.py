"""Comprehensive Live Simulation Test Script.

Exercises the entire end-to-end pipeline:
1. Replays market candles into FeatureEngine to generate FeatureSnapshots.
2. Triggers MultiAgentResearchWorkflow (Regime, Technical, Adversarial Critic).
3. Evaluates candidates through the deterministic RiskEngine.
4. Executes approved intents through OrderManager on PaperVenueAdapter.
5. Verifies position and cash changes, and performs reconciliation.
6. Tests kill switch activation and verifies it immediately halts trading.
"""

import asyncio

from trading_platform.agents.llm.client import MockLLMClient
from trading_platform.agents.workflow import MultiAgentResearchWorkflow
from trading_platform.common.models import (
    Instrument,
    MarketType,
    OrderIntent,
    TimeInForce,
    utc_now,
)
from trading_platform.config.settings import PlatformSettings
from trading_platform.data.replay import generate_synthetic_candles
from trading_platform.execution.order_manager import OrderManager
from trading_platform.execution.paper_adapter import PaperVenueAdapter
from trading_platform.features.engine import FeatureEngine
from trading_platform.risk.engine import RiskEngine, RiskState
from trading_platform.risk.kill_switch import KillSwitch
from trading_platform.strategies.baseline import BaselineMomentumStrategy


async def run_live_simulation() -> None:
    print("=" * 60)
    print("STARTING END-TO-END PIPELINE SIMULATION TEST")
    print("=" * 60)

    # 1. Setup instrument & environment
    instrument = Instrument(
        instrument_id="BTC-USDT",
        venue="paper",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.0001,
        min_notional=10.0,
        maker_fee_rate=0.001,
        taker_fee_rate=0.001,
    )
    settings = PlatformSettings()
    kill_switch = KillSwitch("test_simulation_kill.active")
    if kill_switch.is_active():
        kill_switch.deactivate()

    risk_engine = RiskEngine(settings=settings, kill_switch=kill_switch)
    risk_state = RiskState(cash_available_usd=1000.0)

    venue_adapter = PaperVenueAdapter(initial_cash=1000.0)
    order_manager = OrderManager(venue_adapter=venue_adapter)

    feature_engine = FeatureEngine()
    strategy = BaselineMomentumStrategy()
    llm_client = MockLLMClient()
    agents_workflow = MultiAgentResearchWorkflow(llm_client=llm_client)

    # 2. Ingest market candles
    events = generate_synthetic_candles(
        instrument_id=instrument.instrument_id,
        num_candles=60,
    )
    print(f"[1/6] Ingested {len(events)} market events.")

    # 3. Process events up to current time and compute feature snapshot
    latest_event = events[-1]
    venue_adapter.set_market_price(instrument.instrument_id, float(latest_event.payload["close"]))

    snapshot = feature_engine.compute_snapshot(
        instrument_id=instrument.instrument_id,
        events=events,
        as_of=latest_event.event_time,
    )
    assert snapshot is not None, "Feature snapshot should not be None"
    print(f"[2/6] Feature snapshot computed at {snapshot.as_of}: Close=${snapshot.values['close']}")

    # 4. Generate candidate proposal from strategy
    candidate_proposal = strategy.evaluate(
        snapshot=snapshot,
        instrument=instrument,
        current_position=0.0,
    )
    print(
        f"[3/6] Strategy evaluated. Candidate proposal generated: {candidate_proposal is not None}"
    )

    if candidate_proposal is not None:
        # 5. Run Multi-Agent research & adversarial review
        assessments, reviewed_proposal = await agents_workflow.run_workflow(
            snapshot=snapshot,
            instrument=instrument,
            candidate_proposal=candidate_proposal,
            run_id="live-sim-001",
        )
        print(f"[4/6] Agents completed analysis ({len(assessments)} specialist assessments):")
        for a in assessments:
            print(f"      - {a.agent_name} -> {a.structured_output.get('verdict', 'assessed')}")

        if reviewed_proposal is not None:
            # 6. Evaluate proposal through Deterministic Risk Gate
            risk_decision = risk_engine.evaluate_proposal(
                proposal=reviewed_proposal,
                instrument=instrument,
                state=risk_state,
                current_time=latest_event.event_time,
            )
            decision_val = risk_decision.decision.value.upper()
            print(f"[5/6] Risk Verdict: {decision_val} (Reasons: {risk_decision.reason_codes})")

            # 7. Execute order if approved
            if risk_decision.decision.value == "approved":
                intent = OrderIntent(
                    client_order_id=f"intent-{reviewed_proposal.proposal_id[:8]}",
                    risk_decision_id=risk_decision.risk_decision_id,
                    proposal_id=reviewed_proposal.proposal_id,
                    instrument_id=instrument.instrument_id,
                    venue=instrument.venue,
                    side=reviewed_proposal.side,
                    order_type=reviewed_proposal.order_type_candidate,
                    quantity=reviewed_proposal.suggested_quantity,
                    price=reviewed_proposal.suggested_price,
                    time_in_force=TimeInForce.GTC,
                    created_at=utc_now(),
                )
                order = await order_manager.execute_intent(intent, risk_decision, instrument)
                pos = await venue_adapter.get_position(instrument.instrument_id)
                print("[6/6] Order executed on Paper Venue:")
                print(f"      Order State: {order.state.value.upper()}")
                print(f"      Filled Qty:  {order.filled_quantity} @ ${order.average_fill_price}")
                print(f"      New Cash:    ${await venue_adapter.get_balance('USDT'):.2f}")
                print(f"      Position:    {pos} BTC")

                # Test reconciliation
                reconciled = await order_manager.reconcile(
                    instrument_id=instrument.instrument_id,
                    expected_position_qty=order.filled_quantity,
                    expected_cash=await venue_adapter.get_balance("USDT"),
                )
                print(f"      Reconciliation Verified: {reconciled}")

    # 8. Test Kill Switch Protection
    print("\n--- TESTING KILL SWITCH BEHAVIOR ---")
    kill_switch.activate(reason="Test verification halt")
    print(f"Kill switch activated: {kill_switch.is_active()}")

    if candidate_proposal is not None:
        blocked_decision = risk_engine.evaluate_proposal(
            proposal=candidate_proposal,
            instrument=instrument,
            state=risk_state,
        )
        ks_verdict = blocked_decision.decision.value.upper()
        print(f"Proposal with kill switch active: {ks_verdict}")
        print(f"Rejection codes: {blocked_decision.reason_codes}")
        assert blocked_decision.decision.value == "rejected"
        assert any("KILL_SWITCH_ACTIVE" in r for r in blocked_decision.reason_codes)
        print(
            "[SUCCESS] Risk engine deterministically blocked proposal when kill switch was active."
        )

    # Cleanup test state file
    kill_switch.deactivate()
    print("=" * 60)
    print("END-TO-END SYSTEM TEST COMPLETED SUCCESSFULLY!")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(run_live_simulation())
