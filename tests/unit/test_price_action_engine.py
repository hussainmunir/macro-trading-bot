"""Unit tests for the Price Action & Market-Data Engine (NR7+Inside Bar, SFP+RSI Div, RVOL)."""
from __future__ import annotations

from trading_platform.features.price_action_engine import compute_rvol, evaluate_price_action_engine


def test_compute_rvol() -> None:
    vols = [100.0] * 20 + [220.0]
    assert compute_rvol(vols, 20) == 2.2


def test_nr7_inside_bar_breakout_long() -> None:
    # 25 rising bars with range ~2.0, bar -2 is a tight NR7 + Inside Bar, bar -1 breaks out with RVOL=2.0
    closes = [100.0 + i * 0.2 for i in range(23)]
    highs = [c + 1.0 for c in closes]
    lows = [c - 1.0 for c in closes]
    opens = [c - 0.1 for c in closes]
    vols = [100.0] * 23

    # Bar -2 (index 23): tight NR7 + Inside Bar inside bar 22 [103.4, 105.4]
    opens.append(104.3); highs.append(104.6); lows.append(104.2); closes.append(104.4); vols.append(80.0)
    # Bar -1 (index 24): bullish close breakout > 104.6 with strong RVOL
    opens.append(104.5); highs.append(106.0); lows.append(104.4); closes.append(105.8); vols.append(210.0)

    sigs = evaluate_price_action_engine(closes=closes, highs=highs, lows=lows, opens=opens, volumes=vols, htf_1h_trend="BULLISH")
    assert any(s["setup_name"] == "PA_NR7_InsideBreakoutLong" for s in sigs)


def test_sfp_rsi_divergence_long() -> None:
    # Downtrend to a sharp swing low (low RSI), bounce, then final bar sweeps below swing low & closes above with higher RSI
    closes = [110.0 - i * 0.8 for i in range(15)]  # down to 98.8 -> low RSI
    closes += [99.5, 100.5, 101.2, 100.8, 100.2, 99.8, 99.5, 99.6, 99.4, 99.2]
    highs = [c + 0.5 for c in closes]
    lows = [c - 0.5 for c in closes]
    opens = [c + 0.1 for c in closes]

    # Make bar 14 the prior swing low (low=98.0)
    lows[14] = 98.0
    # Final bar sweeps below 98.0 (low=97.6) and closes back above (close=99.6)
    lows[-1] = 97.6
    closes[-1] = 99.6

    sigs = evaluate_price_action_engine(closes=closes, highs=highs, lows=lows, opens=opens)
    assert any(s["setup_name"] == "PA_SFP_RSIDivLong" for s in sigs)
