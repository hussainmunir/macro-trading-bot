"""Advanced Price Action & Market-Data Analysis Engine.

Implements rules-based price-action & volume-microstructure setups:
1. NR7 + Inside-Bar Volatility Compression Breakout (with RVOL confirmation)
   - PA_NR7_InsideBreakoutLong / PA_NR7_InsideBreakoutShort
2. Swing Failure Pattern (SFP) + RSI(14) Regular Divergence Reversal
   - PA_SFP_RSIDivLong / PA_SFP_RSIDivShort
"""
from __future__ import annotations

from typing import Any


def _compute_rsi_series(closes: list[float], period: int = 14) -> list[float]:
    n = len(closes)
    out = [50.0] * n
    if n <= period:
        return out
    gains = [max(0.0, closes[i] - closes[i - 1]) for i in range(1, n)]
    losses = [max(0.0, closes[i - 1] - closes[i]) for i in range(1, n)]
    avg_g = sum(gains[:period]) / period
    avg_l = sum(losses[:period]) / period
    for i in range(period, n):
        if i > period:
            avg_g = (avg_g * (period - 1) + gains[i - 1]) / period
            avg_l = (avg_l * (period - 1) + losses[i - 1]) / period
        if avg_l <= 1e-12:
            out[i] = 100.0
        else:
            rs = avg_g / avg_l
            out[i] = 100.0 - (100.0 / (1.0 + rs))
    return out


def compute_rvol(volumes: list[float] | None, period: int = 20) -> float:
    """Return Relative Volume (latest bar volume / SMA(volume, period)). Defaults to 1.0."""
    if not volumes or len(volumes) < period + 1:
        return 1.0
    hist = [float(v) for v in volumes[-(period + 1) : -1] if v is not None and float(v) > 0]
    if not hist:
        return 1.0
    avg_v = sum(hist) / len(hist)
    cur_v = float(volumes[-1] or 0.0)
    return round(cur_v / avg_v, 2) if avg_v > 0 and cur_v > 0 else 1.0


def evaluate_price_action_engine(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    opens: list[float] | None = None,
    volumes: list[float] | None = None,
    htf_1h_trend: str = "NEUTRAL",
) -> list[dict[str, Any]]:
    """Scan OHLCV bars for NR7/Inside-Bar breakouts and SFP + RSI divergence reversals."""
    n = len(closes)
    if n < 25 or len(highs) != n or len(lows) != n:
        return []

    cur_c = float(closes[-1])
    cur_h = float(highs[-1])
    cur_l = float(lows[-1])
    cur_o = float(opens[-1]) if (opens and len(opens) == n) else float(closes[-2])
    rvol = compute_rvol(volumes, 20)
    htf_up = str(htf_1h_trend or "NEUTRAL").upper()
    signals: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # 1. NR7 + Inside-Bar Volatility Compression Breakout
    # ------------------------------------------------------------------
    # Check if the previous bar (-2) was an NR7 and Inside Bar relative to (-3)
    ranges_7 = [float(highs[i] - lows[i]) for i in range(n - 8, n - 1)]
    prev_range = ranges_7[-1]
    is_nr7 = prev_range > 0 and prev_range <= min(ranges_7)
    is_inside = float(highs[-2]) <= float(highs[-3]) and float(lows[-2]) >= float(lows[-3])
    vol_ok = (not volumes) or rvol >= 1.3

    if is_nr7 and is_inside and vol_ok:
        sma20 = sum(closes[-20:]) / 20.0
        if cur_c > float(highs[-2]) and cur_c > cur_o and cur_c >= sma20 and "BEAR" not in htf_up:
            signals.append({
                "setup_name": "PA_NR7_InsideBreakoutLong",
                "direction": "LONG",
                "suggested_entry_price": cur_c,
                "rvol": rvol,
                "reason": f"NR7 + Inside-Bar bullish close breakout >{highs[-2]:.4g} (RVOL={rvol:.2f}x)",
            })
        elif cur_c < float(lows[-2]) and cur_c < cur_o and cur_c <= sma20 and "BULL" not in htf_up:
            signals.append({
                "setup_name": "PA_NR7_InsideBreakoutShort",
                "direction": "SHORT",
                "suggested_entry_price": cur_c,
                "rvol": rvol,
                "reason": f"NR7 + Inside-Bar bearish close breakdown <{lows[-2]:.4g} (RVOL={rvol:.2f}x)",
            })

    # ------------------------------------------------------------------
    # 2. Swing Failure Pattern (SFP) + Regular RSI(14) Divergence
    # ------------------------------------------------------------------
    rsi_series = _compute_rsi_series(closes, 14)
    cur_rsi = rsi_series[-1]
    ref_slice_start = max(0, n - 18)
    ref_slice_end = n - 3
    if ref_slice_end > ref_slice_start + 3:
        prior_low_idx = min(range(ref_slice_start, ref_slice_end), key=lambda idx: lows[idx])
        prior_high_idx = max(range(ref_slice_start, ref_slice_end), key=lambda idx: highs[idx])
        prior_low = float(lows[prior_low_idx])
        prior_high = float(highs[prior_high_idx])

        # Bullish SFP + Bullish RSI Divergence: sweep below prior swing low, close back above, higher RSI
        if cur_l < prior_low and cur_c > prior_low and cur_rsi > rsi_series[prior_low_idx] + 2.0 and cur_rsi < 55.0:
            signals.append({
                "setup_name": "PA_SFP_RSIDivLong",
                "direction": "LONG",
                "suggested_entry_price": cur_c,
                "rvol": rvol,
                "reason": (
                    f"Bullish SFP sweep (<{prior_low:.4g}) + RSI divergence "
                    f"({rsi_series[prior_low_idx]:.1f}->{cur_rsi:.1f}, RVOL={rvol:.2f}x)"
                ),
            })

        # Bearish SFP + Bearish RSI Divergence: sweep above prior swing high, close back below, lower RSI
        if cur_h > prior_high and cur_c < prior_high and cur_rsi < rsi_series[prior_high_idx] - 2.0 and cur_rsi > 45.0:
            signals.append({
                "setup_name": "PA_SFP_RSIDivShort",
                "direction": "SHORT",
                "suggested_entry_price": cur_c,
                "rvol": rvol,
                "reason": (
                    f"Bearish SFP sweep (>{prior_high:.4g}) + RSI divergence "
                    f"({rsi_series[prior_high_idx]:.1f}->{cur_rsi:.1f}, RVOL={rvol:.2f}x)"
                ),
            })

    return signals
