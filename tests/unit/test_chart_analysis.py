"""Tests for the bot's deterministic chart drawing pass (agents/chart_analysis.py)."""
from __future__ import annotations

import math

from trading_platform.agents.chart_analysis import analyze_chart


def _zigzag(n: int = 160, drift: float = 0.35, amp: float = 4.0, base: float = 100.0, period: int = 16) -> list[dict]:
    out = []
    for i in range(n):
        mid = base + drift * i + amp * math.sin(2 * math.pi * i / period)
        out.append({"time": 1_700_000_000 + i * 60, "open": mid - 0.2, "close": mid + 0.2,
                    "high": mid + 0.8, "low": mid - 0.8, "volume": 10.0})
    return out


def test_too_few_candles_is_not_ok():
    r = analyze_chart(_zigzag(10))
    assert r["ok"] is False and r["levels"] == [] and r["plan"] is None


def test_uptrend_detected_with_rising_support_and_bullish_bias():
    r = analyze_chart(_zigzag(), with_patterns=False)
    assert r["ok"] and r["structure"] == "UPTREND"
    assert r["bias"] == "BULLISH"
    sup = [t for t in r["trendlines"] if t["kind"] == "support"]
    assert sup and sup[0]["touches"] >= 2 and sup[0]["slope_pct_per_bar"] > 0
    # a rising support line must end below the current price (it was never closed through)
    assert sup[0]["y2"] < r["price"]


def test_downtrend_gets_falling_resistance_and_bearish_bias():
    r = analyze_chart(_zigzag(drift=-0.35, base=200.0), with_patterns=False)
    assert r["structure"] == "DOWNTREND" and r["bias"] == "BEARISH"
    res = [t for t in r["trendlines"] if t["kind"] == "resistance"]
    assert res and res[0]["slope_pct_per_bar"] < 0 and res[0]["y2"] > r["price"]


def test_broken_trendline_is_not_drawn():
    candles = _zigzag()
    # crash the last 4 closes far below any rising support line
    for c in candles[-4:]:
        c["close"] -= 25.0
        c["low"] -= 26.0
    r = analyze_chart(candles, with_patterns=False)
    assert all(t["kind"] != "support" for t in r["trendlines"])


def test_levels_are_classified_relative_to_price():
    r = analyze_chart(_zigzag(), with_patterns=False)
    assert r["levels"]
    for z in r["levels"]:
        assert z["low"] <= z["price"] <= z["high"]
        assert (z["kind"] == "support") == (z["price"] < r["price"])


def test_plan_rr_matches_its_own_levels_and_flags_threshold():
    r = analyze_chart(_zigzag(), with_patterns=False)
    p = r["plan"]
    if p:  # a bracketed uptrend should yield a long idea; check arithmetic regardless of side
        risk = abs(p["entry"] - p["stop"])
        reward = abs(p["target"] - p["entry"])
        assert math.isclose(p["rr"], round(reward / risk, 2), abs_tol=0.01)
        assert p["worth_taking"] == (p["rr"] >= 1.8)


def test_fib_levels_lie_between_swing_extremes():
    r = analyze_chart(_zigzag(), with_patterns=False)
    f = r["fib"]
    assert f is not None
    lo, hi = sorted([f["from_price"], f["to_price"]])
    assert all(lo <= lv["price"] <= hi for lv in f["levels"])


def test_works_with_pattern_scanner_enabled():
    r = analyze_chart(_zigzag(), instrument_id="BTC-USDT", with_patterns=True)
    assert r["ok"] and isinstance(r["patterns"], list)


def test_snapshot_is_json_serialisable_for_position_persistence():
    import json

    r = analyze_chart(_zigzag(), instrument_id="BTC-USDT", with_patterns=True)
    json.dumps(r)  # save_persistent_positions() json.dumps the whole targets dict


def test_candles_from_events_round_trip():
    from datetime import UTC, datetime
    from types import SimpleNamespace

    from trading_platform.agents.chart_analysis import candles_from_events

    ev = SimpleNamespace(event_time=datetime(2026, 1, 1, tzinfo=UTC),
                         payload={"open": 1, "high": 2, "low": 0.5, "close": 1.5, "volume": 3})
    out = candles_from_events([ev])
    assert out == [{"time": 1767225600, "open": 1.0, "high": 2.0, "low": 0.5, "close": 1.5, "volume": 3.0}]
