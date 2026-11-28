"""Profit giveback lock: once a trade has been in profit, most of the peak profit is locked in."""
from trading_platform.execution.chandelier_exit import evaluate_chandelier_trailing_stop as ev

KW = dict(take_profit=0.0, atr_14=0.5, ticks_held=10, giveback_activation_pct=0.002, giveback_keep_ratio=0.80,
          pct_trail_activation=0.0035, round_trip_cost_pct=0.0022)


def test_long_peak_profit_is_locked():
    # entry 100, peak 100.50 (+0.50), price 100.45: the 80% giveback lock (100.40) is capped just under the
    # live price (ATR clearance), and is above entry + round-trip costs, so the trade cannot turn into a loss
    r = ev("LONG", 100.0, 100.45, 100.50, 99.9, 99.0, **{**KW, "take_profit": 105.0})
    assert r.trailing_type == "PROFIT_GIVEBACK_LOCK"
    assert 100.0 * 1.0022 < r.new_trailing_stop < 100.45 and r.new_trailing_stop >= 100.45 * (1 - 0.0016)


def test_short_peak_profit_is_locked():
    # entry 8.31, lowest 8.21 (+0.10 of profit), price bounced to 8.25: the 80% giveback lock (8.23) is
    # already through the price, so the stop sits just above the live price - still locking profit below entry
    r = ev("SHORT", 8.31, 8.25, 8.32, 8.21, 8.40, **{**KW, "take_profit": 7.0})
    assert r.trailing_type == "PROFIT_GIVEBACK_LOCK"
    assert 8.25 < r.new_trailing_stop <= 8.25 * 1.0016 and r.new_trailing_stop < 8.31 * (1 - 0.0022)


def test_small_move_does_not_arm_lock():
    r = ev("LONG", 100.0, 100.05, 100.10, 99.9, 99.0, **{**KW, "take_profit": 105.0})
    assert r.new_trailing_stop <= 99.0 + 1e-9 or r.trailing_type != "PROFIT_GIVEBACK_LOCK"
