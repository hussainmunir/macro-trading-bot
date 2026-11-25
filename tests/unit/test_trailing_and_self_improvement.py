"""Unit tests for percentage profit-locking trailing stops, dynamic SMAs, and continuous backtest state persistence."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from trading_platform.agents.skills_adapter import evaluate_entry_timing
from trading_platform.api import server
from trading_platform.common.http_client import get_shared_ssl_context, make_async_client
from trading_platform.common.models import MarketEvent, MarketType
from trading_platform.execution.chandelier_exit import evaluate_chandelier_trailing_stop
from trading_platform.features.engine import FeatureEngine
from trading_platform.learning.strategy_registry import (
    DEFAULT_STRATEGY_PARAMS,
    StrategyParameterRegistry,
)


def _build_candle_events(closes: list[float], instrument_id: str = "BTC-USDT") -> list[MarketEvent]:
    base_time = datetime(2026, 1, 1, tzinfo=timezone.utc)
    events: list[MarketEvent] = []
    for idx, close in enumerate(closes):
        t = base_time + timedelta(minutes=15 * idx)
        events.append(
            MarketEvent(
                event_id=f"test-{idx}",
                venue="binance",
                market_type=MarketType.CRYPTO_SPOT,
                instrument_id=instrument_id,
                event_type="candle",
                event_time=t,
                received_at=t,
                payload={
                    "open": close - 0.5,
                    "high": close + 1.0,
                    "low": close - 1.0,
                    "close": close,
                    "volume": 100.0 + idx,
                },
            )
        )
    return events


def test_pct_profit_trail_bnb_and_btc_long_cases() -> None:
    """Protect realized-fee-positive gains early once a LONG exceeds pct_trail_activation."""
    bnb = evaluate_chandelier_trailing_stop(
        direction="LONG",
        entry_price=591.04,
        current_price=593.00,
        highest_price=593.00,
        lowest_price=591.00,
        current_stop=587.20,
        take_profit=597.54,
        atr_14=0.8,
        ticks_held=60,
        initial_risk=3.84,
        pct_trail_activation=0.0028,
        pct_trail_gap=0.0006,
        pct_trail_min_lock=0.0022,
    )
    assert bnb.trailing_type == "PROFIT_TRAIL_PCT"
    assert not bnb.is_stop_triggered
    assert 592.60 <= bnb.new_trailing_stop < 593.00
    locked_bnb_pct = (bnb.new_trailing_stop - 591.04) / 591.04
    assert 0.0026 <= locked_bnb_pct <= 0.0028

    btc = evaluate_chandelier_trailing_stop(
        direction="LONG",
        entry_price=64742.82,
        current_price=65030.00,
        highest_price=65030.00,
        lowest_price=64700.00,
        current_stop=64969.42,
        take_profit=65453.16,
        atr_14=50.0,
        ticks_held=120,
        initial_risk=420.0,
        pct_trail_activation=0.0028,
        pct_trail_gap=0.0006,
        pct_trail_min_lock=0.0022,
    )
    assert btc.trailing_type == "PROFIT_TRAIL_PCT"
    assert not btc.is_stop_triggered
    assert 64985.0 <= btc.new_trailing_stop < 65030.00
    locked_btc_pct = (btc.new_trailing_stop - 64742.82) / 64742.82
    assert 0.0037 <= locked_btc_pct <= 0.0040


def test_pct_profit_trail_short_direction() -> None:
    """Mirror percentage trailing profit lock works cleanly for SHORT positions."""
    short = evaluate_chandelier_trailing_stop(
        direction="SHORT",
        entry_price=100.0,
        current_price=99.50,
        highest_price=100.10,
        lowest_price=99.50,
        current_stop=101.00,
        take_profit=98.50,
        atr_14=0.3,
        ticks_held=30,
        initial_risk=1.0,
        pct_trail_activation=0.0028,
        pct_trail_gap=0.0006,
        pct_trail_min_lock=0.0022,
    )
    assert short.trailing_type == "PROFIT_TRAIL_PCT"
    assert not short.is_stop_triggered
    assert 99.50 < short.new_trailing_stop <= 100.0 * (1.0 - 0.0022)


def test_pct_profit_trail_bootstrap_safety_and_monotonic_tightening() -> None:
    """Below activation stays untouched, pullback trails never cross spot, and stops only tighten."""
    below = evaluate_chandelier_trailing_stop(
        direction="LONG",
        entry_price=100.0,
        current_price=100.20,
        highest_price=100.20,
        lowest_price=99.90,
        current_stop=99.0,
        take_profit=102.0,
        atr_14=0.3,
        ticks_held=20,
        initial_risk=1.0,
        pct_trail_activation=0.0028,
        pct_trail_gap=0.0006,
        pct_trail_min_lock=0.0022,
    )
    assert below.trailing_type != "PROFIT_TRAIL_PCT"
    assert below.new_trailing_stop == 99.0

    # Peak triggered (+0.50%), then pulled back (+0.31%) — candidate must remain strictly < current_price
    pullback_long = evaluate_chandelier_trailing_stop(
        direction="LONG",
        entry_price=100.0,
        current_price=100.31,
        highest_price=100.50,
        lowest_price=99.90,
        current_stop=99.0,
        take_profit=102.0,
        atr_14=0.3,
        ticks_held=40,
        initial_risk=1.0,
        pct_trail_activation=0.0028,
        pct_trail_gap=0.0006,
        pct_trail_min_lock=0.0022,
    )
    assert not pullback_long.is_stop_triggered
    assert 100.22 <= pullback_long.new_trailing_stop < 100.31

    # Already tighter stop must never loosen
    tighter = evaluate_chandelier_trailing_stop(
        direction="LONG",
        entry_price=591.04,
        current_price=593.00,
        highest_price=593.00,
        lowest_price=591.00,
        current_stop=592.85,
        take_profit=597.54,
        atr_14=0.8,
        ticks_held=80,
        initial_risk=3.84,
        pct_trail_activation=0.0028,
        pct_trail_gap=0.0006,
        pct_trail_min_lock=0.0022,
    )
    assert tighter.new_trailing_stop >= 592.85


def test_feature_engine_sma_periods_and_custom_entry_timing() -> None:
    """FeatureEngine exposes SMA 9/13/21/34 plus custom periods, and entry timing falls back to closes."""
    # Gentle downtrend followed by a sharp upward cross in recent 8 bars
    closes = [110.0 - 0.3 * i for i in range(30)] + [102.0, 104.0, 106.5, 109.0, 111.5, 114.0, 116.5, 119.0]
    events = _build_candle_events(closes, instrument_id="BTC-USDT")
    engine = FeatureEngine()
    snap = engine.compute_snapshot(
        instrument_id="BTC-USDT",
        events=events,
        as_of=events[-1].event_time,
        sma_periods=(8, 30),
    )
    assert snap is not None
    for period in (9, 13, 21, 34, 8, 30):
        assert f"sma_{period}" in snap.values

    # Omit sma_8 / sma_30 and invert sma_9 < sma_21 to confirm evaluate_entry_timing computes sma_8/sma_30 from closes
    partial_indicators = {k: v for k, v in snap.values.items() if k not in ("sma_8", "sma_30")}
    partial_indicators["sma_9"] = 90.0
    partial_indicators["sma_21"] = 150.0
    partial_indicators["rsi_14"] = 60.0
    partial_indicators["adx_14"] = 28.0
    partial_indicators["macd_histogram"] = 0.5
    signal = evaluate_entry_timing(
        instrument_id="BTC-USDT",
        current_price=closes[-1],
        indicators=partial_indicators,
        fast_period=8,
        slow_period=30,
        rsi_threshold=50.0,
        regime="BULLISH_TREND",
        htf_data={"htf_1h_trend": "BULLISH"},
        closes=closes,
        ignore_policy=True,
    )
    assert signal.triggered
    assert signal.direction == "LONG"


def test_strategy_registry_persists_pct_trail_keys(tmp_path: Path) -> None:
    """StrategyParameterRegistry includes pct_trail_* defaults and persists overrides atomically."""
    registry_path = tmp_path / "strategy_params.json"
    reg = StrategyParameterRegistry(persistence_path=registry_path)
    defaults = reg.get_params("BNB-USDT")
    assert defaults["pct_trail_activation"] is DEFAULT_STRATEGY_PARAMS["pct_trail_activation"] is None
    assert defaults["pct_trail_gap"] == DEFAULT_STRATEGY_PARAMS["pct_trail_gap"] == 0.0006
    assert defaults["pct_trail_min_lock"] == DEFAULT_STRATEGY_PARAMS["pct_trail_min_lock"] == 0.0022

    reg.update_params(
        "BNB-USDT",
        {"pct_trail_activation": 0.0031, "pct_trail_gap": 0.0005, "pct_trail_min_lock": 0.0024},
        oos_metrics={"profit_factor": 1.35, "win_rate": 0.58},
        source="unit_test",
    )
    reloaded = StrategyParameterRegistry(persistence_path=registry_path)
    params = reloaded.get_params("BNB-USDT")
    assert params["pct_trail_activation"] == 0.0031
    assert params["pct_trail_gap"] == 0.0005
    assert params["pct_trail_min_lock"] == 0.0024


def test_continuous_backtest_state_save_and_load_roundtrip(tmp_path: Path, monkeypatch) -> None:
    """Continuous backtest counters, reports, and promotion candidates round-trip across restarts."""
    state_file = tmp_path / "continuous_backtest_state.json"
    original_config = {
        k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
        for k, v in server.continuous_backtest_config.items()
    }
    monkeypatch.setattr(server, "CONTINUOUS_BACKTEST_STATE_PATH", state_file)
    try:
        server.continuous_backtest_config["total_cycles_completed"] = 7
        server.continuous_backtest_config["total_lessons_accumulated"] = 19
        server.continuous_backtest_config["current_index"] = 3
        server.continuous_backtest_config["last_cycle_summary"] = "Walk-forward cycle #7 on XAU-USD"
        server.continuous_backtest_config["reports"] = {
            "XAU-USD": {"oos_trades": 42, "oos_profit_factor": 1.41, "promotable": True}
        }
        server.continuous_backtest_config["promotion_candidates"] = {
            "XAU-USD": {"status": "promoted", "profit_factor": 1.41}
        }
        server._save_continuous_backtest_state()
        assert state_file.exists()

        # Mutate in-memory state, then reload from disk
        server.continuous_backtest_config["total_cycles_completed"] = 0
        server.continuous_backtest_config["total_lessons_accumulated"] = 0
        server.continuous_backtest_config["current_index"] = 0
        server.continuous_backtest_config["last_cycle_summary"] = "Reset"
        server.continuous_backtest_config["reports"] = {}
        server.continuous_backtest_config["promotion_candidates"] = {}

        server._load_continuous_backtest_state()
        assert server.continuous_backtest_config["total_cycles_completed"] == 7
        assert server.continuous_backtest_config["total_lessons_accumulated"] == 19
        assert server.continuous_backtest_config["current_index"] == 3
        assert server.continuous_backtest_config["last_cycle_summary"] == "Walk-forward cycle #7 on XAU-USD"
        assert server.continuous_backtest_config["reports"]["XAU-USD"]["oos_trades"] == 42
        assert server.continuous_backtest_config["promotion_candidates"]["XAU-USD"]["status"] == "promoted"
    finally:
        server.continuous_backtest_config.clear()
        server.continuous_backtest_config.update(original_config)


def test_shared_ssl_context_and_make_async_client_reuses_context() -> None:
    """HTTP client factory reuses a single cached SSLContext to prevent CA re-parsing stalls."""
    import asyncio

    ctx1 = get_shared_ssl_context()
    ctx2 = get_shared_ssl_context()
    assert ctx1 is ctx2

    async def _create_and_close() -> None:
        async with make_async_client(timeout=2.0) as client:
            assert client._transport is not None

    asyncio.run(_create_and_close())
