"""Deterministic technical indicators with point-in-time calculation and no look-ahead.

Formulas:
- SMA: Simple Moving Average
- EMA: Exponential Moving Average
- RSI: Relative Strength Index (Wilder's smoothing)
- ATR: Average True Range (Wilder's smoothing)
- VWAP: Volume Weighted Average Price
"""

from collections.abc import Sequence
from typing import Any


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


def compute_bollinger_bands(
    closes: Sequence[float],
    period: int = 20,
    std_dev_mult: float = 2.0,
) -> dict[str, float] | None:
    """Compute Bollinger Bands: Upper, Middle (SMA), Lower, Bandwidth (BBB), and %B."""
    if period <= 0 or len(closes) < period:
        return None
    window = closes[-period:]
    mid = sum(window) / period
    variance = sum((x - mid) ** 2 for x in window) / period
    std_dev = variance ** 0.5

    upper = mid + (std_dev_mult * std_dev)
    lower = mid - (std_dev_mult * std_dev)
    last_close = closes[-1]

    width = (upper - lower) / mid if mid > 0 else 0.0
    ulr = upper - lower
    percent_b = (last_close - lower) / ulr if ulr > 1e-9 else 0.5

    return {
        "bb_mid": mid,
        "bb_upper": upper,
        "bb_lower": lower,
        "bb_width": width,
        "bb_percent_b": percent_b,
    }


def compute_macd(
    closes: Sequence[float],
    fast_period: int = 12,
    slow_period: int = 26,
    signal_period: int = 9,
) -> dict[str, float] | None:
    """Compute MACD line, Signal line, and MACD Histogram."""
    if len(closes) < max(fast_period, slow_period) + signal_period:
        return None

    # Calculate EMA fast series
    k_fast = 2.0 / (fast_period + 1.0)
    ema_fast = sum(closes[:fast_period]) / fast_period
    fast_series = [ema_fast]
    for c in closes[fast_period:]:
        ema_fast = (c * k_fast) + (ema_fast * (1.0 - k_fast))
        fast_series.append(ema_fast)

    # Calculate EMA slow series
    k_slow = 2.0 / (slow_period + 1.0)
    ema_slow = sum(closes[:slow_period]) / slow_period
    slow_series = [ema_slow]
    for c in closes[slow_period:]:
        ema_slow = (c * k_slow) + (ema_slow * (1.0 - k_slow))
        slow_series.append(ema_slow)

    # Align fast and slow series to compute MACD line
    # fast_series has length: len(closes) - fast_period + 1
    # slow_series has length: len(closes) - slow_period + 1
    diff_len = len(slow_series)
    macd_line_series: list[float] = []
    for i in range(diff_len):
        f_idx = len(fast_series) - diff_len + i
        macd_val = fast_series[f_idx] - slow_series[i]
        macd_line_series.append(macd_val)

    if len(macd_line_series) < signal_period:
        return None

    # Calculate Signal line (EMA of MACD line)
    k_sig = 2.0 / (signal_period + 1.0)
    signal = sum(macd_line_series[:signal_period]) / signal_period
    for m in macd_line_series[signal_period:]:
        signal = (m * k_sig) + (signal * (1.0 - k_sig))

    curr_macd = macd_line_series[-1]
    hist = curr_macd - signal

    return {
        "macd": curr_macd,
        "macd_signal": signal,
        "macd_hist": hist,
    }


def compute_supertrend(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
    multiplier: float = 3.0,
) -> dict[str, float] | None:
    """Compute ATR SuperTrend line, direction (+1 Bullish / -1 Bearish), and distance pct."""
    n = len(closes)
    if n <= period or len(highs) != n or len(lows) != n:
        return None

    # Calculate True Ranges
    true_ranges: list[float] = []
    for i in range(1, n):
        tr = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
        true_ranges.append(tr)

    if len(true_ranges) < period:
        return None

    atr = sum(true_ranges[:period]) / period
    atrs: list[float] = [atr]
    for i in range(period, len(true_ranges)):
        atr = (atr * (period - 1) + true_ranges[i]) / period
        atrs.append(atr)

    # Calculate SuperTrend bands iteratively starting at index `period`
    start_idx = period
    upper_band = 0.0
    lower_band = 0.0
    supertrend = 0.0
    direction = 1  # 1 = bullish, -1 = bearish

    for k in range(len(atrs)):
        idx = start_idx + k
        curr_atr = atrs[k]
        hl2 = (highs[idx] + lows[idx]) / 2.0

        curr_upper = hl2 + (multiplier * curr_atr)
        curr_lower = hl2 - (multiplier * curr_atr)

        if k == 0:
            upper_band = curr_upper
            lower_band = curr_lower
            supertrend = lower_band
            direction = 1
            continue

        prev_close = closes[idx - 1]
        prev_upper = upper_band
        prev_lower = lower_band

        # Adjust bands
        if curr_lower > prev_lower or prev_close < prev_lower:
            lower_band = curr_lower
        else:
            lower_band = prev_lower

        if curr_upper < prev_upper or prev_close > prev_upper:
            upper_band = curr_upper
        else:
            upper_band = prev_upper

        # Direction flip check
        curr_close = closes[idx]
        if direction == 1:
            if curr_close < lower_band:
                direction = -1
                supertrend = upper_band
            else:
                supertrend = lower_band
        else:
            if curr_close > upper_band:
                direction = 1
                supertrend = lower_band
            else:
                supertrend = upper_band

    last_close = closes[-1]
    pct_dist = abs(last_close - supertrend) / last_close if last_close > 0 else 0.0

    return {
        "supertrend": supertrend,
        "supertrend_direction": float(direction),
        "supertrend_distance_pct": pct_dist * 100.0,
    }


def compute_natr(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> float | None:
    """Compute Normalized Average True Range (NATR = ATR / Close * 100)."""
    atr = compute_atr(highs, lows, closes, period)
    if atr is None or not closes or closes[-1] <= 0:
        return None
    return (atr / closes[-1]) * 100.0


def compute_adx(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    period: int = 14,
) -> dict[str, float] | None:
    """Compute Average Directional Index (ADX) to determine true trend strength."""
    n = len(closes)
    if n <= period * 2 or len(highs) != n or len(lows) != n:
        return None

    plus_dm: list[float] = []
    minus_dm: list[float] = []
    tr_list: list[float] = []

    for i in range(1, n):
        up_move = highs[i] - highs[i - 1]
        down_move = lows[i - 1] - lows[i]

        pdm = up_move if (up_move > down_move and up_move > 0) else 0.0
        mdm = down_move if (down_move > up_move and down_move > 0) else 0.0
        tr = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))

        plus_dm.append(pdm)
        minus_dm.append(mdm)
        tr_list.append(tr)

    if len(tr_list) < period:
        return None

    # Smoothed initial values
    tr_smooth = sum(tr_list[:period])
    plus_smooth = sum(plus_dm[:period])
    minus_smooth = sum(minus_dm[:period])

    dx_list: list[float] = []
    for i in range(period, len(tr_list)):
        tr_smooth = tr_smooth - (tr_smooth / period) + tr_list[i]
        plus_smooth = plus_smooth - (plus_smooth / period) + plus_dm[i]
        minus_smooth = minus_smooth - (minus_smooth / period) + minus_dm[i]

        pdi = (100.0 * plus_smooth / tr_smooth) if tr_smooth > 0 else 0.0
        mdi = (100.0 * minus_smooth / tr_smooth) if tr_smooth > 0 else 0.0
        di_sum = pdi + mdi
        dx = (100.0 * abs(pdi - mdi) / di_sum) if di_sum > 0 else 0.0
        dx_list.append(dx)

    if len(dx_list) < period:
        return None

    adx = sum(dx_list[:period]) / period
    for dx in dx_list[period:]:
        adx = (adx * (period - 1) + dx) / period

    return {
        "adx": adx,
        "plus_di": pdi,
        "minus_di": mdi,
        "is_trending": adx >= 25.0,
    }


def compute_ttm_squeeze(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    bb_period: int = 20,
    bb_mult: float = 2.0,
    kc_period: int = 20,
    kc_mult: float = 1.5,
) -> dict[str, Any] | None:
    """Compute John Carter's TTM Squeeze metric using Bollinger Bands and Keltner Channels.
    
    When Bollinger Bands contract inside the Keltner Channels (squeeze_on = True),
    volatility is coiling for an explosive expansion.
    When Bollinger Bands expand outside (squeeze_fired = True), high-momentum breakout starts.
    """
    n = len(closes)
    if n < max(bb_period, kc_period) + 1:
        return None

    # 1. Bollinger Bands
    bb = compute_bollinger_bands(closes, period=bb_period, std_dev_mult=bb_mult)
    if not bb:
        return None

    # 2. Keltner Channels (EMA midline + ATR * multiplier)
    ema_mid = compute_ema(closes, period=kc_period)
    atr = compute_atr(highs, lows, closes, period=kc_period)
    if ema_mid is None or atr is None:
        return None

    kc_upper = ema_mid + (atr * kc_mult)
    kc_lower = ema_mid - (atr * kc_mult)

    bb_upper = bb["bb_upper"]
    bb_lower = bb["bb_lower"]

    # Squeeze is ON when BB is completely inside KC (compression)
    squeeze_on = (bb_lower > kc_lower) and (bb_upper < kc_upper)
    # Squeeze is FIRED when BB expands beyond KC (expansion release)
    squeeze_fired = (bb_lower <= kc_lower) or (bb_upper >= kc_upper)

    # Momentum oscillator: Linear regression / distance from midline
    momentum = closes[-1] - ((ema_mid + bb["bb_mid"]) / 2.0)

    return {
        "squeeze_on": squeeze_on,
        "squeeze_fired": squeeze_fired,
        "squeeze_momentum": momentum,
        "kc_upper": kc_upper,
        "kc_lower": kc_lower,
    }




# ---------------------------------------------------------------------------
# Scalping / order-flow indicators
# ---------------------------------------------------------------------------


def compute_vwap_bands(
    typical_prices: Sequence[float],
    volumes: Sequence[float],
    period: int = 50,
) -> dict[str, float] | None:
    """Rolling VWAP with volume-weighted standard-deviation bands (+-1 and +-2 sigma).

    A rolling window is used instead of a daily reset because crypto trades 24/7 and the
    midnight-UTC reset produces noisy early-session values.
    """
    n = len(typical_prices)
    if period <= 1 or n < period or len(volumes) != n:
        return None
    prices = typical_prices[-period:]
    vols = volumes[-period:]
    total_vol = sum(vols)
    if total_vol <= 0.0:
        return None
    vwap = sum(p * v for p, v in zip(prices, vols, strict=True)) / total_vol
    variance = sum(v * (p - vwap) ** 2 for p, v in zip(prices, vols, strict=True)) / total_vol
    std = variance**0.5
    last = typical_prices[-1]
    zscore = (last - vwap) / std if std > 0 else 0.0
    return {
        "vwap_roll": vwap,
        "vwap_std": std,
        "vwap_upper_1": vwap + std,
        "vwap_lower_1": vwap - std,
        "vwap_upper_2": vwap + 2.0 * std,
        "vwap_lower_2": vwap - 2.0 * std,
        "vwap_zscore": zscore,
    }


def estimate_bar_delta(high: float, low: float, close: float, volume: float) -> float:
    """Approximate signed aggressor volume of one bar from its close location.

    Without tick data, buy-minus-sell volume is estimated as volume * CLV, where
    CLV = ((close - low) - (high - close)) / (high - low) in [-1, 1]. This is a proxy:
    real CVD from the trade tape (see data/adapters/cvd_adapter.py) is preferred when available.
    """
    rng = high - low
    if rng <= 0.0 or volume <= 0.0:
        return 0.0
    clv = ((close - low) - (high - close)) / rng
    return volume * clv


def compute_volume_delta(
    highs: Sequence[float],
    lows: Sequence[float],
    closes: Sequence[float],
    volumes: Sequence[float],
    period: int = 20,
    slope_lookback: int = 5,
) -> dict[str, float] | None:
    """Candle-approximated CVD over a rolling window, its slope, and a normalized last delta.

    Also flags CVD/price divergence over the window:
    - bullish: price prints a lower low in the recent half while CVD prints a higher low
      (sellers are exhausted / passive buyers absorbing).
    - bearish: price prints a higher high while CVD prints a lower high.
    """
    n = len(closes)
    if n < period or len(highs) != n or len(lows) != n or len(volumes) != n or period < 4:
        return None
    deltas = [
        estimate_bar_delta(highs[i], lows[i], closes[i], volumes[i]) for i in range(n - period, n)
    ]
    cvd: list[float] = []
    running = 0.0
    for d in deltas:
        running += d
        cvd.append(running)

    lb = min(slope_lookback, period - 1)
    cvd_slope = cvd[-1] - cvd[-1 - lb]
    window_vol = sum(volumes[-period:])
    avg_vol = window_vol / period if window_vol > 0 else 0.0

    half = period // 2
    w_lows, w_highs = lows[-period:], highs[-period:]
    early_low_idx = min(range(half), key=lambda i: w_lows[i])
    late_low_idx = min(range(half, period), key=lambda i: w_lows[i])
    early_high_idx = max(range(half), key=lambda i: w_highs[i])
    late_high_idx = max(range(half, period), key=lambda i: w_highs[i])

    bullish_div = (
        w_lows[late_low_idx] < w_lows[early_low_idx] and cvd[late_low_idx] > cvd[early_low_idx]
    )
    bearish_div = (
        w_highs[late_high_idx] > w_highs[early_high_idx]
        and cvd[late_high_idx] < cvd[early_high_idx]
    )

    return {
        "cvd_window": cvd[-1],
        "cvd_slope": cvd_slope,
        "delta_last": deltas[-1],
        "delta_last_norm": deltas[-1] / avg_vol if avg_vol > 0 else 0.0,
        "cvd_bullish_divergence": 1.0 if bullish_div else 0.0,
        "cvd_bearish_divergence": 1.0 if bearish_div else 0.0,
    }


def compute_relative_volume(volumes: Sequence[float], period: int = 20) -> float | None:
    """Relative volume (RVOL): last bar volume divided by mean of the preceding `period` bars."""
    if period <= 0 or len(volumes) < period + 1:
        return None
    baseline = sum(volumes[-period - 1 : -1]) / period
    if baseline <= 0.0:
        return None
    return volumes[-1] / baseline
