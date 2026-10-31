"""Unit and simulation tests for event-driven backtesting."""

from datetime import UTC, datetime

from trading_platform.common.models import Instrument, MarketType
from trading_platform.data.replay import generate_synthetic_candles
from trading_platform.simulation.backtest import BacktestEngine
from trading_platform.strategies.baseline import BaselineMomentumStrategy


def test_backtest_execution_and_metrics() -> None:
    """Test full event-driven backtest produces realistic net-of-costs metrics."""
    inst = Instrument(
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
    events = generate_synthetic_candles(
        instrument_id="BTC-USDT",
        num_candles=120,
        start_time=datetime(2026, 1, 1, tzinfo=UTC),
    )

    strategy = BaselineMomentumStrategy()
    engine = BacktestEngine(instrument=inst, strategy=strategy, initial_cash=1000.0)

    summary = engine.run(events)

    assert summary.initial_cash == 1000.0
    assert summary.total_trades > 0
    assert summary.total_fees > 0.0
    # Net PnL must equal Gross PnL minus total fees
    assert round(summary.net_pnl, 2) == round(summary.gross_pnl - summary.total_fees, 2)
