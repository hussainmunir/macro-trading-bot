"""Unit tests for the Smart Money Concepts (SMC) entry detectors in skills_adapter.py.

Each test builds a small synthetic OHLC fixture that unambiguously should (or should
not) trigger the corresponding detector. See skills_adapter.py's SMC section docstring
for the exact conventions implemented (order block, liquidity sweep, FVG, BOS).
"""
from __future__ import annotations

from trading_platform.agents import skills_adapter as sa


def _flat(n: int, price: float = 100.0) -> tuple[list[float], list[float], list[float]]:
    closes = [price] * n
    highs = [price + 0.1] * n
    lows = [price - 0.1] * n
    return closes, highs, lows


# ---------------------------------------------------------------------------
# Order Block Retest
# ---------------------------------------------------------------------------
def test_order_block_retest_long_triggers():
    closes, highs, lows = _flat(60, 100.0)
    # Build a mild up/down chop so swing highs/lows exist, with a clean swing high
    # around index 40, then a bearish OB candle, then a big displacement breakout,
    # then a retrace back into the OB zone.
    for i in range(30, 41):
        bump = 1.0 if (i % 5 == 0) else 0.0
        closes[i] = 100.0 + bump
        highs[i] = closes[i] + 0.2
        lows[i] = closes[i] - 0.2
    # confirmed swing high at idx 40
    highs[40] = 102.5
    closes[40] = 101.0
    lows[40] = 100.5
    # OB candle (bearish, close < prev close) at idx 45
    closes[44] = 101.5
    closes[45] = 101.0  # bearish proxy: close[45] < close[44]
    highs[45] = 101.8
    lows[45] = 100.6
    # displacement breakout candle at idx 48: close breaks above swing high 102.5
    # with a big range (>=1.5x ATR)
    for i in range(46, 48):
        closes[i] = 101.2
        highs[i] = 101.5
        lows[i] = 100.9
    closes[48] = 104.5
    highs[48] = 105.0
    lows[48] = 101.0
    for i in range(49, 59):
        closes[i] = 104.5 + (i - 49) * 0.05
        highs[i] = closes[i] + 0.3
        lows[i] = closes[i] - 0.3
    # retrace back into OB zone [100.6, 101.8], close near the top (rejection)
    closes[59] = 101.5
    highs[59] = 101.7
    lows[59] = 100.7

    result = sa.evaluate_order_block_retest(closes, highs, lows, None, "BULLISH")
    assert result is not None
    assert result.setup_name == "OrderBlockRetestLong"
    assert result.direction == "LONG"


def test_order_block_retest_none_when_no_breakout():
    closes, highs, lows = _flat(80, 100.0)
    # Pure noise, no displacement move -- should never trigger.
    for i in range(80):
        closes[i] = 100.0 + (0.1 if i % 2 == 0 else -0.1)
        highs[i] = closes[i] + 0.15
        lows[i] = closes[i] - 0.15
    result = sa.evaluate_order_block_retest(closes, highs, lows, None, "NEUTRAL")
    assert result is None


# ---------------------------------------------------------------------------
# Liquidity Sweep Reversal
# ---------------------------------------------------------------------------
def test_liquidity_sweep_reversal_short_triggers():
    n = 40
    closes, highs, lows = _flat(n, 100.0)
    # confirmed swing high ~ idx 20 at 102.0
    for i in range(15, 26):
        closes[i] = 100.5
        highs[i] = 100.7
        lows[i] = 100.3
    highs[20] = 102.0
    closes[20] = 101.0
    lows[20] = 100.5
    # final bar: wick sweeps above 102.0 but closes back below it
    closes[-1] = 100.8
    highs[-1] = 102.6  # wick well beyond the swing high
    lows[-1] = 100.6

    result = sa.evaluate_liquidity_sweep_reversal(closes, highs, lows, "NEUTRAL")
    assert result is not None
    assert result.setup_name == "LiquiditySweepReversalShort"
    assert result.direction == "SHORT"


def test_liquidity_sweep_reversal_none_on_genuine_breakout():
    n = 40
    closes, highs, lows = _flat(n, 100.0)
    for i in range(15, 26):
        closes[i] = 100.5
        highs[i] = 100.7
        lows[i] = 100.3
    highs[20] = 102.0
    closes[20] = 101.0
    lows[20] = 100.5
    # final bar breaks out and CLOSES beyond the level (genuine breakout, not a sweep)
    closes[-1] = 102.8
    highs[-1] = 103.0
    lows[-1] = 102.5

    result = sa.evaluate_liquidity_sweep_reversal(closes, highs, lows, "NEUTRAL")
    assert result is None


# ---------------------------------------------------------------------------
# Fair Value Gap Fill
# ---------------------------------------------------------------------------
def test_fair_value_gap_fill_long_triggers():
    n = 65
    closes, highs, lows = _flat(n, 100.0)
    # 3-candle bullish FVG at indices 30,31,32: low[32] > high[30]
    highs[30] = 100.2
    lows[30] = 99.9
    closes[30] = 100.1
    highs[31] = 101.5
    lows[31] = 100.8
    closes[31] = 101.3
    highs[32] = 102.0
    lows[32] = 101.0  # gap_low=100.2 (high[30]), gap_high=101.0 (low[32])
    closes[32] = 101.8
    # keep gap unfilled through to near the end
    for i in range(33, n - 1):
        closes[i] = 101.9
        highs[i] = 102.0
        lows[i] = 101.5
    # final bar returns to <=50% fill level (midpoint of [100.2, 101.0] = 100.6)
    closes[-1] = 100.5
    highs[-1] = 100.7
    lows[-1] = 100.3

    result = sa.evaluate_fair_value_gap_fill(closes, highs, lows, "NEUTRAL")
    assert result is not None
    assert result.setup_name == "FairValueGapFillLong"
    assert result.direction == "LONG"


def test_fair_value_gap_fill_none_when_fully_filled():
    n = 65
    closes, highs, lows = _flat(n, 100.0)
    highs[30] = 100.2
    lows[30] = 99.9
    closes[30] = 100.1
    highs[31] = 101.5
    lows[31] = 100.8
    closes[31] = 101.3
    highs[32] = 102.0
    lows[32] = 101.0
    closes[32] = 101.8
    # gap gets fully filled (price gradually trades back through gap_low=100.2,
    # one small step per bar so no new large FVG is created in the process)
    steps = (n - 1) - 33
    for idx, i in enumerate(range(33, n - 1)):
        frac = idx / max(1, steps - 1)
        level = 101.8 - frac * 1.7  # glides from 101.8 down to ~100.1
        closes[i] = level
        highs[i] = level + 0.15
        lows[i] = level - 0.15
    closes[-1] = 100.0
    highs[-1] = 100.1
    lows[-1] = 99.9

    result = sa.evaluate_fair_value_gap_fill(closes, highs, lows, "NEUTRAL")
    assert result is None


# ---------------------------------------------------------------------------
# Break of Structure
# ---------------------------------------------------------------------------
def _bos_uptrend_fixture() -> tuple[list[float], list[float], list[float]]:
    # Build HH+HL swing structure: swing low idx12 (99.0), swing high idx25 (101.0, > a
    # prior minor swing high idx5 at 100.4), swing low idx38 (99.5, higher than 99.0).
    n = 50
    closes, highs, lows = _flat(n, 100.0)
    highs[5] = 100.4
    closes[5] = 100.3
    lows[5] = 100.1
    lows[12] = 99.0
    closes[12] = 99.2
    highs[12] = 99.4
    highs[25] = 101.0
    closes[25] = 100.8
    lows[25] = 100.6
    lows[38] = 99.5
    closes[38] = 99.6
    highs[38] = 99.7
    # final close breaks above the last swing high (101.0)
    closes[-1] = 101.5
    highs[-1] = 101.6
    lows[-1] = 101.2
    return closes, highs, lows


def test_break_of_structure_long_triggers():
    closes, highs, lows = _bos_uptrend_fixture()
    result = sa.evaluate_break_of_structure(closes, highs, lows, "BULLISH")
    assert result is not None
    assert result.setup_name == "BreakOfStructureLong"
    assert result.direction == "LONG"


def test_break_of_structure_none_when_counter_to_htf():
    closes, highs, lows = _bos_uptrend_fixture()
    # Uptrend BOS but 1h HTF is BEARISH -- the function should refuse to signal it.
    result = sa.evaluate_break_of_structure(closes, highs, lows, "BEARISH")
    assert result is None


# ---------------------------------------------------------------------------
# Regime-family classification
# ---------------------------------------------------------------------------
def test_smc_setup_family_classification():
    assert sa.setup_family("OrderBlockRetestLong") == "TREND"
    assert sa.setup_family("OrderBlockRetestShort") == "TREND"
    assert sa.setup_family("BreakOfStructureLong") == "TREND"
    assert sa.setup_family("BreakOfStructureShort") == "TREND"
    assert sa.setup_family("LiquiditySweepReversalLong") == "MEAN_REVERSION"
    assert sa.setup_family("LiquiditySweepReversalShort") == "MEAN_REVERSION"
    assert sa.setup_family("FairValueGapFillLong") == "MEAN_REVERSION"
    assert sa.setup_family("FairValueGapFillShort") == "MEAN_REVERSION"
