"""Unit tests for Chart BUY/SELL indicator pipeline confirmation and AI confidence gating."""

from __future__ import annotations

import json

from trading_platform.agents import ai_trade_gate as atg
from trading_platform.agents import skills_adapter as sa


def test_chart_indicator_signals_trigger_matching_prochart_rules():
    # 1. Bullish Engulfing reversal at oversold RSI
    opens = [105.0 - i * 0.2 for i in range(30)]
    closes = [104.8 - i * 0.2 for i in range(30)]
    highs = [o + 0.1 for o in opens]
    lows = [c - 0.1 for c in closes]
    # Prev red candle: open 99.2 -> close 98.8 (body 0.4); Curr green engulfing: open 98.7 -> close 99.6 (body 0.9)
    opens[-2], closes[-2] = 99.2, 98.8
    highs[-2], lows[-2] = 99.3, 98.7
    opens[-1], closes[-1] = 98.7, 99.6
    highs[-1], lows[-1] = 99.7, 98.6

    sigs = sa.evaluate_chart_indicator_signals(closes, highs, lows, opens)
    assert sigs
    assert any(s.setup_name == "ChartSignal_EngulfingLong" and s.direction == "LONG" for s in sigs)

    # 2. Bollinger Band upper rejection Short at high RSI
    opens2 = [100.0 + i * 0.3 for i in range(30)]
    closes2 = [100.2 + i * 0.3 for i in range(30)]
    highs2 = [c + 0.1 for c in closes2]
    lows2 = [o - 0.1 for o in opens2]
    opens2[-1], closes2[-1] = 112.5, 112.0
    highs2[-1], lows2[-1] = 113.0, 111.8
    sigs2 = sa.evaluate_chart_indicator_signals(closes2, highs2, lows2, opens2)
    assert any(s.setup_name == "ChartSignal_BBReversionShort" and s.direction == "SHORT" for s in sigs2)


def test_chart_signal_requires_other_agent_confirmation_in_consensus():
    entry = sa.EntrySignal(
        triggered=True,
        setup_name="ChartSignal_BBReversionShort",
        direction="SHORT",
        suggested_entry_price=61350.0,
        reason="Chart SELL Indicator (live bar): Upper BB rejection, RSI=68.0",
    )
    # Without confirmation from other agents -> must NOT execute
    no_confirm = sa.orchestrate_agent_consensus(
        entry_signal=entry,
        regime_data={"regime": "BULLISH_TREND"},
        toxicity_data={"flow_toxic": False, "vpin": 0.15, "obi_depth_ratio": 1.0},
        time_machine={"win_rate_pct": 50.0, "expected_value_r": 0.0},
        news_sentiment={"sentiment": "NEUTRAL", "score": 0.0},
        htf_data={"htf_1h_trend": "BULLISH", "htf_4h_trend": "BULLISH", "htf_aligned": False, "confluence_score": -0.5},
        cvd_data={"cvd_trend": "NEUTRAL", "absorption_signal": "NONE"},
        kronos_data={"signal": "NEUTRAL", "expected_move_pct": 0.0, "confidence": 0.5},
    )
    assert no_confirm["consensus_action"] == "HOLD_AND_MONITOR"

    # With multi-agent confirmation (Kronos + CVD + Whale + Research Debate aligned SHORT) -> executes
    with_confirm = sa.orchestrate_agent_consensus(
        entry_signal=entry,
        regime_data={"regime": "MEAN_REVERSION_RANGE"},
        toxicity_data={"flow_toxic": False, "vpin": 0.15, "obi_depth_ratio": 0.65},
        time_machine={"win_rate_pct": 55.0, "expected_value_r": 0.35},
        news_sentiment={"sentiment": "NEUTRAL", "score": 0.0},
        htf_data={"htf_1h_trend": "NEUTRAL", "htf_4h_trend": "NEUTRAL", "htf_aligned": True, "confluence_score": 0.8},
        cvd_data={"cvd_trend": "BEARISH_AGGRESSION", "absorption_signal": "BEARISH_ABSORPTION", "buy_ratio_pct": 32, "sell_ratio_pct": 68},
        whale_data={"whale_sentiment": "BEARISH_WHALE_DISTRIBUTION", "top_position_ratio": 0.72, "order_book_imbalance_pct": -18.0},
        kronos_data={"signal": "BEARISH", "expected_move_pct": -0.45, "confidence": 0.82},
    )
    assert with_confirm["consensus_action"] == "EXECUTE_SHORT"
    assert with_confirm["conviction_score"] >= 3.9


def test_ai_trade_gate_checks_confidence_threshold_and_pipeline_summary(monkeypatch):
    atg._decision_cache.clear()
    captured: list[str] = []

    def fake_ensemble(prompt, endpoints, timeout=9.0):
        captured.append(prompt)
        return True, 0.9, 52.0, "[1/1 approve | AI Conf 52%] Low confidence scalp", "ensemble(mock)"

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(atg, "_run_parallel_ensemble", fake_ensemble)

    low_conf = atg.evaluate_ai_trade_gate(
        instrument_id="BTC-USDT",
        direction="SHORT",
        setup_name="ChartSignal_BBReversionShort",
        regime="MEAN_REVERSION_RANGE",
        entry_price=61000.0,
        stop_loss=61350.0,
        take_profit=60300.0,
        rr=2.0,
        conviction=4.1,
        pipeline_summary="Swarm Votes=1B/4S | Debate=APPROVED | Hummingbot=5/5 | RiskCommittee=Balanced",
    )
    assert captured and "Swarm Votes=1B/4S" in captured[0]
    assert not low_conf.approved
    assert low_conf.confidence_pct == 52.0
    assert "Low AI confidence" in low_conf.reason

    atg._decision_cache.clear()

    def fake_ensemble_hi(prompt, endpoints, timeout=9.0):
        return True, 1.0, 81.0, "[2/2 approve | AI Conf 81%] Strong alignment", "ensemble(mock)"

    monkeypatch.setattr(atg, "_run_parallel_ensemble", fake_ensemble_hi)
    hi_conf = atg.evaluate_ai_trade_gate(
        instrument_id="BTC-USDT",
        direction="SHORT",
        setup_name="ChartSignal_BBReversionShort",
        regime="MEAN_REVERSION_RANGE",
        entry_price=61000.0,
        stop_loss=61350.0,
        take_profit=60300.0,
        rr=2.0,
        conviction=4.1,
        pipeline_summary="Swarm Votes=1B/4S | Debate=APPROVED | Hummingbot=5/5 | RiskCommittee=Balanced",
    )
    assert hi_conf.approved
    assert hi_conf.confidence_pct == 81.0


def test_parse_json_decision_with_confidence():
    ok, sm, conf, reason = atg._parse_json_decision_with_confidence(
        json.dumps({"approve": True, "confidence_pct": 84, "size_multiplier": 1.1, "reason": "Aligned"})
    )
    assert ok and sm == 1.1 and conf == 84.0 and reason == "Aligned"
