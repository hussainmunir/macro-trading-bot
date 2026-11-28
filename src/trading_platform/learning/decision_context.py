"""Point-in-time record of what every analysis component said when a trade was opened.

Stored on the open position (``decision_context``) and copied onto the closed trade record, so
``scripts/component_attribution.py`` can measure, per component, whether trades it AGREED with win more
often than trades it DISAGREED with.  Without this, components cannot be judged on live results.

Each component is reduced to a vote relative to the trade direction: +1 agrees, -1 disagrees, 0 neutral.
"""
from __future__ import annotations

from typing import Any


def _dir_vote(direction: str, value: Any, bull: tuple[str, ...], bear: tuple[str, ...]) -> int:
    v = str(value or "").upper()
    if not v:
        return 0
    is_long = direction.upper() == "LONG"
    if any(b in v for b in bull):
        return 1 if is_long else -1
    if any(b in v for b in bear):
        return -1 if is_long else 1
    return 0


def _num_vote(direction: str, x: Any, dead: float = 0.0) -> int:
    try:
        f = float(x)
    except (TypeError, ValueError):
        return 0
    if abs(f) <= dead:
        return 0
    s = 1 if f > 0 else -1
    return s if direction.upper() == "LONG" else -s


BULL = ("BULL", "LONG", "BUY", "ACCUMULAT", "UP")
BEAR = ("BEAR", "SHORT", "SELL", "DISTRIBUT", "DOWN")


def build(analysis: dict[str, Any] | None, direction: str) -> dict[str, Any]:
    a = analysis or {}
    g = lambda k: a.get(k) if isinstance(a.get(k), dict) else {}  # noqa: E731
    cons, kr, htf, whale = g("multi_agent_consensus"), g("kronos_prediction"), g("htf_volume_profile"), g("whale_intelligence")
    cvd, ob, reg, tm = g("cvd_analysis"), g("order_book_toxicity"), g("market_regime"), g("time_machine")
    news, ll, kal, cp = g("news_sentiment"), g("lead_lag_macro"), g("kalman_trend"), g("chart_patterns")
    ai, deb, hb, rc = g("_ai_gate"), g("_debate"), g("hummingbot_confluence"), g("risk_committee")
    prim = cp.get("primary_pattern") if isinstance(cp.get("primary_pattern"), dict) else {}
    votes = {
        "kronos": _dir_vote(direction, kr.get("signal"), BULL, BEAR),
        "mtf_bias": _dir_vote(direction, htf.get("mtf_bias_direction"), BULL, BEAR),
        "htf_4h": _dir_vote(direction, htf.get("htf_4h_trend"), BULL, BEAR),
        "htf_1h": _dir_vote(direction, htf.get("htf_1h_trend"), BULL, BEAR),
        "whales": _dir_vote(direction, whale.get("whale_sentiment"), BULL, BEAR),
        "cvd": _dir_vote(direction, cvd.get("cvd_trend"), ("BUYER",), ("SELLER",)),
        "orderbook": _num_vote(direction, (float(ob.get("obi_depth_ratio") or 1.0) - 1.0), 0.15),
        "regime_bias": _dir_vote(direction, reg.get("tactical_bias"), ("LONG",), ("SHORT",)),
        "news": _dir_vote(direction, news.get("sentiment"), BULL, BEAR),
        "lead_lag": _dir_vote(direction, ll.get("alpha_signal"), BULL, BEAR),
        "kalman": _dir_vote(direction, kal.get("trend_state"), BULL, BEAR),
        "chart_pattern": _dir_vote(direction, prim.get("direction"), BULL, BEAR),
        # historical analogs of THIS setup: positive expectancy = agrees with taking it
        "time_machine": _num_vote("LONG", tm.get("expected_value_r"), 0.05) if tm.get("empirical") else 0,
    }
    return {
        "votes": votes,
        "agree": sum(1 for v in votes.values() if v > 0),
        "disagree": sum(1 for v in votes.values() if v < 0),
        "consensus": {k: cons.get(k) for k in ("bullish_votes", "bearish_votes", "conviction_score", "composite_score")},
        "kronos": {k: kr.get(k) for k in ("signal", "expected_move_pct", "confidence")},
        "regime": reg.get("regime"),
        "turbulence": reg.get("turbulence_index"),
        "time_machine_ev_r": tm.get("expected_value_r") if tm.get("empirical") else None,
        "hummingbot_pct": hb.get("confluence_score_pct"),
        "risk_committee_mult": rc.get("sizing_multiplier"),
        "ai_gate": {k: ai.get(k) for k in ("model", "confidence_pct", "size_multiplier", "fallback")} if ai else None,
        "debate": {k: deb.get(k) for k in ("verdict", "confidence")} if deb else None,
    }
