"""Unit tests for ICT & SMC strategies (OTE Discount/Premium, Sweep+MSS+FVG, Killzones)."""
from __future__ import annotations

from datetime import UTC, datetime

from trading_platform.features.ict_strategies import evaluate_ict_strategies, get_ict_killzone


def test_ict_killzone_windows() -> None:
    assert get_ict_killzone(datetime(2026, 11, 28, 8, 30, tzinfo=UTC)) == (True, "London_Open_KZ")
    assert get_ict_killzone(datetime(2026, 11, 28, 14, 15, tzinfo=UTC)) == (True, "NY_Silver_Bullet")
    assert get_ict_killzone(datetime(2026, 11, 28, 3, 0, tzinfo=UTC)) == (False, "Off_Session")


def test_ict_ote_discount_long_triggers_in_fib_pocket() -> None:
    # Build a 40-bar dealing range from 100.0 to 110.0 (span = 10.0)
    # Discount OTE 61.8%-78.6% retracement from 110.0 is [102.14, 103.82]
    closes = [100.0 + (i * 0.3) for i in range(34)] + [109.5, 108.0, 106.0, 104.5, 102.8, 103.2]
    highs = [c + 0.5 for c in closes]
    lows = [c - 0.5 for c in closes]
    opens = [c - 0.2 for c in closes]
    highs[34] = 110.0
    lows[0] = 100.0
    opens[-1] = 102.7
    closes[-1] = 103.2

    sigs = evaluate_ict_strategies(
        closes=closes, highs=highs, lows=lows, opens=opens, atr=1.0, htf_1h_trend="BULLISH",
        now_utc=datetime(2026, 11, 28, 14, 10, tzinfo=UTC),
    )
    names = [s["setup_name"] for s in sigs]
    assert "ICT_OTE_DiscountLong" in names
    sig = next(s for s in sigs if s["setup_name"] == "ICT_OTE_DiscountLong")
    assert sig["killzone"] == "NY_Silver_Bullet"


def test_ict_sweep_mss_fvg_long_triggers() -> None:
    # 25 calm bars around 100.0 (prior_low = 99.5), then sweep below 99.5 closing above,
    # displacement up creating bullish FVG (low[k+1] > high[k-1]), then current bar retests FVG
    closes = [100.0] * 28
    highs = [100.5] * 28
    lows = [99.5] * 28
    opens = [100.0] * 28

    # Bar 25: sweep low 99.0, close 99.8 (> 99.5)
    opens.append(100.0); highs.append(100.2); lows.append(99.0); closes.append(99.8)
    # Bar 26: displacement up (+2.2 >= 1.15 * atr)
    opens.append(99.8); highs.append(102.2); lows.append(99.8); closes.append(102.0)
    # Bar 27: leaves bullish FVG above bar 25 high (100.2) -> low=101.2 > 100.2
    opens.append(102.0); highs.append(102.5); lows.append(101.2); closes.append(102.1)
    # Bar 28: retests FVG [100.2, 101.2] and closes bullish
    opens.append(100.6); highs.append(101.3); lows.append(100.5); closes.append(101.0)

    sigs = evaluate_ict_strategies(
        closes=closes, highs=highs, lows=lows, opens=opens, atr=1.0, htf_1h_trend="NEUTRAL",
    )
    assert any(s["setup_name"] == "ICT_SweepMSS_FVGLong" for s in sigs)
