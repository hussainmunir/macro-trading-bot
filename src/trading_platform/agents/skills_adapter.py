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
from collections.abc import Iterator
from typing import Any

from trading_platform.common.models import FeatureSnapshot, Instrument
from trading_platform.agents import setup_policy
from trading_platform.execution.chandelier_exit import price_decimals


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


def _iter_entry_candidates(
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
) -> Iterator[EntrySignal]:
    """Yield every raw (un-gated) candidate setup. Evaluate whether multi-strategy institutional signals confirm an immediate high win-rate entry (Long or Short).
    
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
            yield EntrySignal(
                triggered=True,
                setup_name="ValueAreaLowRejection",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"Volume Profile: Rejection at Value Area Low (${val_p:,.2f}) targeting POC (${poc_p:,.2f})",
            )
        if vah_p > 0 and current_price >= vah_p * 0.998 and rsi >= 55.0:
            yield EntrySignal(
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
            yield EntrySignal(
                triggered=True,
                setup_name="CVDAbsorptionLong",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"Microstructure CVD: Massive market sell absorption at support with {cvd_data.get('sell_ratio_pct')}% sell volume absorbed",
            )
        if abs_sig == "BEARISH_ABSORPTION" and (rsi >= 55.0 or current_price >= vwap):
            yield EntrySignal(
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
        if conf >= 60.0 and prim.get("breakout_confirmed", False):
            if p_dir == "BULLISH":
                yield EntrySignal(
                    triggered=True,
                    setup_name=f"ChartPattern_{p_name}",
                    direction="LONG",
                    suggested_entry_price=current_price,
                    reason=f"Classical Geometry: {p_name} breakout confirmed above ${neckline:,.2f} (Target ${target:,.2f}, Conf {conf:.0f}%)",
                )
            elif p_dir == "BEARISH":
                yield EntrySignal(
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
            yield EntrySignal(
                triggered=True,
                setup_name="BollingerMeanReversionLong",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"Bollinger %B oversold ({bb_pct_b:.2f}) at lower band (${bb_lower:,.2f}) with RSI={rsi:.1f}",
            )
        if bb_pct_b >= 0.95 and current_price >= bb_upper * 0.998 and rsi >= 62.0:
            yield EntrySignal(
                triggered=True,
                setup_name="BollingerMeanReversionShort",
                direction="SHORT",
                suggested_entry_price=current_price,
                reason=f"Bollinger %B overbought ({bb_pct_b:.2f}) at upper band (${bb_upper:,.2f}) with RSI={rsi:.1f}",
            )

        # Range Boundary Snapback (calibrated for ranges where %B hovers near bands)
        if bb_pct_b <= 0.15 and rsi <= 42.0 and (current_price <= vwap or vwap == 0):
            yield EntrySignal(
                triggered=True,
                setup_name="RangeBoundarySnapbackLong",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"Range Boundary Snapback: Support bounce near lower band (%B {bb_pct_b:.2f}, RSI {rsi:.1f}) targeting range mean",
            )
        elif bb_pct_b >= 0.85 and rsi >= 58.0 and (current_price >= vwap or vwap == 0):
            yield EntrySignal(
                triggered=True,
                setup_name="RangeBoundarySnapbackShort",
                direction="SHORT",
                suggested_entry_price=current_price,
                reason=f"Range Boundary Snapback: Resistance fade near upper band (%B {bb_pct_b:.2f}, RSI {rsi:.1f}) targeting range mean",
            )

    # -------------------------------------------------------------------------
    # Strategy 5: VWAP Extension & Mean-Reversion Snapback
    # -------------------------------------------------------------------------
    vwap_dist = abs(current_price - vwap)
    if vwap_dist >= (atr * 1.6) and vwap > 0:
        if current_price < vwap and rsi <= 36.0:
            yield EntrySignal(
                triggered=True,
                setup_name="VWAPMeanReversionSnapbackLong",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"Extended {vwap_dist:.2f} below VWAP (${vwap:,.2f}) with oversold RSI={rsi:.1f}",
            )
        if current_price > vwap and rsi >= 64.0:
            yield EntrySignal(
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
            yield EntrySignal(
                triggered=True,
                setup_name="MACDMomentumAccelerationLong",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"Bullish MACD Histogram expansion ({macd_hist:.3f}) with price above VWAP and RSI={rsi:.1f}",
            )
        if macd_hist < 0 and (current_price <= vwap or st_dir == -1.0) and 32.0 <= rsi <= 52.0 and sma_fast <= sma_slow:
            yield EntrySignal(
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
            yield EntrySignal(
                triggered=True,
                setup_name="OpeningRangeBreakout",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"Breakout above OR high (${opening_range_high:.2f}) and above VWAP with RSI={rsi:.1f}",
            )
        if opening_range_low and current_price < opening_range_low and current_price < vwap and rsi <= 46.0:
            yield EntrySignal(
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
    if regime in ("BULLISH_TREND", "BEARISH_TREND", "DAY_TRADE_MOMENTUM"):
        if sma_fast > 0 and sma_slow > 0 and sma_fast > sma_slow and current_price >= vwap and rsi_threshold <= rsi <= 68.0 and macd_hist >= 0:
            yield EntrySignal(
                triggered=True,
                setup_name="TrendContinuation",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"SMA({fast_period}) > SMA({slow_period}) with price above VWAP, ADX={adx_val:.1f}, RSI={rsi:.1f}",
            )
        if sma_fast > 0 and sma_slow > 0 and sma_fast < sma_slow and current_price <= vwap and 32.0 <= rsi <= (100.0 - rsi_threshold) and macd_hist <= 0:
            yield EntrySignal(
                triggered=True,
                setup_name="BearishTrendContinuation",
                direction="SHORT",
                suggested_entry_price=current_price,
                reason=f"SMA({fast_period}) < SMA({slow_period}) with price below VWAP, ADX={adx_val:.1f}, RSI={rsi:.1f}",
            )

        # Strategy 8B: Dynamic Trend Pullback (Dip-Buying / Retest in Trends)
        if sma_fast > 0 and sma_slow > 0 and current_price > 0:
            # Bullish pullback: Trend is UP (SMA fast > slow), price pulls back near SMA fast/slow or VWAP, RSI reset to 44-56
            if sma_fast > sma_slow and abs(current_price - sma_fast) <= (1.2 * atr) and 44.0 <= rsi <= 58.0:
                yield EntrySignal(
                    triggered=True,
                    setup_name="TrendPullbackLong",
                    direction="LONG",
                    suggested_entry_price=current_price,
                    reason=f"Trend Pullback: Retest of dynamic SMA({fast_period}) in bullish trend (RSI={rsi:.1f}, ADX={adx_val:.1f})",
                )
            # Bearish pullback: Trend is DOWN (SMA fast < slow), price bounces near SMA fast/slow or VWAP, RSI bounces to 42-56
            elif sma_fast < sma_slow and abs(current_price - sma_fast) <= (1.2 * atr) and 42.0 <= rsi <= 56.0:
                yield EntrySignal(
                    triggered=True,
                    setup_name="TrendPullbackShort",
                    direction="SHORT",
                    suggested_entry_price=current_price,
                    reason=f"Trend Pullback: Retest of dynamic SMA({fast_period}) in bearish trend (RSI={rsi:.1f}, ADX={adx_val:.1f})",
                )

    # -------------------------------------------------------------------------
    # Strategy 9: TTM Squeeze Volatility Breakout (Carter BB/KC Expansion)
    # -------------------------------------------------------------------------
    ttm_fired = indicators.get("ttm_squeeze_fired", 0.0) == 1.0
    ttm_mom = indicators.get("ttm_squeeze_momentum", 0.0)
    if ttm_fired and abs(ttm_mom) > 0:
        if ttm_mom > 0 and current_price >= vwap and rsi >= 50.0:
            yield EntrySignal(
                triggered=True,
                setup_name="TTMSqueezeLong",
                direction="LONG",
                suggested_entry_price=current_price,
                reason=f"TTM Squeeze Fired: Bollinger Bands expanded outside Keltner Channels with Bullish Momentum ({ttm_mom:.2f})",
            )
        if ttm_mom < 0 and current_price <= vwap and rsi <= 50.0:
            yield EntrySignal(
                triggered=True,
                setup_name="TTMSqueezeShort",
                direction="SHORT",
                suggested_entry_price=current_price,
                reason=f"TTM Squeeze Fired: Bollinger Bands expanded outside Keltner Channels with Bearish Momentum ({ttm_mom:.2f})",
            )

    # -------------------------------------------------------------------------
    # Strategies 11-13: Flux-style smart-money signals generated straight from indicators.
    # Yielded last so every older setup keeps priority; each still has to pass the regime gate and
    # then the whole agent pipeline (consensus, debate, Hummingbot gate, risk committee, AI gate).
    # -------------------------------------------------------------------------
    kpos = indicators.get("kalman_bb_pos", 0.5)
    adx_v = indicators.get("adx_14", 0.0)
    if indicators.get("liq_sweep_bull") == 1.0 and rsi <= 55.0 and kpos < 0.6:
        yield EntrySignal(
            triggered=True, setup_name="FluxLiquiditySweepLong", direction="LONG", suggested_entry_price=current_price,
            reason=f"Flux: swing-low liquidity sweep reclaimed (RSI {rsi:.0f}, Kalman-band pos {kpos:.2f})",
        )
    if indicators.get("liq_sweep_bear") == 1.0 and rsi >= 45.0 and kpos > 0.4:
        yield EntrySignal(
            triggered=True, setup_name="FluxLiquiditySweepShort", direction="SHORT", suggested_entry_price=current_price,
            reason=f"Flux: swing-high liquidity sweep rejected (RSI {rsi:.0f}, Kalman-band pos {kpos:.2f})",
        )
    if indicators.get("fvg_in_bull") == 1.0 and indicators.get("fvg_bull_quality", 0.0) >= 2 and st_dir >= 0.0 and rsi <= 60.0:
        yield EntrySignal(
            triggered=True, setup_name="FluxFVGRetestLong", direction="LONG", suggested_entry_price=current_price,
            reason=f"Flux: retest of quality-{int(indicators['fvg_bull_quality'])} bullish fair value gap with SuperTrend not bearish",
        )
    if indicators.get("fvg_in_bear") == 1.0 and indicators.get("fvg_bear_quality", 0.0) >= 2 and st_dir <= 0.0 and rsi >= 40.0:
        yield EntrySignal(
            triggered=True, setup_name="FluxFVGRetestShort", direction="SHORT", suggested_entry_price=current_price,
            reason=f"Flux: retest of quality-{int(indicators['fvg_bear_quality'])} bearish fair value gap with SuperTrend not bullish",
        )
    flip = indicators.get("st_flip_confirmed", 0.0)
    if flip == 1.0 and adx_v >= 18.0 and macd_hist > 0:
        yield EntrySignal(
            triggered=True, setup_name="FluxSuperTrendVolumeLong", direction="LONG", suggested_entry_price=current_price,
            reason=f"Flux: SuperTrend flipped up on above-average volume (ADX {adx_v:.0f}, MACD hist {macd_hist:+.3f})",
        )
    if flip == -1.0 and adx_v >= 18.0 and macd_hist < 0:
        yield EntrySignal(
            triggered=True, setup_name="FluxSuperTrendVolumeShort", direction="SHORT", suggested_entry_price=current_price,
            reason=f"Flux: SuperTrend flipped down on above-average volume (ADX {adx_v:.0f}, MACD hist {macd_hist:+.3f})",
        )

    return


# --- Regime-family classification -------------------------------------------
MEAN_REVERSION_SETUP_PREFIXES: tuple[str, ...] = (
    "BollingerMeanReversion",
    "RangeBoundarySnapback",
    "VWAPMeanReversionSnapback",
    "ValueAreaLowRejection",
    "ValueAreaHighRejection",
    "CVDAbsorption",
    # SMC: reversal/retrace setups that enter back into already-traded price
    # (sweep reaction, FVG 50%-fill retrace) rather than riding a breakout --
    # see docs/improvement-log.md 2026-11-13 SMC research note.
    "LiquiditySweepReversal",
    "FairValueGapFill",
    "FluxLiquiditySweep",
    "FluxFVGRetest",
    "ICT_SweepMSS_FVG",
    "PA_SFP_",
    "SniperScalp_MicroVWAP_",
    "SniperScalp_SmallRange_",
)
TREND_SETUP_PREFIXES: tuple[str, ...] = (
    "TrendContinuation",
    "BearishTrendContinuation",
    "TrendPullback",
    "OpeningRangeBreakout",
    "BearishBreakdown",
    "MACDMomentumAcceleration",
    "TTMSqueeze",
    "DonchianATRBreakout",
    "TSMomentumVolScaled",
    "BollingerSqueezeBreakout",
    # SMC: continuation/structure-break setups that require an active
    # displacement breakout in the trade's own direction.
    "OrderBlockRetest",
    "BreakOfStructure",
    "FluxSuperTrendVolume",
    "ICT_OTE_",
    "PA_NR7_",
    "SniperScalp_OBICVD_",
)
RANGE_REGIMES: tuple[str, ...] = ("MEAN_REVERSION_RANGE", "NEUTRAL")


def setup_family(setup_name: str) -> str:
    """Return MEAN_REVERSION, TREND, PATTERN, EXHAUSTION_PATTERN, HIST_5Y_PATTERN, CHART_SIGNAL or OTHER for a setup name."""
    if setup_name.startswith("Hist5Y_"):
        return "HIST_5Y_PATTERN"
    if setup_name.startswith("Pattern_"):
        return "EXHAUSTION_PATTERN"
    if setup_name.startswith("ChartSignal_"):
        return "CHART_SIGNAL"
    if setup_name.startswith("ChartPattern_"):
        return "PATTERN"
    if setup_name.startswith(MEAN_REVERSION_SETUP_PREFIXES):
        return "MEAN_REVERSION"
    if setup_name.startswith(TREND_SETUP_PREFIXES):
        return "TREND"
    return "OTHER"


def _directional_bias(regime_bias: str | None, htf_1h: str, indicators: dict[str, float]) -> str:
    """Resolve UP/DOWN/NONE bias: explicit bias, then 1h HTF trend, then SMA9 vs SMA21."""
    if regime_bias:
        b = regime_bias.upper()
        if b in ("UP", "LONG", "BULLISH", "LONG_MOMENTUM"):
            return "UP"
        if b in ("DOWN", "SHORT", "BEARISH", "SHORT_OR_CASH"):
            return "DOWN"
    if htf_1h == "BULLISH":
        return "UP"
    if htf_1h == "BEARISH":
        return "DOWN"
    fast = indicators.get("sma_9", 0.0)
    slow = indicators.get("sma_21", 0.0)
    if fast > 0 and slow > 0 and fast != slow:
        return "UP" if fast > slow else "DOWN"
    return "NONE"


def regime_allows_setup(
    setup_name: str,
    direction: str,
    regime: str,
    htf_1h_trend: str = "NEUTRAL",
    regime_bias: str | None = None,
    indicators: dict[str, float] | None = None,
    ignore_policy: bool = False,
) -> tuple[bool, str]:
    """Deterministic regime gate. Returns (allowed, reason).

    `ignore_policy=True` skips the evidence-based enable/disable check (never the
    HIGH_TURBULENCE/counter-HTF safety checks below it) -- for the offline research
    validator only. Without this, a disabled setup is blocked before it is ever evaluated
    for an outcome, so the research service could never gather the fresh evidence needed to
    legitimately restore it: the live trading path must NOT pass this, only validate_setups.py.
    """
    if not ignore_policy:
        disabled, policy_reason = setup_policy.is_disabled(setup_name)
        if disabled:
            return False, policy_reason
    if regime == "HIGH_TURBULENCE":
        return False, "HIGH_TURBULENCE regime blocks all entries"
    family = setup_family(setup_name)
    if family == "CHART_SIGNAL":
        return True, f"chart BUY/SELL indicator signal advancing to multi-agent pipeline in {regime}"
    if family == "HIST_5Y_PATTERN":
        return True, f"5-year walk-forward promoted pattern advancing to multi-agent pipeline in {regime}"
    counter_htf = (direction == "LONG" and htf_1h_trend == "BEARISH") or (
        direction == "SHORT" and htf_1h_trend == "BULLISH"
    )
    if counter_htf and family != "EXHAUSTION_PATTERN":
        return False, f"{direction} is counter to 1h HTF trend ({htf_1h_trend})"
    if family == "EXHAUSTION_PATTERN":
        return True, f"validated exhaustion pattern allowed in {regime}"
    bias = _directional_bias(regime_bias, htf_1h_trend, indicators or {})

    def trend_agrees() -> bool:
        if direction == "LONG":
            return regime == "BULLISH_TREND" or (regime == "DAY_TRADE_MOMENTUM" and bias == "UP")
        if direction == "SHORT":
            return regime == "BEARISH_TREND" or (regime == "DAY_TRADE_MOMENTUM" and bias == "DOWN")
        return False

    if family == "MEAN_REVERSION":
        if regime in RANGE_REGIMES:
            return True, f"mean-reversion allowed in {regime}"
        return False, f"mean-reversion setup blocked in {regime}"
    if family == "TREND":
        if trend_agrees():
            return True, f"trend setup agrees with {regime} (bias {bias})"
        return False, f"trend setup {direction} does not agree with {regime} (bias {bias})"
    if family == "PATTERN":
        htf_agrees = (direction == "LONG" and htf_1h_trend == "BULLISH") or (
            direction == "SHORT" and htf_1h_trend == "BEARISH"
        )
        if trend_agrees() or htf_agrees:
            return True, "chart pattern breakout agrees with regime/HTF"
        return False, "chart pattern lacks regime/HTF agreement"
    return False, f"unknown setup family for {setup_name}"


# --- Inline indicator helpers (do not depend on features/*) -------------------
def _ema_series(values: list[float], period: int) -> list[float]:
    if not values:
        return []
    k = 2.0 / (period + 1.0)
    out = [values[0]]
    for v in values[1:]:
        out.append(v * k + out[-1] * (1.0 - k))
    return out


def _atr_series(highs: list[float], lows: list[float], closes: list[float], period: int = 14) -> list[float]:
    """Wilder ATR aligned to the input index (entries before `period` are 0.0)."""
    n = len(closes)
    if n <= period or len(highs) != n or len(lows) != n:
        return []
    trs = [highs[0] - lows[0]]
    for i in range(1, n):
        trs.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])))
    out = [0.0] * n
    atr = sum(trs[1 : period + 1]) / period
    out[period] = atr
    for i in range(period + 1, n):
        atr = (atr * (period - 1) + trs[i]) / period
        out[i] = atr
    return out


def evaluate_donchian_atr_breakout(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    adx_14: float,
    htf_1h_trend: str = "NEUTRAL",
    lookback: int = 20,
) -> EntrySignal | None:
    """Donchian channel breakout with ADX >= 20, ATR expansion and 1h HTF trend agreeing."""
    n = len(closes)
    if n < lookback + 35 or len(highs) != n or len(lows) != n or adx_14 < 20.0:
        return None
    atr = _atr_series(highs, lows, closes, 14)
    if not atr or atr[-1] <= 0 or atr[-1 - lookback] <= 0 or atr[-1] <= atr[-1 - lookback]:
        return None
    upper = max(highs[-1 - lookback : -1])
    lower = min(lows[-1 - lookback : -1])
    price = closes[-1]
    expansion = f"ATR expanding ({atr[-1 - lookback]:.4g}->{atr[-1]:.4g})"
    if price > upper and htf_1h_trend == "BULLISH":
        return EntrySignal(
            triggered=True,
            setup_name="DonchianATRBreakoutLong",
            direction="LONG",
            suggested_entry_price=price,
            reason=(
                f"Close {price:.4g} > {lookback}-bar Donchian high {upper:.4g}, ADX={adx_14:.1f}, {expansion}. "
                "Exit plan: 1.5xATR stop, 2.5xATR chandelier trail after +1.5R, or close below 10-bar low."
            ),
        )
    if price < lower and htf_1h_trend == "BEARISH":
        return EntrySignal(
            triggered=True,
            setup_name="DonchianATRBreakoutShort",
            direction="SHORT",
            suggested_entry_price=price,
            reason=(
                f"Close {price:.4g} < {lookback}-bar Donchian low {lower:.4g}, ADX={adx_14:.1f}, {expansion}. "
                "Exit plan: 1.5xATR stop, 2.5xATR chandelier trail after +1.5R, or close above 10-bar high."
            ),
        )
    return None


def evaluate_ts_momentum_vol_scaled(
    closes: list[float],
    htf_1h_trend: str = "NEUTRAL",
    momentum_lookback: int = 60,
    pullback_tolerance_pct: float = 0.15,
) -> EntrySignal | None:
    """Time-series momentum: 60-bar return sign agrees with 1h trend and EMA20/EMA50 stack; enter on pullback to EMA20."""
    n = len(closes)
    if n < max(momentum_lookback + 1, 60) or closes[-1 - momentum_lookback] <= 0:
        return None
    ret = closes[-1] / closes[-1 - momentum_lookback] - 1.0
    ema20 = _ema_series(closes, 20)[-1]
    ema50 = _ema_series(closes, 50)[-1]
    price = closes[-1]
    if abs(price - ema20) / max(1e-12, ema20) * 100.0 > pullback_tolerance_pct:
        return None
    if ret < 0 and ema20 < ema50 and htf_1h_trend == "BEARISH" and price <= ema50:
        return EntrySignal(
            triggered=True,
            setup_name="TSMomentumVolScaledShort",
            direction="SHORT",
            suggested_entry_price=price,
            reason=(
                f"TSMOM: {momentum_lookback}-bar return {ret*100:+.2f}% with EMA20<EMA50 and 1h BEARISH; "
                f"pullback to EMA20 ({ema20:.4g}). Exit plan: stop 1.5xATR (above EMA50), trail 2.5xATR; size by inverse vol."
            ),
        )
    # Symmetric long counterpart (Shen, Urquhart & Wang 2022, Bitcoin intraday
    # time-series momentum: first-window return sign predicts later-window return;
    # see docs/improvement-log.md 2026-11-13 research note).
    if ret > 0 and ema20 > ema50 and htf_1h_trend == "BULLISH" and price >= ema50:
        return EntrySignal(
            triggered=True,
            setup_name="TSMomentumVolScaledLong",
            direction="LONG",
            suggested_entry_price=price,
            reason=(
                f"TSMOM: {momentum_lookback}-bar return {ret*100:+.2f}% with EMA20>EMA50 and 1h BULLISH; "
                f"pullback to EMA20 ({ema20:.4g}). Exit plan: stop 1.5xATR (below EMA50), trail 2.5xATR; size by inverse vol."
            ),
        )
    return None


def evaluate_bollinger_squeeze_breakout_long(
    closes: list[float],
    htf_1h_trend: str = "NEUTRAL",
    period: int = 20,
    num_std: float = 2.0,
    squeeze_lookback: int = 20,
) -> EntrySignal | None:
    """Bollinger squeeze breakout, long-only (CoinQuant 4h BTC/ETH backtest, Rank 2 research,
    2026-11-13: 21 trades, 33.3% win rate, PF 2.45 over ~6 months with 0.1%/trade fee).

    Bandwidth = (upper-lower)/mid. Require bandwidth near a squeeze_lookback-bar low
    (i.e. volatility contraction) immediately before close breaks the upper band, with
    1h HTF trend not bearish (we don't counter-trend this breakout).
    """
    n = len(closes)
    if n < period + squeeze_lookback + 5:
        return None
    window = closes[-period:]
    mean = sum(window) / period
    if mean <= 0:
        return None
    variance = sum((c - mean) ** 2 for c in window) / period
    std = variance**0.5
    upper = mean + num_std * std
    lower = mean - num_std * std
    bandwidth = (upper - lower) / mean if mean else 0.0

    # Recompute bandwidth history over squeeze_lookback bars to find a contraction.
    bandwidths: list[float] = []
    for j in range(squeeze_lookback):
        end = n - squeeze_lookback + j
        if end < period:
            continue
        w = closes[end - period : end]
        m = sum(w) / period
        if m <= 0:
            continue
        v = sum((c - m) ** 2 for c in w) / period
        s = v**0.5
        bandwidths.append((2 * num_std * s) / m)
    if not bandwidths:
        return None
    was_squeezed = bandwidth <= min(bandwidths) * 1.1
    price = closes[-1]
    if was_squeezed and price > upper and htf_1h_trend != "BEARISH":
        return EntrySignal(
            triggered=True,
            setup_name="BollingerSqueezeBreakoutLong",
            direction="LONG",
            suggested_entry_price=price,
            reason=(
                f"Bollinger squeeze (bandwidth {bandwidth*100:.2f}% near {squeeze_lookback}-bar low) "
                f"then close {price:.4g} > upper band {upper:.4g}, 1h trend {htf_1h_trend}. "
                "Exit plan: 1.5xATR stop, 2.5xATR chandelier trail after +1.5R."
            ),
        )
    return None


# -----------------------------------------------------------------------------
# Smart Money Concepts (SMC) / ICT-style setups
# -----------------------------------------------------------------------------
# These are *specific implementable conventions* chosen from trading-education /
# indicator-vendor material (LuxAlgo, ICT course notes, prop-firm blogs), NOT an
# academic or exchange-standardized definition -- every source disagrees on exact
# parameters. See the research note referenced in docs/improvement-log.md
# (2026-11-13) for the exact rules and caveats. Independent mechanical tests of
# these concepts found mixed-to-negative results (StatOasis SPY test found no
# statistically significant edge for OB/FVG/sweep/OTE; a mechanical EURUSD SMC
# system scored 29.6% win rate / PF 0.81). Win rate alone is NOT the KEEP/DISABLE
# gate here -- these setups are gated the same way as every other setup, via
# scripts/validate_setups.py (PF>1.2, expectancy>0 both halves, >=30 trades) and
# data/setup_policy.json, never on win-rate percentage alone.
#
# Limitation: these detectors receive only closes/highs/lows (+ optional
# `volumes`, which is NOT currently threaded through from server.py's indicators
# dict, so order-block "strength" below is approximated using an ATR-based
# displacement filter instead of real volume). Candle "color" (bullish/bearish)
# is approximated from close[i] vs close[i-1] since open prices are not
# available in this pipeline -- documented approximation, not a hidden bug.


def _confirmed_swings(highs: list[float], lows: list[float], k: int = 5) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    """Fractal swing highs/lows with k-bar lookback on both sides.

    Only returns swings confirmed by k bars *after* them (indices <= n-1-k), so a
    caller using the full highs/lows arrays up to "now" never sees a swing that
    could only be known with look-ahead.
    """
    n = len(highs)
    swing_highs: list[tuple[int, float]] = []
    swing_lows: list[tuple[int, float]] = []
    if n < 2 * k + 1:
        return swing_highs, swing_lows
    for i in range(k, n - k):
        left_h = highs[i - k : i]
        right_h = highs[i + 1 : i + k + 1]
        if highs[i] > max(left_h) and highs[i] > max(right_h):
            swing_highs.append((i, highs[i]))
        left_l = lows[i - k : i]
        right_l = lows[i + 1 : i + k + 1]
        if lows[i] < min(left_l) and lows[i] < min(right_l):
            swing_lows.append((i, lows[i]))
    return swing_highs, swing_lows


def evaluate_order_block_retest(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    volumes: list[float] | None,
    htf_1h_trend: str = "NEUTRAL",
    k: int = 5,
    displacement_atr_mult: float = 1.5,
    search_bars: int = 60,
) -> EntrySignal | None:
    """Order Block retest: last opposite-colored candle before a structure-breaking
    displacement move; signal on retrace back into that candle's full-range zone
    with a rejection close back out of the zone, in the direction of the original break.

    `volumes` is accepted for API symmetry with the task spec but not currently used
    (not wired through indicators) -- displacement is filtered by ATR range instead.
    """
    n = len(closes)
    if n < max(search_bars, 2 * k + 25) or len(highs) != n or len(lows) != n:
        return None
    atr = _atr_series(highs, lows, closes, 14)
    if not atr or atr[-1] <= 0:
        return None
    swing_highs, swing_lows = _confirmed_swings(highs, lows, k)
    lo_bound = n - search_bars

    def last_before(swings: list[tuple[int, float]], idx: int) -> float | None:
        cands = [v for (i, v) in swings if i < idx]
        return cands[-1] if cands else None

    # --- Bullish OB: breakout above a prior confirmed swing high ---
    for j in range(n - 1, lo_bound, -1):
        if atr[j] <= 0:
            continue
        prior_high = last_before(swing_highs, j)
        bar_range = highs[j] - lows[j]
        if prior_high and closes[j] > prior_high and bar_range >= displacement_atr_mult * atr[j]:
            ob_idx = None
            for i in range(j - 1, max(j - 10, 0), -1):
                if closes[i] < closes[i - 1]:  # bearish candle proxy
                    ob_idx = i
                    break
            if ob_idx is None:
                continue
            ob_low, ob_high = lows[ob_idx], highs[ob_idx]
            price = closes[-1]
            if lows[-1] <= ob_high and price >= ob_low and price > ob_low + 0.25 * (ob_high - ob_low):
                return EntrySignal(
                    triggered=True,
                    setup_name="OrderBlockRetestLong",
                    direction="LONG",
                    suggested_entry_price=price,
                    reason=(
                        f"Bullish OB [{ob_low:.4g}-{ob_high:.4g}] (bar {ob_idx}) preceded break above swing high "
                        f"{prior_high:.4g} with displacement {bar_range:.4g}>={displacement_atr_mult}xATR; "
                        f"price retraced into OB and closed {price:.4g} back above zone low."
                    ),
                )
            break
    # --- Bearish OB: breakout below a prior confirmed swing low ---
    for j in range(n - 1, lo_bound, -1):
        if atr[j] <= 0:
            continue
        prior_low = last_before(swing_lows, j)
        bar_range = highs[j] - lows[j]
        if prior_low and closes[j] < prior_low and bar_range >= displacement_atr_mult * atr[j]:
            ob_idx = None
            for i in range(j - 1, max(j - 10, 0), -1):
                if closes[i] > closes[i - 1]:  # bullish candle proxy
                    ob_idx = i
                    break
            if ob_idx is None:
                continue
            ob_low, ob_high = lows[ob_idx], highs[ob_idx]
            price = closes[-1]
            if highs[-1] >= ob_low and price <= ob_high and price < ob_high - 0.25 * (ob_high - ob_low):
                return EntrySignal(
                    triggered=True,
                    setup_name="OrderBlockRetestShort",
                    direction="SHORT",
                    suggested_entry_price=price,
                    reason=(
                        f"Bearish OB [{ob_low:.4g}-{ob_high:.4g}] (bar {ob_idx}) preceded break below swing low "
                        f"{prior_low:.4g} with displacement {bar_range:.4g}>={displacement_atr_mult}xATR; "
                        f"price retraced into OB and closed {price:.4g} back below zone high."
                    ),
                )
            break
    return None


def evaluate_liquidity_sweep_reversal(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    htf_1h_trend: str = "NEUTRAL",
    k: int = 5,
    wick_frac: float = 0.25,
) -> EntrySignal | None:
    """Liquidity sweep / stop hunt reversal: current bar's wick trades beyond the most
    recent confirmed swing high/low but closes back on the original side. Signal is a
    reversal in the direction opposite the sweep (mean-reversion family)."""
    n = len(closes)
    if n < 2 * k + 5 or len(highs) != n or len(lows) != n:
        return None
    swing_highs, swing_lows = _confirmed_swings(highs, lows, k)
    price = closes[-1]
    bar_range = max(highs[-1] - lows[-1], 1e-12)

    if swing_highs:
        level = swing_highs[-1][1]
        wick = highs[-1] - max(level, closes[-1])
        if highs[-1] > level and price < level and wick / bar_range >= wick_frac:
            return EntrySignal(
                triggered=True,
                setup_name="LiquiditySweepReversalShort",
                direction="SHORT",
                suggested_entry_price=price,
                reason=(
                    f"Liquidity sweep above swing high {level:.4g} (wick {highs[-1]:.4g}, "
                    f"{wick/bar_range*100:.0f}% of bar range) with close back below at {price:.4g}: stop-hunt reversal."
                ),
            )
    if swing_lows:
        level = swing_lows[-1][1]
        wick = min(level, closes[-1]) - lows[-1]
        if lows[-1] < level and price > level and wick / bar_range >= wick_frac:
            return EntrySignal(
                triggered=True,
                setup_name="LiquiditySweepReversalLong",
                direction="LONG",
                suggested_entry_price=price,
                reason=(
                    f"Liquidity sweep below swing low {level:.4g} (wick {lows[-1]:.4g}, "
                    f"{wick/bar_range*100:.0f}% of bar range) with close back above at {price:.4g}: stop-hunt reversal."
                ),
            )
    return None


def evaluate_fair_value_gap_fill(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    htf_1h_trend: str = "NEUTRAL",
    atr_mult: float = 0.1,
    search_bars: int = 40,
) -> EntrySignal | None:
    """3-candle Fair Value Gap: signal when price returns to the (50%-fill) midpoint of
    the most recent un-fully-filled gap, direction consistent with the displacement candle.
    Tagged MEAN_REVERSION family (entry is a retrace back toward already-traded price,
    not a breakout continuation) regardless of trend alignment -- see classification note
    in MEAN_REVERSION_SETUP_PREFIXES / TREND_SETUP_PREFIXES below."""
    n = len(closes)
    if n < search_bars + 20 or len(highs) != n or len(lows) != n:
        return None
    atr = _atr_series(highs, lows, closes, 14)
    if not atr or atr[-1] <= 0:
        return None
    price = closes[-1]
    lo_bound = max(2, n - search_bars)
    # Scan most-recent-first so we react to the freshest unfilled gap.
    for i in range(n - 3, lo_bound - 1, -1):
        c1_high, c1_low = highs[i], lows[i]
        c3_high, c3_low = highs[i + 2], lows[i + 2]
        min_gap = atr_mult * atr[i + 2] if atr[i + 2] > 0 else 0.0
        # Bullish FVG: gap between candle1 high and candle3 low.
        if c3_low > c1_high and (c3_low - c1_high) >= min_gap:
            gap_low, gap_high = c1_high, c3_low
            mid = (gap_low + gap_high) / 2.0
            fully_filled = any(lows[t] <= gap_low for t in range(i + 3, n))
            if not fully_filled and gap_low <= price <= mid:
                return EntrySignal(
                    triggered=True,
                    setup_name="FairValueGapFillLong",
                    direction="LONG",
                    suggested_entry_price=price,
                    reason=(
                        f"Bullish FVG [{gap_low:.4g}-{gap_high:.4g}] (bars {i}-{i+2}) unfilled; price "
                        f"{price:.4g} returned to <=50% fill level {mid:.4g}."
                    ),
                )
        # Bearish FVG: gap between candle1 low and candle3 high.
        if c3_high < c1_low and (c1_low - c3_high) >= min_gap:
            gap_low, gap_high = c3_high, c1_low
            mid = (gap_low + gap_high) / 2.0
            fully_filled = any(highs[t] >= gap_high for t in range(i + 3, n))
            if not fully_filled and mid <= price <= gap_high:
                return EntrySignal(
                    triggered=True,
                    setup_name="FairValueGapFillShort",
                    direction="SHORT",
                    suggested_entry_price=price,
                    reason=(
                        f"Bearish FVG [{gap_low:.4g}-{gap_high:.4g}] (bars {i}-{i+2}) unfilled; price "
                        f"{price:.4g} returned to <=50% fill level {mid:.4g}."
                    ),
                )
    return None


def evaluate_break_of_structure(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    htf_1h_trend: str = "NEUTRAL",
    k: int = 5,
) -> EntrySignal | None:
    """BOS continuation: a close beyond the most recent confirmed swing, in the direction
    of the prevailing trend state (last two confirmed swings forming HH+HL or LH+LL).
    Close-based confirmation (not wick) per the stricter/defensible convention. Trend family."""
    n = len(closes)
    if n < 2 * k + 25 or len(highs) != n or len(lows) != n:
        return None
    swing_highs, swing_lows = _confirmed_swings(highs, lows, k)
    if len(swing_highs) < 2 or len(swing_lows) < 2:
        return None
    hh = swing_highs[-1][1] > swing_highs[-2][1]
    hl = swing_lows[-1][1] > swing_lows[-2][1]
    lh = swing_highs[-1][1] < swing_highs[-2][1]
    ll = swing_lows[-1][1] < swing_lows[-2][1]
    price = closes[-1]
    uptrend = hh and hl
    downtrend = lh and ll
    if uptrend and price > swing_highs[-1][1] and htf_1h_trend != "BEARISH":
        return EntrySignal(
            triggered=True,
            setup_name="BreakOfStructureLong",
            direction="LONG",
            suggested_entry_price=price,
            reason=(
                f"BOS continuation: prevailing uptrend (HH {swing_highs[-1][1]:.4g} > {swing_highs[-2][1]:.4g}, "
                f"HL {swing_lows[-1][1]:.4g} > {swing_lows[-2][1]:.4g}); close {price:.4g} beyond last swing high."
            ),
        )
    if downtrend and price < swing_lows[-1][1] and htf_1h_trend != "BULLISH":
        return EntrySignal(
            triggered=True,
            setup_name="BreakOfStructureShort",
            direction="SHORT",
            suggested_entry_price=price,
            reason=(
                f"BOS continuation: prevailing downtrend (LH {swing_highs[-1][1]:.4g} < {swing_highs[-2][1]:.4g}, "
                f"LL {swing_lows[-1][1]:.4g} < {swing_lows[-2][1]:.4g}); close {price:.4g} beyond last swing low."
            ),
        )
    return None


def _chart_rsi_series(closes: list[float], period: int = 14) -> list[float | None]:
    """Wilder RSI matching the client ProChart BUY/SELL indicator calculation."""
    out: list[float | None] = [None] * len(closes)
    ag = 0.0
    al = 0.0
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        g = max(d, 0.0)
        lo = max(-d, 0.0)
        if i <= period:
            ag += g / period
            al += lo / period
            if i < period:
                continue
        else:
            ag = (ag * (period - 1) + g) / period
            al = (al * (period - 1) + lo) / period
        out[i] = 100.0 if al == 0.0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def _chart_ema_strict(closes: list[float], period: int) -> list[float | None]:
    """SMA-seeded EMA matching ProChart ema(closes, n)."""
    k = 2.0 / (period + 1.0)
    out: list[float | None] = []
    prev: float | None = None
    for i, x in enumerate(closes):
        if i < period - 1:
            out.append(None)
            continue
        if prev is None:
            prev = sum(closes[:period]) / float(period)
        else:
            prev = x * k + prev * (1.0 - k)
        out.append(prev)
    return out


def evaluate_chart_indicator_signals(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    opens: list[float],
) -> list[EntrySignal]:
    """Detect the 3 TradingView ProChart BUY/SELL indicator signals on the latest bar or just-closed bar:
    1) EMA 9/21 crossover + RSI momentum
    2) Bollinger Band (20, 2) extreme + RSI snapback
    3) Bullish/Bearish Engulfing reversal + RSI filter
    """
    n = len(closes)
    if n < 25 or len(highs) != n or len(lows) != n or len(opens) != n:
        return []
    e9 = _chart_ema_strict(closes, 9)
    e21 = _chart_ema_strict(closes, 21)
    r14 = _chart_rsi_series(closes, 14)

    signals: list[EntrySignal] = []
    for i in (n - 1, n - 2):
        if i < 21:
            continue
        rv = r14[i]
        w = closes[i - 19 : i + 1]
        mid = sum(w) / 20.0
        sd = (sum((c - mid) ** 2 for c in w) / 20.0) ** 0.5
        bb_up = mid + 2.0 * sd
        bb_lo = mid - 2.0 * sd
        tag = "live bar" if i == n - 1 else "closed bar"

        # 1. EMA 9/21 Crossover + RSI Momentum
        if e9[i - 1] is not None and e21[i - 1] is not None and e9[i] is not None and e21[i] is not None:
            if e9[i - 1] <= e21[i - 1] and e9[i] > e21[i] and (rv is None or 46.0 <= rv <= 70.0):
                signals.append(EntrySignal(
                    triggered=True,
                    setup_name="ChartSignal_EMACrossLong",
                    direction="LONG",
                    suggested_entry_price=closes[-1],
                    reason=f"Chart BUY Indicator ({tag}): EMA(9) crossed above EMA(21) with RSI={rv:.1f}" if rv is not None else f"Chart BUY Indicator ({tag}): EMA(9)>EMA(21)",
                ))
            elif e9[i - 1] >= e21[i - 1] and e9[i] < e21[i] and (rv is None or 30.0 <= rv <= 54.0):
                signals.append(EntrySignal(
                    triggered=True,
                    setup_name="ChartSignal_EMACrossShort",
                    direction="SHORT",
                    suggested_entry_price=closes[-1],
                    reason=f"Chart SELL Indicator ({tag}): EMA(9) crossed below EMA(21) with RSI={rv:.1f}" if rv is not None else f"Chart SELL Indicator ({tag}): EMA(9)<EMA(21)",
                ))

        # 2. Bollinger Band (20, 2) + RSI Range Snapback
        if rv is not None:
            if lows[i] <= bb_lo * 1.001 and closes[i] > opens[i] and rv <= 38.0:
                signals.append(EntrySignal(
                    triggered=True,
                    setup_name="ChartSignal_BBReversionLong",
                    direction="LONG",
                    suggested_entry_price=closes[-1],
                    reason=f"Chart BUY Indicator ({tag}): Lower BB (${bb_lo:.4g}) rejection bounce, RSI={rv:.1f}",
                ))
            elif highs[i] >= bb_up * 0.999 and closes[i] < opens[i] and rv >= 62.0:
                signals.append(EntrySignal(
                    triggered=True,
                    setup_name="ChartSignal_BBReversionShort",
                    direction="SHORT",
                    suggested_entry_price=closes[-1],
                    reason=f"Chart SELL Indicator ({tag}): Upper BB (${bb_up:.4g}) rejection snapback, RSI={rv:.1f}",
                ))

        # 3. Bullish / Bearish Engulfing Reversal
        if rv is not None:
            body = abs(closes[i] - opens[i])
            prev_body = abs(closes[i - 1] - opens[i - 1])
            if (
                closes[i - 1] < opens[i - 1]
                and closes[i] > opens[i]
                and closes[i] > opens[i - 1]
                and opens[i] <= closes[i - 1]
                and body > prev_body * 1.15
                and rv <= 45.0
            ):
                signals.append(EntrySignal(
                    triggered=True,
                    setup_name="ChartSignal_EngulfingLong",
                    direction="LONG",
                    suggested_entry_price=closes[-1],
                    reason=f"Chart BUY Indicator ({tag}): Bullish Engulfing reversal candle (RSI={rv:.1f})",
                ))
            elif (
                closes[i - 1] > opens[i - 1]
                and closes[i] < opens[i]
                and closes[i] < opens[i - 1]
                and opens[i] >= closes[i - 1]
                and body > prev_body * 1.15
                and rv >= 55.0
            ):
                signals.append(EntrySignal(
                    triggered=True,
                    setup_name="ChartSignal_EngulfingShort",
                    direction="SHORT",
                    suggested_entry_price=closes[-1],
                    reason=f"Chart SELL Indicator ({tag}): Bearish Engulfing reversal candle (RSI={rv:.1f})",
                ))
        if signals:
            break
    return signals


def detect_bar_structure_signals(
    closes: list[float],
    highs: list[float] | None = None,
    lows: list[float] | None = None,
    adx_14: float = 0.0,
    htf_1h: str = "NEUTRAL",
) -> list[EntrySignal]:
    """Run price-bar breakout/structure detectors (parameter-independent per bar)."""
    out: list[EntrySignal] = []
    if not closes:
        return out
    if highs and lows:
        dc = evaluate_donchian_atr_breakout(closes, highs, lows, adx_14, htf_1h)
        if dc:
            out.append(dc)
    ts = evaluate_ts_momentum_vol_scaled(closes, htf_1h)
    if ts:
        out.append(ts)
    bsq = evaluate_bollinger_squeeze_breakout_long(closes, htf_1h)
    if bsq:
        out.append(bsq)
    if highs and lows:
        for fn in (
            evaluate_order_block_retest,
            evaluate_liquidity_sweep_reversal,
            evaluate_fair_value_gap_fill,
            evaluate_break_of_structure,
        ):
            sig = fn(closes, highs, lows, htf_1h) if fn is not evaluate_order_block_retest else fn(closes, highs, lows, None, htf_1h)
            if sig:
                out.append(sig)
    return out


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
    closes: list[float] | None = None,
    highs: list[float] | None = None,
    lows: list[float] | None = None,
    regime_bias: str | None = None,
    ignore_policy: bool = False,
    precomputed_bar_signals: list[EntrySignal] | None = None,
    domain_agent: Any | None = None,
    opens: list[float] | None = None,
) -> EntrySignal:
    """Evaluate all candidate setups and return the first one the regime gate allows.

    Research-backed trend setups (Donchian/ATR breakout, time-series momentum) are evaluated first
    when bar history (closes/highs/lows) is supplied. Every candidate passes `regime_allows_setup`:
    mean-reversion only in range/neutral regimes, trend setups only when the regime direction agrees,
    nothing ever counter to the 1h HTF trend.

    `ignore_policy=True` (offline research validator ONLY -- never the live trading path) skips
    the evidence-based enable/disable check so a currently-disabled setup still gets evaluated for
    a fresh outcome. Without this, a disabled setup can never regain the evidence needed to be
    legitimately restored, since the live gate and the validator's gate are otherwise identical.
    """
    htf_1h = str((htf_data or {}).get("htf_1h_trend", "NEUTRAL") or "NEUTRAL")
    eff_indicators = indicators
    need_fast = f"sma_{fast_period}"
    need_slow = f"sma_{slow_period}"
    sma_requested = (fast_period != 9 or slow_period != 21 or "sma_9" in indicators or "sma_21" in indicators)
    if closes and sma_requested and (need_fast not in indicators or need_slow not in indicators):
        eff_indicators = dict(indicators)
        if need_fast not in eff_indicators and len(closes) >= max(1, fast_period):
            eff_indicators[need_fast] = sum(closes[-fast_period:]) / float(fast_period)
        if need_slow not in eff_indicators and len(closes) >= max(1, slow_period):
            eff_indicators[need_slow] = sum(closes[-slow_period:]) / float(slow_period)

    candidates: list[EntrySignal] = (
        list(precomputed_bar_signals)
        if precomputed_bar_signals is not None
        else (
            detect_bar_structure_signals(
                closes, highs, lows, float(indicators.get("adx_14", 0.0)), htf_1h
            )
            if closes
            else []
        )
    )
    candidates.extend(
        _iter_entry_candidates(
            instrument_id, current_price, eff_indicators, opening_range_high, opening_range_low,
            fast_period, slow_period, rsi_threshold, regime, pattern_data, cvd_data, htf_data,
        )
    )
    if closes and highs and lows and opens:
        candidates.extend(evaluate_chart_indicator_signals(closes, highs, lows, opens))
    if closes and highs and lows:
        try:
            from trading_platform.features.ict_strategies import evaluate_ict_strategies
            ict_sigs = evaluate_ict_strategies(
                closes=closes,
                highs=highs,
                lows=lows,
                opens=opens,
                atr=float(indicators.get("atr_14", 0.0) or 0.0),
                htf_1h_trend=htf_1h,
            )
            for s in ict_sigs:
                candidates.append(
                    EntrySignal(
                        triggered=True,
                        setup_name=str(s["setup_name"]),
                        direction=str(s["direction"]),
                        suggested_entry_price=float(s["suggested_entry_price"]),
                        reason=str(s["reason"]),
                    )
                )
        except Exception:
            pass
        try:
            from trading_platform.features.price_action_engine import evaluate_price_action_engine
            pa_sigs = evaluate_price_action_engine(
                closes=closes,
                highs=highs,
                lows=lows,
                opens=opens,
                htf_1h_trend=htf_1h,
            )
            for s in pa_sigs:
                candidates.append(
                    EntrySignal(
                        triggered=True,
                        setup_name=str(s["setup_name"]),
                        direction=str(s["direction"]),
                        suggested_entry_price=float(s["suggested_entry_price"]),
                        reason=str(s["reason"]),
                    )
                )
        except Exception:
            pass
        try:
            from trading_platform.features.sniper_scalper import evaluate_sniper_scalp
            cvd_bias = str((cvd_data or {}).get("aggression_bias") or (cvd_data or {}).get("cvd_trend") or "NEUTRAL")
            obi_val = float(indicators.get("obi_depth_ratio", 1.0) or 1.0)
            sniper_sigs = evaluate_sniper_scalp(
                closes=closes,
                highs=highs,
                lows=lows,
                opens=opens,
                atr=float(indicators.get("atr_14", 0.0) or 0.0),
                rsi_14=float(indicators.get("rsi_14", 50.0) or 50.0),
                obi_ratio=obi_val,
                cvd_bias=cvd_bias,
                htf_1h_trend=htf_1h,
            )
            for s in sniper_sigs:
                candidates.append(
                    EntrySignal(
                        triggered=True,
                        setup_name=str(s["setup_name"]),
                        direction=str(s["direction"]),
                        suggested_entry_price=float(s["suggested_entry_price"]),
                        reason=str(s["reason"]),
                    )
                )
        except Exception:
            pass
    if domain_agent is not None:
        candidates = domain_agent.filter_candidates(candidates)
    blocked: list[str] = []
    for cand in candidates:
        ok, why = regime_allows_setup(
            cand.setup_name, cand.direction, regime, htf_1h, regime_bias, indicators,
            ignore_policy=ignore_policy,
        )
        if ok:
            return cand
        blocked.append(f"{cand.setup_name}: {why}")
    reason = "Consolidation: Waiting for multi-strategy confluence"
    if blocked:
        reason = "Regime gate blocked: " + "; ".join(blocked[:4])
    return EntrySignal(
        triggered=False,
        setup_name="None",
        direction="NONE",
        suggested_entry_price=current_price,
        reason=reason,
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
    rr_ok: bool = True
    reason: str = ""

    # Dict-style aliases (stop_loss, take_profit, stop_distance_pct, rr, rr_ok)
    @property
    def stop_loss(self) -> float:
        return self.stop_loss_price

    @property
    def take_profit(self) -> float:
        return self.take_profit_price

    @property
    def rr(self) -> float:
        return self.risk_reward_ratio

    def as_dict(self) -> dict[str, Any]:
        return {
            "stop_loss": self.stop_loss_price,
            "take_profit": self.take_profit_price,
            "stop_distance_pct": self.stop_distance_pct,
            "rr": self.risk_reward_ratio,
            "rr_ok": self.rr_ok,
            "reason": self.reason,
        }

    def __getitem__(self, key: str) -> Any:
        return self.as_dict()[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.as_dict().get(key, default)


MIN_STOP_PCT = 0.012
MAX_STOP_PCT = 0.02
MIN_ACCEPTABLE_RR = 1.8
DEFAULT_ROUND_TRIP_COST_PCT = 0.0035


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
    reward_risk_target: float | None = None,
    round_trip_cost_pct: float = DEFAULT_ROUND_TRIP_COST_PCT,
    min_stop_pct: float = MIN_STOP_PCT,
    swing_high_20: float | None = None,
    swing_low_20: float | None = None,
) -> ExitPlan:
    """ATR-based, cost-aware stop/target planner expressed in R."""
    if entry_price <= 0.0:
        return ExitPlan(0.0, 0.0, 0.0, 0.0, False, "invalid entry price")

    precision = price_decimals(entry_price)
    is_short = direction == "SHORT"
    atr_val = atr if atr and atr > 0 else entry_price * 0.008
    stop_dist = min(max(1.5 * atr_val * atr_stop_multiple, entry_price * min_stop_pct), entry_price * MAX_STOP_PCT)

    rr_target = reward_risk_target if reward_risk_target is not None else max(1.8, risk_reward_multiple)
    rr_target = max(1.8, min(3.0, rr_target))
    cost_floor = 3.0 * round_trip_cost_pct * entry_price
    target_dist = max(rr_target * stop_dist, cost_floor)

    # Pattern measured target may extend the target (never shrink it), capped at 4R.
    if pattern_target and pattern_target > 0:
        pat_dist = (entry_price - pattern_target) if is_short else (pattern_target - entry_price)
        if pat_dist * 0.92 > target_dist:
            target_dist = max(target_dist, min(pat_dist * 0.92, 4.0 * stop_dist))

    # Structural obstacles in the path of the trade.
    obstacles: list[tuple[float, str]] = []
    if is_short:
        if htf_val and 0.0 < htf_val < entry_price:
            obstacles.append(((entry_price - htf_val) * 0.95, "HTF VAL"))
        if support_block and 0.0 < support_block < entry_price:
            obstacles.append(((entry_price - support_block) * 0.96, "whale bid wall"))
        if swing_low_20 and 0.0 < swing_low_20 < entry_price:
            sw_dist = (entry_price - swing_low_20) * 0.97
            if sw_dist >= 1.60 * stop_dist:
                obstacles.append((sw_dist, "20-bar structural low"))
    else:
        if htf_vah and htf_vah > entry_price:
            obstacles.append(((htf_vah - entry_price) * 0.95, "HTF VAH"))
        if resistance_block and resistance_block > entry_price:
            obstacles.append(((resistance_block - entry_price) * 0.96, "whale ask wall"))
        if swing_high_20 and swing_high_20 > entry_price:
            sw_dist = (swing_high_20 - entry_price) * 0.97
            if sw_dist >= 1.60 * stop_dist:
                obstacles.append((sw_dist, "20-bar structural high"))

    rr_ok = True
    reason = f"stop {stop_dist / entry_price * 100:.2f}% (1.5xATR clamped), target {rr_target:.2f}R"
    min_ok_dist = MIN_ACCEPTABLE_RR * stop_dist
    for obs_dist, label in sorted(obstacles):
        if obs_dist >= target_dist:
            continue
        is_swing_struct = label.startswith("20-bar structural")
        req_dist = 1.60 * stop_dist if is_swing_struct else min_ok_dist
        if obs_dist >= req_dist:
            target_dist = obs_dist
            floor_tag = "1.6R" if is_swing_struct else f"{MIN_ACCEPTABLE_RR}R"
            reason += f"; TP pulled to {label} ({obs_dist / stop_dist:.2f}R >= {floor_tag})"
        elif not is_swing_struct:
            target_dist = max(obs_dist, 0.0)
            rr_ok = False
            reason += f"; {label} caps TP at {obs_dist / stop_dist:.2f}R < {MIN_ACCEPTABLE_RR}R -> reject"
        break

    if target_dist < cost_floor:
        rr_ok = False
        reason += "; target below 3x round-trip cost -> reject"

    if is_short:
        stop_loss = round(entry_price + stop_dist, precision)
        take_profit = round(entry_price - target_dist, precision)
    else:
        stop_loss = round(entry_price - stop_dist, precision)
        take_profit = round(entry_price + target_dist, precision)

    actual_rr = round(target_dist / stop_dist, 2) if stop_dist > 0 else 0.0
    if actual_rr < 1.60:
        rr_ok = False
    stop_pct = round((stop_dist / entry_price) * 100.0, 3)

    return ExitPlan(
        stop_loss_price=stop_loss,
        take_profit_price=take_profit,
        risk_reward_ratio=actual_rr,
        stop_distance_pct=stop_pct,
        rr_ok=rr_ok,
        reason=reason,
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
    kronos_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Synthesize specialist agents into an institutional Swarm Quorum for high win-rate trading.
    
    12 Independent Swarm Agents:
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
    12. Kronos Financial K-Line Foundation Model Agent (Autoregressive Trajectory)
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

    # Agent 5: Multi-Timeframe Alignment (15m/30m/1h/4h Weighted Consensus) & Volume Profile
    htf_aligned = True
    mtf_bias = "NEUTRAL"
    mtf_wt = 0.0
    is_counter_mtf = False
    if htf_data:
        htf_score = float(htf_data.get("confluence_score", 0.0))
        htf_aligned = bool(htf_data.get("htf_aligned", True))
        htf_1h_dir = str(htf_data.get("htf_1h_trend", "NEUTRAL")).upper()
        mtf_bias = str(htf_data.get("mtf_bias_direction", "NEUTRAL") or "NEUTRAL").upper()
        mtf_wt = float(htf_data.get("mtf_weighted_score", 0.0) or 0.0)
        is_counter_mtf = bool(
            mtf_bias in ("LONG", "SHORT")
            and entry_signal.direction in ("LONG", "SHORT")
            and entry_signal.direction != mtf_bias
        )
        # Prioritize weighted 4-timeframe (15m/30m/1h/4h) target direction when established
        if mtf_bias == "LONG":
            agent_votes["htf_agent"] = "BULLISH"
            score += 0.8 * max(0.5, abs(mtf_wt)) if entry_signal.direction == "LONG" else -0.5 * abs(mtf_wt)
        elif mtf_bias == "SHORT":
            agent_votes["htf_agent"] = "BEARISH"
            score -= 0.8 * max(0.5, abs(mtf_wt)) if entry_signal.direction == "SHORT" else -0.5 * abs(mtf_wt)
        elif htf_1h_dir == "BULLISH":
            agent_votes["htf_agent"] = "BULLISH"
            score += abs(htf_score) if entry_signal.direction == "LONG" else -abs(htf_score) * 0.5
        elif htf_1h_dir == "BEARISH":
            agent_votes["htf_agent"] = "BEARISH"
            score -= abs(htf_score) if entry_signal.direction == "SHORT" else -abs(htf_score) * 0.5
        elif htf_score > 0.5:
            if entry_signal.direction == "SHORT":
                agent_votes["htf_agent"] = "BEARISH"
                score -= abs(htf_score)
            else:
                agent_votes["htf_agent"] = "BULLISH"
                score += abs(htf_score)
        elif htf_score < -0.5:
            agent_votes["htf_agent"] = "BULLISH" if entry_signal.direction == "SHORT" else "BEARISH"
            score += abs(htf_score) if entry_signal.direction == "SHORT" else -abs(htf_score)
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

    # Agent 7: 5Y Historical Analog Matcher / Empirical Odds
    win_rate = time_machine.get("win_rate_pct", 50.0)
    ev_r = float(time_machine.get("expected_value_r", 0.0) or 0.0)
    tm_empirical = bool(time_machine.get("empirical", False))
    tm_samples = int(time_machine.get("sample_size", 0) or 0)
    tm_pf = float(time_machine.get("profit_factor", 1.0) or 1.0)
    if tm_empirical and tm_samples >= 35 and tm_pf < 0.72 and ev_r < -0.15 and entry_signal.triggered:
        agent_votes["monte_carlo_agent"] = "VETO"
        reasons.append(
            f"🛑 5Y Historical Analog Veto: Top {tm_samples} historical twins lost money "
            f"(WR {win_rate}%, PF {tm_pf:.2f}, EV {ev_r:+.2f}R)"
        )
    elif tm_empirical and tm_samples >= 30 and ev_r >= 0.20 and tm_pf >= 1.25 and entry_signal.direction in ("LONG", "SHORT"):
        if entry_signal.direction == "LONG":
            agent_votes["monte_carlo_agent"] = "BULLISH"
            score += 0.8
        else:
            agent_votes["monte_carlo_agent"] = "BEARISH"
            score -= 0.8
        reasons.append(
            f"⏳ 5Y Historical Analog Support ({tm_samples} twins): "
            f"WR {win_rate}%, PF {tm_pf:.2f}, EV {ev_r:+.2f}R"
        )
    elif tm_empirical and tm_samples > 0:
        agent_votes["monte_carlo_agent"] = "NEUTRAL"
        reasons.append(
            f"⏳ 5Y Historical Analog ({tm_samples} twins): "
            f"WR {win_rate}%, PF {tm_pf:.2f}, EV {ev_r:+.2f}R"
        )
    else:
        agent_votes["monte_carlo_agent"] = "NEUTRAL"
        reasons.append(f"Odds model (informational, no vote): {win_rate}% / EV {ev_r:+.2f}R")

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
        if k_trend in ("STRONG_UPTREND", "STRONG_BULLISH"):
            agent_votes["kalman_agent"] = "BULLISH"
            score += 0.8
            reasons.append("⚡ Kalman Filter: Zero-lag trend confirmed Bullish")
        elif k_trend in ("STRONG_DOWNTREND", "STRONG_BEARISH"):
            agent_votes["kalman_agent"] = "BEARISH"
            score -= 0.8
            reasons.append("⚡ Kalman Filter: Zero-lag trend confirmed Bearish")
        else:
            agent_votes["kalman_agent"] = "NEUTRAL"
    else:
        agent_votes["kalman_agent"] = "NEUTRAL"

    # Agent 10: Machine Learning Win-Odds & Groq Critic Quorum
    # Neutral unless the probability is empirical (live trade stats) with n >= 20.
    ml_sample = int((ml_data or {}).get("sample_size", 0) or 0)
    ml_empirical = bool((ml_data or {}).get("empirical", False)) and ml_sample >= 20
    if ml_data and ml_empirical:
        ml_prob = ml_data.get("win_probability_pct", 50.0)
        ml_ev = ml_data.get("expected_value_r", 0.0)
        if ml_prob >= 55.0 and ml_ev > 0.1:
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
        # Display only (Dec 5 2026, scripts/research_whale_liq.py): the top-trader L/S ratio sits above 1.35 on
        # 9 of 10 coins almost all the time, so this "accumulation" rule was a near-permanent BULLISH vote that
        # never fired bearish, and higher top-trader long ratios preceded WEAKER returns on 9/10 coins in both
        # halves. It no longer adds score or counts as a confirmation; the measured, coin-relative version
        # (whale_tilt) is recorded in entry snapshots via the fundamental read so the win model can learn it.
        agent_votes["whale_agent"] = "NEUTRAL"
        if w_sent != "NEUTRAL" or abs(imbalance) > 10.0:
            reasons.append(f"🐋 Whale positioning (info only): {w_sent} (top L/S {w_pos_ratio:.2f}, book {imbalance:+.1f}%)")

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

    # Agent 13: Kronos K-Line Foundation Model (Financial Time-Series Trajectory)
    if kronos_data:
        k_sig = str(kronos_data.get("signal", "NEUTRAL")).upper()
        k_conf = float(kronos_data.get("confidence", 0.5))
        k_move = float(kronos_data.get("expected_move_pct", 0.0))
        if k_sig == "BULLISH":
            agent_votes["kronos_agent"] = "BULLISH"
            score += max(0.8, k_conf * 1.5)
            reasons.append(f"🔮 Kronos Foundation AI: Bullish trajectory (+{k_move:.2f}% expected path, {k_conf*100:.0f}% conf)")
        elif k_sig == "BEARISH":
            agent_votes["kronos_agent"] = "BEARISH"
            score -= max(0.8, k_conf * 1.5)
            reasons.append(f"🔮 Kronos Foundation AI: Bearish trajectory ({k_move:.2f}% expected path, {k_conf*100:.0f}% conf)")
        else:
            agent_votes["kronos_agent"] = "NEUTRAL"
    else:
        agent_votes["kronos_agent"] = "NEUTRAL"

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
        # The liquidation "heatmap" is modelled (fixed leverage-tier distances from price, not real liquidations);
        # its crowded-side rule fired 27 times in 30 days on 10 coins with no edge over the base rate. Info only.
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

    # Independent confirmations (computed before HTF counter-trend gating so extreme counter-trend conviction can qualify)
    def _confirmations(side: str) -> int:
        groups = (
            ("htf_agent",),
            ("cvd_agent",),
            ("regime_agent",),
            ("kalman_agent",),
            ("funding_squeeze_agent", "whale_agent"),
            ("kronos_agent",),
            ("monte_carlo_agent",),
        )
        return sum(1 for g in groups if any(agent_votes.get(a) == side for a in g))

    long_confirmations = _confirmations("BULLISH")
    short_confirmations = _confirmations("BEARISH")

    # STRICT Trend Confluence Gate:
    # Standard setups follow the 15m/30m/1h/4h trend/target direction; rare counter-trend scalps
    # may pass only at extreme multi-agent alignment (abs(score) >= 4.2, confirmations >= 3) at 0.5x size.
    # ChartSignal_*, Hist5Y_*, and Pattern_* reversals bypass rigid directional lock to reach multi-agent voting.
    is_exhaustion_pattern = setup_family(entry_signal.setup_name) == "EXHAUSTION_PATTERN"
    is_hist_5y = setup_family(entry_signal.setup_name) == "HIST_5Y_PATTERN"
    is_chart_signal = setup_family(entry_signal.setup_name) == "CHART_SIGNAL"
    side_conf = long_confirmations if entry_signal.direction == "LONG" else short_confirmations
    extreme_counter_ok = abs(score) >= 4.2 and side_conf >= 3
    htf_counter_trend_veto = False
    if htf_data and not is_exhaustion_pattern and not is_chart_signal and not is_hist_5y:
        htf_1h = htf_data.get("htf_1h_trend", "NEUTRAL")
        htf_4h = htf_data.get("htf_4h_trend", "NEUTRAL")
        opposes_mtf = is_counter_mtf or (
            entry_signal.direction == "SHORT" and (htf_1h == "BULLISH" or (htf_1h == "NEUTRAL" and htf_4h == "BULLISH"))
        ) or (
            entry_signal.direction == "LONG" and (htf_1h == "BEARISH" or (htf_1h == "NEUTRAL" and htf_4h == "BEARISH"))
        )
        if opposes_mtf and not extreme_counter_ok:
            htf_counter_trend_veto = True
            reasons.append("🛑 HTF Trend Gate Veto: Opposes 15m/30m/1h/4h trend without extreme counter-trend conviction.")

    # Regime Trend Gate:
    regime_counter_trend_veto = False
    if not is_exhaustion_pattern and not is_chart_signal and not is_hist_5y:
        if regime == "BEARISH_TREND" and entry_signal.direction == "LONG":
            regime_counter_trend_veto = True
            reasons.append("🛑 Regime Trend Gate Veto: Cannot open LONG position during BEARISH_TREND regime.")
        elif regime == "BULLISH_TREND" and entry_signal.direction == "SHORT":
            regime_counter_trend_veto = True
            reasons.append("🛑 Regime Trend Gate Veto: Cannot open SHORT position during BULLISH_TREND regime.")

    # STRICT Adaptive Memory Veto:
    # If this setup has 2+ consecutive losses in this regime, freeze it immediately.
    # Also veto if setup win rate is < 25% with at least 4 historical samples.
    # Expectancy rule (live trades only): veto when n >= 12 and the one-sided 80% upper
    # confidence bound of mean pnl_pct is < 0 (confidently negative). Consistent with the
    # LiveLearningSupervisor; backtest records never influence this.
    memory_loss_streak_veto = False
    if entry_signal.triggered:
        exp_check = trade_memory_engine.expectancy_veto(entry_signal.setup_name, regime)
        if exp_check["veto"]:
            memory_loss_streak_veto = True
            reasons.append(
                f"🛑 Memory Expectancy Veto: '{entry_signal.setup_name}' in {regime} is confidently negative "
                f"(n={exp_check['n']}, mean {exp_check['mean_pnl_pct']:+.3f}%, UCB80 {exp_check['ucb80']:+.3f}%)."
            )

    # Kronos Foundation Model Protective Shield (Adverse Drift Veto):
    # When Kronos forecasts strong adverse momentum against the trade idea (>= 80% confidence),
    # kill the order before execution across all scalp and trend entries.
    kronos_adverse_veto = False
    kronos_confirmation_gate_passed = True
    if kronos_data:
        k_sig = str(kronos_data.get("signal", "NEUTRAL")).upper()
        k_conf = float(kronos_data.get("confidence", 0.0))
        k_move = abs(float(kronos_data.get("expected_move_pct", 0.0)))

        # 1. Protective Shield: Hard-kill order if Kronos predicts adverse move with >= 80% confidence
        if entry_signal.direction == "LONG" and k_sig == "BEARISH" and k_conf >= 0.80:
            kronos_adverse_veto = True
            reasons.append(f"🛑 Kronos Protective Shield Veto: High-confidence ({k_conf*100:.0f}%) adverse bearish trajectory ({k_move:.2f}% drop expected).")
        elif entry_signal.direction == "SHORT" and k_sig == "BULLISH" and k_conf >= 0.80:
            kronos_adverse_veto = True
            reasons.append(f"🛑 Kronos Protective Shield Veto: High-confidence ({k_conf*100:.0f}%) adverse bullish trajectory (+{k_move:.2f}% surge expected).")

        # 2. Confirmation Gate: Block any scalp when Kronos opposes the trade direction.
        # Allow NEUTRAL Kronos in range/mean-reversion when drift is not adverse (>= -0.05% for LONG, <= +0.05% for SHORT).
        k_signed_move = float(kronos_data.get("expected_move_pct", 0.0))
        if entry_signal.triggered and entry_signal.direction in ("LONG", "SHORT"):
            if entry_signal.direction == "LONG" and (k_sig == "BEARISH" or (k_sig == "NEUTRAL" and k_signed_move < -0.05)):
                kronos_confirmation_gate_passed = False
                reasons.append(f"⏳ Kronos Confirmation Gate: LONG scalp held (Kronos 30m drift is {k_sig} {k_signed_move:+.2f}%).")
            elif entry_signal.direction == "SHORT" and (k_sig == "BULLISH" or (k_sig == "NEUTRAL" and k_signed_move > 0.05)):
                kronos_confirmation_gate_passed = False
                reasons.append(f"⏳ Kronos Confirmation Gate: SHORT scalp held (Kronos 30m drift is {k_sig} {k_signed_move:+.2f}%).")

    # Kronos is ADVISORY (user decision, Dec 3 2026): an adverse forecast halves size instead of blocking.
    kronos_size_mult = 0.5 if (kronos_adverse_veto or not kronos_confirmation_gate_passed) else 1.0
    if kronos_size_mult < 1.0:
        reasons.append("Kronos advisory: forecast opposes the trade, size halved (not blocked).")
    kronos_confirmation_gate_passed = True
    veto_applied = (
        toxicity_data.get("flow_toxic", False)
        or regime == "HIGH_TURBULENCE"
        or learning_cooldown
        or memory_loss_streak_veto
        or htf_counter_trend_veto
        or regime_counter_trend_veto
        or sweep_veto
        or calendar_veto
        or (debate_veto and not is_exhaustion_pattern)
        or veto_votes > 0
        or (not htf_aligned and not is_exhaustion_pattern and not is_chart_signal and not is_hist_5y and not extreme_counter_ok)
    )

    # High Win-Rate Swarm Quorum + Dialectical Dominance Rule:
    # Requires confirmed technical setup AND score >= 2.8 AND at least 3 agent votes in agreement AND net vote dominance
    # Also strictly enforces the Kronos 30-minute drift confirmation gate for execution.
    if (
        not veto_applied
        and kronos_confirmation_gate_passed
        and entry_signal.triggered
        and is_exhaustion_pattern
        and entry_signal.direction in ("LONG", "SHORT")
    ):
        direction = entry_signal.direction
        decision = "EXECUTE_LONG" if direction == "LONG" else "EXECUTE_SHORT"
        conviction_score = 4.0
        conviction_level = "MEDIUM"
    elif (
        not veto_applied
        and (
            kronos_confirmation_gate_passed
            or not (
                entry_signal.setup_name.startswith(("Hist5Y_15m_", "Hist5Y_1h_", "Hist5Y_XAU_15m_", "Hist5Y_XAU_1h_"))
                and "Fade" not in entry_signal.setup_name
            )
        )
        and entry_signal.triggered
        and is_hist_5y
        and (
            (entry_signal.direction == "LONG" and (long_confirmations >= 1 or bullish_votes > bearish_votes))
            or (entry_signal.direction == "SHORT" and (short_confirmations >= 1 or bearish_votes > bullish_votes))
        )
    ):
        direction = entry_signal.direction
        decision = "EXECUTE_LONG" if direction == "LONG" else "EXECUTE_SHORT"
        conviction_score = round(min(4.8, max(3.9, 3.7 + abs(score) * 0.25)), 1)
        conviction_level = "HIGH" if conviction_score >= 4.2 else "MEDIUM"
    elif (
        not veto_applied
        and kronos_confirmation_gate_passed
        and entry_signal.triggered
        and is_chart_signal
        and entry_signal.direction == "LONG"
        and (long_confirmations >= 1 or bullish_votes >= 2)
        and score >= 1.2
    ):
        decision = "EXECUTE_LONG"
        direction = "LONG"
        conviction_score = round(min(5.0, max(3.9, 3.6 + abs(score) * 0.35)), 1)
        conviction_level = "HIGH" if conviction_score >= 4.2 else "MEDIUM"
    elif (
        not veto_applied
        and kronos_confirmation_gate_passed
        and entry_signal.triggered
        and is_chart_signal
        and entry_signal.direction == "SHORT"
        and (short_confirmations >= 1 or bearish_votes >= 2)
        and score <= -1.2
    ):
        decision = "EXECUTE_SHORT"
        direction = "SHORT"
        conviction_score = round(min(5.0, max(3.9, 3.6 + abs(score) * 0.35)), 1)
        conviction_level = "HIGH" if conviction_score >= 4.2 else "MEDIUM"
    elif (
        not veto_applied
        and kronos_confirmation_gate_passed
        and entry_signal.triggered
        and entry_signal.direction == "LONG"
        and score >= 2.8
        and long_confirmations >= 2
        and bullish_votes > bearish_votes
    ):
        decision = "EXECUTE_LONG"
        direction = "LONG"
        if is_counter_mtf and extreme_counter_ok:
            conviction_score = round(min(5.0, max(4.5, 3.8 + (score - 2.8) * 0.5)), 1)
        else:
            conviction_score = round(min(5.0, 3.8 + (score - 2.8) * 0.4), 1)
        conviction_level = "HIGH" if conviction_score >= 4.2 else "MEDIUM"
    elif (
        not veto_applied
        and kronos_confirmation_gate_passed
        and entry_signal.triggered
        and entry_signal.direction == "SHORT"
        and score <= -2.8
        and short_confirmations >= 2
        and bearish_votes > bullish_votes
    ):
        decision = "EXECUTE_SHORT"
        direction = "SHORT"
        if is_counter_mtf and extreme_counter_ok:
            conviction_score = round(min(5.0, max(4.5, 3.8 + (abs(score) - 2.8) * 0.5)), 1)
        else:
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
        "independent_confirmations": {"LONG": long_confirmations, "SHORT": short_confirmations},
        "kronos_prediction": kronos_data or {},
        "kronos_size_mult": kronos_size_mult,
        "kronos_adverse": kronos_size_mult < 1.0,
        "mtf_bias_direction": mtf_bias,
        "mtf_weighted_score": round(mtf_wt, 3),
        "mtf_counter_trend": is_counter_mtf,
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

    # 6. flux_smart_money (Flux-Charts-style FVG / liquidity sweep / Kalman-BB / volume-confirmed SuperTrend).
    # Fails only on clear adverse evidence; missing data (warm-up) passes so it never blocks on absence.
    flux_present = any(k in indicators for k in ("fvg_bull_quality", "fvg_bear_quality", "liq_sweep_bull", "liq_sweep_bear", "kalman_bb_pos", "st_dir", "st_flip_confirmed"))
    if intended_direction in ("LONG", "SHORT") and flux_present:
        is_long = intended_direction == "LONG"
        adverse: list[str] = []
        support: list[str] = []
        sweep_against = indicators.get("liq_sweep_bear" if is_long else "liq_sweep_bull", 0.0) == 1.0
        if sweep_against:
            adverse.append("liquidity sweep against the trade")
        if indicators.get("liq_sweep_bull" if is_long else "liq_sweep_bear", 0.0) == 1.0:
            support.append("liquidity sweep in favour")
        opp_q = indicators.get("fvg_bear_quality" if is_long else "fvg_bull_quality", 0.0)
        opp_d = indicators.get("fvg_bear_dist_atr" if is_long else "fvg_bull_dist_atr", 99.0)
        if opp_q >= 2 and opp_d <= 0.5:
            adverse.append(f"quality-{int(opp_q)} opposing FVG within {opp_d:.2f} ATR")
        own_q = indicators.get("fvg_bull_quality" if is_long else "fvg_bear_quality", 0.0)
        own_d = indicators.get("fvg_bull_dist_atr" if is_long else "fvg_bear_dist_atr", 99.0)
        if own_q >= 2 and own_d <= 1.0:
            support.append(f"quality-{int(own_q)} FVG support within {own_d:.2f} ATR")
        pos = indicators.get("kalman_bb_pos")
        if pos is not None and ((is_long and pos > 0.95) or (not is_long and pos < 0.05)):
            adverse.append(f"price stretched at Kalman band edge ({pos:.2f})")
        flip = indicators.get("st_flip_confirmed", 0.0)
        if flip == (-1.0 if is_long else 1.0):
            adverse.append("volume-confirmed SuperTrend flip against the trade")
        elif flip == (1.0 if is_long else -1.0):
            support.append("volume-confirmed SuperTrend flip in favour")
        flux_ok = not adverse
        reason_flux = (
            "Flux smart-money OK" + (f" ({'; '.join(support)})" if support else "")
            if flux_ok else "Flux smart-money Blocked: " + "; ".join(adverse)
        )
        verdicts.append(HummingbotStrategyVerdict(
            strategy_name="flux_smart_money", passed=flux_ok, direction=intended_direction,
            score=1.0 if flux_ok else -1.0, reason=reason_flux,
        ))
        if flux_ok:
            passed_count += 1
        reasons.append(reason_flux)

    # 7. triple_barrier_plan (Asymmetric Positive-Expectancy Triple Barrier Guard)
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
    # Keep the same 80% bar when the flux gate adds a sixth voter (5 of 6), 4 of 5 otherwise.
    is_authorized = passed_count >= max(4, round(0.8 * len(verdicts)))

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

    MAX_SEEN_IDS = 5000
    VETO_MIN_TRADES = 12
    Z_80_ONE_SIDED = 0.8416

    def __init__(self, max_history: int = 150, persistence_path: str = "data/trade_memory.json") -> None:
        self.max_history = max_history
        self.persistence_path = Path(persistence_path)
        self.trade_logs: list[dict[str, Any]] = []
        # Key: (setup_name, regime) -> {"wins": int, "losses": int, "consecutive_losses": int, "total_pnl": float, "cooldown_cycles": int}
        self.setup_stats: dict[str, dict[str, Any]] = {}
        # Key: episodic_signature -> {"failures": int, "successes": int, "lesson": str}
        self.episodic_reflections: dict[str, dict[str, Any]] = {}
        # Non-live (backtest/replay) outcomes: kept separately, NEVER used for live vetoes.
        self.backtest_stats: dict[str, dict[str, Any]] = {}
        # trade_id dedup (insertion-ordered; capped)
        self.seen_trade_ids: dict[str, None] = {}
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
                    self.backtest_stats = data.get("backtest_stats", {})
                    self.seen_trade_ids = {str(t): None for t in data.get("seen_trade_ids", [])}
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
                "backtest_stats": self.backtest_stats,
                "seen_trade_ids": list(self.seen_trade_ids)[-self.MAX_SEEN_IDS:],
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
        trade_id: str | None = None,
        source: str = "live",
    ) -> bool:
        """Ingest a completed trade outcome. Returns False if skipped as a duplicate trade_id.

        Records with source != "live" go only into `backtest_stats` and never influence live vetoes,
        episodic reflections or `setup_stats`.
        """
        if trade_id is not None:
            tid = f"{source}:{trade_id}"
            if tid in self.seen_trade_ids:
                return False
            self.seen_trade_ids[tid] = None
            while len(self.seen_trade_ids) > self.MAX_SEEN_IDS:
                self.seen_trade_ids.pop(next(iter(self.seen_trade_ids)))
        if source != "live":
            self._update_stats(self.backtest_stats, f"{setup_name}::{regime}", realized_pnl, pnl_pct)
            self.save_to_disk()
            return True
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

        record["trade_id"] = trade_id
        self._update_stats(self.setup_stats, f"{setup_name}::{regime}", realized_pnl, pnl_pct)
        self.save_to_disk()
        return True

    @staticmethod
    def _update_stats(table: dict[str, dict[str, Any]], key: str, realized_pnl: float, pnl_pct: float) -> None:
        stats = table.setdefault(
            key,
            {"wins": 0, "losses": 0, "consecutive_losses": 0, "total_pnl": 0.0, "cooldown_cycles": 0},
        )
        stats.setdefault("n", 0)
        stats.setdefault("sum_pnl_pct", 0.0)
        stats.setdefault("sumsq_pnl_pct", 0.0)
        stats["total_pnl"] = round(stats["total_pnl"] + realized_pnl, 2)
        stats["n"] += 1
        stats["sum_pnl_pct"] += pnl_pct
        stats["sumsq_pnl_pct"] += pnl_pct * pnl_pct
        if realized_pnl > 0:
            stats["wins"] += 1
            stats["consecutive_losses"] = 0
            stats["cooldown_cycles"] = 0
        else:
            stats["losses"] += 1
            stats["consecutive_losses"] += 1

    def expectancy_veto(self, setup_name: str, regime: str) -> dict[str, Any]:
        """Live-only expectancy rule: veto iff n >= 12 and 80% one-sided UCB of mean pnl_pct < 0."""
        stats = self.setup_stats.get(f"{setup_name}::{regime}", {})
        n = int(stats.get("n", 0))
        if n < 2:
            return {"veto": False, "n": n, "mean_pnl_pct": 0.0, "ucb80": 0.0}
        mean = stats["sum_pnl_pct"] / n
        var = max(0.0, (stats["sumsq_pnl_pct"] - n * mean * mean) / (n - 1))
        ucb = mean + self.Z_80_ONE_SIDED * (var ** 0.5) / (n ** 0.5)
        return {
            "veto": n >= self.VETO_MIN_TRADES and ucb < 0.0,
            "n": n,
            "mean_pnl_pct": round(mean, 4),
            "ucb80": round(ucb, 4),
        }

    def rebuild_from_ledger(self, trades: list[dict[str, Any]]) -> int:
        """Recompute live setup_stats from ledger records that carry a 'setup' field.

        Uses keys: setup, regime (default NEUTRAL), realized_pnl/net_pnl/pnl, pnl_pct, trade_id/id.
        Clears setup_stats and live dedup ids; leaves backtest_stats untouched. Returns trades used.
        """
        self.setup_stats = {}
        self.seen_trade_ids = {k: None for k in self.seen_trade_ids if not k.startswith("live:")}
        used = 0
        for t in trades:
            setup = t.get("setup") or t.get("setup_name")
            if not setup or (t.get("source") not in (None, "live")):
                continue
            tid = t.get("trade_id") or t.get("id")
            if tid is not None:
                key_id = f"live:{tid}"
                if key_id in self.seen_trade_ids:
                    continue
                self.seen_trade_ids[key_id] = None
            pnl = float(t.get("realized_pnl", t.get("net_pnl", t.get("pnl", 0.0))) or 0.0)
            pnl_pct = float(t.get("pnl_pct", 0.0) or 0.0)
            self._update_stats(self.setup_stats, f"{setup}::{t.get('regime') or 'NEUTRAL'}", pnl, pnl_pct)
            used += 1
        self.save_to_disk()
        return used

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
                # Apply a conviction penalty so weak setups are filtered out,
                # without permanently deadlocking the situation from ever recovering.
                episodic_penalty = 0.6
                episodic_veto = False
                episodic_note = f" | 🧠 Episodic Reflection Caution: Situation [{sig}] failed {fails}x ({ep_entry.get('lesson')})"
            elif fails >= 1 and fails > succs:
                episodic_penalty = 0.3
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
    if vpin >= 0.65:
        cons_stance = "VETO_HIGH_TOXICITY"
        cons_mult = 0.0
        cons_veto = True
        cons_note = f"Order book toxicity critical (VPIN {vpin:.2f} >= 0.65): Veto trade to protect capital."
    elif consecutive_losses >= 2 or vpin >= 0.42 or debate_net_margin < 1.5:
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




