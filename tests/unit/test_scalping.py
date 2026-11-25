"""Tests for scalping/order-flow indicators and backtester scalp exits (breakeven, time stop)."""

from datetime import UTC, datetime, timedelta

from trading_platform.common.models import (
    Instrument,
    MarketEvent,
    MarketType,
    OrderSide,
    TradeProposal,
)
from trading_platform.data.replay import generate_synthetic_candles
from trading_platform.features.engine import FeatureEngine
from trading_platform.features.indicators import (
    compute_relative_volume,
    compute_volume_delta,
    compute_vwap_bands,
    estimate_bar_delta,
)
from trading_platform.simulation.backtest import BacktestEngine
from trading_platform.strategies.baseline import BaseStrategy

T0 = datetime(2026, 1, 1, tzinfo=UTC)


def make_instrument(taker_fee: float = 0.0004) -> Instrument:
    return Instrument(
        instrument_id="BTC-USDT",
        venue="paper",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.0001,
        min_notional=10.0,
        maker_fee_rate=0.0002,
        taker_fee_rate=taker_fee,
    )


# ----------------------------------------------------------------- indicators


def test_vwap_bands_symmetry_and_zscore() -> None:
    prices = [100.0, 102.0] * 25
    vols = [1.0] * 50
    bands = compute_vwap_bands(prices, vols, period=50)
    assert bands is not None
    assert round(bands["vwap_roll"], 6) == 101.0
    assert round(bands["vwap_std"], 6) == 1.0
    assert round(bands["vwap_upper_2"] - bands["vwap_roll"], 6) == 2.0
    assert round(bands["vwap_zscore"], 6) == 1.0  # last price 102 is +1 sigma
    assert compute_vwap_bands(prices[:10], vols[:10], period=50) is None


def test_bar_delta_sign() -> None:
    assert estimate_bar_delta(high=10, low=9, close=10, volume=5) == 5.0
    assert estimate_bar_delta(high=10, low=9, close=9, volume=5) == -5.0
    assert estimate_bar_delta(high=10, low=10, close=10, volume=5) == 0.0


def test_volume_delta_detects_bullish_divergence() -> None:
    # First half: selling into a low at 95. Second half: lower low at 94 but bars close strong.
    highs = [100.0] * 5 + [96.0] + [100.0] * 4 + [100.0] * 4 + [97.0] + [100.0] * 5
    lows = [99.0] * 5 + [95.0] + [99.0] * 4 + [99.0] * 4 + [94.0] + [99.0] * 5
    closes = [99.1] * 5 + [95.0] + [99.1] * 4 + [99.9] * 4 + [97.0] + [99.9] * 5
    vols = [10.0] * 20
    res = compute_volume_delta(highs, lows, closes, vols, period=20)
    assert res is not None
    assert res["cvd_bullish_divergence"] == 1.0
    assert res["delta_last"] > 0


def test_relative_volume() -> None:
    assert compute_relative_volume([1.0] * 20 + [3.0], period=20) == 3.0
    assert compute_relative_volume([1.0] * 5, period=20) is None


def test_feature_engine_emits_scalping_and_microstructure_features() -> None:
    events = generate_synthetic_candles(instrument_id="BTC-USDT", num_candles=80, start_time=T0)
    snap = FeatureEngine().compute_snapshot(
        "BTC-USDT",
        events,
        as_of=events[-1].event_time,
        microstructure={"book_imbalance": 0.3, "spread_bps": 1.2},
    )
    assert snap is not None
    for key in ("ema_9", "vwap_roll", "vwap_zscore", "rvol_20", "cvd_slope", "high", "low"):
        assert key in snap.values
    assert snap.values["book_imbalance"] == 0.3
    assert snap.values["spread_bps"] == 1.2


# ----------------------------------------------------------------- backtester


class _OneShotStrategy(BaseStrategy):
    """Enters once with a far target so only the time stop can close the trade."""

    def __init__(self) -> None:
        super().__init__("oneshot")
        self.fired = False

    def evaluate(self, snapshot, instrument, current_position=0.0):  # type: ignore[no-untyped-def]
        if self.fired:
            return None
        self.fired = True
        return TradeProposal(
            strategy_id="oneshot",
            instrument_id=instrument.instrument_id,
            side=OrderSide.BUY,
            suggested_price=100.0,
            suggested_quantity=0.5,
            entry_condition="test",
            invalidation_condition="test",
            stop_policy={"stop_price": 1.0},
            exit_policy={"target_price": 1e9, "time_stop_seconds": 300},
            expected_edge_after_costs=50.0,
            expires_at=T0 + timedelta(days=1),
        )


def _flat_candles(n: int) -> list[MarketEvent]:
    return [
        MarketEvent(
            market_type=MarketType.CRYPTO_SPOT,
            venue="paper",
            instrument_id="BTC-USDT",
            event_type="candle",
            event_time=T0 + timedelta(minutes=i),
            received_at=T0 + timedelta(minutes=i),
            payload={"open": 100.0, "high": 100.2, "low": 99.8, "close": 100.0, "volume": 5.0},
        )
        for i in range(n)
    ]


def test_backtester_honours_time_stop() -> None:
    engine = BacktestEngine(instrument=make_instrument(), strategy=_OneShotStrategy())
    summary = engine.run(_flat_candles(20))
    assert summary.total_trades == 1  # closed by the 5-minute time stop, not left open
