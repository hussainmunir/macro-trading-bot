"""Deterministic technical indicators with point-in-time calculation and no look-ahead.

Formulas:
- SMA: Simple Moving Average
- EMA: Exponential Moving Average
- RSI: Relative Strength Index (Wilder's smoothing)
- ATR: Average True Range (Wilder's smoothing)
- VWAP: Volume Weighted Average Price
"""

from collections.abc import Sequence


def compute_sma(values: Sequence[float], period: int) -> float | None:
    """Compute Simple Moving Average. Returns None if insufficient history."""
    if period <= 0 or len(values) < period:
        return None
    window = values[-period:]
    return sum(window) / period


def compute_ema(values: Sequence[float], period: int) -> float | None:
    """Compute Exponential Moving Average over sequence."""
    if period <= 0 or len(values) < period:
        return None

    # Seed with SMA of the initial period
    k = 2.0 / (period + 1.0)
    ema = sum(values[:period]) / period

    for val in values[period:]:
        ema = (val * k) + (ema * (1.0 - k))

    return ema


def compute_rsi(prices: Sequence[float], period: int = 14) -> float | None:
    """Compute Relative Strength Index using Wilder's smoothing."""
    if period <= 0 or len(prices) <= period:
        return None

    gains: list[float] = []
    losses: list[float] = []

    for i in range(1, len(prices)):
        delta = prices[i] - prices[i - 1]
        if delta >= 0:
            gains.append(delta)
            losses.append(0.0)
        else:
            gains.append(0.0)
            losses.append(abs(delta))

    if len(gains) < period:
        return None

    # First average
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    # Wilder's smoothing for subsequent values
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period

    if avg_loss == 0.0:
        return 100.0 if avg_gain > 0 else 50.0

    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def compute_atr(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> float | None:
    """Compute Average True Range using Wilder's smoothing."""
    n = len(closes)
    if period <= 0 or n <= period or len(highs) != n or len(lows) != n:
        return None

    true_ranges: list[float] = []
    for i in range(1, n):
        tr1 = highs[i] - lows[i]
        tr2 = abs(highs[i] - closes[i - 1])
        tr3 = abs(lows[i] - closes[i - 1])
        true_ranges.append(max(tr1, tr2, tr3))

    if len(true_ranges) < period:
        return None

    atr = sum(true_ranges[:period]) / period
    for i in range(period, len(true_ranges)):
        atr = (atr * (period - 1) + true_ranges[i]) / period

    return atr


def compute_vwap(
    typical_prices: Sequence[float],
    volumes: Sequence[float],
) -> float | None:
    """Compute Volume Weighted Average Price."""
    if len(typical_prices) != len(volumes) or not typical_prices:
        return None

    cum_vol = sum(volumes)
    if cum_vol <= 0.0:
        return None

    cum_pv = sum(p * v for p, v in zip(typical_prices, volumes, strict=True))
    return cum_pv / cum_vol
