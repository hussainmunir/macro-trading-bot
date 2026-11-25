"""Unit test for isolated adaptive self-improving backtesting engine."""

from datetime import UTC, datetime, timedelta
import pytest

from trading_platform.common.models import Instrument, MarketType
from trading_platform.data.replay import generate_synthetic_candles
from trading_platform.simulation.adaptive_backtest import AdaptiveBacktestEngine


def test_adaptive_backtest_runs_and_improves():
    inst = Instrument(
        instrument_id="BTC-USDT",
        venue="binance",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.0001,
        min_notional=10.0,
    )

    engine = AdaptiveBacktestEngine(instrument=inst, initial_capital=1000.0)

    # Generate 150 synthetic candles
    candles = generate_synthetic_candles(
        instrument_id="BTC-USDT",
        num_candles=150,
        interval_seconds=60,
        start_price=60000.0,
    )

    result = engine.run_self_improving_backtest(
        events=candles,
        generations_count=3,
        timeframe="1m",
    )

    assert result.instrument_id == "BTC-USDT"
    assert len(result.generations) == 3
    assert len(result.learned_optimizations) == 3
    assert result.initial_capital == 1000.0
    assert isinstance(result.final_capital, float)

    # Check generation progression
    for gen in result.generations:
        assert gen.generation in (1, 2, 3)
        assert "fast_period" in gen.parameters
        assert "slow_period" in gen.parameters
        assert len(gen.improvement_summary) > 0

    # Ensure trade record structure is detailed
    for t in result.trades:
        assert t.instrument_id == "BTC-USDT"
        assert t.entry_price > 0
        assert t.exit_price > 0
        assert t.exit_reason in ("STOP_LOSS", "TAKE_PROFIT", "SESSION_CLOSE")


def _inst() -> Instrument:
    return Instrument(
        instrument_id="BTC-USDT", venue="binance", market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC", quote_asset="USDT", tick_size=0.01, lot_size=0.0001, min_notional=10.0,
    )


def test_walk_forward_reports_oos_and_promotion_gate():
    engine = AdaptiveBacktestEngine(instrument=_inst(), initial_capital=1000.0)
    candles = generate_synthetic_candles(instrument_id="BTC-USDT", num_candles=200, interval_seconds=60)
    result = engine.run_self_improving_backtest(events=candles, generations_count=3, timeframe="1m")
    assert set(result.oos_metrics) >= {"trades", "win_rate_pct", "profit_factor", "expectancy_usd", "max_drawdown_pct"}
    assert result.total_trades_count == result.oos_metrics["trades"] == len(result.trades)
    # Too few OOS trades on 200 bars -> never promotable if below minimum trades
    if result.oos_metrics["trades"] < engine.PROMOTE_MIN_TRADES:
        assert result.promotable is False
    # OOS trades only come from bars after the first train chunk (first 25% of bars)
    first_oos_time = candles[50].event_time.strftime("%Y-%m-%d %H:%M")
    for t in result.trades:
        assert t.entry_time >= first_oos_time
        # Net P&L includes both entry and exit fees
        assert abs(t.net_pnl - (t.gross_pnl - t.fees)) < 1e-3


def test_backtest_does_not_write_live_trade_memory(monkeypatch):
    from trading_platform.agents import skills_adapter

    calls: list[object] = []
    monkeypatch.setattr(
        skills_adapter.trade_memory_engine, "record_completed_trade", lambda *a, **k: calls.append(k)
    )
    engine = AdaptiveBacktestEngine(instrument=_inst())
    candles = generate_synthetic_candles(instrument_id="BTC-USDT", num_candles=120, interval_seconds=60)
    engine.run_self_improving_backtest(events=candles, generations_count=3)
    assert calls == []

