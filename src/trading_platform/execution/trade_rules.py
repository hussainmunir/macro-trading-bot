"""Entry/exit rules from the Nov 30 2026 loss review of the live paper ledger.

Findings they address (last 200 trades):
  * 67 trades lost more than 1.1R (-$46): stops were so tight that round-trip fees were ~0.31R of every
    loss, and fills landed ~0.14R beyond the stop.          -> cost_aware_stop, stop_overshoot_r
  * intraday longs lost 34-36% of the time while every coin's daily SMA10/50 trend pointed down.
                                                            -> daily_trend_conflict
  * correlated same-direction crypto positions lost together. -> MAX_SAME_DIRECTION_CRYPTO
  * winners were locked at +$0.01..0.10 by breakeven moves long before +1R.  -> MIN_PROFIT_LOCK_R
"""
from __future__ import annotations

from typing import Any

MIN_STOP_COST_MULT = 4.0          # stop distance >= 4x round-trip cost: fees stay <= 25% of 1R
MIN_REWARD_RISK = 1.5
MAX_SAME_DIRECTION_CRYPTO = 2     # crypto moves as one bet; a third same-side position adds no diversification
MIN_PROFIT_LOCK_R = 1.0           # intraday: no breakeven / dollar lock before the trade has earned +1R
BREAKEVEN_SHIELD_R = 0.8         # stop to net breakeven at +0.8R (XAU 2026-11-30: +0.84R winner became a full -1R loss)
PARTIAL_BANK_AT_R = 1.0           # bank 60% at +1R instead of moving the stop to breakeven
SWING_LOCK_ACTIVATION_PCT = 0.04  # daily-trend swing trades: no profit lock until +4% from entry
STOP_OVERSHOOT_ALERT_R = 0.25     # flag stop fills more than 0.25R beyond the stop
MANUAL_SETUP = "MANUAL"


def cost_aware_stop(price: float, stop_dist: float, tp_dist: float, round_trip_cost_pct: float,
                    min_rr: float = MIN_REWARD_RISK) -> tuple[float, bool, str]:
    """Widen a stop that sits inside the cost noise to MIN_STOP_COST_MULT x round-trip cost.

    Returns (stop_dist, ok, reason).  Position size is computed from the returned distance, so dollar
    risk is unchanged (the position just gets smaller).  Rejects when the target no longer pays >= min_rr.
    """
    if price <= 0 or stop_dist <= 0 or tp_dist <= 0:
        return stop_dist, False, "invalid exit plan"
    min_dist = price * MIN_STOP_COST_MULT * max(0.0, round_trip_cost_pct)
    widened = max(stop_dist, min_dist)
    rr = tp_dist / widened
    if rr < min_rr:
        return widened, False, (f"stop widened to {MIN_STOP_COST_MULT:.0f}x costs ({widened / price:.2%}) leaves "
                                f"reward/risk {rr:.2f} < {min_rr:.2f}")
    reason = "" if widened == stop_dist else f"stop widened {stop_dist / price:.2%} -> {widened / price:.2%} (4x costs)"
    return widened, True, reason


def daily_trend_conflict(direction: str, daily_signal: dict[str, Any] | None) -> bool:
    """True when an intraday entry fights the coin's daily SMA10/50 trend."""
    if not daily_signal:
        return False
    d = str(daily_signal.get("direction") or "").upper()
    return d in ("LONG", "SHORT") and d != str(direction).upper()


def stop_overshoot_r(direction: str, stop: float, fill: float, initial_risk: float) -> float:
    """How far (in R) a stop exit filled beyond the stop price. 0 when it filled at or better than the stop."""
    if stop <= 0 or fill <= 0 or initial_risk <= 0:
        return 0.0
    beyond = (stop - fill) if str(direction).upper() == "LONG" else (fill - stop)
    return max(0.0, beyond / initial_risk)


# Trading-ebook rules (Dec 3 2026), kept only where the live ledger agreed:
#  * "Maximum two losing trades in a day, then stop" (XAUUSD playbook / gold risk blueprint). Ledger replay of
#    20 days: the trades taken after the 2nd daily loss summed -$125 of the -$140 total; it hurt on 1 day of 18.
#  * "After 16:00 UTC: stop. Late-session moves are thin" (playbook, ICT killzones). Ledger: entries 16-24 UTC
#    won 24% / 37% of the time in each half of the history, the worst session in both.
# NOT wired into the entry gate: the owner wants the bot to keep trading all day (2026-12-03). Kept for research.
MAX_DAILY_LOSING_TRADES = 2
LATE_SESSION_START_UTC = 16


def session_and_daily_loss_block(now: Any, closed_trades: Any) -> tuple[str, str] | None:
    """(code, reason) when an intraday entry is outside the trading window or the day's loss limit is hit."""
    if now.hour >= LATE_SESSION_START_UTC:
        return "LATE_SESSION", f"No new intraday entries after {LATE_SESSION_START_UTC}:00 UTC (thin late session)."
    today = now.strftime("%Y-%m-%d")
    losses = 0
    for t in closed_trades or []:
        if not isinstance(t, dict):
            continue
        if not str(t.get("close_time") or "").startswith(today):
            continue
        if t.get("lane") == "swing" or str(t.get("setup")) in (MANUAL_SETUP, "ManualOrExecution", "DailyTrend_MA10x50"):
            continue
        try:
            if float(t.get("realized_pnl")) <= 0:
                losses += 1
        except (TypeError, ValueError):
            continue
    if losses >= MAX_DAILY_LOSING_TRADES:
        return "DAILY_LOSS_LIMIT", f"{losses} losing intraday trades today (limit {MAX_DAILY_LOSING_TRADES}); resumes 00:00 UTC."
    return None


def stop_touched(direction: str, price: float, stop: float) -> bool:
    if stop <= 0 or price <= 0:
        return False
    return price <= stop if str(direction).upper() == "LONG" else price >= stop
