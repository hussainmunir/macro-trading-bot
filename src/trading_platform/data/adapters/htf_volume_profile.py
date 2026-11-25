"""Higher-Timeframe (HTF) Confluence and Institutional Volume Profile (VWAP) Engine.

Enforces:
1. HTF Trend Alignment: Checks 1-hour and 4-hour trend slopes (SMA50 / EMA200).
   Never take 1m/5m long trades into HTF bearish resistance or shorts into HTF bullish support.
2. Volume Profile & Anchored VWAP:
   Calculates Value Area High (VAH), Value Area Low (VAL), and Point of Control (POC).
   Trades initiated at the outer edge of Value Area have significantly higher statistical expectancy.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class VolumeProfileLevels:
    poc_price: float       # Point of Control (highest volume traded)
    vah_price: float       # Value Area High (top 70% volume boundary)
    val_price: float       # Value Area Low (bottom 70% volume boundary)
    vwap_price: float      # Volume Weighted Average Price
    in_value_area: bool    # Whether current price is inside VAL-VAH


@dataclass
class HTFConfluenceResult:
    instrument_id: str
    current_price: float
    htf_1h_trend: str      # "BULLISH", "BEARISH", "NEUTRAL"
    htf_4h_trend: str      # "BULLISH", "BEARISH", "NEUTRAL"
    volume_profile: VolumeProfileLevels
    htf_aligned: bool      # True if trade direction matches HTF trend
    confluence_score: float # -2.0 to +2.0
    reason: str
    htf_15m_trend: str = "NEUTRAL"
    htf_30m_trend: str = "NEUTRAL"
    mtf_bias_direction: str = "NEUTRAL"  # "LONG", "SHORT", "NEUTRAL"
    mtf_weighted_score: float = 0.0      # -1.0 to +1.0
    mtf_target_price: float | None = None
    mtf_aligned_count: int = 0
    is_counter_htf: bool = False


def compute_volume_profile(candles: list[dict[str, Any]], current_price: float) -> VolumeProfileLevels:
    """Calculate institutional VWAP, POC, VAH, and VAL from historical volume buckets."""
    if not candles:
        return VolumeProfileLevels(
            poc_price=current_price,
            vah_price=round(current_price * 1.015, 2),
            val_price=round(current_price * 0.985, 2),
            vwap_price=current_price,
            in_value_area=True,
        )

    # 1. Compute VWAP
    total_vol = 0.0
    cum_pv = 0.0
    price_buckets: dict[float, float] = {}

    for c in candles:
        p = float(c.get("close", current_price))
        v = float(c.get("volume", 1.0))
        total_vol += v
        cum_pv += p * v

        # Bucket price to 0.1% increments
        bucket = round(p, 1 if current_price > 100 else 3)
        price_buckets[bucket] = price_buckets.get(bucket, 0.0) + v

    vwap = (cum_pv / total_vol) if total_vol > 0 else current_price

    # 2. Compute Point of Control (POC)
    poc_price = max(price_buckets.keys(), key=lambda b: price_buckets[b]) if price_buckets else current_price

    # 3. Compute Value Area (70% of total volume)
    target_va_vol = total_vol * 0.70
    sorted_buckets = sorted(price_buckets.items(), key=lambda x: x[1], reverse=True)

    accumulated = 0.0
    va_prices: list[float] = []
    for b_price, b_vol in sorted_buckets:
        accumulated += b_vol
        va_prices.append(b_price)
        if accumulated >= target_va_vol:
            break

    vah = max(va_prices) if va_prices else current_price * 1.015
    val = min(va_prices) if va_prices else current_price * 0.985
    in_value = (val <= current_price <= vah)

    return VolumeProfileLevels(
        poc_price=round(poc_price, 2),
        vah_price=round(vah, 2),
        val_price=round(val, 2),
        vwap_price=round(vwap, 2),
        in_value_area=in_value,
    )


def _ema_last(values: list[float], period: int) -> float:
    """Compute final EMA value seeded by SMA."""
    if not values:
        return 0.0
    if len(values) < period:
        return sum(values) / float(len(values))
    k = 2.0 / (period + 1.0)
    prev = sum(values[:period]) / float(period)
    for v in values[period:]:
        prev = v * k + prev * (1.0 - k)
    return prev


def _analyze_tf_trend(
    candles: list[dict[str, Any]] | None,
    current_price: float,
) -> tuple[str, float, float | None, float | None]:
    """Return (trend_label, signed_score in [-1, +1], swing_high, swing_low) for one timeframe."""
    if not candles:
        return "NEUTRAL", 0.0, None, None
    closes = [float(c.get("close", current_price)) for c in candles]
    highs = [float(c.get("high", c.get("close", current_price))) for c in candles]
    lows = [float(c.get("low", c.get("close", current_price))) for c in candles]
    swing_high = max(highs[-24:]) if highs else None
    swing_low = min(lows[-24:]) if lows else None

    if len(closes) >= 21:
        ema9 = _ema_last(closes, 9)
        ema21 = _ema_last(closes, 21)
        px = current_price or closes[-1]
        if ema9 > ema21 and px > ema21:
            return "BULLISH", 1.0, swing_high, swing_low
        if ema9 < ema21 and px < ema21:
            return "BEARISH", -1.0, swing_high, swing_low
        if ema9 > ema21:
            return "BULLISH", 0.5, swing_high, swing_low
        if ema9 < ema21:
            return "BEARISH", -0.5, swing_high, swing_low
        return "NEUTRAL", 0.0, swing_high, swing_low

    if len(closes) >= 5:
        avg = sum(closes) / float(len(closes))
        px = current_price or closes[-1]
        if px > avg:
            return "BULLISH", 0.5, swing_high, swing_low
        if px < avg:
            return "BEARISH", -0.5, swing_high, swing_low
    return "NEUTRAL", 0.0, swing_high, swing_low


_TF_WEIGHTS: dict[str, float] = {"4h": 0.35, "1h": 0.30, "30m": 0.20, "15m": 0.15}


def evaluate_htf_confluence(
    instrument_id: str,
    current_price: float,
    intended_direction: str = "NEUTRAL",
    hourly_candles: list[dict[str, Any]] | None = None,
    candles_15m: list[dict[str, Any]] | None = None,
    candles_30m: list[dict[str, Any]] | None = None,
    candles_4h: list[dict[str, Any]] | None = None,
) -> HTFConfluenceResult:
    """Assess higher timeframe (15m, 30m, 1h, 4h) weighted trend, target price, and Value Area boundaries."""
    candles = hourly_candles or []
    vp = compute_volume_profile(candles, current_price)

    t_15m, s_15m, sh_15m, sl_15m = _analyze_tf_trend(candles_15m, current_price)
    t_30m, s_30m, sh_30m, sl_30m = _analyze_tf_trend(candles_30m, current_price)

    # 1h trend (also preserves simple fallback when minimal candles are provided)
    if len(candles) >= 20:
        t_1h, s_1h, sh_1h, sl_1h = _analyze_tf_trend(candles, current_price)
        closes_1h = [float(c.get("close", current_price)) for c in candles]
        fallback_4h = "BULLISH" if closes_1h[-1] > closes_1h[0] else "BEARISH"
    elif candles:
        t_1h = "BULLISH" if current_price >= vp.vwap_price else "BEARISH"
        s_1h = 0.5 if t_1h == "BULLISH" else -0.5
        sh_1h = max(float(c.get("high", current_price)) for c in candles)
        sl_1h = min(float(c.get("low", current_price)) for c in candles)
        fallback_4h = "NEUTRAL"
    else:
        t_1h, s_1h, sh_1h, sl_1h = "BULLISH" if current_price >= vp.vwap_price else "BEARISH", 0.0, None, None
        fallback_4h = "NEUTRAL"

    if candles_4h:
        t_4h, s_4h, sh_4h, sl_4h = _analyze_tf_trend(candles_4h, current_price)
    else:
        t_4h = fallback_4h
        s_4h = 0.5 if t_4h == "BULLISH" else (-0.5 if t_4h == "BEARISH" else 0.0)
        sh_4h, sl_4h = None, None

    tf_entries = [
        ("4h", candles_4h is not None or t_4h != "NEUTRAL", t_4h, s_4h, sh_4h, sl_4h),
        ("1h", bool(candles), t_1h, s_1h, sh_1h, sl_1h),
        ("30m", bool(candles_30m), t_30m, s_30m, sh_30m, sl_30m),
        ("15m", bool(candles_15m), t_15m, s_15m, sh_15m, sl_15m),
    ]
    total_w = sum(_TF_WEIGHTS[name] for name, avail, *_ in tf_entries if avail)
    if total_w > 0:
        weighted_score = sum(_TF_WEIGHTS[name] * s for name, avail, _lbl, s, *_ in tf_entries if avail) / total_w
    else:
        weighted_score = 0.0
    weighted_score = round(weighted_score, 3)

    if weighted_score >= 0.20:
        mtf_bias = "LONG"
    elif weighted_score <= -0.20:
        mtf_bias = "SHORT"
    else:
        mtf_bias = "NEUTRAL"

    expected_lbl = "BULLISH" if mtf_bias == "LONG" else ("BEARISH" if mtf_bias == "SHORT" else "")
    aligned_count = sum(1 for _name, avail, lbl, *_ in tf_entries if avail and expected_lbl and lbl == expected_lbl)

    # Higher-timeframe target price derived from swing extremes / Value Area
    target_price: float | None = None
    if mtf_bias == "LONG":
        up_targets = [sh for _n, av, _l, _s, sh, _sl in tf_entries if av and sh is not None and sh > current_price]
        if vp.vah_price > current_price:
            up_targets.append(vp.vah_price)
        if up_targets:
            target_price = round(max(up_targets) if any(x is not None and x > current_price for x in (sh_4h, sh_1h)) else min(up_targets), 4)
    elif mtf_bias == "SHORT":
        dn_targets = [sl for _n, av, _l, _s, _sh, sl in tf_entries if av and sl is not None and sl < current_price]
        if vp.val_price < current_price:
            dn_targets.append(vp.val_price)
        if dn_targets:
            target_price = round(min(dn_targets) if any(x is not None and x < current_price for x in (sl_4h, sl_1h)) else max(dn_targets), 4)

    # Evaluate alignment with intended direction
    score = 0.0
    aligned = True
    is_counter_htf = False
    reasons: list[str] = []

    avail_labels = [f"{nm}:{lbl[:4]}" for nm, av, lbl, *_ in reversed(tf_entries) if av]
    if avail_labels:
        tgt_str = f" target ${target_price:,.4g}" if target_price is not None else ""
        reasons.append(f"MTF {' '.join(avail_labels)} -> {mtf_bias}{tgt_str} (wt {weighted_score:+.2f})")

    if intended_direction in ("LONG", "SHORT"):
        if mtf_bias == intended_direction:
            score += 1.2 * max(0.5, abs(weighted_score))
            reasons.append(f"Aligned with 15m/30m/1h/4h {mtf_bias} target")
        elif mtf_bias in ("LONG", "SHORT") and intended_direction != mtf_bias:
            score -= 1.5
            aligned = False
            is_counter_htf = True
            reasons.append(f"Counter-trend against 15m/30m/1h/4h {mtf_bias} target")
        elif t_1h == ("BULLISH" if intended_direction == "LONG" else "BEARISH"):
            score += 1.0
            reasons.append(f"1h HTF Trend {t_1h.title()} (+1.0)")
        elif t_1h != "NEUTRAL":
            score -= 1.5
            aligned = False
            is_counter_htf = True
            reasons.append(f"HTF Warning: Counter-trend against 1h {t_1h.title()} trend")

    if intended_direction == "LONG":
        if current_price <= vp.val_price * 1.002:
            score += 1.0
            reasons.append(f"Institutional Value: Buying at Value Area Low (${vp.val_price:,.2f})")
        elif current_price >= vp.vah_price:
            score -= 1.0
            reasons.append(f"Warning: Buying at extended Value Area High (${vp.vah_price:,.2f})")
    elif intended_direction == "SHORT":
        if current_price >= vp.vah_price * 0.998:
            score += 1.0
            reasons.append(f"Institutional Value: Shorting at Value Area High (${vp.vah_price:,.2f})")
        elif current_price <= vp.val_price:
            score -= 1.0
            reasons.append(f"Warning: Shorting at oversold Value Area Low (${vp.val_price:,.2f})")

    return HTFConfluenceResult(
        instrument_id=instrument_id,
        current_price=current_price,
        htf_1h_trend=t_1h,
        htf_4h_trend=t_4h,
        volume_profile=vp,
        htf_aligned=aligned,
        confluence_score=round(score, 2),
        reason="; ".join(reasons) if reasons else "HTF Neutral",
        htf_15m_trend=t_15m,
        htf_30m_trend=t_30m,
        mtf_bias_direction=mtf_bias,
        mtf_weighted_score=weighted_score,
        mtf_target_price=target_price,
        mtf_aligned_count=aligned_count,
        is_counter_htf=is_counter_htf,
    )
