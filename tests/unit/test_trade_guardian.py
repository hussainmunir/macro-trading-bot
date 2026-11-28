from __future__ import annotations

from trading_platform.execution.trade_guardian import evaluate_trade_guardian


def _downtrend_closes(end: float = 99.0, n: int = 45) -> list[float]:
    return [end + (n - 1 - i) * 0.25 for i in range(n)]


def _uptrend_closes(end: float = 100.5, n: int = 45) -> list[float]:
    return [end - (n - 1 - i) * 0.25 for i in range(n)]


def test_guardian_grace_period_never_exits_early() -> None:
    d = evaluate_trade_guardian(
        direction="LONG",
        entry_price=100.0,
        current_price=99.4,
        initial_risk=1.0,
        current_stop=99.0,
        held_seconds=60.0,
        closes=_downtrend_closes(),
        vwap=99.8,
        rsi_14=38.0,
        macd_hist=-0.2,
        prev_macd_hist=-0.1,
        obi_ratio=0.5,
        cvd_aggression="SELLER_AGGRESSION",
        htf_1h_trend="BEARISH",
        regime="BEARISH_TREND",
    )
    assert not d.should_exit
    assert d.action == "HOLD"
    assert d.adverse_count == 4


def test_guardian_profit_rescue_locks_breakeven_and_exits_on_strong_reversal() -> None:
    # Current rules (loosened after the ledger review: early guardian exits had a 0% win rate):
    # breakeven lock only from +0.85R with >= 2 adverse signals, profit-rescue exit only from +1.0R with >= 3.
    common = dict(direction="LONG", entry_price=100.0, initial_risk=1.0, current_stop=99.0, held_seconds=200.0,
                  closes=_downtrend_closes(100.4), vwap=101.5, rsi_14=42.0, macd_hist=-0.05, prev_macd_hist=0.01)

    # +0.42R with 2 adverse signals is now left alone (too early to choke the trade)
    d_early = evaluate_trade_guardian(current_price=100.42, **common)
    assert not d_early.should_exit and d_early.action == "HOLD" and d_early.new_stop_loss == 99.0

    # +0.90R with 2 adverse signals -> tighten stop to breakeven + round-trip cost
    d_lock = evaluate_trade_guardian(current_price=100.9, **common)
    assert not d_lock.should_exit
    assert d_lock.action == "TIGHTEN_BREAKEVEN"
    assert d_lock.new_stop_loss == 100.35

    # +1.20R with 3 adverse signals -> profit rescue exit
    d_exit = evaluate_trade_guardian(current_price=101.2, obi_ratio=0.5, cvd_aggression="SELLER_AGGRESSION", **common)
    assert d_exit.should_exit
    assert d_exit.action == "EXIT_PROFIT_RESCUE"


def test_guardian_respects_stop_on_mild_pullback_and_exits_on_thesis_invalidation() -> None:
    # Mild loss (-0.25R) with 2 adverse signals -> keep the stop intact (HOLD with CAUTION)
    d_hold = evaluate_trade_guardian(
        direction="SHORT",
        entry_price=100.0,
        current_price=100.25,
        initial_risk=1.0,
        current_stop=101.0,
        held_seconds=700.0,
        closes=_uptrend_closes(100.25),
        vwap=99.9,
        rsi_14=60.0,
        macd_hist=0.1,
        prev_macd_hist=0.02,
    )
    assert not d_hold.should_exit
    assert d_hold.action == "HOLD"
    assert d_hold.new_stop_loss == 101.0

    adverse = dict(direction="SHORT", entry_price=100.0, initial_risk=1.0, current_stop=101.0, vwap=99.9, rsi_14=60.0,
                   macd_hist=0.1, prev_macd_hist=0.02, obi_ratio=1.8, cvd_aggression="BUYER_AGGRESSION")

    # -0.55R after 12m, never in profit (mfe 0), 3 adverse signals -> dead-trade cut instead of riding to -1R
    d_dead = evaluate_trade_guardian(current_price=100.55, held_seconds=700.0, closes=_uptrend_closes(100.55), **adverse)
    assert d_dead.should_exit and d_dead.action == "EXIT_DEAD_TRADE_CUT"
    assert d_dead.exit_reason and d_dead.exit_reason.startswith("GUARDIAN_DEAD_TRADE_CUT")

    # same -0.55R, but the trade had worked (+0.5R excursion) and it's only 12m in: the stop decides
    d_mid = evaluate_trade_guardian(current_price=100.55, held_seconds=700.0, closes=_uptrend_closes(100.55),
                                    mfe_r=0.5, **adverse)
    assert not d_mid.should_exit and d_mid.action == "HOLD"

    # -0.90R after 60m with all 4 factors against a trade that had worked -> thesis invalidation exit
    d_inv = evaluate_trade_guardian(current_price=100.9, held_seconds=3700.0, closes=_uptrend_closes(100.9),
                                    htf_1h_trend="BULLISH", mfe_r=0.5, **adverse)
    assert d_inv.should_exit
    assert d_inv.action == "EXIT_THESIS_INVALIDATED"
    assert d_inv.exit_reason and d_inv.exit_reason.startswith("GUARDIAN_THESIS_INVALIDATION")


def test_guardian_holds_healthy_trade() -> None:
    d = evaluate_trade_guardian(
        direction="LONG",
        entry_price=100.0,
        current_price=100.3,
        initial_risk=1.0,
        current_stop=99.0,
        held_seconds=300.0,
        closes=_uptrend_closes(95.0),
        vwap=99.5,
        rsi_14=58.0,
        macd_hist=0.2,
        prev_macd_hist=0.1,
        obi_ratio=1.3,
        cvd_aggression="BUYER_AGGRESSION",
        htf_1h_trend="BULLISH",
        regime="BULLISH_TREND",
    )
    assert not d.should_exit
    assert d.status == "HEALTHY"
    assert d.action == "HOLD"
    assert d.new_stop_loss == 99.0
