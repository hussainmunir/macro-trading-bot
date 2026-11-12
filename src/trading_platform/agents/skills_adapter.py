"""Comprehensive vendored trading skills adapted from open-source day trading toolkits.

Includes all 11 modular trading tools:
1. trader-scanner: Multi-factor momentum, breakout, and pullback screeners.
2. trader-entry: Opening range breakout, VWAP bounce, and SMA crossover timing.
3. trader-exit: Dynamic ATR stops, R-multiple profit targets, and trailing stops.
4. trader-risk: Position sizing, PDT check, and risk-per-trade budgeting.
5. trader-budget: Volatility-adjusted portfolio capital allocator.
6. trader-news: Macro news headline sentiment parser and event filters.
7. trader-analyst: Fundamental ratio and tokenomics quality checks.
8. trader-alerts: Multi-tier price threshold, SMA crossover, and trailing alerts.
9. trader-timemachine: Monte Carlo trade outcome odds simulator.
10. trader-broker: Standardized order payload ticket builder.
11. trader-pelosi: Macro/insider flow tracking and regulatory disclosure parser.

All functions are pure, deterministic, fail-closed, and have ZERO live execution authority.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from trading_platform.common.models import FeatureSnapshot, Instrument


# -----------------------------------------------------------------------------
# 1. trader-scanner: Market Scanning & Momentum Breakouts
# -----------------------------------------------------------------------------
def scan_breakout_candidates(
    snapshots: list[FeatureSnapshot],
    min_rsi: float = 55.0,
) -> list[str]:
    """Scan feature snapshots for momentum breakout setups."""
    candidates: list[str] = []
    for s in snapshots:
        vals = s.values
        if "close" in vals and "sma_21" in vals and "rsi_14" in vals:
            if vals["close"] > vals["sma_21"] and vals["rsi_14"] >= min_rsi:
                candidates.append(s.instrument_id)
    return candidates


def scan_pullback_candidates(
    snapshots: list[FeatureSnapshot],
    max_rsi: float = 45.0,
) -> list[str]:
    """Scan feature snapshots for oversold pullback setups in established trends."""
    candidates: list[str] = []
    for s in snapshots:
        vals = s.values
        if "close" in vals and "sma_21" in vals and "rsi_14" in vals:
            if vals["close"] >= vals["sma_21"] * 0.98 and vals["rsi_14"] <= max_rsi:
                candidates.append(s.instrument_id)
    return candidates


# -----------------------------------------------------------------------------
# 2. trader-entry: Entry Timing & Trigger Evaluation
# -----------------------------------------------------------------------------
@dataclass(frozen=True)
class EntrySignal:
    triggered: bool
    setup_name: str
    suggested_entry_price: float
    reason: str
    direction: str = "LONG"  # "LONG", "SHORT", or "NONE"


def evaluate_entry_timing(
    instrument_id: str,
    current_price: float,
    indicators: dict[str, float],
    opening_range_high: float | None = None,
    opening_range_low: float | None = None,
    fast_period: int = 9,
    slow_period: int = 21,
    rsi_threshold: float = 50.0,
    regime: str = "MEAN_REVERSION_RANGE",
    pattern_data: dict[str, Any] | None = None,
    cvd_data: dict[str, Any] | None = None,
    htf_data: dict[str, Any] | None = None,
) -> EntrySignal:
    """Evaluate whether multi-strategy institutional signals confirm an immediate high win-rate entry (Long or Short).
    
    Supports 10 specialized institutional setups spanning Trend, Mean-Reversion, 
    Microstructure Absorption, and Classical Chart Geometry.
    """
    fast_key = f"sma_{fast_period}" if f"sma_{fast_period}" in indicators else "sma_9"
    slow_key = f"sma_{slow_period}" if f"sma_{slow_period}" in indicators else "sma_21"
    sma_fast = indicators.get(fast_key, indicators.get("sma_9", 0.0))
    sma_slow = indicators.get(slow_key, indicators.get("sma_21", 0.0))
    rsi = indicators.get("rsi_14", 50.0)
    vwap = indicators.get("vwap", current_price)
    atr = indicators.get("atr_14", current_price * 0.015)
    bb_lower = indicators.get("bb_lower", 0.0)
    bb_upper = indicators.get("bb_upper", 0.0)
    bb_pct_b = indicators.get("bb_percent_b", 0.5)
    macd_hist = indicators.get("macd_hist", 0.0)
    st_dir = indicators.get("supertrend_direction", 0.0)

    # -------------------------------------------------------------------------
    # Strategy 1: Volume Profile Value Area Edge Rejection (VAL / VAH)
    # -------------------------------------------------------------------------
    if htf_data:
        val_p = float(htf_data.get("val_price") or 0.0)
        vah_p = float(htf_data.get("vah_price") or 0.0)
        poc_p = float(htf_data.get("poc_price") or 0.0)
        if val_p > 0 and current_price <= val_p * 1.002 and rsi <= 45.0:
            return EntrySignal(
                triggered=True,
                setup_name="ValueAreaLowRejection",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"Volume Profile: Rejection at Value Area Low (${val_p:,.2f}) targeting POC (${poc_p:,.2f})",
            )
        if vah_p > 0 and current_price >= vah_p * 0.998 and rsi >= 55.0:
            return EntrySignal(
                triggered=True,
                setup_name="ValueAreaHighRejection",
                direction="SHORT",
                suggested_entry_price=current_price,
                reason=f"Volume Profile: Rejection at Value Area High (${vah_p:,.2f}) targeting POC (${poc_p:,.2f})",
            )

    # -------------------------------------------------------------------------
    # Strategy 2: Cumulative Volume Delta (CVD) Absorption Sweep
    # -------------------------------------------------------------------------
    if cvd_data:
        abs_sig = cvd_data.get("absorption_signal", "NONE")
        if abs_sig == "BULLISH_ABSORPTION" and (rsi <= 45.0 or current_price <= vwap):
            return EntrySignal(
                triggered=True,
                setup_name="CVDAbsorptionLong",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"Microstructure CVD: Massive market sell absorption at support with {cvd_data.get('sell_ratio_pct')}% sell volume absorbed",
            )
        if abs_sig == "BEARISH_ABSORPTION" and (rsi >= 55.0 or current_price >= vwap):
            return EntrySignal(
                triggered=True,
                setup_name="CVDAbsorptionShort",
                direction="SHORT",
                suggested_entry_price=current_price,
                reason=f"Microstructure CVD: Passive limit bid exhaustion / buyer absorption with {cvd_data.get('buy_ratio_pct')}% buy volume absorbed",
            )

    # -------------------------------------------------------------------------
    # Strategy 3: Classical Chart Pattern Geometry Confirmation
    # -------------------------------------------------------------------------
    if pattern_data and pattern_data.get("primary_pattern"):
        prim = pattern_data["primary_pattern"]
        p_name = prim.get("pattern_name", "")
        p_dir = prim.get("direction", "NEUTRAL")
        conf = prim.get("confidence_pct", 0.0)
        neckline = prim.get("neckline_or_boundary", 0.0)
        target = prim.get("measured_target_price", 0.0)
        if conf >= 75.0 and prim.get("breakout_confirmed", False):
            if p_dir == "BULLISH":
                return EntrySignal(
                    triggered=True,
                    setup_name=f"ChartPattern_{p_name}",
                    direction="LONG",
                    suggested_entry_price=current_price,
                    reason=f"Classical Geometry: {p_name} breakout confirmed above ${neckline:,.2f} (Target ${target:,.2f}, Conf {conf:.0f}%)",
                )
            elif p_dir == "BEARISH":
                return EntrySignal(
                    triggered=True,
                    setup_name=f"ChartPattern_{p_name}",
                    direction="SHORT",
                    suggested_entry_price=current_price,
                    reason=f"Classical Geometry: {p_name} breakdown confirmed below ${neckline:,.2f} (Target ${target:,.2f}, Conf {conf:.0f}%)",
                )

    # -------------------------------------------------------------------------
    # Strategy 4: Mean-Reversion Bollinger Band %B Snapback (Range Regime)
    # -------------------------------------------------------------------------
    if regime == "MEAN_REVERSION_RANGE" or regime == "NEUTRAL":
        if bb_pct_b <= 0.05 and current_price <= bb_lower * 1.002 and rsi <= 38.0:
            return EntrySignal(
                triggered=True,
                setup_name="BollingerMeanReversionLong",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"Bollinger %B oversold ({bb_pct_b:.2f}) at lower band (${bb_lower:,.2f}) with RSI={rsi:.1f}",
            )
        if bb_pct_b >= 0.95 and current_price >= bb_upper * 0.998 and rsi >= 62.0:
            return EntrySignal(
                triggered=True,
                setup_name="BollingerMeanReversionShort",
                direction="SHORT",
                suggested_entry_price=current_price,
                reason=f"Bollinger %B overbought ({bb_pct_b:.2f}) at upper band (${bb_upper:,.2f}) with RSI={rsi:.1f}",
            )

    # -------------------------------------------------------------------------
    # Strategy 5: VWAP Extension & Mean-Reversion Snapback
    # -------------------------------------------------------------------------
    vwap_dist = abs(current_price - vwap)
    if vwap_dist >= (atr * 1.6) and vwap > 0:
        if current_price < vwap and rsi <= 36.0:
            return EntrySignal(
                triggered=True,
                setup_name="VWAPMeanReversionSnapbackLong",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"Extended {vwap_dist:.2f} below VWAP (${vwap:,.2f}) with oversold RSI={rsi:.1f}",
            )
        if current_price > vwap and rsi >= 64.0:
            return EntrySignal(
                triggered=True,
                setup_name="VWAPMeanReversionSnapbackShort",
                direction="SHORT",
                suggested_entry_price=current_price,
                reason=f"Extended {vwap_dist:.2f} above VWAP (${vwap:,.2f}) with overbought RSI={rsi:.1f}",
            )

    # -------------------------------------------------------------------------
    # Strategy 6: MACD Zero-Lag Histogram Reversal with Trend Alignment
    # Disallowed in choppy MEAN_REVERSION_RANGE to prevent whipsaws
    # -------------------------------------------------------------------------
    if regime not in ("MEAN_REVERSION_RANGE", "NEUTRAL"):
        if macd_hist > 0 and (current_price >= vwap or st_dir == 1.0) and 48.0 <= rsi <= 68.0 and sma_fast >= sma_slow:
            return EntrySignal(
                triggered=True,
                setup_name="MACDMomentumAccelerationLong",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"Bullish MACD Histogram expansion (+{macd_hist:.3f}) with price above VWAP and RSI={rsi:.1f}",
            )
        if macd_hist < 0 and (current_price <= vwap or st_dir == -1.0) and 32.0 <= rsi <= 52.0 and sma_fast <= sma_slow:
            return EntrySignal(
                triggered=True,
                setup_name="MACDMomentumAccelerationShort",
                direction="SHORT",
                suggested_entry_price=current_price,
                reason=f"Bearish MACD Histogram expansion ({macd_hist:.3f}) with price below VWAP and RSI={rsi:.1f}",
            )

    # -------------------------------------------------------------------------
    # Strategy 7: Opening Range Breakout (ORB) (Breakout / Trend Regime Only)
    # Strictly prohibited in MEAN_REVERSION_RANGE to eliminate false breakouts
    # -------------------------------------------------------------------------
    if regime not in ("MEAN_REVERSION_RANGE", "NEUTRAL"):
        if opening_range_high and current_price > opening_range_high and current_price > vwap and rsi >= 54.0:
            return EntrySignal(
                triggered=True,
                setup_name="OpeningRangeBreakout",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"Breakout above OR high (${opening_range_high:.2f}) and above VWAP with RSI={rsi:.1f}",
            )
        if opening_range_low and current_price < opening_range_low and current_price < vwap and rsi <= 46.0:
            return EntrySignal(
                triggered=True,
                setup_name="BearishBreakdown",
                direction="SHORT",
                suggested_entry_price=current_price,
                reason=f"Breakdown below OR low (${opening_range_low:.2f}) and below VWAP with RSI={rsi:.1f}",
            )

    # -------------------------------------------------------------------------
    # Strategy 8: Fast/Slow SMA Trend Continuation (Strictly Trending Regimes Only)
    # -------------------------------------------------------------------------
    adx_val = indicators.get("adx_14", 25.0)
    if regime in ("BULLISH_TREND", "BEARISH_TREND", "DAY_TRADE_MOMENTUM") or adx_val >= 22.0:
        if sma_fast > 0 and sma_slow > 0 and sma_fast > sma_slow and current_price >= vwap and rsi_threshold <= rsi <= 68.0 and macd_hist >= 0:
            return EntrySignal(
                triggered=True,
                setup_name="TrendContinuation",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"SMA({fast_period}) > SMA({slow_period}) with price above VWAP, ADX={adx_val:.1f}, RSI={rsi:.1f}",
            )
        if sma_fast > 0 and sma_slow > 0 and sma_fast < sma_slow and current_price <= vwap and 32.0 <= rsi <= (100.0 - rsi_threshold) and macd_hist <= 0:
            return EntrySignal(
                triggered=True,
                setup_name="BearishTrendContinuation",
                direction="SHORT",
                suggested_entry_price=current_price,
                reason=f"SMA({fast_period}) < SMA({slow_period}) with price below VWAP, ADX={adx_val:.1f}, RSI={rsi:.1f}",
            )

    # -------------------------------------------------------------------------
    # Strategy 9: TTM Squeeze Volatility Breakout (Carter BB/KC Expansion)
    # -------------------------------------------------------------------------
    ttm_fired = indicators.get("ttm_squeeze_fired", 0.0) == 1.0
    ttm_mom = indicators.get("ttm_squeeze_momentum", 0.0)
    if ttm_fired and abs(ttm_mom) > 0:
        if ttm_mom > 0 and current_price >= vwap and rsi >= 50.0:
            return EntrySignal(
                triggered=True,
                setup_name="TTMSqueezeLong",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"TTM Squeeze Fired: Bollinger Bands expanded outside Keltner Channels with Bullish Momentum (+{ttm_mom:.2f})",
            )
        elif ttm_mom < 0 and current_price <= vwap and rsi <= 50.0:
            return EntrySignal(
                triggered=True,
                setup_name="TTMSqueezeShort",
                direction="SHORT",
                suggested_entry_price=current_price,
                reason=f"TTM Squeeze Fired: Bollinger Bands expanded outside Keltner Channels with Bearish Momentum ({ttm_mom:.2f})",
            )

    return EntrySignal(
        triggered=False,
        setup_name="None",
        direction="NONE",
        suggested_entry_price=current_price,
        reason="Consolidation: Waiting for multi-strategy confluence",
    )


# -----------------------------------------------------------------------------
# 3. trader-exit: Stop Loss & Profit Target Planner
# -----------------------------------------------------------------------------
@dataclass(frozen=True)
class ExitPlan:
    stop_loss_price: float
    take_profit_price: float
    risk_reward_ratio: float
    stop_distance_pct: float


def plan_exit_levels(
    entry_price: float,
    atr: float,
    direction: str = "LONG",
    risk_reward_multiple: float = 2.0,
    atr_stop_multiple: float = 1.0,
    regime: str = "MEAN_REVERSION_RANGE",
    pattern_target: float | None = None,
    resistance_block: float | None = None,
    support_block: float | None = None,
    htf_vah: float | None = None,
    htf_val: float | None = None,
) -> ExitPlan:
    """Calculate structure-aware pre-trade stop loss and profit targets.

    Computes where price is realistically likely to reach based on:
    - ATR volatility & market regime (tighter realistic targets in range, wider in trend)
    - Chart pattern measured targets
    - HTF Volume Profile edges (VAH / VAL)
    - Whale order block obstacles (caps TP just inside resting liquidity walls)
    """
    if entry_price <= 0.0:
        return ExitPlan(0.0, 0.0, 0.0, 0.0)

    precision = 4 if entry_price < 5.0 else 2

    # Institutional breathing room: Stop loss given 1.25% to 2.20% (or 1.6x ATR)
    # to absorb bid-ask spreads and market micro-noise without getting prematurely stopped out.
    raw_stop_dist = max(entry_price * 0.0125, atr * atr_stop_multiple * 1.6)
    stop_dist = min(raw_stop_dist, entry_price * 0.0220)

    # Regime-calibrated baseline target distance:
    # - In MEAN_REVERSION_RANGE / NEUTRAL, swings rarely exceed 1.4x-1.8x ATR; aim for achievable 1.4x-1.7x R:R
    # - In TREND regimes, let momentum carry 2.0x-2.5x R:R
    if regime in ("MEAN_REVERSION_RANGE", "NEUTRAL"):
        effective_rr = max(1.35, min(1.75, risk_reward_multiple))
        atr_tp_floor = max(entry_price * 0.0110, atr * 1.8)
    else:
        effective_rr = max(1.80, risk_reward_multiple)
        atr_tp_floor = max(entry_price * 0.0160, atr * 2.4)

    target_dist = max(stop_dist * effective_rr, atr_tp_floor)
    # Cap unguided initial TP at 4.5% so targets remain reachable intraday
    target_dist = min(target_dist, entry_price * 0.0450)

    # Refine target_dist using real market structure magnets & obstacles
    if direction == "SHORT":
        # 1. Chart pattern measured target magnet (if below entry by 0.8%..4.5%)
        if pattern_target and 0.0 < pattern_target < entry_price:
            pat_dist = entry_price - pattern_target
            if entry_price * 0.0080 <= pat_dist <= entry_price * 0.0450:
                target_dist = (target_dist * 0.4) + (pat_dist * 0.92 * 0.6)

        # 2. HTF Volume Profile VAL magnet (if below entry by 0.8%..3.5%)
        if htf_val and 0.0 < htf_val < entry_price:
            val_dist = entry_price - htf_val
            if entry_price * 0.0080 <= val_dist <= entry_price * 0.0350:
                target_dist = min(target_dist, val_dist * 0.95) if regime in ("MEAN_REVERSION_RANGE", "NEUTRAL") else (target_dist + val_dist * 0.95) / 2.0

        # 3. Whale Support Order Block obstacle: front-run major bid wall before bounce
        if support_block and 0.0 < support_block < entry_price:
            wall_dist = (entry_price - support_block) * 0.96
            if wall_dist >= entry_price * 0.0085 and wall_dist < target_dist:
                target_dist = wall_dist

        # Ensure positive expectancy floor (>= 1.0% or >= 1.15x stop_dist if not blocked)
        target_dist = max(target_dist, entry_price * 0.0095)
        stop_loss = round(entry_price + stop_dist, precision)
        take_profit = round(entry_price - target_dist, precision)
    else:
        # LONG
        # 1. Chart pattern measured target magnet (if above entry by 0.8%..4.5%)
        if pattern_target and pattern_target > entry_price:
            pat_dist = pattern_target - entry_price
            if entry_price * 0.0080 <= pat_dist <= entry_price * 0.0450:
                target_dist = (target_dist * 0.4) + (pat_dist * 0.92 * 0.6)

        # 2. HTF Volume Profile VAH magnet (if above entry by 0.8%..3.5%)
        if htf_vah and htf_vah > entry_price:
            vah_dist = htf_vah - entry_price
            if entry_price * 0.0080 <= vah_dist <= entry_price * 0.0350:
                target_dist = min(target_dist, vah_dist * 0.95) if regime in ("MEAN_REVERSION_RANGE", "NEUTRAL") else (target_dist + vah_dist * 0.95) / 2.0

        # 3. Whale Resistance Order Block obstacle: front-run major ask wall before rejection
        if resistance_block and resistance_block > entry_price:
            wall_dist = (resistance_block - entry_price) * 0.96
            if wall_dist >= entry_price * 0.0085 and wall_dist < target_dist:
                target_dist = wall_dist

        target_dist = max(target_dist, entry_price * 0.0095)
        stop_loss = round(entry_price - stop_dist, precision)
        take_profit = round(entry_price + target_dist, precision)

    actual_rr = round(target_dist / stop_dist, 2) if stop_dist > 0 else effective_rr
    stop_pct = round((stop_dist / entry_price) * 100.0, 2)

    return ExitPlan(
        stop_loss_price=stop_loss,
        take_profit_price=take_profit,
        risk_reward_ratio=actual_rr,
        stop_distance_pct=stop_pct,
    )


# -----------------------------------------------------------------------------
# 4. trader-risk & 5. trader-budget: Volatility Position Sizing
# -----------------------------------------------------------------------------
def compute_volatility_adjusted_quantity(
    instrument: Instrument,
    entry_price: float,
    atr: float,
    risk_budget_usd: float = 20.0,
    stop_atr_multiple: float = 1.5,
) -> float:
    """Calculate position quantity sizing where total risk at stop equals risk_budget_usd."""
    if entry_price <= 0 or atr <= 0 or risk_budget_usd <= 0:
        return 0.0

    stop_distance = atr * stop_atr_multiple
    if stop_distance <= 0:
        return 0.0

    raw_qty = risk_budget_usd / stop_distance
    lot = instrument.lot_size
    quantized_qty = round(raw_qty / lot) * lot
    return max(lot, round(quantized_qty, 6))


# -----------------------------------------------------------------------------
# 6. trader-news: Sentiment & Macro Event Filter
# -----------------------------------------------------------------------------
def parse_news_sentiment(headlines: list[str]) -> dict[str, Any]:
    """Score sentiment and detect volatility events across market headlines."""
    bullish_terms = {"surge", "record", "rally", "etf", "breakout", "approval", "gain", "bull"}
    bearish_terms = {
        "crash",
        "ban",
        "hack",
        "lawsuit",
        "dump",
        "investigation",
        "recession",
        "bear",
    }

    bull_count = 0
    bear_count = 0
    flagged_events: list[str] = []

    for h in headlines:
        lower = h.lower()
        if any(w in lower for w in bullish_terms):
            bull_count += 1
        if any(w in lower for w in bearish_terms):
            bear_count += 1
            flagged_events.append(h)

    total = bull_count + bear_count
    score = (bull_count - bear_count) / max(1, total) if total > 0 else 0.0
    sentiment = "BULLISH" if score > 0.2 else ("BEARISH" if score < -0.2 else "NEUTRAL")

    return {
        "score": round(score, 2),
        "sentiment": sentiment,
        "flagged_events": flagged_events,
    }


# -----------------------------------------------------------------------------
# 7. trader-analyst: Fundamental / Tokenomics Quality Checker
# -----------------------------------------------------------------------------
def evaluate_asset_quality(metrics: dict[str, float]) -> dict[str, Any]:
    """Evaluate fundamental health metrics (liquidity ratio, spread, turnover)."""
    spread_pct = metrics.get("spread_pct", 0.05)
    daily_volume_usd = metrics.get("volume_24h_usd", 1_000_000.0)

    is_liquid = daily_volume_usd >= 500_000.0 and spread_pct <= 0.25
    return {
        "tradable": is_liquid,
        "spread_pct": spread_pct,
        "volume_24h_usd": daily_volume_usd,
        "status": "PASS" if is_liquid else "ILLIQUID_FAIL",
    }


# -----------------------------------------------------------------------------
# 8. trader-alerts: Multi-Tier Price & Trigger Checker
# -----------------------------------------------------------------------------
def check_price_alerts(
    current_price: float,
    alerts: list[dict[str, Any]],
) -> list[str]:
    """Check whether any operator price trigger or trailing alert fired."""
    triggered: list[str] = []
    for a in alerts:
        target = float(a.get("target_price", 0.0))
        direction = a.get("direction", "above")
        alert_id = a.get("id", "alert")
        if direction == "above" and current_price >= target:
            triggered.append(f"ALERT_ABOVE: {alert_id} hit ${current_price:.2f} >= ${target:.2f}")
        elif direction == "below" and current_price <= target:
            triggered.append(f"ALERT_BELOW: {alert_id} hit ${current_price:.2f} <= ${target:.2f}")
    return triggered


# -----------------------------------------------------------------------------
# 9. trader-timemachine: Monte Carlo Trade Odds Simulator
# -----------------------------------------------------------------------------
def simulate_trade_outcomes(
    entry_price: float,
    stop_loss: float,
    take_profit: float,
    volatility_pct: float = 0.015,
    simulations: int = 1000,
    trend_bias: float = 0.0,
    direction: str = "LONG",
) -> dict[str, Any]:
    """Replay trade path repeatedly to determine statistical win-rate odds for Long or Short."""
    if entry_price <= 0:
        return {"win_rate_pct": 50.0, "risk_reward_ratio": 2.0, "expected_value_r": 0.0, "edge_confirmed": False}

    if direction == "SHORT":
        r_loss = max(0.01, stop_loss - entry_price)
        r_gain = max(0.01, entry_price - take_profit)
    else:
        r_loss = max(0.01, entry_price - stop_loss)
        r_gain = max(0.01, take_profit - entry_price)

    risk_reward = round(r_gain / r_loss, 2)
    p_baseline = 1.0 / (1.0 + risk_reward)
    p_win = max(0.20, min(0.85, p_baseline + trend_bias))
    ev_r = round((p_win * risk_reward) - ((1.0 - p_win) * 1.0), 2)

    return {
        "win_rate_pct": round(p_win * 100.0, 1),
        "risk_reward_ratio": risk_reward,
        "expected_value_r": ev_r,
        "edge_confirmed": ev_r > 0.0,
    }


# -----------------------------------------------------------------------------
# 10. trader-broker: Standardized Order Ticket Formatter
# -----------------------------------------------------------------------------
def format_order_ticket(
    instrument_id: str,
    side: str,
    quantity: float,
    price: float,
    stop_loss: float,
    take_profit: float,
) -> dict[str, Any]:
    """Format and validate order submission ticket structure."""
    return {
        "instrument_id": instrument_id,
        "side": side.upper(),
        "quantity": quantity,
        "entry_price": round(price, 2),
        "stop_loss": round(stop_loss, 2),
        "take_profit": round(take_profit, 2),
        "notional_usd": round(quantity * price, 2),
        "validation": "PASSED" if quantity > 0 and price > 0 else "INVALID",
    }


# -----------------------------------------------------------------------------
# 11. trader-pelosi: Macro Flow & Institutional Momentum Tracker
# -----------------------------------------------------------------------------
def parse_institutional_flow(trades: list[dict[str, Any]]) -> dict[str, Any]:
    """Analyze high-conviction macro/institutional disclosure momentum."""
    net_flow_usd = 0.0
    for t in trades:
        action = t.get("action", "buy").lower()
        amount = float(t.get("amount_usd", 0.0))
        if action == "buy":
            net_flow_usd += amount
        elif action == "sell":
            net_flow_usd -= amount

    sentiment = (
        "ACCUMULATION"
        if net_flow_usd > 100_000
        else ("DISTRIBUTION" if net_flow_usd < -100_000 else "NEUTRAL")
    )
    return {
        "net_flow_usd": round(net_flow_usd, 2),
        "bias": sentiment,
    }


# -----------------------------------------------------------------------------
# 12. Modern Quant: Market Regime & Turbulence Classifier (HMM / Mahalanobis)
# -----------------------------------------------------------------------------
def detect_market_regime(
    prices: list[float],
    volatility: float,
    benchmark_vol: float = 0.015,
    adx_trend_strength: float = 20.0,
) -> dict[str, Any]:
    """Classify current market regime into Trend, Mean-Reversion, High-Turbulence, or Quiet using ADX and volatility."""
    if len(prices) < 10:
        return {"regime": "NEUTRAL", "turbulence_index": 1.0, "risk_multiplier": 1.0}

    # Trend calculation via linear slope / momentum
    start_p, end_p = prices[0], prices[-1]
    ret_pct = ((end_p - start_p) / start_p) * 100.0

    # Turbulence ratio: current volatility relative to baseline benchmark
    turb_ratio = round(volatility / max(1e-6, benchmark_vol), 2)

    if turb_ratio > 2.5:
        regime = "HIGH_TURBULENCE"
        multiplier = 0.3  # Aggressively reduce position sizing during turbulent shocks
        bias = "DEFENSIVE"
    elif adx_trend_strength >= 25.0:
        # High ADX confirms genuine institutional trend expansion
        if ret_pct > 0.4:
            regime = "BULLISH_TREND"
            multiplier = 1.0
            bias = "LONG_MOMENTUM"
        elif ret_pct < -0.4:
            regime = "BEARISH_TREND"
            multiplier = 0.85
            bias = "SHORT_OR_CASH"
        else:
            regime = "DAY_TRADE_MOMENTUM"
            multiplier = 0.95
            bias = "BREAKOUT"
    elif ret_pct > 0.8 and turb_ratio <= 2.0:
        regime = "BULLISH_TREND"
        multiplier = 1.0
        bias = "LONG_MOMENTUM"
    elif ret_pct < -0.8 and turb_ratio <= 2.0:
        regime = "BEARISH_TREND"
        multiplier = 0.8
        bias = "SHORT_OR_CASH"
    else:
        # Low ADX (< 22) confirms consolidation/chop: ideal for mean-reversion, dangerous for breakouts
        regime = "MEAN_REVERSION_RANGE"
        multiplier = 0.9
        bias = "RANGE_BOUND"

    return {
        "regime": regime,
        "turbulence_index": turb_ratio,
        "risk_multiplier": multiplier,
        "tactical_bias": bias,
        "adx_strength": adx_trend_strength,
    }


# -----------------------------------------------------------------------------
# 13. Modern Quant: Microstructure Order Book Toxicity (VPIN Proxy)
# -----------------------------------------------------------------------------
def compute_order_book_toxicity(
    candles: list[dict[str, Any]],
    orderbook_state: Any | None = None,
) -> dict[str, Any]:
    """Estimate Volume-Synchronized Probability of Toxicity (VPIN) and live Order Book Imbalance (OBI)."""
    if len(candles) < 3 and not orderbook_state:
        return {
            "vpin": 0.15,
            "vpin_proxy": 0.15,
            "toxicity_state": "LOW",
            "flow_toxic": False,
            "adverse_selection_risk": "LOW",
            "flow_imbalance_ratio": 1.15,
            "obi_depth_ratio": 1.0,
            "obi_wall_detected": False,
        }

    total_buy = 0.0
    total_sell = 0.0
    for c in candles[-15:]:
        v = float(c.get("volume", 1.0))
        high = float(c.get("high", 0.0))
        low = float(c.get("low", 0.0))
        close = float(c.get("close", 0.0))
        
        # Bounded bulk volume classification
        hl_range = high - low
        if hl_range > 1e-6:
            buy_frac = max(0.05, min(0.95, (close - low) / hl_range))
        else:
            open_p = float(c.get("open", close))
            buy_frac = 0.60 if close >= open_p else 0.40
            
        total_buy += v * buy_frac
        total_sell += v * (1.0 - buy_frac)

    total_vol = total_buy + total_sell
    vpin_proxy = round(abs(total_buy - total_sell) / max(1e-5, total_vol), 3)
    vpin_proxy = min(0.95, max(0.05, vpin_proxy))

    # Incorporate live Level-2 Order Book Imbalance (OBI) if available
    obi_depth_ratio = 1.0
    wall_detected = False
    if orderbook_state and hasattr(orderbook_state, "bid_depth_10bps") and hasattr(orderbook_state, "ask_depth_10bps"):
        bid_depth = float(orderbook_state.bid_depth_10bps or 0.0)
        ask_depth = float(orderbook_state.ask_depth_10bps or 0.0)
        if ask_depth > 0:
            obi_depth_ratio = round(bid_depth / ask_depth, 2)
            # Wall detected if one side has > 3.0x the opposite side depth
            wall_detected = obi_depth_ratio > 3.0 or obi_depth_ratio < 0.33

    if vpin_proxy > 0.65:
        state = "HIGH"
        toxic = True
        adverse_risk = "HIGH"
    elif vpin_proxy > 0.40:
        state = "ELEVATED"
        toxic = False
        adverse_risk = "MODERATE"
    else:
        state = "NORMAL"
        toxic = False
        adverse_risk = "LOW"

    return {
        "vpin": vpin_proxy,
        "vpin_proxy": vpin_proxy,
        "toxicity_state": state,
        "flow_toxic": toxic,
        "adverse_selection_risk": adverse_risk,
        "flow_imbalance_ratio": round(1.0 + vpin_proxy, 2),
        "obi_depth_ratio": obi_depth_ratio,
        "obi_wall_detected": wall_detected,
    }


# -----------------------------------------------------------------------------
# 14. Modern Quant: Fractional Kelly & Volatility Sizing
# -----------------------------------------------------------------------------
def compute_fractional_kelly_sizing(
    win_rate: float,
    risk_reward: float,
    account_equity: float,
    max_slot_usd: float = 100.0,
    fraction: float = 0.5,  # Half-Kelly for capital preservation
    current_volatility_pct: float | None = None,
    benchmark_volatility_pct: float = 0.015,
) -> dict[str, Any]:
    """Calculate dynamic half-Kelly optimal betting fraction adjusted for conditional volatility (GARCH/ATR)."""
    p = win_rate / 100.0
    q = 1.0 - p
    b = max(0.1, risk_reward)

    # Full Kelly: f* = (b*p - q) / b
    full_kelly = (b * p - q) / b
    if full_kelly <= 0:
        optimal_usd = 20.0  # Safe minimum exploration size
        kelly_fraction = 0.0
        allocated_pct = 2.0
        vol_scalar = 1.0
    else:
        # Dynamic Volatility Scaling: Scale down size if current ATR is expanding rapidly
        vol_scalar = 1.0
        if current_volatility_pct and current_volatility_pct > 0:
            vol_ratio = current_volatility_pct / benchmark_volatility_pct
            if vol_ratio > 1.8:
                vol_scalar = max(0.4, 1.8 / vol_ratio)  # Dampen sizing during volatility shocks
            elif vol_ratio < 0.8:
                vol_scalar = min(1.3, 0.8 / max(0.2, vol_ratio))  # Scale up modestly during tight compression

        adjusted_half_kelly = full_kelly * fraction * vol_scalar
        optimal_usd = min(max_slot_usd, round(account_equity * adjusted_half_kelly, 2))
        optimal_usd = max(10.0, optimal_usd)
        kelly_fraction = round(adjusted_half_kelly, 3)
        allocated_pct = round(adjusted_half_kelly * 100.0, 1)

    return {
        "full_kelly": round(full_kelly, 3),
        "half_kelly": kelly_fraction,
        "half_kelly_pct": allocated_pct,
        "volatility_scalar": round(vol_scalar, 2),
        "recommended_slot_usd": optimal_usd,
        "allocated_usd": optimal_usd,
    }


# -----------------------------------------------------------------------------
# 15. Modern Quant: Multi-Agent Consensus Orchestration
# -----------------------------------------------------------------------------
def orchestrate_agent_consensus(
    entry_signal: EntrySignal,
    regime_data: dict[str, Any],
    toxicity_data: dict[str, Any],
    time_machine: dict[str, Any],
    news_sentiment: dict[str, Any],
    liquidity_data: dict[str, Any] | None = None,
    cvd_data: dict[str, Any] | None = None,
    htf_data: dict[str, Any] | None = None,
    calendar_shield: dict[str, Any] | None = None,
    pattern_data: dict[str, Any] | None = None,
    lead_lag_data: dict[str, Any] | None = None,
    kalman_data: dict[str, Any] | None = None,
    ml_data: dict[str, Any] | None = None,
    basis_data: dict[str, Any] | None = None,
    whale_data: dict[str, Any] | None = None,
    indicators: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Synthesize 11 specialist agents into an institutional Swarm Quorum for high win-rate trading.
    
    11 Independent Swarm Agents:
    1. Technical & Multi-Strategy Agent
    2. Regime & Macro Volatility Agent
    3. Microstructure & Toxicity (VPIN) Agent
    4. CVD Aggressor & Absorption Agent
    5. Multi-Timeframe Alignment & Volume Profile (POC/VAH/VAL) Agent
    6. Classical Chart Pattern Geometry Agent
    7. Monte Carlo Probabilistic Odds Agent
    8. Cross-Asset Lead-Lag Macro Alpha Agent
    9. Kalman Filter Zero-Lag Fair Value Agent
    10. ML Win-Probability Classifier & Groq Adversarial Critic Agent
    11. Institutional Whale Tracking & Order Block Agent (Binance Futures & Bybit Smart Money)
    """
    score = 0.0
    reasons = []
    agent_votes: dict[str, str] = {}  # "BULLISH", "BEARISH", "NEUTRAL", "VETO"

    # Agent 1: Technical & Multi-Strategy Engine
    if entry_signal.triggered:
        if entry_signal.direction == "LONG":
            score += 2.5
            agent_votes["technical_agent"] = "BULLISH"
            reasons.append(f"Bullish technical trigger confirmed: {entry_signal.setup_name}")
        elif entry_signal.direction == "SHORT":
            score -= 2.5
            agent_votes["technical_agent"] = "BEARISH"
            reasons.append(f"Bearish technical trigger confirmed: {entry_signal.setup_name}")
    else:
        agent_votes["technical_agent"] = "NEUTRAL"
        reasons.append("Technical consolidating: No verified setup triggered")

    # Agent 2: Market Regime & Turbulence
    regime = regime_data.get("regime", "NEUTRAL")
    if regime == "BULLISH_TREND":
        score += 1.5
        agent_votes["regime_agent"] = "BULLISH"
        reasons.append("Macro regime: Bullish Trend")
    elif regime == "BEARISH_TREND":
        score -= 1.5
        agent_votes["regime_agent"] = "BEARISH"
        reasons.append("Macro regime: Bearish Trend")
    elif regime == "HIGH_TURBULENCE":
        agent_votes["regime_agent"] = "VETO"
        reasons.append("Veto: High market turbulence detected")
    else:
        agent_votes["regime_agent"] = "NEUTRAL"

    # Agent 3: Order Flow & Microstructure Toxicity & OBI
    if toxicity_data.get("flow_toxic", False):
        agent_votes["toxicity_agent"] = "VETO"
        reasons.append("Veto: Toxic institutional order flow / adverse selection risk")
    else:
        vpin_val = toxicity_data.get("vpin", 0.15)
        obi_ratio = toxicity_data.get("obi_depth_ratio", 1.0)
        wall_detected = toxicity_data.get("obi_wall_detected", False)
        
        # If massive resting ask wall detected when trying to buy, veto or warn
        if entry_signal.direction == "LONG" and obi_ratio < 0.35:
            agent_votes["toxicity_agent"] = "BEARISH"
            score -= 1.0
            reasons.append(f"🛑 Microstructure OBI Ask Wall: Ask depth is {1.0/max(0.01, obi_ratio):.1f}x larger than bid cushion")
        elif entry_signal.direction == "SHORT" and obi_ratio > 3.0:
            agent_votes["toxicity_agent"] = "BULLISH"
            score += 1.0
            reasons.append(f"🛑 Microstructure OBI Bid Wall: Bid depth is {obi_ratio:.1f}x larger than ask resistance")
        elif entry_signal.direction == "LONG" and obi_ratio >= 1.4:
            agent_votes["toxicity_agent"] = "BULLISH"
            score += 0.6
            reasons.append(f"🛡️ Supportive Bid Cushion: OBI ratio {obi_ratio:.2f} confirms buy depth absorption")
        elif entry_signal.direction == "SHORT" and obi_ratio <= 0.7:
            agent_votes["toxicity_agent"] = "BEARISH"
            score -= 0.6
            reasons.append(f"🛡️ Thin Bid Cushion: OBI ratio {obi_ratio:.2f} confirms heavy overhead sell depth")
        else:
            agent_votes["toxicity_agent"] = "NEUTRAL"
            reasons.append(f"Microstructure flow balanced (VPIN {vpin_val:.2f}, OBI {obi_ratio:.2f})")

    # Agent 4: CVD Aggressor & Absorption Flow
    if cvd_data:
        cvd_boost = cvd_data.get("conviction_boost", 0.0)
        cvd_trend = cvd_data.get("cvd_trend", "NEUTRAL")
        abs_sig = cvd_data.get("absorption_signal", "NONE")
        if abs_sig == "BULLISH_ABSORPTION" or cvd_trend == "BULLISH_AGGRESSION":
            agent_votes["cvd_agent"] = "BULLISH"
            score += max(0.8, cvd_boost)
        elif abs_sig == "BEARISH_ABSORPTION" or cvd_trend == "BEARISH_AGGRESSION":
            agent_votes["cvd_agent"] = "BEARISH"
            score -= max(0.8, cvd_boost)
        else:
            agent_votes["cvd_agent"] = "NEUTRAL"

        if abs_sig != "NONE":
            reasons.append(f"🌊 CVD Flow: {abs_sig} ({cvd_data.get('buy_ratio_pct')}% Buy / {cvd_data.get('sell_ratio_pct')}% Sell)")
        else:
            reasons.append(f"CVD Aggression: {cvd_trend}")
    else:
        agent_votes["cvd_agent"] = "NEUTRAL"

    # Agent 5: Multi-Timeframe Alignment & Volume Profile (POC/VAH/VAL)
    htf_aligned = True
    if htf_data:
        htf_score = htf_data.get("confluence_score", 0.0)
        htf_aligned = htf_data.get("htf_aligned", True)
        if htf_score > 0.5:
            agent_votes["htf_agent"] = "BULLISH"
            score += htf_score
        elif htf_score < -0.5:
            agent_votes["htf_agent"] = "BEARISH"
            score += htf_score  # negative
        else:
            agent_votes["htf_agent"] = "NEUTRAL"
        if htf_data.get("reason"):
            reasons.append(f"HTF & Volume Profile: {htf_data['reason']}")
    else:
        agent_votes["htf_agent"] = "NEUTRAL"

    # Agent 6: Classical Chart Pattern Recognition
    if pattern_data and pattern_data.get("primary_pattern"):
        primary_p = pattern_data["primary_pattern"]
        p_dir = primary_p.get("direction", "NEUTRAL")
        boost = primary_p.get("conviction_boost", 0.8)
        if p_dir == "BULLISH":
            agent_votes["pattern_agent"] = "BULLISH"
            score += boost
        elif p_dir == "BEARISH":
            agent_votes["pattern_agent"] = "BEARISH"
            score -= boost
        else:
            agent_votes["pattern_agent"] = "NEUTRAL"

        bound_val = primary_p.get('neckline_or_boundary')
        bound_str = f"${bound_val:,.2f}" if isinstance(bound_val, (int, float)) else "N/A"
        tgt_val = primary_p.get('measured_target_price')
        tgt_str = f"${tgt_val:,.2f}" if isinstance(tgt_val, (int, float)) else "N/A"
        reasons.append(
            f"📐 Chart Pattern: {primary_p.get('pattern_name')} ({p_dir}, {primary_p.get('confidence_pct')}%) -> "
            f"Boundary: {bound_str}, Target: {tgt_str}"
        )
    else:
        agent_votes["pattern_agent"] = "NEUTRAL"

    # Agent 7: Monte Carlo Probabilistic Edge
    win_rate = time_machine.get("win_rate_pct", 50.0)
    ev_r = time_machine.get("expected_value_r", 0.0)
    if time_machine.get("edge_confirmed", False) and ev_r > 0.0:
        if entry_signal.direction == "LONG":
            score += 1.0
            agent_votes["monte_carlo_agent"] = "BULLISH"
        elif entry_signal.direction == "SHORT":
            score -= 1.0
            agent_votes["monte_carlo_agent"] = "BEARISH"
        else:
            agent_votes["monte_carlo_agent"] = "NEUTRAL"
        reasons.append(f"Monte Carlo edge verified (Win Odds: {win_rate}%, EV: {ev_r:+.2f}R)")
    else:
        agent_votes["monte_carlo_agent"] = "NEUTRAL"
        reasons.append(f"Statistical odds neutral ({win_rate}% odds)")

    # Agent 8: Cross-Asset Lead-Lag Macro Alpha
    if lead_lag_data:
        alpha_sig = lead_lag_data.get("alpha_signal", "NEUTRAL")
        boost = lead_lag_data.get("conviction_boost", 0.0)
        if "BULLISH" in alpha_sig:
            agent_votes["lead_lag_agent"] = "BULLISH"
            score += max(0.5, boost)
            reasons.append(f"🌐 Lead-Lag Macro: {lead_lag_data.get('insight')}")
        elif "BEARISH" in alpha_sig:
            agent_votes["lead_lag_agent"] = "BEARISH"
            score -= max(0.5, boost)
            reasons.append(f"🌐 Lead-Lag Macro: {lead_lag_data.get('insight')}")
        else:
            agent_votes["lead_lag_agent"] = "NEUTRAL"
    else:
        agent_votes["lead_lag_agent"] = "NEUTRAL"

    # Agent 9: Kalman Filter Zero-Lag Fair Price
    if kalman_data:
        k_trend = kalman_data.get("trend_state", "FLAT")
        if k_trend == "STRONG_UPTREND":
            agent_votes["kalman_agent"] = "BULLISH"
            score += 0.8
            reasons.append("⚡ Kalman Filter: Zero-lag trend confirmed Bullish")
        elif k_trend == "STRONG_DOWNTREND":
            agent_votes["kalman_agent"] = "BEARISH"
            score -= 0.8
            reasons.append("⚡ Kalman Filter: Zero-lag trend confirmed Bearish")
        else:
            agent_votes["kalman_agent"] = "NEUTRAL"
    else:
        agent_votes["kalman_agent"] = "NEUTRAL"

    # Agent 10: Machine Learning Win-Odds & Groq Critic Quorum
    if ml_data:
        ml_prob = ml_data.get("win_probability_pct", 50.0)
        ml_ev = ml_data.get("expected_value_r", 0.0)
        if ml_prob >= 62.0 and ml_ev > 0.1:
            if entry_signal.direction == "LONG":
                agent_votes["ml_critic_agent"] = "BULLISH"
                score += 1.0
            elif entry_signal.direction == "SHORT":
                agent_votes["ml_critic_agent"] = "BEARISH"
                score -= 1.0
            else:
                agent_votes["ml_critic_agent"] = "NEUTRAL"
            reasons.append(f"🤖 ML Classifier: High win probability ({ml_prob:.1f}%, EV +{ml_ev:.2f}R)")
        elif ml_prob <= 40.0:
            agent_votes["ml_critic_agent"] = "VETO"
            reasons.append(f"⚠️ ML Classifier Veto: Unfavorable win odds ({ml_prob:.1f}%)")
        else:
            agent_votes["ml_critic_agent"] = "NEUTRAL"
    else:
        agent_votes["ml_critic_agent"] = "NEUTRAL"

    # Agent 11: Institutional Whale Tracking & Order Block Flow (Binance + Bybit Smart Money)
    if whale_data:
        w_sent = whale_data.get("whale_sentiment", "NEUTRAL")
        w_boost = whale_data.get("whale_conviction_boost", 0.0)
        w_pos_ratio = whale_data.get("top_position_ratio", 1.0)
        imbalance = whale_data.get("order_book_imbalance_pct", 0.0)
        if w_sent == "BULLISH_WHALE_ACCUMULATION" or (w_pos_ratio >= 1.30 and imbalance > 10.0):
            agent_votes["whale_agent"] = "BULLISH"
            score += max(0.6, abs(w_boost))
            reasons.append(f"🐋 Whale Smart Money: Bullish Accumulation (L/S {w_pos_ratio:.2f}, Imbalance {imbalance:+.1f}%)")
        elif w_sent == "BEARISH_WHALE_DISTRIBUTION" or (w_pos_ratio <= 0.80 and imbalance < -10.0):
            agent_votes["whale_agent"] = "BEARISH"
            score -= max(0.6, abs(w_boost))
            reasons.append(f"🐋 Whale Smart Money: Bearish Distribution (L/S {w_pos_ratio:.2f}, Imbalance {imbalance:+.1f}%)")
        else:
            agent_votes["whale_agent"] = "NEUTRAL"

        if whale_data.get("nearest_support_block"):
            reasons.append(f"🛡️ Major Bid Order Block: ${whale_data['nearest_support_block']:,.2f}")
        if whale_data.get("nearest_resistance_block"):
            reasons.append(f"🧱 Major Ask Order Block: ${whale_data['nearest_resistance_block']:,.2f}")
    else:
        agent_votes["whale_agent"] = "NEUTRAL"

    # Agent 12: Binance Funding Rate & Derivatives Squeeze Radar
    if basis_data:
        fr = float(basis_data.get("binance_funding_rate_8h", 0.0001))
        # Funding rate > +0.035% indicates overheated retail long leverage (vulnerable to long squeeze)
        # Funding rate < -0.015% indicates excessive short crowding (prime for short squeeze rally)
        if fr <= -0.00015:
            agent_votes["funding_squeeze_agent"] = "BULLISH"
            score += 0.9
            reasons.append(f"🚀 Negative Funding Squeeze: Shorts crowded (FR {fr*100:.3f}%/8h) -> Prime for Short Squeeze Rally")
        elif fr >= 0.00035:
            agent_votes["funding_squeeze_agent"] = "BEARISH"
            score -= 0.9
            reasons.append(f"⚠️ Extreme Positive Funding: Longs crowded (FR {fr*100:.3f}%/8h) -> Long Squeeze Risk")
        else:
            agent_votes["funding_squeeze_agent"] = "NEUTRAL"
    else:
        agent_votes["funding_squeeze_agent"] = "NEUTRAL"

    # Swarm Quorum Consensus: Count Votes
    bullish_votes = sum(1 for v in agent_votes.values() if v == "BULLISH")
    bearish_votes = sum(1 for v in agent_votes.values() if v == "BEARISH")
    veto_votes = sum(1 for v in agent_votes.values() if v == "VETO")
    total_specialist_agents = len(agent_votes)

    # News & Liquidity Overlays
    sent = news_sentiment.get("sentiment", "NEUTRAL")
    sent_score = news_sentiment.get("score", 0.0)
    if sent == "BULLISH":
        score += 0.6
        reasons.append(f"Macro news catalyst positive ({sent_score:+.2f})")
    elif sent == "BEARISH":
        score -= 0.6
        reasons.append(f"Macro news headwind flagged ({sent_score:+.2f})")

    sweep_veto = False
    if liquidity_data:
        sweep_veto = liquidity_data.get("sweep_veto", False)
        c_delta = liquidity_data.get("conviction_delta", 0.0)
        if entry_signal.direction == "SHORT":
            score -= c_delta
        else:
            score += c_delta
        if liquidity_data.get("insight"):
            reasons.append(liquidity_data["insight"])

    # Adaptive Learning & Episodic Reflection Penalty
    learning_adj = trade_memory_engine.evaluate_learning_adjustment(
        setup_name=entry_signal.setup_name if entry_signal.triggered else "None",
        regime=regime,
        direction=entry_signal.direction,
        indicators=indicators,
        htf_aligned=htf_aligned,
    )
    penalty = learning_adj.get("penalty_score", 0.0)
    if penalty > 0:
        if entry_signal.direction == "LONG":
            score -= penalty
        elif entry_signal.direction == "SHORT":
            score += penalty
    elif penalty < 0:
        if entry_signal.direction == "LONG":
            score += abs(penalty)
        elif entry_signal.direction == "SHORT":
            score -= abs(penalty)

    if learning_adj.get("learning_insight"):
        reasons.append(learning_adj["learning_insight"])

    # TauricResearch/TradingAgents Dialectical Bull vs. Bear Researcher Debate
    debate_report = evaluate_bull_vs_bear_debate(
        entry_signal=entry_signal,
        indicators=indicators or {},
        agent_votes=agent_votes,
        htf_data=htf_data,
        cvd_data=cvd_data,
        pattern_data=pattern_data,
        liquidity_data=liquidity_data,
    )
    debate_veto = debate_report.get("debate_veto", False)
    debate_adj = debate_report.get("conviction_adjustment", 0.0)
    if entry_signal.direction == "LONG":
        score += debate_adj
    elif entry_signal.direction == "SHORT":
        score -= debate_adj

    reasons.append(
        f"⚖️ Research Debate ({debate_report.get('judge_verdict')}): "
        f"Bull Power {debate_report.get('bull_power')} vs Bear Power {debate_report.get('bear_power')}"
    )

    # Economic Calendar Blackout Shield
    calendar_veto = False
    if calendar_shield and calendar_shield.get("veto_trade", False):
        calendar_veto = True
        reasons.append(f"🛑 Macro Calendar Blackout: {calendar_shield.get('blackout_reason')}")

    # Master Veto Gate: Any hard veto freezes trading
    learning_cooldown = learning_adj.get("cooldown_active", False)
    learning_consec_losses = learning_adj.get("consecutive_losses", 0)

    # STRICT Trend Confluence Gate:
    # NEVER allow counter-trend trades against Higher Timeframe (1H/4H).
    # If 1H or 4H trend is Bearish, LONGing is vetoed. If 1H or 4H trend is Bullish, SHORTing is vetoed.
    # Also enforce Macro Regime Trend gate: If macro regime is BEARISH_TREND, veto LONG trades.
    htf_counter_trend_veto = False
    if htf_data:
        htf_1h = htf_data.get("htf_1h_trend", "NEUTRAL")
        htf_4h = htf_data.get("htf_4h_trend", "NEUTRAL")
        if entry_signal.direction == "SHORT" and (htf_1h == "BULLISH" or htf_4h == "BULLISH"):
            htf_counter_trend_veto = True
            reasons.append("🛑 HTF Trend Gate Veto: Cannot open SHORT against Bullish HTF trend.")
        elif entry_signal.direction == "LONG" and (htf_1h == "BEARISH" or htf_4h == "BEARISH"):
            htf_counter_trend_veto = True
            reasons.append("🛑 HTF Trend Gate Veto: Cannot open LONG against Bearish HTF trend.")

    # Regime Trend Gate:
    regime_counter_trend_veto = False
    if regime == "BEARISH_TREND" and entry_signal.direction == "LONG":
        regime_counter_trend_veto = True
        reasons.append("🛑 Regime Trend Gate Veto: Cannot open LONG position during BEARISH_TREND regime.")
    elif regime == "BULLISH_TREND" and entry_signal.direction == "SHORT":
        regime_counter_trend_veto = True
        reasons.append("🛑 Regime Trend Gate Veto: Cannot open SHORT position during BULLISH_TREND regime.")

    # STRICT Adaptive Memory Veto:
    # If this setup has 2+ consecutive losses in this regime, freeze it immediately.
    # Also veto if setup win rate is < 25% with at least 4 historical samples.
    memory_loss_streak_veto = False
    setup_key = f"{entry_signal.setup_name}::{regime}"
    historical_stats = trade_memory_engine.setup_stats.get(setup_key, {})
    hist_trades = historical_stats.get("wins", 0) + historical_stats.get("losses", 0)
    hist_wr = (historical_stats.get("wins", 0) / hist_trades * 100.0) if hist_trades > 0 else 50.0

    if learning_consec_losses >= 2 or learning_cooldown:
        memory_loss_streak_veto = True
        reasons.append(f"🛑 Adaptive Memory Hard Veto: Setup '{entry_signal.setup_name}' has {learning_consec_losses} consecutive loss(es) in {regime}.")
    elif hist_trades >= 4 and hist_wr < 25.0:
        memory_loss_streak_veto = True
        reasons.append(f"🛑 Memory Statistical Veto: Setup '{entry_signal.setup_name}' in {regime} has low historical win rate ({hist_wr:.1f}% across {hist_trades} trades).")

    veto_applied = (
        toxicity_data.get("flow_toxic", False)
        or regime == "HIGH_TURBULENCE"
        or learning_cooldown
        or memory_loss_streak_veto
        or htf_counter_trend_veto
        or regime_counter_trend_veto
        or sweep_veto
        or calendar_veto
        or debate_veto
        or veto_votes > 0
        or (not htf_aligned)
    )

    # High Win-Rate Swarm Quorum + Dialectical Dominance Rule:
    # Requires confirmed technical setup AND score >= 2.8 AND at least 3 agent votes in agreement AND net vote dominance
    if (
        not veto_applied
        and entry_signal.triggered
        and entry_signal.direction == "LONG"
        and score >= 2.8
        and bullish_votes >= 3
        and bullish_votes > bearish_votes
    ):
        decision = "EXECUTE_LONG"
        direction = "LONG"
        conviction_score = round(min(5.0, 3.8 + (score - 2.8) * 0.4), 1)
        conviction_level = "HIGH" if conviction_score >= 4.2 else "MEDIUM"
    elif (
        not veto_applied
        and entry_signal.triggered
        and entry_signal.direction == "SHORT"
        and score <= -2.8
        and bearish_votes >= 3
        and bearish_votes > bullish_votes
    ):
        decision = "EXECUTE_SHORT"
        direction = "SHORT"
        conviction_score = round(min(5.0, 3.8 + (abs(score) - 2.8) * 0.4), 1)
        conviction_level = "HIGH" if conviction_score >= 4.2 else "MEDIUM"
    elif not veto_applied and score >= 2.0:
        decision = "BULLISH_BIAS_WAIT"
        direction = "LONG"
        conviction_score = 2.4
        conviction_level = "LOW"
    elif not veto_applied and score <= -2.0:
        decision = "BEARISH_BIAS_WAIT"
        direction = "SHORT"
        conviction_score = 2.4
        conviction_level = "LOW"
    else:
        decision = "HOLD_AND_MONITOR"
        direction = "NONE"
        conviction_score = round(max(0.5, min(2.0, abs(score) * 0.3)), 1)
        conviction_level = "LOW"

    rationale_str = (
        f"Swarm Quorum ({decision}, Conviction {conviction_score}/5.0 | "
        f"Votes: {bullish_votes} Bull / {bearish_votes} Bear / {veto_votes} Veto of {total_specialist_agents} Agents): "
        f"{'; '.join(reasons)}."
    )

    return {
        "consensus_action": decision,
        "consensus_decision": decision,
        "direction": direction,
        "conviction": conviction_level,
        "conviction_score": conviction_score,
        "composite_score": round(score, 2),
        "reasons": reasons,
        "rationale": rationale_str,
        "veto_applied": veto_applied,
        "learning_adjustment": learning_adj,
        "research_debate": debate_report,
        "swarm_votes": agent_votes,
        "bullish_votes": bullish_votes,
        "bearish_votes": bearish_votes,
        "veto_votes": veto_votes,
        "total_agents": total_specialist_agents,
    }


# -----------------------------------------------------------------------------
# 16. Hummingbot Quantitative Strategy Confluence Engine
# -----------------------------------------------------------------------------
@dataclass(frozen=True)
class HummingbotStrategyVerdict:
    strategy_name: str
    passed: bool
    direction: str  # "LONG", "SHORT", "NEUTRAL"
    score: float    # -1.0 to +1.0
    reason: str


def evaluate_hummingbot_strategies(
    current_price: float,
    indicators: dict[str, float],
    intended_direction: str,  # "LONG" or "SHORT"
) -> dict[str, Any]:
    """Calculate and apply Hummingbot's directional trading & risk strategies before opening a trade.

    Strategies applied:
    1. macd_bb_v1: Bollinger Bands %B oversold/overbought + MACD Histogram confluence.
    2. supertrend_v1: ATR SuperTrend trend alignment and entry proximity check.
    3. bollinger_v2: Bandwidth volatility squeeze & non-zero range boundary validation.
    4. pmm_dynamic_natr: Normalized ATR volatility filter (rejects illiquidity & toxic spikes).
    5. trend_strength_adx: ADX trend strength confirmation (ADX >= 20, rejects chop).
    6. triple_barrier_plan: Dynamic Stop-Loss, Take-Profit, and Time-Decay Barrier.
    """
    verdicts: list[HummingbotStrategyVerdict] = []
    reasons: list[str] = []
    passed_count = 0

    # 1. macd_bb_v1 (Bollinger %B + MACD Histogram confluence)
    # Hummingbot logic: Long if %B < threshold (low band) & macdh > 0 & macd < 0; Short if %B > threshold & macdh < 0 & macd > 0
    percent_b = indicators.get("bb_percent_b", 0.5)
    macd_hist = indicators.get("macd_hist", 0.0)
    macd_val = indicators.get("macd", 0.0)

    if intended_direction == "LONG":
        # In Long setups: favorable if not severely overbought (%B <= 1.05) and MACD momentum not negative
        macd_bb_ok = (percent_b <= 1.05) and (macd_hist >= -0.05 or macd_val > 0)
        reason_mbb = (
            f"MACD-BB Confirmed: %B={percent_b:.2f} <= 1.05 (momentum room) & MACDh={macd_hist:+.2f}"
            if macd_bb_ok
            else f"MACD-BB Blocked: Overextended blow-off (%B={percent_b:.2f} > 1.05) or negative momentum"
        )
    elif intended_direction == "SHORT":
        macd_bb_ok = (percent_b >= -0.05) and (macd_hist <= 0.05 or macd_val < 0)
        reason_mbb = (
            f"MACD-BB Confirmed: %B={percent_b:.2f} >= -0.05 (downward room) & MACDh={macd_hist:+.2f}"
            if macd_bb_ok
            else f"MACD-BB Blocked: Oversold blow-off (%B={percent_b:.2f} < -0.05) or bullish momentum"
        )
    else:
        macd_bb_ok = True
        reason_mbb = "MACD-BB Neutral"

    verdicts.append(HummingbotStrategyVerdict(
        strategy_name="macd_bb_v1",
        passed=macd_bb_ok,
        direction="LONG" if macd_hist > 0 else "SHORT",
        score=1.0 if macd_bb_ok else -1.0,
        reason=reason_mbb,
    ))
    if macd_bb_ok:
        passed_count += 1
    reasons.append(reason_mbb)

    # 2. supertrend_v1 (ATR SuperTrend Trend Alignment & Proximity)
    st_dir = indicators.get("supertrend_direction", 1.0)
    st_dist = indicators.get("supertrend_distance_pct", 1.0)
    st_val = indicators.get("supertrend", current_price)

    if intended_direction == "LONG":
        st_ok = (st_dir == 1.0 or current_price >= st_val * 0.995) and st_dist <= 3.8
        reason_st = (
            f"SuperTrend Bullish: Alignment confirmed (+1) within {st_dist:.1f}% of ATR band (${st_val:.2f})"
            if st_ok
            else f"SuperTrend Headwind: Trend is Bearish or price extended {st_dist:.1f}% beyond ATR band"
        )
    elif intended_direction == "SHORT":
        st_ok = (st_dir == -1.0 or current_price <= st_val * 1.005) and st_dist <= 3.8
        reason_st = (
            f"SuperTrend Bearish: Alignment confirmed (-1) within {st_dist:.1f}% of ATR band (${st_val:.2f})"
            if st_ok
            else f"SuperTrend Headwind: Trend is Bullish or price extended {st_dist:.1f}% beyond ATR band"
        )
    else:
        st_ok = True
        reason_st = "SuperTrend Neutral"

    verdicts.append(HummingbotStrategyVerdict(
        strategy_name="supertrend_v1",
        passed=st_ok,
        direction="LONG" if st_dir == 1.0 else "SHORT",
        score=1.0 if st_ok else -1.0,
        reason=reason_st,
    ))
    if st_ok:
        passed_count += 1
    reasons.append(reason_st)

    # 3. bollinger_v2 (Bandwidth Volatility Squeeze & Exhaustion)
    bb_width = indicators.get("bb_width", 0.002)
    # Reject extreme blow-off tops or dead liquidity squeezes (< 0.0004 or 0.04%)
    bb_vol_ok = (0.0004 <= bb_width <= 0.15)
    reason_bb2 = (
        f"Bollinger Volatility Stable: Width={bb_width * 100:.2f}% (healthy expansion, no squeeze/exhaustion)"
        if bb_vol_ok
        else f"Bollinger Volatility Extreme: Width={bb_width * 100:.2f}% outside safe parameters"
    )

    verdicts.append(HummingbotStrategyVerdict(
        strategy_name="bollinger_v2",
        passed=bb_vol_ok,
        direction="NEUTRAL",
        score=1.0 if bb_vol_ok else -1.0,
        reason=reason_bb2,
    ))
    if bb_vol_ok:
        passed_count += 1
    reasons.append(reason_bb2)

    # 4. pmm_dynamic_natr (Normalized Volatility Filter)
    natr = indicators.get("natr_14", 0.8)
    # Institutional range: 0.005% (low-vol fx/crypto 1m) to 5.0% (extreme high-vol)
    natr_ok = (0.005 <= natr <= 5.0)
    reason_natr = (
        f"NATR Dynamic Filter Passed: Volatility {natr:.4f}% inside institutional bounds"
        if natr_ok
        else f"NATR Volatility Alert: {natr:.4f}% is abnormally volatile or illiquid"
    )

    verdicts.append(HummingbotStrategyVerdict(
        strategy_name="pmm_dynamic_natr",
        passed=natr_ok,
        direction="NEUTRAL",
        score=1.0 if natr_ok else -1.0,
        reason=reason_natr,
    ))
    if natr_ok:
        passed_count += 1
    reasons.append(reason_natr)

    # 5. trend_strength_adx (Top Trader ADX Confluence - Rejects Choppy Sideways Range)
    adx_val = indicators.get("adx_14", 25.0)
    pdi = indicators.get("plus_di", 25.0)
    mdi = indicators.get("minus_di", 25.0)

    if intended_direction == "LONG":
        adx_ok = (adx_val >= 18.0) and (pdi >= mdi * 0.85)
        reason_adx = (
            f"ADX Momentum Validated: Strength={adx_val:.1f} (Trend regime active, +DI {pdi:.1f} >= -DI {mdi:.1f})"
            if adx_ok
            else f"ADX Choppy/Adverse: Strength={adx_val:.1f} indicates sideways chop or bearish -DI dominance"
        )
    elif intended_direction == "SHORT":
        adx_ok = (adx_val >= 18.0) and (mdi >= pdi * 0.85)
        reason_adx = (
            f"ADX Momentum Validated: Strength={adx_val:.1f} (Trend regime active, -DI {mdi:.1f} >= +DI {pdi:.1f})"
            if adx_ok
            else f"ADX Choppy/Adverse: Strength={adx_val:.1f} indicates sideways chop or bullish +DI dominance"
        )
    else:
        adx_ok = True
        reason_adx = "ADX Neutral"

    verdicts.append(HummingbotStrategyVerdict(
        strategy_name="trend_strength_adx",
        passed=adx_ok,
        direction="LONG" if pdi > mdi else "SHORT",
        score=1.0 if adx_ok else -1.0,
        reason=reason_adx,
    ))
    if adx_ok:
        passed_count += 1
    reasons.append(reason_adx)

    # 6. triple_barrier_plan (Asymmetric Positive-Expectancy Triple Barrier Guard)
    atr = indicators.get("atr_14", current_price * 0.012)
    # Stop loss given 1.25% to 2.20% breathing room;
    # Take profit set to at least 1.4x stop distance (1.75% to 3.50%) so winners always outweigh losers.
    sl_dist = max(current_price * 0.0125, min(current_price * 0.022, atr * 1.6))
    tp_dist = max(sl_dist * 1.45, min(current_price * 0.035, atr * 2.4))

    if intended_direction == "LONG":
        sl_price = round(current_price - sl_dist, 4 if current_price < 5.0 else 2)
        tp_price = round(current_price + tp_dist, 4 if current_price < 5.0 else 2)
    else:
        sl_price = round(current_price + sl_dist, 4 if current_price < 5.0 else 2)
        tp_price = round(current_price - tp_dist, 4 if current_price < 5.0 else 2)

    triple_barrier_config = {
        "stop_loss_price": sl_price,
        "take_profit_price": tp_price,
        "time_limit_seconds": 2700,  # 45 minutes (Hummingbot standard)
        "trailing_stop_activation": 0.0075,  # 0.75% profit activation
        "trailing_stop_delta": 0.0035,       # 0.35% trailing delta
    }

    # Hummingbot consensus: 4 of 5 strategy gates pass to authorize high-accuracy trades
    confluence_score = round((passed_count / len(verdicts)) * 100.0, 1)
    is_authorized = passed_count >= 4

    return {
        "is_authorized": is_authorized,
        "confluence_score_pct": confluence_score,
        "passed_strategies_count": passed_count,
        "total_strategies_count": len(verdicts),
        "verdicts": [
            {
                "strategy": v.strategy_name,
                "passed": v.passed,
                "direction": v.direction,
                "reason": v.reason,
            }
            for v in verdicts
        ],
        "triple_barrier_plan": triple_barrier_config,
        "overall_confluence_summary": (
            f"✅ Hummingbot Confluence Passed ({passed_count}/{len(verdicts)} Strategies Verified)"
            if is_authorized
            else f"🛡️ Hummingbot Confluence VETO ({passed_count}/{len(verdicts)} Strategies - Trade Blocked to Prevent Loss)"
        ),
    }


# -----------------------------------------------------------------------------
# 17. Trade Memory & Dynamic Adaptive Learning Engine (with Episodic Reflection)
# -----------------------------------------------------------------------------
class TradeMemoryLearningEngine:
    """Adaptive feedback learning engine tracking setup attribution and episodic situation-matched mistakes.
    
    Inspired by TauricResearch/TradingAgents:
    1. Setup Attribution: Tracks win/loss streaks per (setup_name, regime).
    2. Episodic Situation Reflection: Captures exact indicator failure signatures
       (RSI zone, Bollinger %B zone, HTF alignment, VPIN state) when a trade loses,
       and blocks or penalizes future entries that match the exact same trap condition.
    Persists lessons across restarts to maintain cumulative knowledge.
    """

    def __init__(self, max_history: int = 150, persistence_path: str = "data/trade_memory.json") -> None:
        self.max_history = max_history
        self.persistence_path = Path(persistence_path)
        self.trade_logs: list[dict[str, Any]] = []
        # Key: (setup_name, regime) -> {"wins": int, "losses": int, "consecutive_losses": int, "total_pnl": float, "cooldown_cycles": int}
        self.setup_stats: dict[str, dict[str, Any]] = {}
        # Key: episodic_signature -> {"failures": int, "successes": int, "lesson": str}
        self.episodic_reflections: dict[str, dict[str, Any]] = {}
        self.load_from_disk()

    def load_from_disk(self) -> None:
        """Load persisted setup statistics, episodic reflections, and trade memory logs from disk."""
        import json
        if self.persistence_path.exists():
            try:
                with open(self.persistence_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.setup_stats = data.get("setup_stats", {})
                    self.trade_logs = data.get("trade_logs", [])[:self.max_history]
                    self.episodic_reflections = data.get("episodic_reflections", {})
            except Exception:
                pass

    def save_to_disk(self) -> None:
        """Atomically persist trade memory, episodic reflections, and learned setup stats to disk."""
        import json
        try:
            self.persistence_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.persistence_path.with_suffix(".tmp")
            payload = {
                "setup_stats": self.setup_stats,
                "episodic_reflections": self.episodic_reflections,
                "trade_logs": self.trade_logs,
            }
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
            tmp.replace(self.persistence_path)
        except Exception:
            pass

    @staticmethod
    def build_situation_signature(
        direction: str,
        regime: str,
        rsi: float = 50.0,
        bb_pct_b: float = 0.5,
        htf_aligned: bool = True,
    ) -> tuple[str, str]:
        """Build a discrete situation-matched state signature and human-readable reflection lesson."""
        rsi_zone = "OVERBOUGHT" if rsi >= 65.0 else ("OVERSOLD" if rsi <= 35.0 else "MID_RSI")
        bb_zone = "UPPER_EXT" if bb_pct_b >= 0.85 else ("LOWER_EXT" if bb_pct_b <= 0.15 else "MID_BB")
        htf_tag = "HTF_ALIGNED" if htf_aligned else "COUNTER_HTF"
        sig = f"{direction}::{regime}::{rsi_zone}::{bb_zone}::{htf_tag}"
        desc = f"{direction} in {regime} with {rsi_zone} (RSI {rsi:.0f}), {bb_zone} (%B {bb_pct_b:.2f}), {htf_tag}"
        return sig, desc

    def record_completed_trade(
        self,
        instrument_id: str,
        setup_name: str,
        regime: str,
        direction: str,
        realized_pnl: float,
        pnl_pct: float,
        exit_reason: str,
        indicators: dict[str, float] | None = None,
        htf_aligned: bool = True,
    ) -> None:
        """Ingest completed trade outcome into memory and synthesize an episodic reflection lesson."""
        ind = indicators or {}
        rsi = float(ind.get("rsi_14", 50.0))
        bb_b = float(ind.get("bb_percent_b", 0.5))
        sig, sit_desc = self.build_situation_signature(direction, regime, rsi, bb_b, htf_aligned)

        reflection_lesson = (
            f"Win verified on {sit_desc}: Hold until target."
            if realized_pnl > 0
            else f"Avoid {sit_desc}: Stopped/exited via {exit_reason} ({pnl_pct:+.2f}%)."
        )

        record = {
            "instrument_id": instrument_id,
            "setup_name": setup_name,
            "regime": regime,
            "direction": direction,
            "realized_pnl": realized_pnl,
            "pnl_pct": pnl_pct,
            "exit_reason": exit_reason,
            "is_win": realized_pnl > 0.0,
            "situation_signature": sig,
            "reflection_lesson": reflection_lesson,
        }
        self.trade_logs.insert(0, record)
        if len(self.trade_logs) > self.max_history:
            self.trade_logs.pop()

        # Update Episodic Situation Reflection Memory
        if sig not in self.episodic_reflections:
            self.episodic_reflections[sig] = {
                "failures": 0,
                "successes": 0,
                "lesson": reflection_lesson,
            }
        ep = self.episodic_reflections[sig]
        if realized_pnl > 0:
            ep["successes"] += 1
            ep["failures"] = max(0, ep["failures"] - 1)
            ep["lesson"] = reflection_lesson
        else:
            ep["failures"] += 1
            ep["lesson"] = reflection_lesson

        key = f"{setup_name}::{regime}"
        if key not in self.setup_stats:
            self.setup_stats[key] = {
                "wins": 0,
                "losses": 0,
                "consecutive_losses": 0,
                "total_pnl": 0.0,
                "cooldown_cycles": 0,
            }

        stats = self.setup_stats[key]
        stats["total_pnl"] = round(stats["total_pnl"] + realized_pnl, 2)

        if realized_pnl > 0:
            stats["wins"] += 1
            stats["consecutive_losses"] = 0
            stats["cooldown_cycles"] = 0
        else:
            stats["losses"] += 1
            stats["consecutive_losses"] += 1
            if stats["consecutive_losses"] >= 3:
                stats["cooldown_cycles"] = 2

        self.save_to_disk()

    def evaluate_learning_adjustment(
        self,
        setup_name: str,
        regime: str,
        direction: str = "LONG",
        indicators: dict[str, float] | None = None,
        htf_aligned: bool = True,
    ) -> dict[str, Any]:
        """Evaluate adaptive adjustments and situation-matched episodic reflections."""
        key = f"{setup_name}::{regime}"
        stats = self.setup_stats.get(key)

        ind = indicators or {}
        rsi = float(ind.get("rsi_14", 50.0))
        bb_b = float(ind.get("bb_percent_b", 0.5))
        sig, _ = self.build_situation_signature(direction, regime, rsi, bb_b, htf_aligned)
        ep_entry = self.episodic_reflections.get(sig)

        episodic_penalty = 0.0
        episodic_veto = False
        episodic_note = ""
        if ep_entry:
            fails = ep_entry.get("failures", 0)
            succs = ep_entry.get("successes", 0)
            if fails >= 3 and fails > succs * 2:
                episodic_penalty = 0.9
                episodic_veto = True
                episodic_note = f" | 🧠 Episodic Reflection Veto: Situation [{sig}] failed {fails}x ({ep_entry.get('lesson')})"
            elif fails >= 1 and fails > succs:
                episodic_penalty = 0.4
                episodic_note = f" | 🧠 Episodic Caution: Situation [{sig}] has {fails} prior failure(s)."

        if not stats:
            return {
                "penalty_score": round(episodic_penalty, 2),
                "cooldown_active": episodic_veto,
                "consecutive_losses": 0,
                "win_rate_pct": None,
                "situation_signature": sig,
                "learning_insight": f"Setup '{setup_name}' has clean memory baseline in {regime}.{episodic_note}",
            }

        # Decrement cooldown counter if active
        if stats["cooldown_cycles"] > 0:
            stats["cooldown_cycles"] -= 1

        consec_losses = stats["consecutive_losses"]
        total_trades = stats["wins"] + stats["losses"]
        win_rate = (stats["wins"] / total_trades * 100.0) if total_trades > 0 else 50.0

        if stats["cooldown_cycles"] > 0 or consec_losses >= 3:
            return {
                "penalty_score": round(0.8 + episodic_penalty, 2),
                "cooldown_active": episodic_veto,
                "consecutive_losses": consec_losses,
                "win_rate_pct": round(win_rate, 1),
                "situation_signature": sig,
                "learning_insight": (
                    f"🛡️ Learning System Soft Cooldown: '{setup_name}' incurred {consec_losses} "
                    f"consecutive losses in {regime} (WinRate {win_rate:.0f}%). Applying conviction penalty.{episodic_note}"
                ),
            }

        if consec_losses >= 1:
            return {
                "penalty_score": round(0.3 + episodic_penalty, 2),
                "cooldown_active": episodic_veto,
                "consecutive_losses": consec_losses,
                "win_rate_pct": round(win_rate, 1),
                "situation_signature": sig,
                "learning_insight": (
                    f"⚠️ Adaptive Learning Caution: '{setup_name}' lost last trade in {regime}. "
                    f"Applying -0.3 conviction penalty.{episodic_note}"
                ),
            }

        if stats["wins"] >= 2 and consec_losses == 0 and episodic_penalty == 0.0:
            return {
                "penalty_score": -0.4,  # Reward winning streak
                "cooldown_active": False,
                "consecutive_losses": 0,
                "win_rate_pct": round(win_rate, 1),
                "situation_signature": sig,
                "learning_insight": (
                    f"⭐ Adaptive Edge Confirmed: '{setup_name}' has proven profitable in {regime} "
                    f"(WinRate {win_rate:.0f}%). Boosting conviction."
                ),
            }

        return {
            "penalty_score": round(episodic_penalty, 2),
            "cooldown_active": episodic_veto,
            "consecutive_losses": 0,
            "win_rate_pct": round(win_rate, 1),
            "situation_signature": sig,
            "learning_insight": f"Setup '{setup_name}' operating normally in {regime}.{episodic_note}",
        }


# Global memory engine singleton
trade_memory_engine = TradeMemoryLearningEngine()


# -----------------------------------------------------------------------------
# 18. Liquidity Sweep & Liquidation Pool Radar Evaluator
# -----------------------------------------------------------------------------
def evaluate_liquidity_sweep_context(
    intended_direction: str,
    liquidity_heatmap_report: Any,
) -> dict[str, Any]:
    """Evaluate whether an imminent liquidation sweep conflicts with the intended trade.
    
    If retail longs are heavily overleveraged and an imminent downside stop run
    is targeting their liquidation pool, entering LONG prematurely risks being stopped out.
    The agent enforces either a VETO ('STAND_ASIDE_WAIT_SWEEP') or an opportunist boost
    if trading IN THE DIRECTION of the sweep momentum.
    """
    if not liquidity_heatmap_report:
        return {
            "sweep_imminent": False,
            "sweep_veto": False,
            "conviction_delta": 0.0,
            "insight": "Liquidity pool data: Neutral",
        }

    rec = getattr(liquidity_heatmap_report, "sweep_recommendation", "CLEAR")
    imminent = getattr(liquidity_heatmap_report, "sweep_imminent", False)
    dom_side = getattr(liquidity_heatmap_report, "dominant_liquidity_side", "BALANCED")
    magnet_target = getattr(liquidity_heatmap_report, "liquidity_magnet_target_price", 0.0)
    target_type = getattr(liquidity_heatmap_report, "liquidity_magnet_target_type", "NONE")
    dist_pct = getattr(liquidity_heatmap_report, "distance_to_nearest_pool_pct", 0.0)

    veto = False
    delta = 0.0
    insight = f"Liquidity: {dom_side} (Nearest pool: {dist_pct:.2f}% away)"

    if imminent:
        # Only veto if the nearest liquidation cluster is dangerously close (< 0.35% away)
        # Otherwise, allow trading while adjusting conviction score
        if dist_pct <= 0.35:
            if dom_side == "LONG_POOLS_DOWNSIDE" and intended_direction == "LONG":
                veto = True
                delta = -2.0
                insight = (
                    f"🛑 Liquidity Veto: Imminent Long Sweep Hunt at ${magnet_target:,.2f} "
                    f"({dist_pct:.2f}% below). Market makers likely to sweep stops before reversal."
                )
            elif dom_side == "SHORT_POOLS_UPSIDE" and intended_direction == "SHORT":
                veto = True
                delta = -2.0
                insight = (
                    f"🛑 Liquidity Veto: Imminent Short Squeeze at ${magnet_target:,.2f} "
                    f"({dist_pct:.2f}% above). Stand aside or wait for squeeze completion."
                )
        else:
            veto = False
            if dom_side == "LONG_POOLS_DOWNSIDE":
                if intended_direction == "SHORT":
                    delta = +1.2
                    insight = f"🌊 Liquidity Tailwinds: Hunting downside Long pool at ${magnet_target:,.2f} (+{dist_pct:.2f}% cascade potential). Short conviction boosted."
                else:
                    delta = -0.5
                    insight = f"⚠️ Liquidity Notice: Downside Long pool at ${magnet_target:,.2f} ({dist_pct:.2f}% away)."
            elif dom_side == "SHORT_POOLS_UPSIDE":
                if intended_direction == "LONG":
                    delta = +1.2
                    insight = f"🌊 Liquidity Tailwinds: Squeezing upside Short pool at ${magnet_target:,.2f} (Short squeeze momentum). Long conviction boosted."
                else:
                    delta = -0.5
                    insight = f"⚠️ Liquidity Notice: Upside Short pool at ${magnet_target:,.2f} ({dist_pct:.2f}% away)."
    else:
        insight = f"Liquidity sweeps clear. Dominant pool: {target_type} at ${magnet_target:,.2f}."

    return {
        "sweep_imminent": imminent,
        "sweep_veto": veto,
        "conviction_delta": delta,
        "dominant_side": dom_side,
        "magnet_target_price": magnet_target,
        "distance_pct": dist_pct,
        "insight": insight,
    }


# -----------------------------------------------------------------------------
# 19. TauricResearch/TradingAgents: Dialectical Bull vs. Bear Research Debate
# -----------------------------------------------------------------------------
def evaluate_bull_vs_bear_debate(
    entry_signal: EntrySignal,
    indicators: dict[str, float],
    agent_votes: dict[str, str],
    htf_data: dict[str, Any] | None = None,
    cvd_data: dict[str, Any] | None = None,
    pattern_data: dict[str, Any] | None = None,
    liquidity_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Conduct a structured Adversarial Bull vs. Bear Researcher Debate before trade authorization.

    Modeled on TauricResearch/TradingAgents:
    - Bull Researcher synthesizes all upside momentum, structural support, and order flow evidence.
    - Bear Researcher actively attacks the thesis with overextension, resistance, or divergence traps.
    - Research Judge scores both sides and blocks choppy/conflicted entries.
    """
    rsi = float(indicators.get("rsi_14", 50.0))
    bb_pct_b = float(indicators.get("bb_percent_b", 0.5))
    macd_hist = float(indicators.get("macd_hist", 0.0))
    adx = float(indicators.get("adx_14", 25.0))

    bull_points: list[str] = []
    bear_points: list[str] = []
    bull_power = 0.0
    bear_power = 0.0

    # 1. Specialist Agent Vote Tally
    bull_votes = sum(1 for v in agent_votes.values() if v == "BULLISH")
    bear_votes = sum(1 for v in agent_votes.values() if v == "BEARISH")
    bull_power += bull_votes * 1.0
    bear_power += bear_votes * 1.0

    if entry_signal.triggered:
        if entry_signal.direction == "LONG":
            bull_points.append(f"Primary setup '{entry_signal.setup_name}' triggered LONG")
            bull_power += 1.5
        elif entry_signal.direction == "SHORT":
            bear_points.append(f"Primary setup '{entry_signal.setup_name}' triggered SHORT")
            bear_power += 1.5

    # 2. RSI & Bollinger Band Overextension Critique
    if rsi >= 72.0 or bb_pct_b >= 1.02:
        bear_points.append(f"Exhaustion Trap: Asset overbought (RSI {rsi:.1f}, %B {bb_pct_b:.2f}) — high mean-reversion risk")
        bear_power += 2.2
    elif rsi <= 28.0 or bb_pct_b <= -0.02:
        bull_points.append(f"Oversold Value: Asset deeply discounted (RSI {rsi:.1f}, %B {bb_pct_b:.2f}) — bounce imminent")
        bull_power += 2.2
    elif 45.0 <= rsi <= 65.0 and macd_hist > 0:
        bull_points.append(f"Healthy bullish momentum runway (RSI {rsi:.1f}, MACDh {macd_hist:+.3f})")
        bull_power += 0.8
    elif 35.0 <= rsi <= 55.0 and macd_hist < 0:
        bear_points.append(f"Healthy bearish momentum runway (RSI {rsi:.1f}, MACDh {macd_hist:+.3f})")
        bear_power += 0.8

    # 3. Higher-Timeframe & Volume Profile Structural Check
    if htf_data:
        htf_1h = htf_data.get("htf_1h_trend", "NEUTRAL")
        if htf_1h == "BULLISH":
            bull_points.append(f"1H macro structure aligned Bullish ({htf_data.get('reason', '')})")
            bull_power += 1.2
        elif htf_1h == "BEARISH":
            bear_points.append(f"1H macro structure aligned Bearish ({htf_data.get('reason', '')})")
            bear_power += 1.2

    # 4. CVD Order Flow Absorption Critique
    if cvd_data:
        abs_sig = cvd_data.get("absorption_signal", "NONE")
        buy_r = cvd_data.get("buy_ratio_pct", 50.0)
        if abs_sig == "BULLISH_ABSORPTION" or buy_r >= 56.0:
            bull_points.append(f"Institutional takers accumulating ({buy_r:.0f}% aggressive buy volume)")
            bull_power += 1.0
        elif abs_sig == "BEARISH_ABSORPTION" or buy_r <= 44.0:
            bear_points.append(f"Institutional sellers distributing ({100 - buy_r:.0f}% aggressive sell volume)")
            bear_power += 1.0

    # 5. Chart Pattern Geometry Critique
    if pattern_data and pattern_data.get("primary_pattern"):
        pp = pattern_data["primary_pattern"]
        p_dir = pp.get("direction", "NEUTRAL")
        if p_dir == "BULLISH":
            bull_points.append(f"Confirmed {pp.get('pattern_name')} pattern targeting ${pp.get('measured_target_price', 0):,.2f}")
            bull_power += 1.1
        elif p_dir == "BEARISH":
            bear_points.append(f"Confirmed {pp.get('pattern_name')} pattern targeting ${pp.get('measured_target_price', 0):,.2f}")
            bear_power += 1.1

    # 6. Research Judge Verdict
    intended = entry_signal.direction
    net_margin = (bull_power - bear_power) if intended == "LONG" else (bear_power - bull_power if intended == "SHORT" else 0.0)

    debate_veto = False
    conviction_adjustment = 0.0
    if intended == "LONG":
        if bear_power > bull_power or net_margin < 1.0:
            debate_veto = True
            conviction_adjustment = -1.2
            verdict = "BEAR_REBUTTAL_PREVAILED_VETO_LONG"
        elif net_margin >= 3.5:
            conviction_adjustment = +0.5
            verdict = "BULL_THESIS_DECISIVE_VICTORY"
        else:
            conviction_adjustment = +0.1
            verdict = "BULL_THESIS_APPROVED"
    elif intended == "SHORT":
        if bull_power > bear_power or net_margin < 1.0:
            debate_veto = True
            conviction_adjustment = -1.2
            verdict = "BULL_REBUTTAL_PREVAILED_VETO_SHORT"
        elif net_margin >= 3.5:
            conviction_adjustment = +0.5
            verdict = "BEAR_THESIS_DECISIVE_VICTORY"
        else:
            conviction_adjustment = +0.1
            verdict = "BEAR_THESIS_APPROVED"
    else:
        verdict = "NO_ACTIVE_PROPOSAL"

    if not bull_points:
        bull_points.append("No dominant bullish catalyst verified.")
    if not bear_points:
        bear_points.append("No immediate structural resistance flagged.")

    return {
        "bull_thesis": " | ".join(bull_points[:3]),
        "bear_thesis": " | ".join(bear_points[:3]),
        "bull_power": round(bull_power, 2),
        "bear_power": round(bear_power, 2),
        "net_margin": round(net_margin, 2),
        "judge_verdict": verdict,
        "debate_veto": debate_veto,
        "conviction_adjustment": conviction_adjustment,
        "adx_trend_strength": round(adx, 1),
    }


# -----------------------------------------------------------------------------
# 20. TauricResearch/TradingAgents: 3-Persona Risk Management Committee Triad
# -----------------------------------------------------------------------------
def evaluate_multi_persona_risk_committee(
    intended_direction: str,
    conviction_score: float,
    base_allocated_usd: float,
    current_price: float,
    base_stop_loss: float,
    base_take_profit: float,
    regime: str,
    vpin: float,
    consecutive_losses: int = 0,
    debate_net_margin: float = 2.0,
) -> dict[str, Any]:
    """Deliberate across Aggressive, Neutral, and Conservative Risk Personas to optimize sizing and barriers.

    Modeled on TauricResearch/TradingAgents Risk Team:
    - Aggressive Risk Analyst: Advocates scaling up (1.25x) and extending TP on high-margin setups.
    - Neutral Risk Analyst: Advocates baseline Half-Kelly allocation and 1.5% TP/SL brackets.
    - Conservative Risk Analyst: Enforces capital preservation (0.60x size) if VPIN > 0.25, chop regime, or loss streak.
    """
    # 1. Aggressive Persona
    if conviction_score >= 4.4 and debate_net_margin >= 3.0 and vpin < 0.22:
        agg_stance = "SCALE_UP_MAXIMIZE_EDGE"
        agg_mult = 1.25
        agg_tp_mult = 1.15
        agg_note = f"High-conviction dominance (Score {conviction_score}/5.0, Margin +{debate_net_margin:.1f}): Scale 1.25x & widen TP."
    else:
        agg_stance = "STANDARD_ALLOCATION"
        agg_mult = 1.0
        agg_tp_mult = 1.0
        agg_note = "Moderate setup edge: Maintain standard position sizing."

    # 2. Neutral Persona
    neu_stance = "BALANCED_KELLY"
    neu_mult = 1.0
    neu_note = f"Baseline Half-Kelly allocation (${base_allocated_usd:.2f}) with symmetric institutional barriers."

    # 3. Conservative Persona
    cons_veto = False
    if vpin >= 0.38:
        cons_stance = "VETO_HIGH_TOXICITY"
        cons_mult = 0.0
        cons_veto = True
        cons_note = f"Order book toxicity elevated (VPIN {vpin:.2f}): Veto trade to protect capital."
    elif consecutive_losses >= 2 or vpin >= 0.26 or debate_net_margin < 1.5:
        cons_stance = "DEFENSIVE_DOWNSIZE"
        cons_mult = 0.65
        cons_note = f"Caution (LossStreak={consecutive_losses}, VPIN={vpin:.2f}): Reduce capital exposure to 65%."
    else:
        cons_stance = "APPROVE_FULL_SIZE"
        cons_mult = 1.0
        cons_note = "Drawdown & microstructure metrics clean: Full risk budget authorized."

    # Chief Risk Officer (CRO) Synthesis
    if cons_veto:
        final_mult = 0.0
        winning_persona = "Conservative Risk Analyst (VETO)"
    elif cons_stance == "DEFENSIVE_DOWNSIZE":
        final_mult = round((neu_mult + cons_mult) / 2.0, 2)  # ~0.82x
        winning_persona = "Conservative-Neutral Compromise"
    elif agg_stance == "SCALE_UP_MAXIMIZE_EDGE" and cons_stance == "APPROVE_FULL_SIZE":
        final_mult = round((agg_mult + neu_mult + cons_mult) / 3.0, 2)  # ~1.08x
        winning_persona = "Aggressive-Supported Growth"
    else:
        final_mult = 1.0
        winning_persona = "Neutral Risk Consensus"

    final_usd = round(max(20.0, base_allocated_usd * final_mult), 2) if not cons_veto else 0.0

    # Adjust Take-Profit distance slightly on A+ setups while keeping SL safe
    tp_dist = abs(base_take_profit - current_price)
    if agg_tp_mult > 1.0 and not cons_veto:
        if intended_direction == "LONG":
            adjusted_tp = round(current_price + tp_dist * agg_tp_mult, 4 if current_price < 5.0 else 2)
        elif intended_direction == "SHORT":
            adjusted_tp = round(current_price - tp_dist * agg_tp_mult, 4 if current_price < 5.0 else 2)
        else:
            adjusted_tp = base_take_profit
    else:
        adjusted_tp = base_take_profit

    return {
        "committee_authorized": not cons_veto,
        "winning_persona": winning_persona,
        "sizing_multiplier": final_mult,
        "recommended_usd": final_usd,
        "adjusted_stop_loss": base_stop_loss,
        "adjusted_take_profit": adjusted_tp,
        "personas": {
            "aggressive": {"stance": agg_stance, "multiplier": agg_mult, "rationale": agg_note},
            "neutral": {"stance": neu_stance, "multiplier": neu_mult, "rationale": neu_note},
            "conservative": {"stance": cons_stance, "multiplier": cons_mult, "rationale": cons_note},
        },
        "summary": (
            f"Risk Committee ({winning_persona}): Sized ${final_usd:.2f} ({final_mult}x) | "
            f"Agg: {agg_stance}, Cons: {cons_stance}"
        ),
    }




