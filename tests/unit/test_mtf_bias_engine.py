"""Unit tests for weighted 15m/30m/1h/4h trend & target analysis and counter-trend rules."""

from __future__ import annotations

from trading_platform.agents import skills_adapter as sa
from trading_platform.data.adapters.htf_volume_profile import evaluate_htf_confluence


def _trend_bars(start: float, step: float, n: int = 30) -> list[dict[str, float]]:
    out = []
    for i in range(n):
        c = start + i * step
        out.append({
            "open": c - step * 0.5,
            "high": c + abs(step) + 0.5,
            "low": c - abs(step) - 0.5,
            "close": c,
            "volume": 100.0,
        })
    return out


def test_weighted_4tf_consensus_prefers_higher_timeframes_over_15m_noise():
    # 4h, 1h, and 30m are strongly BULLISH, while 15m is temporarily pulling back (BEARISH)
    bars_4h = _trend_bars(90.0, 0.6, 30)
    bars_1h = _trend_bars(96.0, 0.4, 30)
    bars_30m = _trend_bars(102.0, 0.2, 30)
    bars_15m = _trend_bars(112.0, -0.2, 30)

    res = evaluate_htf_confluence(
        instrument_id="BTC-USDT",
        current_price=108.0,
        intended_direction="LONG",
        hourly_candles=bars_1h,
        candles_15m=bars_15m,
        candles_30m=bars_30m,
        candles_4h=bars_4h,
    )
    assert res.htf_4h_trend == "BULLISH"
    assert res.htf_1h_trend == "BULLISH"
    assert res.htf_30m_trend == "BULLISH"
    assert res.htf_15m_trend == "BEARISH"
    assert res.mtf_bias_direction == "LONG"
    assert res.mtf_weighted_score > 0.5
    assert res.mtf_target_price is not None and res.mtf_target_price > 108.0
    assert res.htf_aligned is True
    assert res.is_counter_htf is False


def test_with_htf_boost_vs_counter_htf_gate_and_exemptions(monkeypatch):
    # Isolate from the live data/trade_memory.json: real losing trades must not decide a unit test.
    monkeypatch.setattr(sa.trade_memory_engine, "expectancy_veto",
                        lambda *a, **k: {"veto": False, "n": 0, "mean_pnl_pct": 0.0, "ucb80": 0.0})
    # 1. With-HTF LONG standard setup gets boosted & passes easily
    entry_long = sa.EntrySignal(
        triggered=True,
        setup_name="OrderBlockRetestLong",
        direction="LONG",
        suggested_entry_price=108.0,
        reason="Test long pullback",
    )
    with_htf = sa.orchestrate_agent_consensus(
        entry_signal=entry_long,
        regime_data={"regime": "BULLISH_TREND"},
        toxicity_data={"flow_toxic": False, "vpin": 0.15, "obi_depth_ratio": 1.1},
        time_machine={"win_rate_pct": 55.0, "expected_value_r": 0.3},
        news_sentiment={"sentiment": "NEUTRAL", "score": 0.0},
        htf_data={
            "htf_15m_trend": "BULLISH",
            "htf_30m_trend": "BULLISH",
            "htf_1h_trend": "BULLISH",
            "htf_4h_trend": "BULLISH",
            "mtf_bias_direction": "LONG",
            "mtf_weighted_score": 1.0,
            "htf_aligned": True,
            "confluence_score": 1.2,
        },
        kronos_data={"signal": "BULLISH", "expected_move_pct": 0.4, "confidence": 0.78},
    )
    assert with_htf["consensus_action"] == "EXECUTE_LONG"
    assert with_htf["mtf_bias_direction"] == "LONG"
    assert with_htf["mtf_counter_trend"] is False

    # 2. Standard setup against 4-TF target without extreme conviction is blocked
    entry_short = sa.EntrySignal(
        triggered=True,
        setup_name="OrderBlockRetestShort",
        direction="SHORT",
        suggested_entry_price=108.0,
        reason="Counter-trend short",
    )
    blocked_counter = sa.orchestrate_agent_consensus(
        entry_signal=entry_short,
        regime_data={"regime": "MEAN_REVERSION_RANGE"},
        toxicity_data={"flow_toxic": False, "vpin": 0.15, "obi_depth_ratio": 0.9},
        time_machine={"win_rate_pct": 50.0, "expected_value_r": 0.0},
        news_sentiment={"sentiment": "NEUTRAL", "score": 0.0},
        htf_data={
            "htf_15m_trend": "BEARISH",
            "htf_30m_trend": "BULLISH",
            "htf_1h_trend": "BULLISH",
            "htf_4h_trend": "BULLISH",
            "mtf_bias_direction": "LONG",
            "mtf_weighted_score": 0.7,
            "htf_aligned": False,
            "confluence_score": -1.5,
        },
        cvd_data={"cvd_trend": "BEARISH_AGGRESSION", "absorption_signal": "NONE"},
        kronos_data={"signal": "BEARISH", "expected_move_pct": -0.2, "confidence": 0.65},
    )
    assert blocked_counter["consensus_action"] != "EXECUTE_SHORT"

    # 3. Chart BUY/SELL reversal remains allowed to proceed for AI approval (tagged mtf_counter_trend=True)
    chart_short = sa.EntrySignal(
        triggered=True,
        setup_name="ChartSignal_BBReversionShort",
        direction="SHORT",
        suggested_entry_price=108.0,
        reason="Upper BB snapback",
    )
    rev_counter = sa.orchestrate_agent_consensus(
        entry_signal=chart_short,
        regime_data={"regime": "MEAN_REVERSION_RANGE"},
        toxicity_data={"flow_toxic": False, "vpin": 0.15, "obi_depth_ratio": 0.65},
        time_machine={"win_rate_pct": 55.0, "expected_value_r": 0.3},
        news_sentiment={"sentiment": "NEUTRAL", "score": 0.0},
        htf_data={
            "htf_15m_trend": "BEARISH",
            "htf_30m_trend": "BULLISH",
            "htf_1h_trend": "BULLISH",
            "htf_4h_trend": "BULLISH",
            "mtf_bias_direction": "LONG",
            "mtf_weighted_score": 0.7,
            "htf_aligned": False,
            "confluence_score": -1.0,
        },
        cvd_data={"cvd_trend": "BEARISH_AGGRESSION", "absorption_signal": "BEARISH_ABSORPTION", "buy_ratio_pct": 30, "sell_ratio_pct": 70},
        whale_data={"whale_sentiment": "BEARISH_WHALE_DISTRIBUTION", "top_position_ratio": 0.72, "order_book_imbalance_pct": -18.0},
        kronos_data={"signal": "BEARISH", "expected_move_pct": -0.4, "confidence": 0.80},
    )
    assert rev_counter["consensus_action"] == "EXECUTE_SHORT"
    assert rev_counter["mtf_counter_trend"] is True
