"""Unit tests for the Fee-Aware Sniper Scalping Engine."""
from __future__ import annotations

from trading_platform.features.sniper_scalper import evaluate_sniper_scalp


def test_sniper_obicvd_long_burst() -> None:
    closes = [100.0] * 19 + [100.8]
    highs = [c + 0.4 for c in closes]
    lows = [c - 0.4 for c in closes]
    opens = [100.0] * 19 + [100.2]

    sigs = evaluate_sniper_scalp(
        closes=closes, highs=highs, lows=lows, opens=opens,
        atr=0.6, obi_ratio=1.55, cvd_bias="BULLISH_AGGRESSION", htf_1h_trend="BULLISH",
    )
    assert any(s["setup_name"] == "SniperScalp_OBICVD_Long" for s in sigs)


def test_sniper_blocks_low_volatility_fee_bleed() -> None:
    closes = [100.0] * 19 + [100.05]
    highs = [c + 0.05 for c in closes]
    lows = [c - 0.05 for c in closes]
    opens = [100.0] * 20

    sigs = evaluate_sniper_scalp(
        closes=closes, highs=highs, lows=lows, opens=opens,
        atr=0.08, obi_ratio=1.80, cvd_bias="BULLISH_AGGRESSION",
    )
    assert sigs == []


def test_sniper_micro_vwap_snapback_short() -> None:
    closes = [100.0] * 19 + [102.0]
    highs = [100.3] * 19 + [102.6]
    lows = [99.7] * 19 + [101.8]
    opens = [100.0] * 19 + [102.4]  # bearish reversal candle at +2 sigma

    sigs = evaluate_sniper_scalp(
        closes=closes, highs=highs, lows=lows, opens=opens,
        atr=0.5, rsi_14=72.0,
    )
    assert any(s["setup_name"] == "SniperScalp_MicroVWAP_SnapShort" for s in sigs)


def test_sniper_small_range_support_bounce_long() -> None:
    # 12-bar range [100.0, 100.6] (0.60% span > 0.35% fee threshold)
    closes = [100.3, 100.5, 100.4, 100.2, 100.1, 100.3, 100.5, 100.4, 100.2, 100.1] * 2
    highs = [c + 0.1 for c in closes]
    lows = [c - 0.1 for c in closes]
    opens = [c for c in closes]
    # Final bar bounces off lower 25% of range
    closes[-2] = 100.06
    opens[-1] = 100.05
    closes[-1] = 100.12
    lows[-1] = 100.00

    sigs = evaluate_sniper_scalp(closes=closes, highs=highs, lows=lows, opens=opens, atr=0.18, rsi_14=42.0)
    assert any(s["setup_name"] == "SniperScalp_SmallRange_Long" for s in sigs)
