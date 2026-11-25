"""Deterministic chart technical analysis: the lines a human technician would draw.

Produces horizontal support/resistance zones, trendlines through swing points, classical chart
patterns (via the existing ChartPatternScanner), a Fibonacci retracement of the last major swing,
market-structure bias, and a plain-language read.  Pure functions, no I/O.

This output is *informational*.  It is drawn on the chart and stored with each trade for review,
but it does not gate entries: no drawn level has been shown to have edge in the bot's backtests,
and the repo's rule is no behaviour change without out-of-sample evidence.
"""
from __future__ import annotations

from typing import Any

import numpy as np

FIB_RATIOS = (0.236, 0.382, 0.5, 0.618, 0.786)


def candles_from_events(events: list[Any]) -> list[dict[str, Any]]:
    """Convert MarketEvent candle objects into plain dicts with a unix `time`."""
    out: list[dict[str, Any]] = []
    for ev in events or []:
        p = ev.payload
        out.append({
            "time": int(ev.event_time.timestamp()),
            "open": float(p["open"]), "high": float(p["high"]),
            "low": float(p["low"]), "close": float(p["close"]),
            "volume": float(p.get("volume", 0.0)),
        })
    return out


def _pivots(high: np.ndarray, low: np.ndarray, w: int) -> tuple[list[int], list[int]]:
    """Indices of swing highs / lows: strictly the extreme of the +-w neighbourhood."""
    highs: list[int] = []
    lows: list[int] = []
    for i in range(w, len(high) - w):
        if high[i] > high[i - w:i].max() and high[i] >= high[i + 1:i + w + 1].max():
            highs.append(i)
        if low[i] < low[i - w:i].min() and low[i] <= low[i + 1:i + w + 1].min():
            lows.append(i)
    return highs, lows


def _cluster_levels(prices: list[tuple[float, int]], tol: float, n: int) -> list[dict[str, Any]]:
    """Group swing prices within `tol` of each other into zones (touches = pivots in zone)."""
    zones: list[dict[str, Any]] = []
    for price, idx in sorted(prices):
        if zones and price - zones[-1]["_max"] <= tol:
            z = zones[-1]
            z["_p"].append(price)
            z["_i"].append(idx)
            z["_max"] = price
        else:
            zones.append({"_p": [price], "_i": [idx], "_max": price})
    out = []
    for z in zones:
        p = z["_p"]
        out.append({
            "price": float(np.mean(p)), "low": float(min(p)), "high": float(max(p)),
            "touches": len(p), "last_index": int(max(z["_i"])),
            "recency": float(max(z["_i"])) / max(1, n - 1),
        })
    return out


def _fit_trendline(pivots: list[int], series: np.ndarray, close: np.ndarray, times: list[int],
                   kind: str, tol: float) -> dict[str, Any] | None:
    """Best trendline through recent swing points.

    kind='support': connects rising swing lows, must not be closed below by > tol.
    kind='resistance': connects falling swing highs, must not be closed above by > tol.
    Score = touches first, then recency of the second anchor.  Needs >= 2 touches.
    """
    cand = pivots[-5:]
    best: dict[str, Any] | None = None
    n = len(close)
    for ai in range(len(cand)):
        for bi in range(ai + 1, len(cand)):
            a, b = cand[ai], cand[bi]
            if b - a < 3:
                continue
            slope = (series[b] - series[a]) / (b - a)
            if kind == "support" and slope <= 0:
                continue
            if kind == "resistance" and slope >= 0:
                continue
            xs = np.arange(a, n)
            line = series[a] + slope * (xs - a)
            seg = close[a:n]
            broken = bool((seg < line - tol).any()) if kind == "support" else bool((seg > line + tol).any())
            if broken:
                continue
            touches = sum(1 for p in pivots if p >= a and abs(series[p] - (series[a] + slope * (p - a))) <= tol)
            if touches < 2:
                continue
            score = (touches, b)
            if best is None or score > best["_score"]:
                best = {
                    "_score": score, "kind": kind, "touches": int(touches),
                    "x1": int(times[a]), "y1": float(series[a]),
                    "x2": int(times[n - 1]), "y2": float(series[a] + slope * (n - 1 - a)),
                    "slope_pct_per_bar": float(slope / max(1e-12, series[a]) * 100.0),
                    "anchors": [int(times[p]) for p in pivots if p >= a and abs(series[p] - (series[a] + slope * (p - a))) <= tol],
                }
    if best:
        best.pop("_score")
    return best


def _structure(high: np.ndarray, low: np.ndarray, hi_idx: list[int], lo_idx: list[int]) -> str:
    if len(hi_idx) >= 2 and len(lo_idx) >= 2:
        hh = high[hi_idx[-1]] > high[hi_idx[-2]]
        hl = low[lo_idx[-1]] > low[lo_idx[-2]]
        if hh and hl:
            return "UPTREND"
        if not hh and not hl:
            return "DOWNTREND"
    return "RANGE"


def analyze_chart(candles: list[dict[str, Any]], current_price: float | None = None,
                  instrument_id: str = "", with_patterns: bool = True) -> dict[str, Any]:
    """Run the full drawing pass over `candles` (oldest first, each with time/open/high/low/close)."""
    n = len(candles)
    empty: dict[str, Any] = {
        "ok": False, "bars": n, "levels": [], "trendlines": [], "patterns": [], "fib": None,
        "structure": "UNKNOWN", "bias": "NEUTRAL", "reasons": ["Not enough candles (need >= 30)."], "plan": None,
    }
    if n < 30:
        return empty

    high = np.array([c["high"] for c in candles], dtype=float)
    low = np.array([c["low"] for c in candles], dtype=float)
    close = np.array([c["close"] for c in candles], dtype=float)
    times = [int(c.get("time", i)) for i, c in enumerate(candles)]
    price = float(current_price or close[-1])
    atr = float(np.mean((high - low)[-14:]))
    tol = max(0.25 * atr, price * 0.001)

    w = 3 if n < 120 else 4
    hi_idx, lo_idx = _pivots(high, low, w)
    structure = _structure(high, low, hi_idx, lo_idx)

    # --- horizontal support / resistance zones --------------------------------------------
    pts = [(float(high[i]), i) for i in hi_idx] + [(float(low[i]), i) for i in lo_idx]
    zones = _cluster_levels(pts, max(0.6 * atr, price * 0.002), n)
    # a zone needs >= 2 touches, or one very recent pivot, to be worth drawing
    zones = [z for z in zones if z["touches"] >= 2 or z["recency"] > 0.8]
    for z in zones:
        z["kind"] = "support" if z["price"] < price else "resistance"
        z["strength"] = round(z["touches"] + z["recency"], 2)
        z["last_time"] = times[z["last_index"]]
    sup = sorted((z for z in zones if z["kind"] == "support"), key=lambda z: price - z["price"])[:3]
    res = sorted((z for z in zones if z["kind"] == "resistance"), key=lambda z: z["price"] - price)[:3]
    levels = [{k: v for k, v in z.items() if k != "last_index"} for z in sup + res]

    # --- trendlines -------------------------------------------------------------------------
    trendlines = []
    for line in (
        _fit_trendline(lo_idx, low, close, times, "support", tol),
        _fit_trendline(hi_idx, high, close, times, "resistance", tol),
    ):
        if line:
            trendlines.append(line)

    # --- classical patterns (reuses the live scanner so chart == what the bot trades on) ----
    patterns: list[dict[str, Any]] = []
    if with_patterns:
        try:
            from trading_platform.features.pattern_engine import chart_pattern_scanner
            scan = chart_pattern_scanner.scan_patterns(
                instrument_id or "?",
                [{"high": c["high"], "low": c["low"], "close": c["close"], "time": c.get("time", 0)} for c in candles[-120:]],
                price,
            )
            for p in scan.detected_patterns[:4]:
                patterns.append({
                    "name": p.pattern_name, "direction": p.direction,
                    "confidence_pct": round(float(p.confidence_pct), 1),
                    "neckline": float(p.neckline_or_boundary), "target": float(p.measured_target_price),
                    "breakout_confirmed": bool(p.breakout_confirmed),
                })
        except Exception:  # pattern scanner is optional decoration; never break the drawing pass
            patterns = []

    # --- fibonacci retracement of the last major swing -------------------------------------
    fib = None
    look = min(n, 120)
    seg_h, seg_l = high[-look:], low[-look:]
    ih, il = int(np.argmax(seg_h)), int(np.argmin(seg_l))
    rng = float(seg_h[ih] - seg_l[il])
    if rng > 4 * atr:
        up_leg = il < ih  # low came first -> impulse up, retracement measured down from the high
        start_p, end_p = (float(seg_l[il]), float(seg_h[ih])) if up_leg else (float(seg_h[ih]), float(seg_l[il]))
        base = n - look
        fib = {
            "direction": "UP" if up_leg else "DOWN",
            "from_time": times[base + (il if up_leg else ih)], "from_price": start_p,
            "to_time": times[base + (ih if up_leg else il)], "to_price": end_p,
            "levels": [{"ratio": r, "price": float(end_p - (end_p - start_p) * r)} for r in FIB_RATIOS],
        }

    # --- bias + plain-language read ----------------------------------------------------------
    ema50 = float(np.mean(close[-50:]))  # SMA proxy: dependency-free and stable on short windows
    reasons = [f"Market structure: {structure.lower()} ({len(hi_idx)} swing highs, {len(lo_idx)} swing lows)."]
    score = {"UPTREND": 1, "DOWNTREND": -1, "RANGE": 0}[structure]
    if price > ema50:
        score += 1
        reasons.append("Price is above its 50-bar average.")
    else:
        score -= 1
        reasons.append("Price is below its 50-bar average.")
    for t in trendlines:
        reasons.append(f"{t['kind'].capitalize()} trendline with {t['touches']} touches is intact.")
    for p in patterns:
        reasons.append(f"{p['name']} ({p['direction'].lower()}, {p['confidence_pct']:.0f}% conf)"
                       f"{' - breakout confirmed' if p['breakout_confirmed'] else ' - not yet confirmed'}.")
    bias = "BULLISH" if score >= 2 else "BEARISH" if score <= -2 else "NEUTRAL"

    plan: dict[str, Any] | None = None
    near_s = sup[0] if sup else None
    near_r = res[0] if res else None
    if bias == "BULLISH" and near_s and near_r:
        stop = near_s["low"] - 0.25 * atr
        risk, reward = price - stop, near_r["price"] - price
        plan = {"side": "LONG", "entry": price, "stop": float(stop), "target": float(near_r["price"]),
                "rr": round(reward / risk, 2) if risk > 0 else 0.0}
    elif bias == "BEARISH" and near_s and near_r:
        stop = near_r["high"] + 0.25 * atr
        risk, reward = stop - price, price - near_s["price"]
        plan = {"side": "SHORT", "entry": price, "stop": float(stop), "target": float(near_s["price"]),
                "rr": round(reward / risk, 2) if risk > 0 else 0.0}
    if plan:
        plan["worth_taking"] = plan["rr"] >= 1.8
        reasons.append(f"Chart-derived idea: {plan['side']} to the nearest {'resistance' if plan['side']=='LONG' else 'support'}, "
                       f"R:R {plan['rr']}{'' if plan['worth_taking'] else ' (below the 1.8 minimum - skip)'}.")
    else:
        reasons.append("No clean chart-derived trade idea (bias neutral or no bracketing levels).")

    return {
        "ok": True, "bars": n, "price": price, "atr": atr,
        "structure": structure, "bias": bias, "levels": levels, "trendlines": trendlines,
        "patterns": patterns, "fib": fib, "reasons": reasons, "plan": plan,
        "swing_highs": [{"time": times[i], "price": float(high[i])} for i in hi_idx[-8:]],
        "swing_lows": [{"time": times[i], "price": float(low[i])} for i in lo_idx[-8:]],
    }
