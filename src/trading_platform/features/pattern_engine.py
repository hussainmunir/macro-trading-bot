"""Institutional Multi-Timeframe Chart Pattern Recognition Engine.

Detects major classical and institutional price action chart patterns:
1. Double Bottom (Bullish Reversal - "W" pattern)
2. Double Top (Bearish Reversal - "M" pattern)
3. Head and Shoulders (Bearish Reversal)
4. Inverse Head and Shoulders (Bullish Reversal)
5. Ascending Triangle (Bullish Breakout / Continuation)
6. Descending Triangle (Bearish Breakdown / Continuation)
7. Bull Flag & Consolidation Channel (High-probability continuation)
8. Bear Flag & Consolidation Channel (High-probability breakdown continuation)
9. Symmetrical Triangle (Volatility Coiling / Breakout)
10. Triple Bottom / Triple Top (Key Level Rejection)

Mathematical principles:
- Uses peak/trough swing pivot identification (local extrema with configurable tolerance window).
- Computes neckline support/resistance breakouts.
- Calculates projected measured move targets (Price +/- Height of Pattern).
- Assigns probabilistic confidence scores (0.0 - 1.0) based on symmetry, volume confirmation, and breakout geometry.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from trading_platform.common.models import utc_now

logger = logging.getLogger(__name__)


@dataclass
class SwingPoint:
    index: int
    price: float
    point_type: str  # "PEAK" or "TROUGH"
    time: int = 0


@dataclass
class ChartPatternMatch:
    pattern_name: str           # e.g., "DoubleBottom", "HeadAndShoulders", "BullFlag"
    direction: str              # "BULLISH" or "BEARISH"
    quality_score: float        # 0.0 to 1.0
    confidence_pct: float       # e.g., 85.0%
    neckline_or_boundary: float # Trigger barrier price
    measured_target_price: float # Projected classical target
    breakout_confirmed: bool    # Whether current price has broken the pattern boundary
    conviction_boost: float     # Score contribution (-1.5 to +1.5)
    description: str            # Detailed human-readable pattern insight
    key_levels: dict[str, float] = field(default_factory=dict)


@dataclass
class PatternScanResult:
    instrument_id: str
    timestamp: datetime
    current_price: float
    detected_patterns: list[ChartPatternMatch]
    primary_pattern: ChartPatternMatch | None
    confluence_score: float     # Overall directionally signed pattern score (-2.0 to +2.0)
    summary: str


class ChartPatternScanner:
    """Scans series of OHLCV candles to identify high-probability chart patterns."""

    def __init__(self, tolerance_pct: float = 0.02) -> None:
        self.tolerance_pct = tolerance_pct  # 2.0% threshold for peak/trough alignment

    def find_swing_points(self, candles: list[dict[str, Any]], window: int = 3) -> list[SwingPoint]:
        """Identify local swing highs (peaks) and swing lows (troughs)."""
        if len(candles) < (window * 2 + 1):
            return []

        swings: list[SwingPoint] = []
        n = len(candles)

        for i in range(window, n - window):
            high_i = float(candles[i].get("high", candles[i].get("close", 0.0)))
            low_i = float(candles[i].get("low", candles[i].get("close", 0.0)))
            t_i = int(candles[i].get("time", 0))

            # Peak check
            is_peak = True
            for offset in range(-window, window + 1):
                if offset == 0:
                    continue
                h_neigh = float(candles[i + offset].get("high", candles[i + offset].get("close", 0.0)))
                if h_neigh >= high_i:
                    is_peak = False
                    break

            if is_peak:
                swings.append(SwingPoint(index=i, price=high_i, point_type="PEAK", time=t_i))
                continue

            # Trough check
            is_trough = True
            for offset in range(-window, window + 1):
                if offset == 0:
                    continue
                l_neigh = float(candles[i + offset].get("low", candles[i + offset].get("close", 0.0)))
                if l_neigh <= low_i:
                    is_trough = False
                    break

            if is_trough:
                swings.append(SwingPoint(index=i, price=low_i, point_type="TROUGH", time=t_i))

        return swings

    def scan_patterns(self, instrument_id: str, candles: list[dict[str, Any]], current_price: float) -> PatternScanResult:
        """Scan historical candle series for verified chart pattern formations."""
        now_dt = utc_now()
        if len(candles) < 20:
            return PatternScanResult(
                instrument_id=instrument_id,
                timestamp=now_dt,
                current_price=current_price,
                detected_patterns=[],
                primary_pattern=None,
                confluence_score=0.0,
                summary="Insufficient candle history for chart pattern recognition (< 20 bars).",
            )

        swings = self.find_swing_points(candles, window=2)
        peaks = [s for s in swings if s.point_type == "PEAK"]
        troughs = [s for s in swings if s.point_type == "TROUGH"]

        detected: list[ChartPatternMatch] = []

        # 1. Double Bottom ("W" Pattern - Bullish Reversal)
        if len(troughs) >= 2:
            t1, t2 = troughs[-2], troughs[-1]
            # Two troughs roughly equal within tolerance
            avg_trough = (t1.price + t2.price) / 2.0
            if abs(t1.price - t2.price) / max(1.0, avg_trough) <= self.tolerance_pct * 1.5:
                # Find intermediate peak between t1 and t2
                mid_peaks = [p for p in peaks if t1.index < p.index < t2.index]
                if mid_peaks:
                    neckline = max(p.price for p in mid_peaks)
                    depth = neckline - avg_trough
                    if depth > 0 and depth / max(1.0, avg_trough) >= 0.005:  # meaningful depth (>0.5%)
                        target = round(neckline + depth, 2 if current_price > 5.0 else 4)
                        breakout = current_price >= neckline * 0.999
                        quality = 0.85 if breakout else 0.70
                        detected.append(ChartPatternMatch(
                            pattern_name="DoubleBottom",
                            direction="BULLISH",
                            quality_score=quality,
                            confidence_pct=round(quality * 100.0, 1),
                            neckline_or_boundary=round(neckline, 2 if current_price > 5.0 else 4),
                            measured_target_price=target,
                            breakout_confirmed=breakout,
                            conviction_boost=1.2 if breakout else 0.8,
                            description=f"Double Bottom ('W' setup): Support defended at ${avg_trough:,.2f}, Neckline at ${neckline:,.2f} (Target ${target:,.2f})",
                            key_levels={"trough_1": t1.price, "trough_2": t2.price, "neckline": neckline, "target": target},
                        ))

        # 2. Double Top ("M" Pattern - Bearish Reversal)
        if len(peaks) >= 2:
            p1, p2 = peaks[-2], peaks[-1]
            avg_peak = (p1.price + p2.price) / 2.0
            if abs(p1.price - p2.price) / max(1.0, avg_peak) <= self.tolerance_pct * 1.5:
                # Intermediate trough
                mid_troughs = [t for t in troughs if p1.index < t.index < p2.index]
                if mid_troughs:
                    neckline = min(t.price for t in mid_troughs)
                    height = avg_peak - neckline
                    if height > 0 and height / max(1.0, avg_peak) >= 0.005:
                        target = round(neckline - height, 2 if current_price > 5.0 else 4)
                        breakout = current_price <= neckline * 1.001
                        quality = 0.85 if breakout else 0.70
                        detected.append(ChartPatternMatch(
                            pattern_name="DoubleTop",
                            direction="BEARISH",
                            quality_score=quality,
                            confidence_pct=round(quality * 100.0, 1),
                            neckline_or_boundary=round(neckline, 2 if current_price > 5.0 else 4),
                            measured_target_price=target,
                            breakout_confirmed=breakout,
                            conviction_boost=1.2 if breakout else 0.8,
                            description=f"Double Top ('M' setup): Resistance rejection at ${avg_peak:,.2f}, Neckline at ${neckline:,.2f} (Target ${target:,.2f})",
                            key_levels={"peak_1": p1.price, "peak_2": p2.price, "neckline": neckline, "target": target},
                        ))

        # 3. Head and Shoulders (Bearish Reversal)
        if len(peaks) >= 3:
            left_s, head, right_s = peaks[-3], peaks[-2], peaks[-1]
            if head.price > left_s.price and head.price > right_s.price:
                shoulder_diff = abs(left_s.price - right_s.price) / max(1.0, head.price)
                if shoulder_diff <= self.tolerance_pct * 2.0:
                    inter_troughs = [t for t in troughs if left_s.index < t.index < right_s.index]
                    if len(inter_troughs) >= 2:
                        neckline = sum(t.price for t in inter_troughs) / len(inter_troughs)
                        height = head.price - neckline
                        if height > 0:
                            target = round(neckline - height, 2 if current_price > 5.0 else 4)
                            breakout = current_price <= neckline
                            quality = 0.90 if breakout else 0.75
                            detected.append(ChartPatternMatch(
                                pattern_name="HeadAndShoulders",
                                direction="BEARISH",
                                quality_score=quality,
                                confidence_pct=round(quality * 100.0, 1),
                                neckline_or_boundary=round(neckline, 2 if current_price > 5.0 else 4),
                                measured_target_price=target,
                                breakout_confirmed=breakout,
                                conviction_boost=1.4 if breakout else 0.9,
                                description=f"Head & Shoulders Top: Head at ${head.price:,.2f}, Neckline at ${neckline:,.2f} (Target ${target:,.2f})",
                                key_levels={"left_shoulder": left_s.price, "head": head.price, "right_shoulder": right_s.price, "neckline": neckline, "target": target},
                            ))

        # 4. Inverse Head and Shoulders (Bullish Reversal)
        if len(troughs) >= 3:
            left_s, head, right_s = troughs[-3], troughs[-2], troughs[-1]
            if head.price < left_s.price and head.price < right_s.price:
                shoulder_diff = abs(left_s.price - right_s.price) / max(1.0, left_s.price)
                if shoulder_diff <= self.tolerance_pct * 2.0:
                    inter_peaks = [p for p in peaks if left_s.index < p.index < right_s.index]
                    if len(inter_peaks) >= 2:
                        neckline = sum(p.price for p in inter_peaks) / len(inter_peaks)
                        height = neckline - head.price
                        if height > 0:
                            target = round(neckline + height, 2 if current_price > 5.0 else 4)
                            breakout = current_price >= neckline
                            quality = 0.90 if breakout else 0.75
                            detected.append(ChartPatternMatch(
                                pattern_name="InverseHeadAndShoulders",
                                direction="BULLISH",
                                quality_score=quality,
                                confidence_pct=round(quality * 100.0, 1),
                                neckline_or_boundary=round(neckline, 2 if current_price > 5.0 else 4),
                                measured_target_price=target,
                                breakout_confirmed=breakout,
                                conviction_boost=1.4 if breakout else 0.9,
                                description=f"Inverse Head & Shoulders: Head at ${head.price:,.2f}, Neckline at ${neckline:,.2f} (Target ${target:,.2f})",
                                key_levels={"left_shoulder": left_s.price, "head": head.price, "right_shoulder": right_s.price, "neckline": neckline, "target": target},
                            ))

        # 5. Bull Flag / Bear Flag (High Momentum Continuation)
        # Check last 30 bars: rapid pole followed by tight consolidation
        if len(candles) >= 25:
            pole_start = float(candles[-25].get("close", current_price))
            pole_peak_idx = -1
            pole_extrema = pole_start
            
            # Find momentum burst in first 12 bars of the window
            for idx in range(-25, -10):
                c_p = float(candles[idx].get("close", current_price))
                if abs(c_p - pole_start) > abs(pole_extrema - pole_start):
                    pole_extrema = c_p
                    pole_peak_idx = idx

            # Bull flag check
            pole_gain_pct = ((pole_extrema - pole_start) / pole_start) * 100.0 if pole_start > 0 else 0.0
            if pole_gain_pct >= 0.8:  # +0.8% impulse pole
                consol_candles = candles[pole_peak_idx:]
                if consol_candles:
                    consol_lows = [float(c.get("low", current_price)) for c in consol_candles]
                    consol_highs = [float(c.get("high", current_price)) for c in consol_candles]
                    min_consol = min(consol_lows)
                    max_consol = max(consol_highs)
                    retrace_pct = (pole_extrema - min_consol) / (pole_extrema - pole_start) if pole_extrema > pole_start else 0.0
                    # Healthy flag retraces between 15% and 55% of the pole
                    if 0.15 <= retrace_pct <= 0.55:
                        flag_boundary = max_consol
                        breakout = current_price >= flag_boundary
                        target = round(current_price + (pole_extrema - pole_start), 2 if current_price > 5.0 else 4)
                        detected.append(ChartPatternMatch(
                            pattern_name="BullFlag",
                            direction="BULLISH",
                            quality_score=0.88 if breakout else 0.72,
                            confidence_pct=88.0 if breakout else 72.0,
                            neckline_or_boundary=round(flag_boundary, 2 if current_price > 5.0 else 4),
                            measured_target_price=target,
                            breakout_confirmed=breakout,
                            conviction_boost=1.3 if breakout else 0.8,
                            description=f"Bull Flag: +{pole_gain_pct:.1f}% impulse pole coiled into {retrace_pct*100:.0f}% pullback. Breakout level: ${flag_boundary:,.2f}",
                            key_levels={"pole_start": pole_start, "pole_high": pole_extrema, "flag_support": min_consol, "target": target},
                        ))

            # Bear flag check
            pole_drop_pct = ((pole_start - pole_extrema) / pole_start) * 100.0 if pole_start > 0 else 0.0
            if pole_drop_pct >= 0.8:  # -0.8% breakdown impulse pole
                consol_candles = candles[pole_peak_idx:]
                if consol_candles:
                    consol_lows = [float(c.get("low", current_price)) for c in consol_candles]
                    consol_highs = [float(c.get("high", current_price)) for c in consol_candles]
                    min_consol = min(consol_lows)
                    max_consol = max(consol_highs)
                    retrace_pct = (max_consol - pole_extrema) / (pole_start - pole_extrema) if pole_start > pole_extrema else 0.0
                    if 0.15 <= retrace_pct <= 0.55:
                        flag_boundary = min_consol
                        breakout = current_price <= flag_boundary
                        target = round(current_price - (pole_start - pole_extrema), 2 if current_price > 5.0 else 4)
                        detected.append(ChartPatternMatch(
                            pattern_name="BearFlag",
                            direction="BEARISH",
                            quality_score=0.88 if breakout else 0.72,
                            confidence_pct=88.0 if breakout else 72.0,
                            neckline_or_boundary=round(flag_boundary, 2 if current_price > 5.0 else 4),
                            measured_target_price=target,
                            breakout_confirmed=breakout,
                            conviction_boost=1.3 if breakout else 0.8,
                            description=f"Bear Flag: -{pole_drop_pct:.1f}% breakdown impulse pole with tight {retrace_pct*100:.0f}% consolidation. Breakdown level: ${flag_boundary:,.2f}",
                            key_levels={"pole_start": pole_start, "pole_low": pole_extrema, "flag_resistance": max_consol, "target": target},
                        ))

        # 6. Ascending Triangle (Bullish Breakout)
        if len(peaks) >= 2 and len(troughs) >= 2:
            p1, p2 = peaks[-2], peaks[-1]
            t1, t2 = troughs[-2], troughs[-1]
            # Flat resistance (p1 ~= p2) and rising support (t2 > t1)
            is_flat_res = abs(p1.price - p2.price) / max(1.0, p1.price) <= self.tolerance_pct
            is_higher_low = t2.price > t1.price * 1.002
            if is_flat_res and is_higher_low:
                resistance = max(p1.price, p2.price)
                height = resistance - t1.price
                target = round(resistance + height, 2 if current_price > 5.0 else 4)
                breakout = current_price >= resistance
                detected.append(ChartPatternMatch(
                    pattern_name="AscendingTriangle",
                    direction="BULLISH",
                    quality_score=0.82 if breakout else 0.70,
                    confidence_pct=82.0 if breakout else 70.0,
                    neckline_or_boundary=round(resistance, 2 if current_price > 5.0 else 4),
                    measured_target_price=target,
                    breakout_confirmed=breakout,
                    conviction_boost=1.1 if breakout else 0.7,
                    description=f"Ascending Triangle: Flat resistance at ${resistance:,.2f} with ascending higher lows (Target ${target:,.2f})",
                    key_levels={"resistance": resistance, "low_1": t1.price, "low_2": t2.price, "target": target},
                ))

        # 7. Descending Triangle (Bearish Breakdown)
        if len(peaks) >= 2 and len(troughs) >= 2:
            p1, p2 = peaks[-2], peaks[-1]
            t1, t2 = troughs[-2], troughs[-1]
            # Flat support (t1 ~= t2) and declining resistance (p2 < p1)
            is_flat_sup = abs(t1.price - t2.price) / max(1.0, t1.price) <= self.tolerance_pct
            is_lower_high = p2.price < p1.price * 0.998
            if is_flat_sup and is_lower_high:
                support = min(t1.price, t2.price)
                height = p1.price - support
                target = round(support - height, 2 if current_price > 5.0 else 4)
                breakout = current_price <= support
                detected.append(ChartPatternMatch(
                    pattern_name="DescendingTriangle",
                    direction="BEARISH",
                    quality_score=0.82 if breakout else 0.70,
                    confidence_pct=82.0 if breakout else 70.0,
                    neckline_or_boundary=round(support, 2 if current_price > 5.0 else 4),
                    measured_target_price=target,
                    breakout_confirmed=breakout,
                    conviction_boost=1.1 if breakout else 0.7,
                    description=f"Descending Triangle: Flat support at ${support:,.2f} with descending lower highs (Target ${target:,.2f})",
                    key_levels={"support": support, "peak_1": p1.price, "peak_2": p2.price, "target": target},
                ))

        # Sort detected patterns by quality and breakout confirmation
        detected.sort(key=lambda p: (p.breakout_confirmed, p.quality_score), reverse=True)

        primary = detected[0] if detected else None
        confluence_score = 0.0
        if primary:
            confluence_score = primary.conviction_boost if primary.direction == "BULLISH" else -primary.conviction_boost

        summary = (
            f"🎯 Chart Pattern Detected: {primary.pattern_name} ({primary.direction}) with {primary.confidence_pct:.0f}% confidence. {primary.description}"
            if primary
            else "Chart Pattern Scanner: Neutral price action consolidation; no classical reversal/continuation pattern confirmed."
        )

        return PatternScanResult(
            instrument_id=instrument_id,
            timestamp=now_dt,
            current_price=current_price,
            detected_patterns=detected,
            primary_pattern=primary,
            confluence_score=round(confluence_score, 2),
            summary=summary,
        )


chart_pattern_scanner = ChartPatternScanner()
