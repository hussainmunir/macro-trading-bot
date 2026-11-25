"""High-conviction sizing: when every layer agrees strongly, size the trade up to the largest safe lot.

"All agents very confident" means every one of these holds at entry time:
  1. consensus certainty >= 80% (conviction >= 4.0 / 5)
  2. the Hummingbot-style confluence gate passed every check (not just the 80% bar)
  3. the Claude bull-vs-bear debate approved the trade (not skipped, not vetoed)
  4. Kronos forecasts the same direction with >= 60% confidence
  5. the AI pre-trade gate approved with a real model (not the rule-based fallback)

Validated exhaustion patterns (Pattern_*) skip the Hummingbot gate by design, so for them check 2 is
not required. Safety rails (portfolio drawdown, prediction-audit anti-predictive scores) are checked by
the caller; the size itself is bounded by risk-at-stop, remaining daily loss budget and notional caps.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

MIN_CERTAINTY_PCT = 80.0
MIN_KRONOS_CONF = 0.60


@dataclass
class HighConvictionCheck:
    qualified: bool
    passed: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)


def evaluate(
    analysis: dict[str, Any],
    direction: str,
    setup_name: str,
    certainty_pct: float,
    ai_approved: bool,
    ai_fallback: bool,
) -> HighConvictionCheck:
    passed: list[str] = []
    missing: list[str] = []

    def check(ok: bool, label: str) -> None:
        (passed if ok else missing).append(label)

    check(certainty_pct >= MIN_CERTAINTY_PCT, f"consensus {certainty_pct:.0f}% (need {MIN_CERTAINTY_PCT:.0f}%)")

    if not (setup_name.startswith("Pattern_") or setup_name.startswith("Hist5Y_")):
        hb = analysis.get("hummingbot_confluence") or {}
        n_ok, n_all = int(hb.get("passed_strategies_count") or 0), int(hb.get("total_strategies_count") or 0)
        check(n_all > 0 and n_ok == n_all, f"strategy gate {n_ok}/{n_all}")

    deb = analysis.get("research_debate") or (analysis.get("multi_agent_consensus") or {}).get("research_debate") or {}
    check(str(deb.get("judge_verdict", "")).startswith("CLAUDE_DEBATE_APPROVED"), "Claude debate approved")

    kr = analysis.get("kronos_prediction") or (analysis.get("multi_agent_consensus") or {}).get("kronos_prediction") or {}
    want = "BULLISH" if direction == "LONG" else "BEARISH"
    k_sig, k_conf = str(kr.get("signal", "NEUTRAL")).upper(), float(kr.get("confidence", 0.0) or 0.0)
    check(k_sig == want and k_conf >= MIN_KRONOS_CONF, f"Kronos {k_sig} {k_conf * 100:.0f}%")

    check(ai_approved and not ai_fallback, "AI gate approved (real model)")
    return HighConvictionCheck(qualified=not missing, passed=passed, missing=missing)


def max_safe_qty(
    *,
    equity: float,
    stop_dist: float,
    price: float,
    usd_base: bool,
    max_risk_pct: float,
    daily_loss_left_usd: float,
    max_notional_usd: float,
) -> float:
    """Largest quantity whose loss at the stop stays within max_risk_pct of equity and half the remaining
    daily-loss budget, and whose notional stays within max_notional_usd."""
    if equity <= 0 or stop_dist <= 0 or price <= 0 or max_notional_usd <= 0:
        return 0.0
    risk_usd = min(equity * max_risk_pct / 100.0, max(0.0, daily_loss_left_usd) * 0.5)
    if risk_usd <= 0:
        return 0.0
    qty = risk_usd * price / stop_dist if usd_base else risk_usd / stop_dist
    notional = qty if usd_base else qty * price
    if notional > max_notional_usd:
        qty = max_notional_usd if usd_base else max_notional_usd / price
    return qty
