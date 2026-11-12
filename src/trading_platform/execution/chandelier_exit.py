"""Dynamic Chandelier ATR Trailing Stop and Trend Runner Engine.

Enforces:
1. Chandelier Exit:
   - For LONG: Stop = Highest High reached since entry - (ATR_14 * multiplier)
   - For SHORT: Stop = Lowest Low reached since entry + (ATR_14 * multiplier)
   - Allows high-momentum trades to ride massive 5%-15% trends without being cut short.
2. Time-Decay Acceleration:
   - As trade duration passes 45 mins, 90 mins, and 120 mins without hitting full profit,
     tightens stop-loss systematically to protect accumulated profits and free up capital.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class TrailingStopEvaluation:
    current_stop_loss: float
    is_stop_triggered: bool
    is_take_profit_triggered: bool
    is_time_decay_triggered: bool
    new_trailing_stop: float
    trigger_reason: str | None
    trailing_type: str  # "CHANDELIER_ATR", "BREAKEVEN_LOCK", "TIME_DECAY", "INITIAL"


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
    multiplier: float = 2.2,
) -> TrailingStopEvaluation:
    """Evaluate dynamic Chandelier ATR trailing stop and time-decay progression."""
    stop = current_stop
    new_stop = current_stop
    trailing_type = "INITIAL"
    triggered_reason = None
    stop_hit = False
    tp_hit = False
    time_hit = False

    # 1. Chandelier ATR Trailing & Profitable Breakeven Lock Calculation
    if direction == "LONG":
        # Check take profit
        if current_price >= take_profit and take_profit > 0:
            tp_hit = True
            triggered_reason = f"TAKE_PROFIT_HIT (${current_price:.2f} >= TP ${take_profit:.2f})"
        # Check current stop
        elif current_price <= stop and stop > 0:
            stop_hit = True
            triggered_reason = f"STOP_LOSS_HIT (${current_price:.2f} <= SL ${stop:.2f})"
        else:
            # Update Chandelier Stop: trails behind the highest price reached
            # Institutional breathing room:
            # 1. Only activate trailing once the trade is solidly in profit (>= +0.80% gain)
            #    so normal 0.1%-0.6% bid-ask noise never causes premature stop-outs.
            # 2. Clamped so it NEVER trails into negative/slippage territory (floor >= entry_price + 0.25%).
            if highest_price >= entry_price * 1.0080:
                chandelier_floor = highest_price - (atr_14 * multiplier)
                min_safe_floor = entry_price * 1.0025
                effective_floor = max(min_safe_floor, chandelier_floor)
                if effective_floor > stop:
                    new_stop = round(effective_floor, 4)
                    trailing_type = "CHANDELIER_ATR"

            # Progressive Multi-Stage Breakeven & Runner Locks (Noise-Immune):
            # - Below +0.80% gain: Keep initial wide SL untouched so trade has room to work.
            # - At >= +0.80% gain: Lock SL at +0.25% (clears spread/slippage safely)
            # - At >= +1.25% gain: Lock SL at +0.60% profit
            # - At >= +2.00% gain: Lock SL at +1.10% profit
            # - At >= +4.00% gain: Lock SL at +2.20% profit
            # - At >= +10.0% gain: Breakeven/Profit lock (+0.25%+)
            # - At >= +15.0% gain: Lock SL at +5.0% profit
            # - At >= +20.0% gain: Lock SL at +10.0% profit
            # - At >= +120.0% gain: Lock SL at +60.0% profit
            if highest_price >= entry_price * 2.200:
                be_level = entry_price * 1.600
                if new_stop < be_level:
                    new_stop = round(be_level, 4)
                    trailing_type = "RUNNER_LOCK_120PCT"
            elif highest_price >= entry_price * 1.200:
                be_level = entry_price * 1.100
                if new_stop < be_level:
                    new_stop = round(be_level, 4)
                    trailing_type = "RUNNER_LOCK_20PCT_SL10PCT"
            elif highest_price >= entry_price * 1.150:
                be_level = entry_price * 1.050
                if new_stop < be_level:
                    new_stop = round(be_level, 4)
                    trailing_type = "RUNNER_LOCK_15PCT_SL5PCT"
            elif highest_price >= entry_price * 1.100:
                be_level = entry_price * 1.0025
                if new_stop < be_level:
                    new_stop = round(be_level, 4)
                    trailing_type = "BREAKEVEN_LOCK_10PCT_BE"
            elif highest_price >= entry_price * 1.0400:
                be_level = entry_price * 1.0220
                if new_stop < be_level:
                    new_stop = round(be_level, 4)
                    trailing_type = "RUNNER_LOCK_400BP"
            elif highest_price >= entry_price * 1.0200:
                be_level = entry_price * 1.0110
                if new_stop < be_level:
                    new_stop = round(be_level, 4)
                    trailing_type = "RUNNER_LOCK_200BP"
            elif highest_price >= entry_price * 1.0125:
                be_level = entry_price * 1.0060
                if new_stop < be_level:
                    new_stop = round(be_level, 4)
                    trailing_type = "PROFIT_LOCK_125BP"
            elif highest_price >= entry_price * 1.0080:
                be_level = entry_price * 1.0025
                if new_stop < be_level:
                    new_stop = round(be_level, 4)
                    trailing_type = "PROFIT_LOCK_80BP"

    else:
        # SHORT Position
        if current_price <= take_profit and take_profit > 0:
            tp_hit = True
            triggered_reason = f"SHORT_TAKE_PROFIT_HIT (${current_price:.2f} <= TP ${take_profit:.2f})"
        elif current_price >= stop and stop > 0:
            stop_hit = True
            triggered_reason = f"SHORT_STOP_LOSS_HIT (${current_price:.2f} >= SL ${stop:.2f})"
        else:
            # Update Chandelier Stop: trails behind the lowest price reached
            # Institutional breathing room:
            # 1. Only activate trailing once the short drops >= +0.80% into profit.
            # 2. Clamped so it NEVER trails into negative/slippage territory (ceiling <= entry_price - 0.25%).
            if lowest_price <= entry_price * 0.9920:
                chandelier_ceiling = lowest_price + (atr_14 * multiplier)
                max_safe_ceiling = entry_price * 0.9975
                effective_ceiling = min(max_safe_ceiling, chandelier_ceiling)
                if stop == 0.0 or effective_ceiling < stop:
                    new_stop = round(effective_ceiling, 4)
                    trailing_type = "CHANDELIER_ATR"

            # Progressive Multi-Stage Breakeven & Runner Locks for SHORT (Noise-Immune):
            if lowest_price <= entry_price * 0.500:
                be_level = entry_price * 0.700
                if new_stop > be_level or new_stop == 0.0:
                    new_stop = round(be_level, 4)
                    trailing_type = "RUNNER_LOCK_SHORT_CRASH"
            elif lowest_price <= entry_price * 0.800:
                be_level = entry_price * 0.900
                if new_stop > be_level or new_stop == 0.0:
                    new_stop = round(be_level, 4)
                    trailing_type = "RUNNER_LOCK_20PCT_SL10PCT"
            elif lowest_price <= entry_price * 0.850:
                be_level = entry_price * 0.950
                if new_stop > be_level or new_stop == 0.0:
                    new_stop = round(be_level, 4)
                    trailing_type = "RUNNER_LOCK_15PCT_SL5PCT"
            elif lowest_price <= entry_price * 0.900:
                be_level = entry_price * 0.9975
                if new_stop > be_level or new_stop == 0.0:
                    new_stop = round(be_level, 4)
                    trailing_type = "BREAKEVEN_LOCK_10PCT_BE"
            elif lowest_price <= entry_price * 0.9600:
                be_level = entry_price * 0.9780
                if new_stop > be_level or new_stop == 0.0:
                    new_stop = round(be_level, 4)
                    trailing_type = "RUNNER_LOCK_400BP"
            elif lowest_price <= entry_price * 0.9800:
                be_level = entry_price * 0.9890
                if new_stop > be_level or new_stop == 0.0:
                    new_stop = round(be_level, 4)
                    trailing_type = "RUNNER_LOCK_200BP"
            elif lowest_price <= entry_price * 0.9875:
                be_level = entry_price * 0.9940
                if new_stop > be_level or new_stop == 0.0:
                    new_stop = round(be_level, 4)
                    trailing_type = "PROFIT_LOCK_125BP"
            elif lowest_price <= entry_price * 0.9920:
                be_level = entry_price * 0.9975
                if new_stop > be_level or new_stop == 0.0:
                    new_stop = round(be_level, 4)
                    trailing_type = "PROFIT_LOCK_80BP"

    # 2. Asymmetric Green Harvester & Stagnation Controller:
    # - NEVER close a trade in a loss on time decay alone! Let valid setups work to TP or SL without premature cuts.
    # - Allow winners to run: do not cut winners short at a tiny micro-fraction.
    # - Only harvest after 1500 ticks (~25 mins) if the trade has achieved >= +0.80% profit (substantial positive expectancy).
    # - Stagnant positions held beyond 3600 ticks (~60 mins) only close if at least solidly in green (>= +0.35%).
    is_solid_green = (
        (direction == "LONG" and current_price >= entry_price * 1.0080)
        or (direction == "SHORT" and current_price <= entry_price * 0.9920)
    )
    is_mild_green = (
        (direction == "LONG" and current_price >= entry_price * 1.0035)
        or (direction == "SHORT" and current_price <= entry_price * 0.9965)
    )
    if not stop_hit and not tp_hit:
        if ticks_held >= 1500 and is_solid_green:
            time_hit = True
            triggered_reason = f"SOLID_PROFIT_HARVEST_EXIT (${current_price:.2f} after {ticks_held} ticks)"
        elif ticks_held >= 3600 and is_mild_green:
            time_hit = True
            triggered_reason = f"STAGNANT_PROFIT_RECYCLE (${current_price:.2f} after {ticks_held} ticks)"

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
) -> DynamicTakeProfitEvaluation:
    """Continuously monitor live price action and dynamically adjust Take Profit.

    1. Momentum Surge Extension: When price approaches TP with strong accelerating momentum,
       extend TP by 0.5x ATR (capped at +6% from entry) to capture trend runners.
    2. Exhaustion / Reversal Harvest: When a trade has reached solid profit (>= +0.65% peak)
       and is still green (>= +0.30%), but live indicators (RSI extreme, BB extreme,
       opposing order book wall, or >40% profit giveback from peak) signal reversal,
       pull TP right to market to lock in the profit before it turns into a loss.
    """
    if entry_price <= 0.0 or current_price <= 0.0 or current_tp <= 0.0:
        return DynamicTakeProfitEvaluation(current_tp, False, "UNCHANGED", None)

    precision = 4 if entry_price < 5.0 else 2

    if direction == "LONG":
        unrealized_pct = (current_price - entry_price) / entry_price
        peak_pct = (highest_price - entry_price) / entry_price
        dist_to_tp_pct = (current_tp - current_price) / current_price
        # Check if price gave back >40% of its peak gain
        giveback_ratio = (highest_price - current_price) / max(1e-9, highest_price - entry_price) if highest_price > entry_price else 0.0

        # Case A: Exhaustion or reversal after achieving solid profit -> harvest profit now
        if peak_pct >= 0.0065 and unrealized_pct >= 0.0030:
            is_exhausted = (
                rsi_14 >= 74.0
                or bb_percent_b >= 0.98
                or obi_ratio < 0.45
                or (peak_pct >= 0.0085 and giveback_ratio >= 0.42 and macd_hist <= 0.0)
            )
            if is_exhausted:
                return DynamicTakeProfitEvaluation(
                    new_take_profit=round(current_price, precision),
                    should_harvest_now=True,
                    adjustment_type="HARVEST_NOW",
                    reason=(
                        f"DYNAMIC_TP_EXHAUSTION_HARVEST (LONG +{unrealized_pct*100:.2f}% from peak "
                        f"+{peak_pct*100:.2f}%, RSI={rsi_14:.1f}, BB%B={bb_percent_b:.2f}, OBI={obi_ratio:.2f})"
                    ),
                )

            # Case B: Moderate pullback (30% giveback after >= 0.80% peak) -> tighten TP closer to price
            if peak_pct >= 0.0080 and giveback_ratio >= 0.30:
                tightened_tp = round(max(current_price * 1.0015, (current_price + current_tp) / 2.0), precision)
                if tightened_tp < current_tp:
                    return DynamicTakeProfitEvaluation(
                        new_take_profit=tightened_tp,
                        should_harvest_now=False,
                        adjustment_type="TIGHTENED_EXHAUSTION",
                        reason=f"Tightened LONG TP to ${tightened_tp} on {giveback_ratio*100:.0f}% pullback from peak",
                    )

        # Case C: Momentum Surge near TP -> extend TP to let winner run
        if unrealized_pct >= 0.0080 and 0.0 < dist_to_tp_pct <= 0.0035:
            strong_momentum = (macd_hist > 0.0 and 50.0 <= rsi_14 <= 71.0 and obi_ratio >= 1.10)
            max_tp_cap = entry_price * 1.0600
            if strong_momentum and current_tp < max_tp_cap:
                extended_tp = round(min(max_tp_cap, current_tp + max(atr_14 * 0.5, current_price * 0.0040)), precision)
                if extended_tp > current_tp:
                    return DynamicTakeProfitEvaluation(
                        new_take_profit=extended_tp,
                        should_harvest_now=False,
                        adjustment_type="EXTENDED_MOMENTUM",
                        reason=f"Extended LONG TP to ${extended_tp} on surging momentum (RSI={rsi_14:.1f}, OBI={obi_ratio:.2f})",
                    )

    else:
        # SHORT
        unrealized_pct = (entry_price - current_price) / entry_price
        peak_pct = (entry_price - lowest_price) / entry_price
        dist_to_tp_pct = (current_price - current_tp) / current_price
        giveback_ratio = (current_price - lowest_price) / max(1e-9, entry_price - lowest_price) if lowest_price < entry_price else 0.0

        # Case A: Exhaustion or reversal after achieving solid profit -> harvest profit now
        if peak_pct >= 0.0065 and unrealized_pct >= 0.0030:
            is_exhausted = (
                rsi_14 <= 26.0
                or bb_percent_b <= 0.02
                or obi_ratio > 2.20
                or (peak_pct >= 0.0085 and giveback_ratio >= 0.42 and macd_hist >= 0.0)
            )
            if is_exhausted:
                return DynamicTakeProfitEvaluation(
                    new_take_profit=round(current_price, precision),
                    should_harvest_now=True,
                    adjustment_type="HARVEST_NOW",
                    reason=(
                        f"DYNAMIC_TP_EXHAUSTION_HARVEST (SHORT +{unrealized_pct*100:.2f}% from peak "
                        f"+{peak_pct*100:.2f}%, RSI={rsi_14:.1f}, BB%B={bb_percent_b:.2f}, OBI={obi_ratio:.2f})"
                    ),
                )

            # Case B: Moderate pullback -> tighten TP closer to price
            if peak_pct >= 0.0080 and giveback_ratio >= 0.30:
                tightened_tp = round(min(current_price * 0.9985, (current_price + current_tp) / 2.0), precision)
                if tightened_tp > current_tp:
                    return DynamicTakeProfitEvaluation(
                        new_take_profit=tightened_tp,
                        should_harvest_now=False,
                        adjustment_type="TIGHTENED_EXHAUSTION",
                        reason=f"Tightened SHORT TP to ${tightened_tp} on {giveback_ratio*100:.0f}% bounce from low",
                    )

        # Case C: Momentum Surge near TP -> extend TP to let winner run
        if unrealized_pct >= 0.0080 and 0.0 < dist_to_tp_pct <= 0.0035:
            strong_momentum = (macd_hist < 0.0 and 29.0 <= rsi_14 <= 50.0 and obi_ratio <= 0.90)
            min_tp_cap = entry_price * 0.9400
            if strong_momentum and current_tp > min_tp_cap:
                extended_tp = round(max(min_tp_cap, current_tp - max(atr_14 * 0.5, current_price * 0.0040)), precision)
                if extended_tp < current_tp:
                    return DynamicTakeProfitEvaluation(
                        new_take_profit=extended_tp,
                        should_harvest_now=False,
                        adjustment_type="EXTENDED_MOMENTUM",
                        reason=f"Extended SHORT TP to ${extended_tp} on surging sell momentum (RSI={rsi_14:.1f}, OBI={obi_ratio:.2f})",
                    )

    return DynamicTakeProfitEvaluation(current_tp, False, "UNCHANGED", None)
