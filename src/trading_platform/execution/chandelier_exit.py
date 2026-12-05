"""R-based Chandelier ATR trailing stop and dynamic take-profit engine.

All profit thresholds are expressed in R, where R = the initial stop distance (price units),
stored by the caller in position targets as 'initial_risk'.

Trailing stop rules:
1. Default (R-only callers): no profit lock before +1.0R (gives the trade room to work).
2. At +1.0R peak: stop moves to entry +/- round-trip cost (default 0.35%), so a "locked" trade
   is at least break-even net of fees and slippage.
3. Optional percentage profit-protection trail (`pct_trail_activation` e.g. 0.0028 = +0.28%):
   once peak profit clears round-trip cost + buffer, ratchets the stop continuously behind peak
   profit (`pct_trail_gap` default 0.06% in early scalp zone, scaling smoothly up to 0.40% on larger runs)
   with at least `pct_trail_min_lock` (+0.22%) net-profit protection.
4. After +1.5R peak: stop trails at max(cost lock, extreme -/+ multiplier * ATR14) (Chandelier).
5. Time-based profit harvests (SOLID_PROFIT_HARVEST / STAGNANT_PROFIT_RECYCLE) require >= +1.0R.

Dynamic take-profit rules:
- May extend TP on strong momentum near the target.
- May harvest at market only when the trade is >= +1.2R and exhaustion signals appear.
- Never shrinks TP below entry +/- 1.5R.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Any

from trading_platform.simulation.fill_model import (
    realizable_net_pnl_usd,
    stop_price_for_target_net_pnl_usd,
)

logger = logging.getLogger(__name__)

DEFAULT_ROUND_TRIP_COST_PCT = 0.0035
# Raised 2026-11-29: live winners kept a median 32% of peak; give them room before locking.
EARLY_LOCK_AT_R = 0.60
LOCK_AT_R = 1.00
TRAIL_AT_R = 1.50
HARVEST_MIN_R = 1.0
DYNAMIC_HARVEST_MIN_R = 1.2
MIN_TP_R = 1.5
USD_TRAIL_START = 0.40   # net USD profit at which the dollar lock always engages
USD_TRAIL_GAP = 0.10     # lock trails this far behind the peak net profit
from trading_platform.execution.trade_rules import MIN_PROFIT_LOCK_R, SWING_LOCK_ACTIVATION_PCT  # noqa: E402


def compute_target_locked_profit_usd(
    peak_net_usd: float,
    peak_r: float = 0.0,
    runner_mode: bool = False,
) -> float | None:
    """Return direct dollar net profit target to lock behind ``peak_net_usd``.

    When ``runner_mode=True`` (remaining 40% runner after 60% partial profit banked),
    gives wider breathing room so the runner can extend toward $1.00-$2.50+ targets
    instead of getting stopped out on minor noise ticks.
    """
    peak = float(peak_net_usd)
    if not runner_mode and peak >= USD_TRAIL_START:
        # Owner rule (Dec 5 2026): once a trade is +$0.40 net, lock profit and trail it $0.10 behind the peak
        # (+$0.42 -> lock +$0.32, +$0.52 -> +$0.42 ...), whatever the R multiple. Above +$1.00 the gap is 10% of
        # the peak so large winners are not shaken out by one tick of noise.
        return round(peak - max(USD_TRAIL_GAP, 0.10 * peak), 4)
    if not runner_mode and peak_r < MIN_PROFIT_LOCK_R:
        # Loss review 2026-11-30: dollar locks at +$0.08..0.25 (~0.2R) turned would-be winners into +$0.01 exits.
        return None
    if runner_mode:
        if peak > 1.50:
            return round(max(1.20, peak - min(2.00, 0.25 * peak)), 4)
        if peak >= 0.60:
            return round(max(0.15, peak - 0.30), 4)
        if peak >= 0.20:
            return 0.12
        return None
    if peak > 1.50:
        return round(max(1.15, peak - min(1.75, 0.20 * peak)), 4)
    if peak > 0.65:
        return round(max(0.55, peak - max(0.18, 0.22 * peak)), 4)
    if peak >= 0.40:
        return round(peak - 0.10, 4)
    if peak >= 0.25:
        return round(peak - 0.12, 4)
    if peak_r >= 0.50 and peak >= 0.08:
        return round(max(0.03, peak - 0.05), 4)
    return None


def evaluate_dollar_profit_trail(
    *,
    direction: str,
    entry_price: float,
    current_price: float,
    highest_price: float,
    lowest_price: float,
    quantity: float,
    instrument: Any = None,
    entry_fees_usd: float | None = None,
    funding_paid_usd: float = 0.0,
    peak_r: float = 0.0,
    runner_mode: bool = False,
) -> tuple[float | None, str | None, float, float, float | None]:
    """Solve exact stop trigger price locking net dollar profit behind peak realizable USD P&L."""
    qty = abs(float(quantity))
    if qty <= 0.0 or entry_price <= 0.0 or current_price <= 0.0:
        return None, None, 0.0, 0.0, None

    is_long = str(direction).upper() in ("LONG", "BUY")
    peak_price = max(entry_price, highest_price) if is_long else min(entry_price, lowest_price)
    if peak_price <= 0.0:
        peak_price = current_price

    peak_net_usd = realizable_net_pnl_usd(
        direction=direction,
        entry_price=entry_price,
        trigger_price=peak_price,
        quantity=qty,
        instrument=instrument,
        entry_fees_usd=entry_fees_usd,
        funding_paid_usd=funding_paid_usd,
        include_exit_slippage=True,
    )
    cur_net_usd = realizable_net_pnl_usd(
        direction=direction,
        entry_price=entry_price,
        trigger_price=current_price,
        quantity=qty,
        instrument=instrument,
        entry_fees_usd=entry_fees_usd,
        funding_paid_usd=funding_paid_usd,
        include_exit_slippage=True,
    )
    target_lock_usd = compute_target_locked_profit_usd(peak_net_usd, peak_r=peak_r, runner_mode=runner_mode)
    if target_lock_usd is None:
        return None, None, peak_net_usd, cur_net_usd, None

    prec = price_decimals(entry_price)
    cand_stop = stop_price_for_target_net_pnl_usd(
        direction=direction,
        entry_price=entry_price,
        quantity=qty,
        target_net_pnl_usd=target_lock_usd,
        instrument=instrument,
        entry_fees_usd=entry_fees_usd,
        funding_paid_usd=funding_paid_usd,
        round_decimals=prec,
    )
    return cand_stop, f"USD_PROFIT_LOCK_+${target_lock_usd:.2f}", peak_net_usd, cur_net_usd, target_lock_usd


def price_decimals(price: float) -> int:
    """Price-aware display & order precision (handles sub-dollar coins like DOGE alongside Gold/BTC)."""
    if price <= 0.0:
        return 4
    if price >= 100.0:
        return 2
    if price >= 1.0:
        return 4
    if price >= 0.01:
        return 5
    return 6


@dataclass
class TrailingStopEvaluation:
    current_stop_loss: float
    is_stop_triggered: bool
    is_take_profit_triggered: bool
    is_time_decay_triggered: bool
    new_trailing_stop: float
    trigger_reason: str | None
    trailing_type: str  # "CHANDELIER_ATR", "PROFIT_TRAIL_PCT", "PROFIT_LOCK_R", "BREAKEVEN_COST_LOCK", "INITIAL"


def _compute_pct_profit_trail(
    *,
    is_long: bool,
    entry_price: float,
    current_price: float,
    extreme_price: float,
    activation_pct: float,
    base_gap_pct: float,
    min_lock_pct: float,
) -> float | None:
    """Return a fee-safe profit-locking stop once favorable excursion reaches ``activation_pct``."""
    if entry_price <= 0.0 or current_price <= 0.0 or activation_pct <= 0.0:
        return None
    peak_pct = (
        (extreme_price - entry_price) / entry_price
        if is_long
        else (entry_price - extreme_price) / entry_price
    )
    if peak_pct < activation_pct:
        return None
    # Keep ~0.06% tight trail through early scalp moves (e.g. +0.28%..+0.45%), scaling gently up to 0.40% on big runs
    gap_pct = max(base_gap_pct, min(0.0040, base_gap_pct + max(0.0, peak_pct - 0.0045) * 0.20))
    clearance = min(gap_pct, 0.0006)
    if is_long:
        floor_lock = entry_price * (1.0 + min_lock_pct)
        raw_lock = max(floor_lock, extreme_price - entry_price * gap_pct)
        safe_cap = current_price - entry_price * clearance
        candidate = min(raw_lock, max(floor_lock, safe_cap))
        return candidate if candidate < current_price else None
    floor_lock = entry_price * (1.0 - min_lock_pct)
    raw_lock = min(floor_lock, extreme_price + entry_price * gap_pct)
    safe_cap = current_price + entry_price * clearance
    candidate = max(raw_lock, min(floor_lock, safe_cap))
    return candidate if candidate > current_price else None


def resolve_initial_risk(
    direction: str, entry_price: float, current_stop: float, initial_risk: float | None
) -> float:
    """R in price units: explicit initial_risk, else distance to a stop on the loss side, else 1% of entry."""
    if initial_risk is not None and initial_risk > 0:
        return float(initial_risk)
    if current_stop > 0:
        dist = entry_price - current_stop if direction == "LONG" else current_stop - entry_price
        if dist > 0:
            return dist
    return entry_price * 0.01


def evaluate_chandelier_trailing_stop(
    direction: str,
    entry_price: float,
    current_price: float,
    highest_price: float,
    lowest_price: float,
    current_stop: float,
    take_profit: float,
    atr_14: float,
    ticks_held: int,
    multiplier: float = 2.5,
    initial_risk: float | None = None,
    round_trip_cost_pct: float = DEFAULT_ROUND_TRIP_COST_PCT,
    harvest_after_ticks: int = 1500,
    stagnant_after_ticks: int = 3600,
    lock_at_r: float = LOCK_AT_R,
    profit_lock_at_r: float | None = None,
    early_lock_at_r: float = EARLY_LOCK_AT_R,
    pct_trail_activation: float | None = None,
    pct_trail_gap: float = 0.0006,
    pct_trail_min_lock: float = 0.0022,
    giveback_activation_pct: float | None = None,
    giveback_keep_ratio: float = 0.80,
    quantity: float = 0.0,
    instrument: Any = None,
    entry_fees_usd: float | None = None,
    funding_paid_usd: float = 0.0,
    runner_mode: bool = False,
) -> TrailingStopEvaluation:
    """Evaluate R-based Chandelier and exact USD net-profit trailing stop with zero-loss lock protection."""
    stop = current_stop
    new_stop = current_stop
    trailing_type = "INITIAL"
    triggered_reason: str | None = None
    stop_hit = False
    tp_hit = False
    time_hit = False

    risk = resolve_initial_risk(direction, entry_price, current_stop, initial_risk)
    atr = atr_14 if atr_14 and atr_14 > 0 else risk / 1.5
    stop_precision = price_decimals(entry_price)
    step = 10.0 ** (-stop_precision)
    clearance = max(current_price * 0.0005, min(0.12 * atr, current_price * 0.0015))
    is_long = direction == "LONG"
    cost_amount = entry_price * round_trip_cost_pct
    cost_r = cost_amount / risk
    qty = abs(float(quantity))

    peak_r = ((highest_price - entry_price) if is_long else (entry_price - lowest_price)) / risk
    usd_stop: float | None = None
    usd_label: str | None = None
    peak_net_usd = 0.0
    cur_net_usd = 0.0
    target_lock_usd: float | None = None
    if qty > 0.0:
        usd_stop, usd_label, peak_net_usd, cur_net_usd, target_lock_usd = evaluate_dollar_profit_trail(
            direction=direction,
            entry_price=entry_price,
            current_price=current_price,
            highest_price=highest_price,
            lowest_price=lowest_price,
            quantity=qty,
            instrument=instrument,
            entry_fees_usd=entry_fees_usd,
            funding_paid_usd=funding_paid_usd,
            peak_r=peak_r,
            runner_mode=runner_mode,
        )

    if is_long:
        min_net_stop = entry_price + cost_amount + 0.05 * risk
        min_net_rounded = round(math.ceil(min_net_stop / step) * step, stop_precision)
        if take_profit > 0 and current_price >= take_profit:
            tp_hit = True
            triggered_reason = f"TAKE_PROFIT_HIT (${current_price:.{stop_precision}f} >= TP ${take_profit:.{stop_precision}f})"
        elif stop > 0 and current_price <= stop:
            stop_hit = True
            triggered_reason = f"STOP_LOSS_HIT (${current_price:.{stop_precision}f} <= SL ${stop:.{stop_precision}f})"
        else:
            candidate: float | None = None
            kind = "INITIAL"
            effective_early_r = max(early_lock_at_r, 1.70 * cost_r)
            effective_lock_at_r = max(lock_at_r, 2.30 * cost_r)
            if peak_r >= effective_early_r:
                # Stage 1: Early Profit Shield (guarantees net gain once excursion clears cost hurdle)
                candidate = min_net_stop
                kind = "EARLY_PROFIT_SHIELD"
                if peak_r >= effective_lock_at_r:
                    # Stage 2: Solid winner profit shield (+0.25R net above costs)
                    candidate = entry_price + cost_amount + 0.25 * risk
                    kind = "BREAKEVEN_COST_LOCK"
                effective_profit_lock_r = max(profit_lock_at_r, cost_r + 0.50) if profit_lock_at_r is not None else None
                if effective_profit_lock_r is not None and peak_r >= effective_profit_lock_r:
                    # Stage 3: Smooth continuous profit-retention curve (42% -> 75% of net excursion)
                    keep_ratio = min(0.75, max(0.42, 0.42 + 0.16 * max(0.0, peak_r - 1.15)))
                    locked_r = cost_r + keep_ratio * max(0.0, peak_r - cost_r)
                    p_lock = entry_price + locked_r * risk
                    if p_lock > candidate and p_lock < highest_price:
                        candidate, kind = p_lock, "PROFIT_LOCK_R"
                if peak_r >= TRAIL_AT_R:
                    # Stage 4: Adaptive Chandelier ATR trail tightening progressively on extended runners
                    eff_mult = max(1.5, multiplier - 0.25 * max(0.0, peak_r - 1.5))
                    chand = highest_price - atr * eff_mult
                    if chand > candidate:
                        candidate, kind = chand, "CHANDELIER_ATR"
            if pct_trail_activation is not None:
                pct_lock = _compute_pct_profit_trail(
                    is_long=True,
                    entry_price=entry_price,
                    current_price=current_price,
                    extreme_price=highest_price,
                    activation_pct=pct_trail_activation,
                    base_gap_pct=pct_trail_gap,
                    min_lock_pct=pct_trail_min_lock,
                )
                if pct_lock is not None and (candidate is None or pct_lock > candidate):
                    candidate, kind = pct_lock, "PROFIT_TRAIL_PCT"
            if giveback_activation_pct is not None and entry_price > 0:
                peak_move = highest_price - entry_price
                if peak_move / entry_price >= giveback_activation_pct:
                    gb_lock = entry_price + giveback_keep_ratio * peak_move
                    if candidate is None or gb_lock > candidate:
                        candidate, kind = gb_lock, "PROFIT_GIVEBACK_LOCK"
            if candidate is not None:
                if candidate >= min_net_stop:
                    if current_price >= min_net_stop + clearance:
                        safe_cand = max(min_net_stop, min(candidate, current_price - clearance))
                        rounded = max(min_net_rounded, round(safe_cand, stop_precision))
                        if rounded > new_stop:
                            new_stop = rounded
                            trailing_type = kind
                    elif (
                        (usd_stop is None or current_price <= usd_stop)
                        and peak_r >= max(0.60, 2.0 * cost_r)
                        and current_price > entry_price + cost_amount
                        and new_stop < min_net_stop
                    ):
                        stop_hit = True
                        triggered_reason = f"PROFIT_SHIELD_BREACH_EXIT (${current_price:.{stop_precision}f} reversed from +{peak_r:.2f}R)"
                else:
                    safe_cand = min(candidate, current_price - clearance)
                    if safe_cand > 0 and safe_cand > new_stop:
                        rounded = round(safe_cand, stop_precision)
                        if rounded > new_stop:
                            new_stop = rounded
                            trailing_type = kind

            if usd_stop is not None and usd_label is not None and not stop_hit:
                if current_price > usd_stop:
                    if usd_stop > new_stop:
                        new_stop = usd_stop
                        trailing_type = usd_label
                elif cur_net_usd > 0.0 and new_stop < usd_stop:
                    stop_hit = True
                    triggered_reason = (
                        f"USD_PROFIT_SHIELD_EXIT (+${cur_net_usd:.2f} net preserved, "
                        f"peak +${peak_net_usd:.2f} <= lock +${float(target_lock_usd or 0.0):.2f})"
                    )

            if qty > 0.0 and trailing_type != "INITIAL" and not stop_hit and new_stop > stop:
                net_at_sl = realizable_net_pnl_usd(
                    direction=direction,
                    entry_price=entry_price,
                    trigger_price=new_stop,
                    quantity=qty,
                    instrument=instrument,
                    entry_fees_usd=entry_fees_usd,
                    funding_paid_usd=funding_paid_usd,
                    include_exit_slippage=True,
                )
                if net_at_sl <= 0.0:
                    floor_usd = max(float(target_lock_usd or 0.0), 0.01)
                    safe_usd = stop_price_for_target_net_pnl_usd(
                        direction=direction,
                        entry_price=entry_price,
                        quantity=qty,
                        target_net_pnl_usd=floor_usd,
                        instrument=instrument,
                        entry_fees_usd=entry_fees_usd,
                        funding_paid_usd=funding_paid_usd,
                        round_decimals=stop_precision,
                    )
                    if safe_usd < current_price and safe_usd > stop:
                        new_stop = safe_usd
                        trailing_type = f"USD_PROFIT_LOCK_+${floor_usd:.2f}"
                    else:
                        new_stop = stop
                        trailing_type = "INITIAL"
        current_r = (current_price - entry_price) / risk
    else:
        min_net_stop = entry_price - cost_amount - 0.05 * risk
        min_net_rounded = round(math.floor(min_net_stop / step) * step, stop_precision)
        if take_profit > 0 and current_price <= take_profit:
            tp_hit = True
            triggered_reason = f"SHORT_TAKE_PROFIT_HIT (${current_price:.{stop_precision}f} <= TP ${take_profit:.{stop_precision}f})"
        elif stop > 0 and current_price >= stop:
            stop_hit = True
            triggered_reason = f"SHORT_STOP_LOSS_HIT (${current_price:.{stop_precision}f} >= SL ${stop:.{stop_precision}f})"
        else:
            candidate = None
            kind = "INITIAL"
            effective_early_r = max(early_lock_at_r, 1.70 * cost_r)
            effective_lock_at_r = max(lock_at_r, 2.30 * cost_r)
            if peak_r >= effective_early_r:
                # Stage 1: Early Profit Shield (guarantees net gain below entry minus costs)
                candidate = min_net_stop
                kind = "EARLY_PROFIT_SHIELD"
                if peak_r >= effective_lock_at_r:
                    # Stage 2: Solid winner profit shield (+0.25R net below entry minus costs)
                    candidate = entry_price - cost_amount - 0.25 * risk
                    kind = "BREAKEVEN_COST_LOCK"
                effective_profit_lock_r = max(profit_lock_at_r, cost_r + 0.50) if profit_lock_at_r is not None else None
                if effective_profit_lock_r is not None and peak_r >= effective_profit_lock_r:
                    # Stage 3: Smooth continuous profit-retention curve (42% -> 75% of net excursion)
                    keep_ratio = min(0.75, max(0.42, 0.42 + 0.16 * max(0.0, peak_r - 1.15)))
                    locked_r = cost_r + keep_ratio * max(0.0, peak_r - cost_r)
                    p_lock = entry_price - locked_r * risk
                    if p_lock < candidate and p_lock > lowest_price:
                        candidate, kind = p_lock, "PROFIT_LOCK_R"
                if peak_r >= TRAIL_AT_R:
                    # Stage 4: Adaptive Chandelier ATR trail tightening progressively on extended runners
                    eff_mult = max(1.5, multiplier - 0.25 * max(0.0, peak_r - 1.5))
                    chand = lowest_price + atr * eff_mult
                    if chand < candidate:
                        candidate, kind = chand, "CHANDELIER_ATR"
            if pct_trail_activation is not None:
                pct_lock = _compute_pct_profit_trail(
                    is_long=False,
                    entry_price=entry_price,
                    current_price=current_price,
                    extreme_price=lowest_price,
                    activation_pct=pct_trail_activation,
                    base_gap_pct=pct_trail_gap,
                    min_lock_pct=pct_trail_min_lock,
                )
                if pct_lock is not None and (candidate is None or pct_lock < candidate):
                    candidate, kind = pct_lock, "PROFIT_TRAIL_PCT"
            if giveback_activation_pct is not None and entry_price > 0:
                peak_move = entry_price - lowest_price
                if peak_move / entry_price >= giveback_activation_pct:
                    gb_lock = entry_price - giveback_keep_ratio * peak_move
                    if candidate is None or gb_lock < candidate:
                        candidate, kind = gb_lock, "PROFIT_GIVEBACK_LOCK"
            if candidate is not None:
                if candidate <= min_net_stop:
                    if current_price <= min_net_stop - clearance:
                        safe_cand = min(min_net_stop, max(candidate, current_price + clearance))
                        rounded = min(min_net_rounded, round(safe_cand, stop_precision))
                        if new_stop == 0.0 or rounded < new_stop:
                            new_stop = rounded
                            trailing_type = kind
                    elif (
                        (usd_stop is None or current_price >= usd_stop)
                        and peak_r >= max(0.60, 2.0 * cost_r)
                        and current_price < entry_price - cost_amount
                        and (new_stop == 0.0 or new_stop > min_net_stop)
                    ):
                        stop_hit = True
                        triggered_reason = f"PROFIT_SHIELD_BREACH_EXIT (${current_price:.{stop_precision}f} reversed from +{peak_r:.2f}R)"
                else:
                    safe_cand = max(candidate, current_price + clearance)
                    if new_stop == 0.0 or safe_cand < new_stop:
                        rounded = round(safe_cand, stop_precision)
                        if new_stop == 0.0 or rounded < new_stop:
                            new_stop = rounded
                            trailing_type = kind

            if usd_stop is not None and usd_label is not None and not stop_hit:
                if current_price < usd_stop:
                    if new_stop == 0.0 or usd_stop < new_stop:
                        new_stop = usd_stop
                        trailing_type = usd_label
                elif cur_net_usd > 0.0 and (new_stop == 0.0 or new_stop > usd_stop):
                    stop_hit = True
                    triggered_reason = (
                        f"USD_PROFIT_SHIELD_EXIT (+${cur_net_usd:.2f} net preserved, "
                        f"peak +${peak_net_usd:.2f} >= lock +${float(target_lock_usd or 0.0):.2f})"
                    )

            if qty > 0.0 and trailing_type != "INITIAL" and not stop_hit and (stop == 0.0 or new_stop < stop):
                net_at_sl = realizable_net_pnl_usd(
                    direction=direction,
                    entry_price=entry_price,
                    trigger_price=new_stop,
                    quantity=qty,
                    instrument=instrument,
                    entry_fees_usd=entry_fees_usd,
                    funding_paid_usd=funding_paid_usd,
                    include_exit_slippage=True,
                )
                if net_at_sl <= 0.0:
                    floor_usd = max(float(target_lock_usd or 0.0), 0.01)
                    safe_usd = stop_price_for_target_net_pnl_usd(
                        direction=direction,
                        entry_price=entry_price,
                        quantity=qty,
                        target_net_pnl_usd=floor_usd,
                        instrument=instrument,
                        entry_fees_usd=entry_fees_usd,
                        funding_paid_usd=funding_paid_usd,
                        round_decimals=stop_precision,
                    )
                    if safe_usd > current_price and (stop == 0.0 or safe_usd < stop):
                        new_stop = safe_usd
                        trailing_type = f"USD_PROFIT_LOCK_+${floor_usd:.2f}"
                    else:
                        new_stop = stop
                        trailing_type = "INITIAL"
        current_r = (entry_price - current_price) / risk

    # Time-based harvests only for trades already >= +1R (net of costs by construction).
    if not stop_hit and not tp_hit and current_r >= HARVEST_MIN_R:
        if ticks_held >= harvest_after_ticks and current_r >= TRAIL_AT_R:
            time_hit = True
            triggered_reason = f"SOLID_PROFIT_HARVEST_EXIT (+{current_r:.2f}R after {ticks_held} ticks)"
        elif ticks_held >= stagnant_after_ticks:
            time_hit = True
            triggered_reason = f"STAGNANT_PROFIT_RECYCLE (+{current_r:.2f}R after {ticks_held} ticks)"

    return TrailingStopEvaluation(
        current_stop_loss=stop,
        is_stop_triggered=stop_hit,
        is_take_profit_triggered=tp_hit,
        is_time_decay_triggered=time_hit,
        new_trailing_stop=new_stop,
        trigger_reason=triggered_reason,
        trailing_type=trailing_type,
    )


@dataclass
class DynamicTakeProfitEvaluation:
    new_take_profit: float
    should_harvest_now: bool
    adjustment_type: str  # "UNCHANGED", "EXTENDED_MOMENTUM", "TIGHTENED_EXHAUSTION", "HARVEST_NOW"
    reason: str | None


def evaluate_dynamic_take_profit(
    direction: str,
    entry_price: float,
    current_price: float,
    highest_price: float,
    lowest_price: float,
    current_tp: float,
    atr_14: float,
    ticks_held: int,
    rsi_14: float = 50.0,
    macd_hist: float = 0.0,
    bb_percent_b: float = 0.5,
    obi_ratio: float = 1.0,
    initial_risk: float | None = None,
    round_trip_cost_pct: float = DEFAULT_ROUND_TRIP_COST_PCT,
    current_stop: float = 0.0,
) -> DynamicTakeProfitEvaluation:
    """Extend TP on momentum, harvest only at >= +1.2R on exhaustion, never shrink TP below 1.5R."""
    del ticks_held, round_trip_cost_pct  # kept for backward-compatible signature
    if entry_price <= 0.0 or current_price <= 0.0 or current_tp <= 0.0:
        return DynamicTakeProfitEvaluation(current_tp, False, "UNCHANGED", None)

    precision = price_decimals(entry_price)
    risk = resolve_initial_risk(direction, entry_price, current_stop, initial_risk)
    atr = atr_14 if atr_14 and atr_14 > 0 else risk / 1.5
    tp_dist = abs(current_tp - entry_price)

    if direction == "LONG":
        current_r = (current_price - entry_price) / risk
        peak_r = (highest_price - entry_price) / risk
        peak_dist = highest_price - entry_price
        tp_progress = peak_dist / max(1e-12, tp_dist)
        floor_tp = entry_price + MIN_TP_R * risk
        giveback = (highest_price - current_price) / max(1e-12, peak_dist) if peak_dist > 0 else 0.0
        mom_turning = macd_hist <= 0.0 or rsi_14 >= 68.0
        if (peak_r >= 1.45 or tp_progress >= 0.82) and current_r >= max(0.95, 0.55 * peak_r) and giveback >= 0.28 and mom_turning:
            return DynamicTakeProfitEvaluation(
                round(current_price, precision), True, "HARVEST_NOW",
                f"NEAR_TARGET_REJECTION_HARVEST (LONG +{current_r:.2f}R from peak +{peak_r:.2f}R, {tp_progress*100:.0f}% of TP)",
            )
        exhausted = rsi_14 >= 74.0 or bb_percent_b >= 0.98 or obi_ratio < 0.45 or (giveback >= 0.42 and macd_hist <= 0.0)
        if current_r >= DYNAMIC_HARVEST_MIN_R and exhausted:
            return DynamicTakeProfitEvaluation(
                round(current_price, precision), True, "HARVEST_NOW",
                f"DYNAMIC_TP_EXHAUSTION_HARVEST (LONG +{current_r:.2f}R, peak +{peak_r:.2f}R, RSI={rsi_14:.1f}, "
                f"BB%B={bb_percent_b:.2f}, OBI={obi_ratio:.2f})",
            )
        if peak_r >= 2.0 and giveback >= 0.30:
            tightened = round(max(floor_tp, current_price * 1.0015, (current_price + current_tp) / 2.0), precision)
            if tightened < current_tp:
                return DynamicTakeProfitEvaluation(
                    tightened, False, "TIGHTENED_EXHAUSTION",
                    f"Tightened LONG TP to ${tightened} on {giveback*100:.0f}% pullback (floor 1.5R)",
                )
        dist_to_tp = (current_tp - current_price) / current_price
        if current_r >= 1.0 and 0.0 < dist_to_tp <= 0.0035:
            if macd_hist > 0.0 and 50.0 <= rsi_14 <= 71.0 and obi_ratio >= 1.10:
                cap = entry_price + 4.0 * risk
                extended = round(min(cap, current_tp + max(atr * 0.5, current_price * 0.0040)), precision)
                if extended > current_tp:
                    return DynamicTakeProfitEvaluation(
                        extended, False, "EXTENDED_MOMENTUM",
                        f"Extended LONG TP to ${extended} on surging momentum (RSI={rsi_14:.1f}, OBI={obi_ratio:.2f})",
                    )
    else:
        current_r = (entry_price - current_price) / risk
        peak_r = (entry_price - lowest_price) / risk
        peak_dist = entry_price - lowest_price
        tp_progress = peak_dist / max(1e-12, tp_dist)
        floor_tp = entry_price - MIN_TP_R * risk
        giveback = (current_price - lowest_price) / max(1e-12, peak_dist) if peak_dist > 0 else 0.0
        mom_turning = macd_hist >= 0.0 or rsi_14 <= 32.0
        if (peak_r >= 1.45 or tp_progress >= 0.82) and current_r >= max(0.95, 0.55 * peak_r) and giveback >= 0.28 and mom_turning:
            return DynamicTakeProfitEvaluation(
                round(current_price, precision), True, "HARVEST_NOW",
                f"NEAR_TARGET_REJECTION_HARVEST (SHORT +{current_r:.2f}R from peak +{peak_r:.2f}R, {tp_progress*100:.0f}% of TP)",
            )
        exhausted = rsi_14 <= 26.0 or bb_percent_b <= 0.02 or obi_ratio > 2.20 or (giveback >= 0.42 and macd_hist >= 0.0)
        if current_r >= DYNAMIC_HARVEST_MIN_R and exhausted:
            return DynamicTakeProfitEvaluation(
                round(current_price, precision), True, "HARVEST_NOW",
                f"DYNAMIC_TP_EXHAUSTION_HARVEST (SHORT +{current_r:.2f}R, peak +{peak_r:.2f}R, RSI={rsi_14:.1f}, "
                f"BB%B={bb_percent_b:.2f}, OBI={obi_ratio:.2f})",
            )
        if peak_r >= 2.0 and giveback >= 0.30:
            tightened = round(min(floor_tp, current_price * 0.9985, (current_price + current_tp) / 2.0), precision)
            if tightened > current_tp:
                return DynamicTakeProfitEvaluation(
                    tightened, False, "TIGHTENED_EXHAUSTION",
                    f"Tightened SHORT TP to ${tightened} on {giveback*100:.0f}% bounce (floor 1.5R)",
                )
        dist_to_tp = (current_price - current_tp) / current_price
        if current_r >= 1.0 and 0.0 < dist_to_tp <= 0.0035:
            if macd_hist < 0.0 and 29.0 <= rsi_14 <= 50.0 and obi_ratio <= 0.90:
                cap = entry_price - 4.0 * risk
                extended = round(max(cap, current_tp - max(atr * 0.5, current_price * 0.0040)), precision)
                if extended < current_tp:
                    return DynamicTakeProfitEvaluation(
                        extended, False, "EXTENDED_MOMENTUM",
                        f"Extended SHORT TP to ${extended} on surging sell momentum (RSI={rsi_14:.1f}, OBI={obi_ratio:.2f})",
                    )

    return DynamicTakeProfitEvaluation(current_tp, False, "UNCHANGED", None)


@dataclass
class SwingExitEvaluation:
    new_stop_loss: float
    new_take_profit: float
    new_initial_risk: float
    stop_updated: bool
    tp_updated: bool
    trailing_type: str
    trigger_reason: str | None
    summary: str


def _candle_stats(candles: list[Any] | None) -> tuple[float, float, float, float]:
    """Return (atr14, lo20, hi20, ema9) from closed OHLC bars (or 0s if insufficient)."""
    if not candles or len(candles) < 16:
        return 0.0, 0.0, 0.0, 0.0
    highs: list[float] = []
    lows: list[float] = []
    closes: list[float] = []
    bars = candles[:-1] if len(candles) > 20 else candles
    for item in bars:
        p = item if isinstance(item, dict) else getattr(item, "payload", None)
        if not isinstance(p, dict):
            continue
        try:
            h_v, l_v, c_v = float(p["high"]), float(p["low"]), float(p["close"])
        except (KeyError, TypeError, ValueError):
            continue
        if h_v > 0 and l_v > 0 and c_v > 0:
            highs.append(h_v)
            lows.append(l_v)
            closes.append(c_v)
    if len(closes) < 15:
        return 0.0, 0.0, 0.0, 0.0

    trs = [highs[0] - lows[0]]
    for i in range(1, len(closes)):
        pc = closes[i - 1]
        trs.append(max(highs[i] - lows[i], abs(highs[i] - pc), abs(lows[i] - pc)))
    atr14 = sum(trs[:14]) / 14.0
    for tr in trs[14:]:
        atr14 = (atr14 * 13.0 + tr) / 14.0

    win = min(20, len(closes))
    lo20 = min(lows[-win:])
    hi20 = max(highs[-win:])

    alpha = 2.0 / 10.0
    ema9 = closes[0]
    for cv in closes[1:]:
        ema9 = alpha * cv + (1.0 - alpha) * ema9
    return float(atr14), float(lo20), float(hi20), float(ema9)


def evaluate_swing_profit_math(
    *,
    direction: str,
    entry_price: float,
    current_price: float,
    highest_price: float,
    lowest_price: float,
    current_stop: float,
    current_tp: float,
    initial_risk: float,
    held_seconds: float,
    funding_paid_usd: float = 0.0,
    allocated_usd: float = 100.0,
    candles_1h: list[Any] | None = None,
    candles_4h: list[Any] | None = None,
    candles_1d: list[Any] | None = None,
    quantity: float = 0.0,
    instrument: Any = None,
    entry_fees_usd: float | None = None,
    runner_mode: bool = False,
) -> SwingExitEvaluation:
    """Mathematical ATR/structure TP calibration, direct-USD & continuous profit ratchet for swing trades."""
    is_long = direction == "LONG"
    prec = price_decimals(entry_price)
    atr_1d, _, _, _ = _candle_stats(candles_1d)
    atr_4h, lo20_4h, hi20_4h, _ = _candle_stats(candles_4h)
    _atr_1h, lo20_1h, hi20_1h, ema9_1h = _candle_stats(candles_1h)

    sl = float(current_stop)
    tp = float(current_tp)
    risk = float(initial_risk) if initial_risk > 0 else entry_price * 0.08
    stop_updated = False
    tp_updated = False
    trailing_type = "INITIAL"
    qty = abs(float(quantity))

    # 1. Recalibrate placeholder +/-50% swing brackets or oversized 20% risk to ATR + 4h structural levels
    needs_recal = tp <= 0.0 or abs(tp - entry_price) / entry_price >= 0.25 or risk / entry_price >= 0.16
    if needs_recal:
        calc_risk = min(max(2.0 * atr_1d if atr_1d > 0 else 3.2 * atr_4h, entry_price * 0.035), entry_price * 0.10)
        risk = round(calc_risk, prec)
        raw_sl = entry_price - calc_risk if is_long else entry_price + calc_risk
        cand_sl = round(raw_sl, prec)
        if sl <= 0.0 or (is_long and cand_sl > sl and cand_sl < current_price) or (not is_long and cand_sl < sl and cand_sl > current_price):
            sl = cand_sl
            stop_updated = True
            trailing_type = "SWING_ATR_SL_CALIBRATED"

        if is_long:
            if hi20_4h > entry_price and (hi20_4h * 0.997 - entry_price) >= entry_price * 0.022:
                struct_tp = hi20_4h * 0.997
            else:
                struct_tp = entry_price + min(max(2.6 * atr_4h if atr_4h > 0 else 1.2 * calc_risk, entry_price * 0.028), entry_price * 0.095)
        else:
            if 0.0 < lo20_4h < entry_price and (entry_price - lo20_4h * 1.003) >= entry_price * 0.022:
                struct_tp = lo20_4h * 1.003
            else:
                struct_tp = entry_price - min(max(2.6 * atr_4h if atr_4h > 0 else 1.2 * calc_risk, entry_price * 0.028), entry_price * 0.095)
        tp = round(struct_tp, prec)
        tp_updated = True

    peak_r = max(0.0, ((highest_price - entry_price) if is_long else (entry_price - lowest_price)) / max(1e-9, risk))
    usd_stop: float | None = None
    usd_label: str | None = None
    peak_net_usd = 0.0
    cur_net_usd = 0.0
    target_lock_usd: float | None = None
    if qty > 0.0:
        usd_stop, usd_label, peak_net_usd, cur_net_usd, target_lock_usd = evaluate_dollar_profit_trail(
            direction=direction,
            entry_price=entry_price,
            current_price=current_price,
            highest_price=highest_price,
            lowest_price=lowest_price,
            quantity=qty,
            instrument=instrument,
            entry_fees_usd=entry_fees_usd,
            funding_paid_usd=funding_paid_usd,
            peak_r=peak_r,
            runner_mode=runner_mode,
        )

    # 2. Check active TP and SL first before computing new ratchet
    tp_hit = (tp > 0.0 and ((is_long and current_price >= tp) or (not is_long and current_price <= tp)))
    stop_hit = (sl > 0.0 and ((is_long and current_price <= sl) or (not is_long and current_price >= sl)))

    total_cost_pct = 0.0022 + (max(0.0, funding_paid_usd) / max(1.0, allocated_usd))
    peak_pct = max(0.0, (highest_price - entry_price) / entry_price if is_long else (entry_price - lowest_price) / entry_price)
    cur_pct = (current_price - entry_price) / entry_price if is_long else (entry_price - current_price) / entry_price

    if tp_hit:
        reason = f"SWING_MATHEMATICAL_TP_HIT ({current_price:.{prec}f} {'≥' if is_long else '≤'} TP {tp:.{prec}f}, +{cur_pct*100:.2f}%)"
        return SwingExitEvaluation(sl, tp, risk, stop_updated, tp_updated, trailing_type, reason, reason)

    if stop_hit:
        is_profit_exit = (cur_net_usd > 0.0) if qty > 0.0 else ((current_price > entry_price) if is_long else (current_price < entry_price))
        reason = (
            f"SWING_PROFIT_DEFENSE ({current_price:.{prec}f} {'<=' if is_long else '>='} SL {sl:.{prec}f}, {cur_pct*100:+.2f}%)"
            if is_profit_exit
            else f"SWING_DISASTER_STOP ({current_price:.{prec}f} {'<=' if is_long else '>='} SL {sl:.{prec}f})"
        )
        return SwingExitEvaluation(sl, tp, risk, stop_updated, tp_updated, trailing_type, reason, reason)

    # 3. Direct dollar net profit lock + continuous mathematical profit-retention stop + 4h Chandelier trail
    cand_r: float | None = None
    cand_label = trailing_type
    # Daily-trend trades are held for days: no lock until +4% (a +0.88% lock after 10 min killed the edge).
    act_pct = max(SWING_LOCK_ACTIVATION_PCT, total_cost_pct + 0.006)
    if peak_pct < act_pct:
        usd_stop = usd_label = None
    if peak_pct >= act_pct:
        keep = min(0.72, max(0.46, 0.46 + max(0.0, peak_pct - 0.012) * 3.5))
        lock_pct = max(total_cost_pct + 0.0045, peak_pct * keep)
        clearance = current_price * 0.0008
        if is_long:
            cand = entry_price * (1.0 + lock_pct)
            cand_label = f"SWING_MATH_LOCK_+{lock_pct*100:.2f}%"
            if peak_pct >= 0.035 and atr_4h > 0:
                chand = highest_price - 2.2 * atr_4h
                if chand > cand:
                    cand, cand_label = chand, "SWING_CHANDELIER_4H"
            cand = min(cand, current_price - clearance)
            cand_r = round(cand, prec)
        else:
            cand = entry_price * (1.0 - lock_pct)
            cand_label = f"SWING_MATH_LOCK_+{lock_pct*100:.2f}%"
            if peak_pct >= 0.035 and atr_4h > 0:
                chand = lowest_price + 2.2 * atr_4h
                if chand < cand:
                    cand, cand_label = chand, "SWING_CHANDELIER_4H"
            cand = max(cand, current_price + clearance)
            cand_r = round(cand, prec)

    if usd_stop is not None and usd_label is not None:
        if is_long:
            if current_price > usd_stop:
                if cand_r is None or usd_stop > cand_r:
                    cand_r, cand_label = usd_stop, usd_label
            elif cur_net_usd > 0.0 and (sl <= 0.0 or sl < usd_stop):
                reason = (
                    f"SWING_PROFIT_DEFENSE (+${cur_net_usd:.2f} net preserved, "
                    f"peak +${peak_net_usd:.2f} <= lock +${float(target_lock_usd or 0.0):.2f})"
                )
                return SwingExitEvaluation(sl, tp, risk, stop_updated, tp_updated, trailing_type, reason, reason)
        else:
            if current_price < usd_stop:
                if cand_r is None or usd_stop < cand_r:
                    cand_r, cand_label = usd_stop, usd_label
            elif cur_net_usd > 0.0 and (sl <= 0.0 or sl > usd_stop):
                reason = (
                    f"SWING_PROFIT_DEFENSE (+${cur_net_usd:.2f} net preserved, "
                    f"peak +${peak_net_usd:.2f} >= lock +${float(target_lock_usd or 0.0):.2f})"
                )
                return SwingExitEvaluation(sl, tp, risk, stop_updated, tp_updated, trailing_type, reason, reason)

    if cand_r is not None:
        is_better = (cand_r > sl) if is_long else (sl <= 0.0 or cand_r < sl)
        if is_better:
            if qty > 0.0:
                net_at_cand = realizable_net_pnl_usd(
                    direction=direction,
                    entry_price=entry_price,
                    trigger_price=cand_r,
                    quantity=qty,
                    instrument=instrument,
                    entry_fees_usd=entry_fees_usd,
                    funding_paid_usd=funding_paid_usd,
                    include_exit_slippage=True,
                )
                if net_at_cand <= 0.0:
                    floor_usd = max(float(target_lock_usd or 0.0), 0.01)
                    safe_usd = stop_price_for_target_net_pnl_usd(
                        direction=direction,
                        entry_price=entry_price,
                        quantity=qty,
                        target_net_pnl_usd=floor_usd,
                        instrument=instrument,
                        entry_fees_usd=entry_fees_usd,
                        funding_paid_usd=funding_paid_usd,
                        round_decimals=prec,
                    )
                    valid_side = (safe_usd < current_price) if is_long else (safe_usd > current_price)
                    valid_better = (safe_usd > sl) if is_long else (sl <= 0.0 or safe_usd < sl)
                    if valid_side and valid_better:
                        cand_r = safe_usd
                        cand_label = f"USD_PROFIT_LOCK_+${floor_usd:.2f}"
                    else:
                        cand_r = None
            if cand_r is not None:
                sl = cand_r
                stop_updated = True
                trailing_type = cand_label

    # 4. Time-decayed structural profit harvest for multi-day swings stalling near support/resistance
    net_cur_pct = cur_pct - total_cost_pct
    if held_seconds >= 36.0 * 3600.0 and net_cur_pct >= 0.0065 and peak_pct >= 0.016:
        giveback = (peak_pct - cur_pct) / max(1e-9, peak_pct)
        tested_1h = (
            (hi20_1h > 0 and highest_price >= hi20_1h * 0.998)
            if is_long
            else (lo20_1h > 0 and lowest_price <= lo20_1h * 1.002)
        )
        momentum_faded = (
            (ema9_1h > 0 and current_price < ema9_1h)
            if is_long
            else (ema9_1h > 0 and current_price > ema9_1h)
        )
        if giveback >= 0.30 and (tested_1h or (held_seconds >= 72.0 * 3600.0 and momentum_faded)):
            reason = (
                f"SWING_TIME_DECAY_STRUCTURAL_HARVEST ({direction} +{cur_pct*100:.2f}% gross / "
                f"+{net_cur_pct*100:.2f}% net after {held_seconds/3600:.1f}h, "
                f"giveback={giveback*100:.0f}% from +{peak_pct*100:.2f}% peak)"
            )
            return SwingExitEvaluation(sl, tp, risk, stop_updated, tp_updated, trailing_type, reason, reason)

    usd_note = f" net=${cur_net_usd:+.2f} peak_net=${peak_net_usd:+.2f}" if qty > 0.0 else ""
    summary = f"SL={sl:.{prec}f} TP={tp:.{prec}f} cur={cur_pct*100:+.2f}% peak={peak_pct*100:+.2f}% cost={total_cost_pct*100:.2f}%{usd_note}"
    return SwingExitEvaluation(sl, tp, risk, stop_updated, tp_updated, trailing_type, None, summary)
