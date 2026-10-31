"""Unit tests for Phase 5 skills adapter, Phase 6 API, Phase 7 experiments,
and Phase 8 security gates.
"""

import pytest
from httpx import ASGITransport, AsyncClient

from trading_platform.agents.skills_adapter import (
    compute_volatility_adjusted_quantity,
    scan_breakout_candidates,
)
from trading_platform.api.server import app
from trading_platform.common.models import FeatureSnapshot, Instrument, MarketType, utc_now
from trading_platform.config.settings import PlatformSettings
from trading_platform.data.replay import generate_synthetic_candles
from trading_platform.learning.registry import ExperimentRegistry
from trading_platform.risk.kill_switch import KillSwitch
from trading_platform.security.gatekeeper import ReleaseGatekeeper
from trading_platform.strategies.baseline import BaselineMomentumStrategy


def test_skills_adapter_calculations() -> None:
    """Test scanner and ATR position sizing in skills adapter."""
    inst = Instrument(
        instrument_id="BTC-USDT",
        venue="paper",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.0001,
    )
    # Risk budget $20, stop distance 500 -> 20 / 500 = 0.04
    qty = compute_volatility_adjusted_quantity(
        inst,
        entry_price=60000.0,
        atr=333.333,
        risk_budget_usd=20.0,
        stop_atr_multiple=1.5,
    )
    assert qty == 0.04

    # Scanner test
    snap = FeatureSnapshot(
        instrument_id="ETH-USDT",
        as_of=utc_now(),
        values={"close": 3500.0, "sma_21": 3400.0, "rsi_14": 65.0},
    )
    matches = scan_breakout_candidates([snap], min_rsi=60.0)
    assert matches == ["ETH-USDT"]


@pytest.mark.asyncio
async def test_api_health_and_kill_switch_endpoints() -> None:
    """Test API endpoints for health, readiness, and kill switch."""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Health
        res = await client.get("/health")
        assert res.status_code == 200
        assert res.json() == {"status": "ok"}

        # Trigger kill switch
        post_res = await client.post("/risk/kill-switch", json={"reason": "Testing endpoint"})
        assert post_res.status_code == 200
        assert post_res.json()["status"] == "activated"

        # Readiness should show degraded
        ready_res = await client.get("/ready")
        assert ready_res.status_code == 200
        assert ready_res.json()["status"] == "degraded"

        # Deactivate
        deact_res = await client.post("/risk/kill-switch/deactivate")
        assert deact_res.status_code == 200
        assert deact_res.json()["status"] == "deactivated"


def test_experiment_registry_walk_forward() -> None:
    """Test offline experiment registry and train/test holdout separation."""
    registry = ExperimentRegistry()
    events = generate_synthetic_candles(num_candles=60)
    inst = Instrument(
        instrument_id="BTC-USDT",
        venue="paper",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.0001,
    )
    strat = BaselineMomentumStrategy()

    record = registry.run_walk_forward_trial(
        experiment_id="exp-001",
        strategy=strat,
        instrument=inst,
        events=events,
        train_split_ratio=0.7,
        parameters={"fast": 9, "slow": 21},
    )
    assert record.experiment_id == "exp-001"
    assert "train bars" in record.dataset_window
    assert record.promoted is False


def test_release_gatekeeper(tmp_path: object) -> None:
    """Test Phase 8 pre-flight release gates."""
    settings = PlatformSettings()
    kill_switch = KillSwitch()
    gatekeeper = ReleaseGatekeeper(settings=settings, kill_switch=kill_switch)

    # Without operator signature, release gate fails
    gates = gatekeeper.evaluate_gates(has_operator_signature=False)
    assert any(g.name == "Operator Human Authorization" and not g.passed for g in gates)

    # With operator signature, passes all release gates
    gates_approved = gatekeeper.evaluate_gates(has_operator_signature=True)
    assert all(g.passed for g in gates_approved)
