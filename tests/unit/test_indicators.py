"""Unit tests for deterministic technical indicators."""

from trading_platform.features.indicators import (
    compute_atr,
    compute_ema,
    compute_rsi,
    compute_sma,
    compute_vwap,
)


def test_compute_sma() -> None:
    """Test SMA calculations and insufficient history handling."""
    assert compute_sma([1.0, 2.0, 3.0], period=3) == 2.0
    assert compute_sma([1.0, 2.0], period=3) is None
    assert compute_sma([10.0, 20.0, 30.0, 40.0], period=2) == 35.0


def test_compute_ema() -> None:
    """Test EMA calculation."""
    values = [10.0, 11.0, 12.0, 13.0, 14.0]
    ema = compute_ema(values, period=3)
    assert ema is not None
    assert round(ema, 2) == 13.0


def test_compute_rsi() -> None:
    """Test RSI bounded between 0 and 100."""
    uptrend = [float(i) for i in range(1, 30)]
    rsi = compute_rsi(uptrend, period=14)
    assert rsi is not None
    assert rsi == 100.0  # Perfect consecutive gains

    downtrend = [float(30 - i) for i in range(1, 30)]
    rsi_down = compute_rsi(downtrend, period=14)
    assert rsi_down is not None
    assert rsi_down < 5.0


def test_compute_atr() -> None:
    """Test ATR calculation on high/low/close prices."""
    highs = [12.0, 13.0, 14.0, 15.0, 16.0]
    lows = [9.0, 10.0, 11.0, 12.0, 13.0]
    closes = [10.0, 11.0, 12.0, 13.0, 14.0]

    atr = compute_atr(highs, lows, closes, period=3)
    assert atr is not None
    assert atr > 0.0


def test_compute_vwap() -> None:
    """Test VWAP weighted calculation."""
    typical = [100.0, 110.0]
    volumes = [10.0, 20.0]
    # (100*10 + 110*20) / 30 = (1000 + 2200) / 30 = 3200 / 30 = 106.6667
    vwap = compute_vwap(typical, volumes)
    assert vwap is not None
    assert round(vwap, 2) == 106.67
