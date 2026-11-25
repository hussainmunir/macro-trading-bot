from trading_platform.agents import high_conviction as hc

FULL = {
    "hummingbot_confluence": {"passed_strategies_count": 6, "total_strategies_count": 6},
    "research_debate": {"judge_verdict": "CLAUDE_DEBATE_APPROVED (x): ok"},
    "kronos_prediction": {"signal": "BEARISH", "confidence": 0.7},
}


def test_all_agree_qualifies():
    assert hc.evaluate(FULL, "SHORT", "TrendPullbackShort", 85, True, False).qualified


def test_any_doubt_disqualifies():
    assert not hc.evaluate(FULL, "LONG", "X", 85, True, False).qualified  # Kronos disagrees
    assert not hc.evaluate(FULL, "SHORT", "X", 70, True, False).qualified  # consensus too low
    assert not hc.evaluate(FULL, "SHORT", "X", 85, True, True).qualified  # AI fallback
    partial = {**FULL, "hummingbot_confluence": {"passed_strategies_count": 5, "total_strategies_count": 6}}
    assert not hc.evaluate(partial, "SHORT", "X", 85, True, False).qualified
    assert hc.evaluate(partial, "SHORT", "Pattern_X", 85, True, False).qualified  # patterns skip that gate


def test_max_safe_qty_respects_every_cap():
    # 2% of 1000 = $20 risk, stop $2 -> 10 units = $1000 notional, capped to $500 -> 5 units
    assert hc.max_safe_qty(equity=1000, stop_dist=2, price=100, usd_base=False, max_risk_pct=2,
                           daily_loss_left_usd=120, max_notional_usd=500) == 5
    # daily budget left $10 -> risk $5 -> 2.5 units
    assert hc.max_safe_qty(equity=1000, stop_dist=2, price=100, usd_base=False, max_risk_pct=2,
                           daily_loss_left_usd=10, max_notional_usd=5000) == 2.5
    assert hc.max_safe_qty(equity=1000, stop_dist=2, price=100, usd_base=False, max_risk_pct=2,
                           daily_loss_left_usd=-5, max_notional_usd=5000) == 0
