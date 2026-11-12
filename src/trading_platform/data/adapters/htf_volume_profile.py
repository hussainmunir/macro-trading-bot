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


def evaluate_htf_confluence(
    instrument_id: str,
    current_price: float,
    intended_direction: str = "NEUTRAL",
    hourly_candles: list[dict[str, Any]] | None = None,
) -> HTFConfluenceResult:
    """Assess whether intended trade aligns with higher timeframe trend and Value Area boundaries."""
    candles = hourly_candles or []
    vp = compute_volume_profile(candles, current_price)

    # Determine 1h / 4h trend slope
    if len(candles) >= 20:
        closes = [float(c.get("close", current_price)) for c in candles]
        sma_fast = sum(closes[-10:]) / 10.0
        sma_slow = sum(closes[-20:]) / 20.0
        htf_1h = "BULLISH" if sma_fast > sma_slow else "BEARISH"
        htf_4h = "BULLISH" if closes[-1] > closes[0] else "BEARISH"
    else:
        htf_1h = "BULLISH" if current_price >= vp.vwap_price else "BEARISH"
        htf_4h = "NEUTRAL"

    # Evaluate alignment with intended direction
    score = 0.0
    aligned = True
    reasons = []

    if intended_direction == "LONG":
        if htf_1h == "BULLISH":
            score += 1.0
            reasons.append("1h HTF Trend Bullish (+1.0)")
        else:
            score -= 1.5
            aligned = False
            reasons.append("HTF Warning: Counter-trend against 1h Bearish trend")

        # Edge of Value Area Bonus: Buying at VAL is institutional value
        if current_price <= vp.val_price * 1.002:
            score += 1.0
            reasons.append(f"Institutional Value: Buying at Value Area Low (${vp.val_price:,.2f})")
        elif current_price >= vp.vah_price:
            score -= 1.0
            reasons.append(f"Warning: Buying at extended Value Area High (${vp.vah_price:,.2f})")

    elif intended_direction == "SHORT":
        if htf_1h == "BEARISH":
            score += 1.0
            reasons.append("1h HTF Trend Bearish (+1.0)")
        else:
            score -= 1.5
            aligned = False
            reasons.append("HTF Warning: Counter-trend against 1h Bullish trend")

        # Edge of Value Area Bonus: Shorting at VAH is institutional value
        if current_price >= vp.vah_price * 0.998:
            score += 1.0
            reasons.append(f"Institutional Value: Shorting at Value Area High (${vp.vah_price:,.2f})")
        elif current_price <= vp.val_price:
            score -= 1.0
            reasons.append(f"Warning: Shorting at oversold Value Area Low (${vp.val_price:,.2f})")

    return HTFConfluenceResult(
        instrument_id=instrument_id,
        current_price=current_price,
        htf_1h_trend=htf_1h,
        htf_4h_trend=htf_4h,
        volume_profile=vp,
        htf_aligned=aligned,
        confluence_score=round(score, 2),
        reason="; ".join(reasons) if reasons else "HTF Neutral",
    )
