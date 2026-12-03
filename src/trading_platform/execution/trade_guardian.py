"""Active Trade Guardian Agent for per-position continuous price-action & order-flow management.

Evaluates open positions on live market state (EMA9/21 structure, VWAP, MACD/RSI momentum,
order-book imbalance & CVD aggression, and 1H HTF / macro regime) to:
1. Rescue profits early when reversal signals appear before the +0.60R breakeven lock.
2. Tighten stops to -0.55R when structure/momentum turns adverse.
3. Exit early on multi-factor thesis invalidation instead of riding losers to -1.0R.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class TradeGuardianDecision:
    status: str  # "HEALTHY", "CAUTION", "REVERSAL_DETECTED", "PROFIT_PROTECTED"
    action: str  # "HOLD", "TIGHTEN_BREAKEVEN", "TIGHTEN_STOP", "EXIT_PROFIT_RESCUE", "EXIT_THESIS_INVALIDATED"
    new_stop_loss: float
    should_exit: bool
    exit_reason: str | None
    adverse_count: int
    adverse_factors: list[str]
    summary: str


def _ema_last_two(values: list[float], period: int) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    k = 2.0 / (period + 1.0)
    ema = values[0]
    prev = ema
    for v in values[1:]:
        prev = ema
        ema = v * k + ema * (1.0 - k)
    return ema, prev


def evaluate_trade_guardian(
    *,
    direction: str,
    entry_price: float,
    current_price: float,
    initial_risk: float,
    current_stop: float,
    held_seconds: float,
    closes: list[float] | None = None,
    vwap: float | None = None,
    rsi_14: float = 50.0,
    macd_hist: float = 0.0,
    prev_macd_hist: float = 0.0,
    obi_ratio: float = 1.0,
    cvd_aggression: str = "NEUTRAL",
    htf_1h_trend: str = "NEUTRAL",
    regime: str = "MEAN_REVERSION_RANGE",
    round_trip_cost_pct: float = 0.0035,
    mfe_r: float = 0.0,
    peak_net_usd: float = 0.0,
    kronos_adverse: bool = False,
    cur_net_usd: float | None = None,
    target_r: float = 0.0,
) -> TradeGuardianDecision:
    """Assess live thesis health for an open trade and return protective stop/exit actions."""
    if entry_price <= 0.0 or current_price <= 0.0 or initial_risk <= 0.0:
        return TradeGuardianDecision(
            status="HEALTHY",
            action="HOLD",
            new_stop_loss=current_stop,
            should_exit=False,
            exit_reason=None,
            adverse_count=0,
            adverse_factors=[],
            summary="Guardian standby (awaiting valid price/risk)",
        )

    is_long = direction.upper() == "LONG"
    sign = 1.0 if is_long else -1.0
    unreal_r = sign * (current_price - entry_price) / initial_risk
    precision = 5 if entry_price < 0.5 else 4

    adverse_factors: list[str] = []

    # 1. Price structure: EMA9/EMA21 cross + VWAP break
    if closes and len(closes) >= 21:
        ema9, _ = _ema_last_two(closes[-35:], 9)
        ema21, _ = _ema_last_two(closes[-45:], 21)
        vwap_ok = vwap is None or vwap <= 0.0
        if is_long:
            below_vwap = vwap_ok or current_price < float(vwap)
            if ema9 < ema21 and current_price < ema21 and below_vwap:
                adverse_factors.append("EMA9<EMA21 & <VWAP")
        else:
            above_vwap = vwap_ok or current_price > float(vwap)
            if ema9 > ema21 and current_price > ema21 and above_vwap:
                adverse_factors.append("EMA9>EMA21 & >VWAP")

    # 2. Momentum shift: MACD histogram turning + RSI cross
    if is_long:
        if macd_hist < 0.0 and macd_hist <= prev_macd_hist and rsi_14 < 46.0:
            adverse_factors.append(f"Bearish momentum (RSI {rsi_14:.1f})")
    else:
        if macd_hist > 0.0 and macd_hist >= prev_macd_hist and rsi_14 > 54.0:
            adverse_factors.append(f"Bullish momentum (RSI {rsi_14:.1f})")

    # 3. Order-flow reversal: OBI + CVD aggression aligned against position
    cvd_up = (cvd_aggression or "NEUTRAL").upper()
    if is_long:
        if obi_ratio < 0.65 and cvd_up == "SELLER_AGGRESSION":
            adverse_factors.append(f"Order flow SELL (OBI {obi_ratio:.2f})")
    else:
        if obi_ratio > 1.55 and cvd_up == "BUYER_AGGRESSION":
            adverse_factors.append(f"Order flow BUY (OBI {obi_ratio:.2f})")

    # 4. Higher-timeframe / macro regime flip against position
    htf_up = (htf_1h_trend or "NEUTRAL").upper()
    reg_up = (regime or "NEUTRAL").upper()
    if is_long:
        if htf_up == "BEARISH" or reg_up in ("BEARISH_TREND", "HIGH_TURBULENCE"):
            adverse_factors.append(f"Macro/HTF {htf_up}/{reg_up}")
    else:
        if htf_up == "BULLISH" or reg_up in ("BULLISH_TREND", "HIGH_TURBULENCE"):
            adverse_factors.append(f"Macro/HTF {htf_up}/{reg_up}")

    adverse_count = len(adverse_factors)
    new_stop = current_stop

    # Grace period: never early-exit in the first 120s so entry spread doesn't churn
    if held_seconds < 120.0:
        status = "CAUTION" if adverse_count >= 2 else "HEALTHY"
        return TradeGuardianDecision(
            status=status,
            action="HOLD",
            new_stop_loss=new_stop,
            should_exit=False,
            exit_reason=None,
            adverse_count=adverse_count,
            adverse_factors=adverse_factors,
            summary=f"Guardian {status} ({unreal_r:+.2f}R, {adverse_count}/4 adverse, warmup)",
        )

    # Profit Rescue / Breakeven: wait until trade reaches >= +0.85R so normal volatility isn't choked early
    if 1.00 <= unreal_r < 1.50 and adverse_count >= 3:
        reason = f"GUARDIAN_PROFIT_RESCUE ({unreal_r:+.2f}R, {', '.join(adverse_factors)})"
        return TradeGuardianDecision(
            status="PROFIT_PROTECTED",
            action="EXIT_PROFIT_RESCUE",
            new_stop_loss=new_stop,
            should_exit=True,
            exit_reason=reason,
            adverse_count=adverse_count,
            adverse_factors=adverse_factors,
            summary=reason,
        )
    if 0.85 <= unreal_r < 1.25 and adverse_count >= 2:
        be_lock = round(
            entry_price * (1.0 + round_trip_cost_pct) if is_long else entry_price * (1.0 - round_trip_cost_pct),
            precision,
        )
        if (is_long and be_lock > new_stop and current_price > be_lock) or (
            not is_long and (new_stop == 0.0 or be_lock < new_stop) and current_price < be_lock
        ):
            new_stop = be_lock
            return TradeGuardianDecision(
                status="PROFIT_PROTECTED",
                action="TIGHTEN_BREAKEVEN",
                new_stop_loss=new_stop,
                should_exit=False,
                exit_reason=None,
                adverse_count=adverse_count,
                adverse_factors=adverse_factors,
                summary=f"Guardian locked breakeven+cost (${new_stop}) on {adverse_count}/4 reversal signals",
            )

    # Small-profit guard (below the +0.8R breakeven shield). The start level scales with the trade's own
    # target: a <=1.4R target is guarded from +0.25R, 1.6R from ~0.29R, 2.8R+ from +0.50R. It acts only when the live
    # market turns against the position (>= 2 reversal signals, or Kronos adverse with >= 1).
    if unreal_r < 0.85 and peak_net_usd > 0.0:
        start_r = min(0.50, max(0.25, 0.18 * target_r)) if target_r > 0 else 0.40
        turning = adverse_count >= 2 or (kronos_adverse and adverse_count >= 1)
        if mfe_r >= start_r and turning:
            net_now = cur_net_usd if cur_net_usd is not None else 0.0
            gave_back = peak_net_usd > 0 and net_now <= 0.6 * peak_net_usd
            if net_now > 0.02 and (adverse_count >= 3 or gave_back):
                factors_txt = ", ".join(adverse_factors) + (", Kronos adverse" if kronos_adverse else "")
                reason = (f"GUARDIAN_SMALL_PROFIT_RESCUE ({unreal_r:+.2f}R, net=${net_now:+.2f}, "
                          f"peak=${peak_net_usd:+.2f}, target {target_r:.1f}R, {factors_txt})")
                return TradeGuardianDecision(
                    status="PROFIT_PROTECTED", action="EXIT_SMALL_PROFIT_RESCUE", new_stop_loss=new_stop,
                    should_exit=True, exit_reason=reason, adverse_count=adverse_count,
                    adverse_factors=adverse_factors, summary=reason,
                )
            be_lock = round(
                entry_price * (1.0 + round_trip_cost_pct) if is_long else entry_price * (1.0 - round_trip_cost_pct),
                precision,
            )
            if (is_long and be_lock > new_stop and current_price > be_lock) or (
                not is_long and (new_stop == 0.0 or be_lock < new_stop) and current_price < be_lock
            ):
                return TradeGuardianDecision(
                    status="PROFIT_PROTECTED", action="TIGHTEN_BREAKEVEN", new_stop_loss=be_lock,
                    should_exit=False, exit_reason=None, adverse_count=adverse_count,
                    adverse_factors=adverse_factors,
                    summary=(f"Guardian small-profit shield: stop -> breakeven+cost (${be_lock}) at "
                             f"{unreal_r:+.2f}R, target {target_r:.1f}R, {adverse_count}/4 reversal signals"),
                )

    # Early Dead-Trade Cut: cut zero-progress losers after 6m at -$0.45 net or -0.35R instead of riding to -1.0R
    loss_breached = (unreal_r <= -0.35) or (cur_net_usd is not None and cur_net_usd <= -0.45)
    if (
        held_seconds >= 360.0
        and mfe_r < 0.15
        and peak_net_usd < 0.08
        and loss_breached
        and (adverse_count >= 2 or kronos_adverse)
    ):
        net_txt = f", net=${cur_net_usd:+.2f}" if cur_net_usd is not None else ""
        factors_txt = ", ".join(adverse_factors) + (", Kronos adverse" if kronos_adverse else "")
        reason = f"GUARDIAN_DEAD_TRADE_CUT ({unreal_r:+.2f}R{net_txt}, mfe={mfe_r:+.2f}R after {held_seconds / 60:.0f}m, {factors_txt})"
        return TradeGuardianDecision(
            status="REVERSAL_DETECTED",
            action="EXIT_DEAD_TRADE_CUT",
            new_stop_loss=new_stop,
            should_exit=True,
            exit_reason=reason,
            adverse_count=adverse_count,
            adverse_factors=adverse_factors,
            summary=reason,
        )

    # Thesis Invalidation Early Exit: after 30m, -0.65R drawdown, and >= 3/4 adverse factors.
    if held_seconds >= 1800.0 and unreal_r <= -0.65 and adverse_count >= 3:
        reason = f"GUARDIAN_THESIS_INVALIDATION ({unreal_r:+.2f}R, {', '.join(adverse_factors)})"
        return TradeGuardianDecision(
            status="REVERSAL_DETECTED",
            action="EXIT_THESIS_INVALIDATED",
            new_stop_loss=new_stop,
            should_exit=True,
            exit_reason=reason,
            adverse_count=adverse_count,
            adverse_factors=adverse_factors,
            summary=reason,
        )

    status = "CAUTION" if adverse_count >= 2 else "HEALTHY"
    return TradeGuardianDecision(
        status=status,
        action="HOLD",
        new_stop_loss=new_stop,
        should_exit=False,
        exit_reason=None,
        adverse_count=adverse_count,
        adverse_factors=adverse_factors,
        summary=f"Guardian {status} ({unreal_r:+.2f}R, {adverse_count}/4 adverse)",
    )
