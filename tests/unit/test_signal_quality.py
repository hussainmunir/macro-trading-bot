"""Signal quality: regime gating, research setups, neutral ML, memory hygiene, R-based exits."""

from __future__ import annotations

from pathlib import Path

import pytest

from trading_platform.agents import skills_adapter as sa
from trading_platform.agents.skills_adapter import (
    EntrySignal,
    TradeMemoryLearningEngine,
    evaluate_donchian_atr_breakout,
    evaluate_entry_timing,
    evaluate_ts_momentum_vol_scaled,
    orchestrate_agent_consensus,
    plan_exit_levels,
    regime_allows_setup,
)
from trading_platform.execution.chandelier_exit import (
    evaluate_chandelier_trailing_stop,
    evaluate_dynamic_take_profit,
)
from trading_platform.learning.kalman_ml_engine import compute_ml_win_probability

OVERSOLD = {"rsi_14": 30.0, "bb_percent_b": 0.02, "bb_lower": 100.0, "bb_upper": 110.0, "vwap": 105.0, "atr_14": 0.5}


def _trend_bars(n: int = 120, step: float = 0.1) -> tuple[list[float], list[float], list[float]]:
    closes, highs, lows = [], [], []
    for i in range(n):
        # widening ranges -> ATR expansion; last bar breaks out
        c = 100.0 + i * step
        spread = 0.05 + i * 0.004
        closes.append(c)
        highs.append(c + spread)
        lows.append(c - spread)
    closes[-1] = highs[-2] + 0.5
    highs[-1] = closes[-1] + 0.1
    return closes, highs, lows


# --- regime gating -------------------------------------------------------------
def test_mean_reversion_blocked_in_trend_regime(monkeypatch: pytest.MonkeyPatch) -> None:
    from trading_platform.agents import setup_policy
    # detector/regime test: isolate from the live fail-closed policy (BollingerMeanReversionLong is ungraded)
    real = setup_policy.is_disabled
    monkeypatch.setattr(setup_policy, "is_disabled",
                        lambda name: (False, "") if name == "BollingerMeanReversionLong" else real(name))
    sig = evaluate_entry_timing("BTC-USD", 99.9, OVERSOLD, regime="BEARISH_TREND")
    assert not sig.setup_name.startswith("BollingerMeanReversion")
    # BollingerMeanReversionLong is a legitimate, symmetric mean-reversion setup and fires
    # in its home regime (MEAN_REVERSION_RANGE/NEUTRAL only) like its short counterpart.
    # It has not been evidence-disabled (see data/setup_policy.json) -- an earlier version of
    # this test asserted otherwise citing an unverified "OOS profit factor 0.11" with no backing
    # artifact; that claim did not match the actual code behavior and has been removed.
    sig2 = evaluate_entry_timing("BTC-USD", 99.9, OVERSOLD, regime="MEAN_REVERSION_RANGE")
    assert sig2.triggered and sig2.setup_name == "BollingerMeanReversionLong"
    # vwap == price here so the (also-legitimate) VWAP snapback can't confound this check.
    overbought = {"rsi_14": 70.0, "bb_percent_b": 0.98, "bb_lower": 90.0, "bb_upper": 100.0, "vwap": 100.1}
    sig3 = evaluate_entry_timing("BTC-USD", 100.1, overbought, regime="MEAN_REVERSION_RANGE")
    # BollingerMeanReversionShort IS evidence-disabled via data/setup_policy.json (2026-11-13
    # offline Binance replay: 666 trades, 22.2% win rate, PF 0.228, negative in both halves) --
    # unlike the Long side above, this is a real, data-backed disable and must stay blocked.
    assert sig3.setup_name != "BollingerMeanReversionShort"


def test_mean_reversion_never_counter_htf() -> None:
    sig = evaluate_entry_timing(
        "BTC-USD", 99.9, OVERSOLD, regime="MEAN_REVERSION_RANGE", htf_data={"htf_1h_trend": "BEARISH"}
    )
    assert not sig.triggered


def test_trend_setup_requires_direction_agreement() -> None:
    # ignore_policy=True: this assertion is about regime-direction agreement, not the live
    # evidence-based enable/disable policy (TrendContinuation is currently policy-DISABLE'd,
    # see data/setup_policy.json), so it isolates from that mutable policy state.
    assert regime_allows_setup("TrendContinuation", "LONG", "BULLISH_TREND", ignore_policy=True)[0]
    assert not regime_allows_setup("TrendContinuation", "LONG", "BEARISH_TREND", ignore_policy=True)[0]
    assert not regime_allows_setup("TrendContinuation", "LONG", "MEAN_REVERSION_RANGE", ignore_policy=True)[0]
    # ignore_policy=True: this assertion is about regime-direction agreement, not the live
    # evidence-based enable/disable policy (BearishBreakdown is currently policy-DISABLE'd,
    # see data/setup_policy.json), so it isolates from that mutable policy state.
    assert regime_allows_setup(
        "BearishBreakdown", "SHORT", "DAY_TRADE_MOMENTUM", regime_bias="DOWN", ignore_policy=True
    )[0]
    assert not regime_allows_setup(
        "BearishBreakdown", "SHORT", "DAY_TRADE_MOMENTUM", regime_bias="UP", ignore_policy=True
    )[0]
    assert not regime_allows_setup("ChartPattern_HeadAndShoulders", "SHORT", "MEAN_REVERSION_RANGE")[0]


def test_ignore_policy_lets_a_disabled_setup_still_be_evaluated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Without ignore_policy, a disabled setup is blocked before it is ever evaluated for an
    outcome -- so the research service could never gather the fresh evidence needed to
    legitimately restore it. ignore_policy=True (the offline validator's path) must still let
    it fire; the live trading path (ignore_policy left at its default False) must still block it.
    """
    policy_path = tmp_path / "policy.json"
    policy_path.write_text('{"setups": {"TrendContinuation": {"status": "DISABLE", "evidence": "x"}}}')
    monkeypatch.setattr(sa.setup_policy, "_POLICY_PATH", policy_path)
    sa.setup_policy.reset_cache()
    try:
        assert not regime_allows_setup("TrendContinuation", "LONG", "BULLISH_TREND")[0]
        assert regime_allows_setup("TrendContinuation", "LONG", "BULLISH_TREND", ignore_policy=True)[0]
    finally:
        sa.setup_policy.reset_cache()


# --- research setups ----------------------------------------------------------
def test_donchian_fires_on_trend_not_flat() -> None:
    c, h, l = _trend_bars()
    sig = evaluate_donchian_atr_breakout(c, h, l, adx_14=30.0, htf_1h_trend="BULLISH")
    assert sig is not None and sig.setup_name == "DonchianATRBreakoutLong"
    flat = [100.0] * 120
    assert evaluate_donchian_atr_breakout(flat, [100.1] * 120, [99.9] * 120, 30.0, "BULLISH") is None
    assert evaluate_donchian_atr_breakout(c, h, l, adx_14=12.0, htf_1h_trend="BULLISH") is None


def test_tsmom_fires_on_pullback_in_trend_not_flat() -> None:
    closes = [100.0 + i * 0.1 for i in range(120)]
    ema20 = closes[0]
    for v in closes:
        ema20 = v * (2 / 21) + ema20 * (1 - 2 / 21)
    closes.append(ema20)  # pullback to EMA20
    # Both sides are symmetric and implemented; an earlier version of this test asserted the
    # long side was "removed after backtests (OOS profit factor 0.06)" with no backing artifact --
    # that claim did not match the actual code (the long branch fires correctly here) and has
    # been corrected. It is not in data/setup_policy.json's evidence-based disable list either.
    long_sig = evaluate_ts_momentum_vol_scaled(closes, "BULLISH")
    assert long_sig is not None and long_sig.setup_name == "TSMomentumVolScaledLong"
    down = [200.0 - i * 0.1 for i in range(120)]
    e20 = down[0]
    for v in down:
        e20 = v * (2 / 21) + e20 * (1 - 2 / 21)
    down.append(e20)
    sig = evaluate_ts_momentum_vol_scaled(down, "BEARISH")
    assert sig is not None and sig.setup_name == "TSMomentumVolScaledShort"
    assert evaluate_ts_momentum_vol_scaled([100.0] * 121, "BEARISH") is None


def test_entry_timing_uses_bars_and_regime() -> None:
    c, h, l = _trend_bars()
    ind = {"adx_14": 30.0, "rsi_14": 60.0, "vwap": c[-1]}
    # DonchianATRBreakoutLong is evidence-disabled via data/setup_policy.json (2026-11-13 offline
    # Binance replay: 609 trades, 15.4% win rate, PF 0.14) and must never trigger, in any regime.
    sig = evaluate_entry_timing(
        "BTC-USD", c[-1], ind, regime="BULLISH_TREND", htf_data={"htf_1h_trend": "BULLISH"},
        closes=c, highs=h, lows=l,
    )
    assert not sig.triggered
    blocked = evaluate_entry_timing(
        "BTC-USD", c[-1], ind, regime="MEAN_REVERSION_RANGE", htf_data={"htf_1h_trend": "BULLISH"},
        closes=c, highs=h, lows=l,
    )
    assert not blocked.setup_name.startswith("Donchian")
    # Confirm the raw (ungated) breakout detector still works correctly on these bars -- proving
    # the block above is the evidence-based policy gate, not a broken detector.
    raw = evaluate_donchian_atr_breakout(c, h, l, float(ind["adx_14"]), "BULLISH")
    assert raw is not None and raw.setup_name == "DonchianATRBreakoutLong"


# --- ML neutrality ------------------------------------------------------------
def test_ml_neutral_without_empirical_data() -> None:
    res = compute_ml_win_probability("LONG", 0.15, 50.0, 50.0, True, 0.0, 1.0)
    assert res.win_probability_pct == 50.0 and res.confidence_tier == "UNCALIBRATED"
    assert res.expected_value_r == 0.0
    small = compute_ml_win_probability("LONG", 0.15, 50.0, 50.0, True, 0.0, 1.0, empirical_win_rate=0.9, sample_size=10)
    assert small.confidence_tier == "UNCALIBRATED"
    emp = compute_ml_win_probability("LONG", 0.15, 50.0, 50.0, True, 0.0, 1.0, empirical_win_rate=0.6, sample_size=40)
    assert emp.empirical and abs(emp.win_probability_pct - round((24 + 2) / 44 * 100, 1)) < 1e-9


def test_consensus_no_self_echo(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(sa, "trade_memory_engine", TradeMemoryLearningEngine(persistence_path=str(tmp_path / "m.json")))
    sig = EntrySignal(True, "TrendContinuation", 100.0, "t", "LONG")
    out = orchestrate_agent_consensus(
        entry_signal=sig,
        regime_data={"regime": "NEUTRAL"},
        toxicity_data={},
        time_machine={"win_rate_pct": 70.0, "expected_value_r": 1.0, "edge_confirmed": True},
        news_sentiment={},
        ml_data={"win_probability_pct": 80.0, "expected_value_r": 1.2},
    )
    assert out["swarm_votes"]["monte_carlo_agent"] == "NEUTRAL"
    assert out["swarm_votes"]["ml_critic_agent"] == "NEUTRAL"
    assert not out["consensus_action"].startswith("EXECUTE")


# --- memory hygiene -----------------------------------------------------------
def test_memory_dedup_and_backtest_isolation(tmp_path: Path) -> None:
    eng = TradeMemoryLearningEngine(persistence_path=str(tmp_path / "m.json"))
    assert eng.record_completed_trade("BTC", "S", "R", "LONG", -1.0, -0.5, "SL", trade_id="t1")
    assert not eng.record_completed_trade("BTC", "S", "R", "LONG", -1.0, -0.5, "SL", trade_id="t1")
    assert eng.setup_stats["S::R"]["losses"] == 1
    for i in range(30):
        eng.record_completed_trade("BTC", "B", "R", "LONG", -1.0, -0.5, "SL", trade_id=f"b{i}", source="backtest")
    assert "B::R" not in eng.setup_stats and eng.backtest_stats["B::R"]["n"] == 30
    assert not eng.expectancy_veto("B", "R")["veto"]


def test_memory_expectancy_veto_and_rebuild(tmp_path: Path) -> None:
    eng = TradeMemoryLearningEngine(persistence_path=str(tmp_path / "m.json"))
    trades = [{"setup": "X", "regime": "R", "realized_pnl": -1.0, "pnl_pct": -0.4 - 0.01 * i, "trade_id": i} for i in range(11)]
    assert eng.rebuild_from_ledger(trades) == 11
    assert not eng.expectancy_veto("X", "R")["veto"]  # n < 12
    eng.record_completed_trade("BTC", "X", "R", "LONG", -1.0, -0.45, "SL", trade_id="new")
    assert eng.expectancy_veto("X", "R")["veto"]
    reloaded = TradeMemoryLearningEngine(persistence_path=str(tmp_path / "m.json"))
    assert not reloaded.record_completed_trade("BTC", "X", "R", "LONG", -1.0, -0.45, "SL", trade_id="new")


# --- exits --------------------------------------------------------------------
def test_profit_lock_stages_respect_costs() -> None:
    # entry 100, stop 99 -> R = 1.0, round-trip cost 0.35% = 0.35R.
    # Below the early-lock threshold (max(0.60R, 1.7 x cost) = 0.60R) the stop must not move.
    ev = evaluate_chandelier_trailing_stop("LONG", 100.0, 100.3, 100.35, 99.5, 99.0, 102.0, 0.3, 5000, initial_risk=1.0)
    assert ev.new_trailing_stop == 99.0 and ev.trailing_type == "INITIAL" and not ev.is_time_decay_triggered
    # +1.2R peak (LOCK_AT_R = 1.0): the stop is locked into NET profit (above entry + costs) but stays below the live price
    ev1 = evaluate_chandelier_trailing_stop("LONG", 100.0, 100.8, 101.2, 99.5, 99.0, 102.0, 0.3, 5000, initial_risk=1.0)
    assert ev1.trailing_type == "BREAKEVEN_COST_LOCK" and 100.35 < ev1.new_trailing_stop < 100.8
    ev2 = evaluate_chandelier_trailing_stop("LONG", 100.0, 100.8, 101.1, 99.5, 99.0, 103.0, 0.3, 10, initial_risk=1.0)
    assert abs(ev2.new_trailing_stop - 100.6) < 1e-6  # entry + cost + 0.25R
    # +3R runner: adaptive chandelier trail, capped just under the live price
    ev3 = evaluate_chandelier_trailing_stop("LONG", 100.0, 102.0, 103.0, 99.5, 99.0, 105.0, 0.3, 10, initial_risk=1.0)
    assert ev3.trailing_type == "CHANDELIER_ATR" and 101.0 < ev3.new_trailing_stop < 102.0
    short = evaluate_chandelier_trailing_stop("SHORT", 100.0, 99.7, 100.1, 99.65, 101.0, 98.0, 0.3, 5000, initial_risk=1.0)
    assert short.new_trailing_stop == 101.0 and not short.is_time_decay_triggered


def test_dynamic_tp_never_harvests_below_threshold_or_shrinks_below_1_5r() -> None:
    ev = evaluate_dynamic_take_profit("LONG", 100.0, 100.8, 101.0, 99.5, 102.0, 0.3, 10, rsi_14=80.0, initial_risk=1.0)
    assert not ev.should_harvest_now
    ev2 = evaluate_dynamic_take_profit("LONG", 100.0, 101.3, 101.5, 99.5, 102.0, 0.3, 10, rsi_14=80.0, initial_risk=1.0)
    assert ev2.should_harvest_now
    ev3 = evaluate_dynamic_take_profit("LONG", 100.0, 101.0, 102.2, 99.5, 103.0, 0.3, 10, initial_risk=1.0)
    assert ev3.new_take_profit >= 101.5


def test_plan_exit_levels_rr() -> None:
    for atr in (0.01, 0.3, 1.0, 5.0):
        for d in ("LONG", "SHORT"):
            p = plan_exit_levels(100.0, atr, direction=d)
            # 1.2% floor is a noise safeguard (see skills_adapter.MIN_STOP_PCT docstring), not just
            # a cost floor: a tighter stop gets run by ordinary 1-minute noise regardless of
            # direction (2026-11-13 incident: 6/6 live trades stopped out on 0.38-0.70% stops).
            assert 1.2 <= p.stop_distance_pct <= 2.0
            assert p.rr >= 1.8 and p["rr_ok"]
    capped = plan_exit_levels(100.0, 0.5, direction="LONG", htf_vah=100.6)
    assert capped.rr_ok is False
    pulled = plan_exit_levels(100.0, 0.5, direction="LONG", resistance_block=101.3)
    assert pulled.rr_ok is False  # obstacle well inside 1.8R of the 1.2%-floored stop -> reject
    pulled = plan_exit_levels(100.0, 0.5, direction="LONG", resistance_block=102.5)
    assert pulled.rr_ok and pulled.rr >= 1.8
