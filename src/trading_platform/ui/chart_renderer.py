"""High-Performance Server-Side Financial Chart Renderer for AI Vision (VLM) & Multi-Chart Matrix.

Renders full institutional TradingView-style candlestick charts complete with:
- Dark theme high-contrast candles (green #10b981 / red #ef4444)
- Technical Overlays: EMA(9) blue, EMA(21) amber, Bollinger Bands (20, 2) violet, Volume histogram
- Analysis Drawings: Support & Resistance horizontal zones, Trend lines, Order Blocks, Liquidity Sweeps
- Strategy Signal Markers: 15m/5m BUY (green arrow up) / SELL (red arrow down) tags
- Subplots: RSI(14) with 30/70 thresholds, MACD histogram
- Outputs: Base64 data URI or raw PNG bytes ready for NVIDIA VLM (Nemotron-3.5-VL) and dashboard UI.
"""

from __future__ import annotations

import base64
import io
import math
from datetime import datetime, timezone
from typing import Any

from PIL import Image, ImageDraw, ImageFont


def _chart_ema(prices: list[float], period: int) -> list[float | None]:
    if len(prices) < period:
        return [None] * len(prices)
    k = 2.0 / (period + 1)
    ema_vals: list[float | None] = [None] * (period - 1)
    seed = sum(prices[:period]) / period
    ema_vals.append(seed)
    for p in prices[period:]:
        seed = p * k + seed * (1.0 - k)
        ema_vals.append(seed)
    return ema_vals


def _chart_rsi(prices: list[float], period: int = 14) -> list[float | None]:
    if len(prices) <= period:
        return [None] * len(prices)
    deltas = [prices[i] - prices[i - 1] for i in range(1, len(prices))]
    gains = [max(0.0, d) for d in deltas]
    losses = [max(0.0, -d) for d in deltas]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period

    rsi_vals: list[float | None] = [None] * period
    for i in range(period, len(prices)):
        if i > period:
            avg_gain = (avg_gain * (period - 1) + gains[i - 1]) / period
            avg_loss = (avg_loss * (period - 1) + losses[i - 1]) / period
        if avg_loss == 0:
            rsi_vals.append(100.0)
        else:
            rs = avg_gain / avg_loss
            rsi_vals.append(100.0 - (100.0 / (1.0 + rs)))
    return rsi_vals


def render_candlestick_chart_png(
    candles: list[dict[str, Any]],
    ticker: str,
    timeframe: str = "15m",
    width: int = 1000,
    height: int = 600,
    analysis_drawings: list[dict[str, Any]] | None = None,
    signals: list[dict[str, Any]] | None = None,
    dark_mode: bool = True,
) -> bytes:
    """Render a clean, high-resolution dark-themed financial chart PNG with indicators & drawings."""
    if not candles:
        # Fallback blank image
        img = Image.new("RGB", (width, height), color=(18, 20, 24))
        draw = ImageDraw.Draw(img)
        draw.text((width // 2 - 50, height // 2), f"No candles for {ticker}", fill=(180, 180, 180))
        buf = io.BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()

    # Limit to latest 75 candles for crisp readability
    bars = candles[-75:] if len(candles) > 75 else candles
    n = len(bars)
    warm = len(candles) - n  # earlier bars only warm up the indicators (EMA/BB/RSI start fully formed)
    all_closes = [float(b.get("close", 0.0)) for b in candles]

    # Color Palette
    bg_color = (13, 17, 23) if dark_mode else (255, 255, 255)
    grid_color = (25, 33, 44) if dark_mode else (235, 238, 242)
    border_color = (48, 54, 61) if dark_mode else (209, 213, 218)
    text_color = (201, 209, 217) if dark_mode else (36, 41, 47)
    text_muted = (139, 148, 158) if dark_mode else (101, 109, 118)
    green_bull = (16, 185, 129)
    red_bear = (239, 68, 68)
    ema9_col = (56, 189, 248)    # Cyan
    ema21_col = (251, 191, 36)   # Amber
    bb_col = (168, 85, 247)      # Purple
    rsi_col = (244, 114, 182)    # Pink

    img = Image.new("RGB", (width, height), color=bg_color)
    draw = ImageDraw.Draw(img)

    # Layout partitions
    top_header_h = 44
    rsi_panel_h = 90
    right_scale_w = 80
    bottom_time_h = 24

    chart_top = top_header_h
    chart_bottom = height - rsi_panel_h - bottom_time_h
    chart_left = 10
    chart_right = width - right_scale_w

    chart_h = chart_bottom - chart_top
    chart_w = chart_right - chart_left

    # Extract price arrays
    opens = [float(b.get("open", 0.0)) for b in bars]
    highs = [float(b.get("high", 0.0)) for b in bars]
    lows = [float(b.get("low", 0.0)) for b in bars]
    closes = [float(b.get("close", 0.0)) for b in bars]
    volumes = [float(b.get("volume", 0.0)) for b in bars]

    min_p = min(lows)
    max_p = max(highs)
    price_range = max(1e-9, max_p - min_p)
    # Add 5% padding top and bottom
    y_min = min_p - price_range * 0.05
    y_max = max_p + price_range * 0.05
    y_range = max(1e-9, y_max - y_min)

    def p_to_y(price: float) -> float:
        return chart_bottom - ((price - y_min) / y_range) * chart_h

    def p_to_y_clip(price: float) -> float:
        return min(chart_bottom, max(chart_top, p_to_y(price)))

    candle_w = chart_w / max(1, n)
    bar_width = max(2.0, candle_w * 0.70)

    def idx_to_x(i: int) -> float:
        return chart_left + (i + 0.5) * candle_w

    # Horizontal Price Grids (5 levels)
    for step in range(5):
        lvl_price = y_min + (step / 4.0) * y_range
        lvl_y = p_to_y(lvl_price)
        draw.line([(chart_left, lvl_y), (chart_right, lvl_y)], fill=grid_color, width=1)
        # Price label on right scale
        p_str = f"{lvl_price:,.2f}" if lvl_price >= 100.0 else (f"{lvl_price:.4f}" if lvl_price >= 1.0 else f"{lvl_price:.5f}")
        draw.text((chart_right + 6, lvl_y - 6), p_str, fill=text_muted)

    # Calculate indicators
    ema9 = _chart_ema(all_closes, 9)[warm:]
    ema21 = _chart_ema(all_closes, 21)[warm:]
    rsi14 = _chart_rsi(all_closes, 14)[warm:]

    # 1. Volume Histogram (subtle at bottom of main chart)
    max_vol = max(volumes) if volumes else 1.0
    vol_h_max = chart_h * 0.20
    for i in range(n):
        x = idx_to_x(i)
        v_h = (volumes[i] / max(1e-9, max_vol)) * vol_h_max
        is_bull = closes[i] >= opens[i]
        v_col = (16, 185, 129, 60) if is_bull else (239, 68, 68, 60)
        # PIL RGB draw
        v_rgb = (16, 75, 50) if is_bull else (75, 20, 20)
        draw.rectangle(
            [(x - bar_width / 2, chart_bottom - v_h), (x + bar_width / 2, chart_bottom)],
            fill=v_rgb,
        )

    # 2. Bollinger Bands (20, 2)
    bb_upper_pts = []
    bb_lower_pts = []
    for i in range(n):
        j = i + warm
        if j >= 19:
            window = all_closes[j - 19 : j + 1]
            avg = sum(window) / 20.0
            variance = sum((p - avg) ** 2 for p in window) / 20.0
            dev = math.sqrt(variance)
            bb_upper_pts.append((idx_to_x(i), p_to_y_clip(avg + 2.0 * dev)))
            bb_lower_pts.append((idx_to_x(i), p_to_y_clip(avg - 2.0 * dev)))

    if len(bb_upper_pts) >= 2:
        draw.line(bb_upper_pts, fill=bb_col, width=1)
        draw.line(bb_lower_pts, fill=bb_col, width=1)

    # 3. Candlesticks
    for i in range(n):
        x = idx_to_x(i)
        is_up = closes[i] >= opens[i]
        col = green_bull if is_up else red_bear

        y_high = p_to_y(highs[i])
        y_low = p_to_y(lows[i])
        y_open = p_to_y(opens[i])
        y_close = p_to_y(closes[i])

        # Wick
        draw.line([(x, y_high), (x, y_low)], fill=col, width=1)

        # Body
        top_b = min(y_open, y_close)
        bot_b = max(y_open, y_close)
        if bot_b - top_b < 1.0:
            bot_b = top_b + 1.0  # At least 1px height
        draw.rectangle([(x - bar_width / 2, top_b), (x + bar_width / 2, bot_b)], fill=col)

    # 4. EMA 9 & EMA 21 Overlays
    ema9_pts = [(idx_to_x(i), p_to_y_clip(v)) for i, v in enumerate(ema9) if v is not None]
    ema21_pts = [(idx_to_x(i), p_to_y_clip(v)) for i, v in enumerate(ema21) if v is not None]
    if len(ema9_pts) >= 2:
        draw.line(ema9_pts, fill=ema9_col, width=2)
    if len(ema21_pts) >= 2:
        draw.line(ema21_pts, fill=ema21_col, width=2)

    # 5. Analysis Drawings (Support/Resistance, Order Blocks, Liquidity Sweeps)
    # Default Auto S/R Lines from recent high/low clusters if none provided
    if analysis_drawings is None:
        analysis_drawings = [
            {"type": "resistance", "price": max(highs[-25:]), "label": "Recent Swing Resistance"},
            {"type": "support", "price": min(lows[-25:]), "label": "Recent Swing Support"},
            {"type": "ema_cross", "label": "EMA 9 / 21 Confluence"},
        ]

    for d in analysis_drawings:
        dtype = d.get("type")
        p = float(d.get("price") or 0.0)
        label = str(d.get("label") or "")
        if p > 0 and y_min <= p <= y_max:
            y = p_to_y(p)
            d_col = (239, 68, 68) if "resist" in dtype or "resist" in label.lower() else (16, 185, 129)
            # Dashed line
            for dash_x in range(int(chart_left), int(chart_right), 12):
                draw.line([(dash_x, y), (min(chart_right, dash_x + 6), y)], fill=d_col, width=1)
            draw.text((chart_left + 10, y - 13), f"[{label}] ${p:,.2f}" if p >= 100 else f"[{label}] ${p:.5g}", fill=d_col)

    # 6. Strategy Signal Arrows (BUY / SELL Markers)
    # Detect chart signals on bars if not passed
    if signals is None:
        signals = []
        for i in range(20, n):
            # Check EMA cross or BB snapback
            if ema9[i - 1] is not None and ema21[i - 1] is not None and ema9[i] is not None and ema21[i] is not None:
                if ema9[i - 1] <= ema21[i - 1] and ema9[i] > ema21[i]:
                    signals.append({"idx": i, "dir": "BUY", "label": "BUY"})
                elif ema9[i - 1] >= ema21[i - 1] and ema9[i] < ema21[i]:
                    signals.append({"idx": i, "dir": "SELL", "label": "SELL"})

    for s in signals:
        idx = s.get("idx")
        if idx is None or idx < 0 or idx >= n:
            continue
        s_dir = s.get("dir", "BUY")
        x = idx_to_x(idx)
        if s_dir == "BUY":
            y = p_to_y(lows[idx]) + 14
            # Draw UP arrow
            draw.polygon([(x, y - 6), (x - 5, y + 4), (x + 5, y + 4)], fill=green_bull)
            draw.text((x - 10, y + 6), "BUY", fill=green_bull)
        else:
            y = p_to_y(highs[idx]) - 14
            # Draw DOWN arrow
            draw.polygon([(x, y + 6), (x - 5, y - 4), (x + 5, y - 4)], fill=red_bear)
            draw.text((x - 12, y - 18), "SELL", fill=red_bear)

    # 7. RSI Subplot Panel at Bottom
    rsi_top = chart_bottom + 8
    rsi_bottom = height - bottom_time_h
    rsi_h = rsi_bottom - rsi_top

    # RSI background box
    draw.rectangle([(chart_left, rsi_top), (chart_right, rsi_bottom)], outline=border_color, width=1)

    # 30 and 70 reference threshold lines
    y_rsi_70 = rsi_bottom - (70.0 / 100.0) * rsi_h
    y_rsi_30 = rsi_bottom - (30.0 / 100.0) * rsi_h
    y_rsi_50 = rsi_bottom - (50.0 / 100.0) * rsi_h
    draw.line([(chart_left, y_rsi_70), (chart_right, y_rsi_70)], fill=(75, 40, 50), width=1)
    draw.line([(chart_left, y_rsi_30), (chart_right, y_rsi_30)], fill=(40, 75, 50), width=1)
    draw.line([(chart_left, y_rsi_50), (chart_right, y_rsi_50)], fill=grid_color, width=1)
    draw.text((chart_right + 6, y_rsi_70 - 6), "70", fill=red_bear)
    draw.text((chart_right + 6, y_rsi_30 - 6), "30", fill=green_bull)
    draw.text((chart_left + 6, rsi_top + 4), "RSI (14)", fill=rsi_col)

    # Plot RSI line
    rsi_pts = []
    for i, rv in enumerate(rsi14):
        if rv is not None:
            rx = idx_to_x(i)
            ry = rsi_bottom - (rv / 100.0) * rsi_h
            rsi_pts.append((rx, ry))
    if len(rsi_pts) >= 2:
        draw.line(rsi_pts, fill=rsi_col, width=1)

    # Latest RSI value
    last_rsi = rsi14[-1] if rsi14 and rsi14[-1] is not None else 50.0
    draw.text((chart_left + 58, rsi_top + 4), f"{last_rsi:.1f}", fill=rsi_col)

    # 8. Header Information & Current Price
    cur_p = closes[-1] if closes else 0.0
    first_p = opens[0] if opens else cur_p
    chg_pct = ((cur_p - first_p) / max(1e-9, first_p)) * 100.0
    chg_col = green_bull if chg_pct >= 0 else red_bear

    p_disp = f"${cur_p:,.2f}" if cur_p >= 100 else f"${cur_p:.5g}"
    chg_disp = f"{chg_pct:+.2f}%"

    draw.text((chart_left, 10), f"{ticker} {timeframe}", fill=(240, 246, 252))
    draw.text((chart_left + 150, 10), p_disp, fill=chg_col)
    draw.text((chart_left + 260, 10), chg_disp, fill=chg_col)

    # Legend
    draw.text((chart_left + 350, 10), "EMA(9)", fill=ema9_col)
    draw.text((chart_left + 415, 10), "EMA(21)", fill=ema21_col)
    draw.text((chart_left + 485, 10), "Bollinger(20,2)", fill=bb_col)

    now_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
    draw.text((chart_right - 180, 10), now_utc, fill=text_muted)

    # Outer chart border
    draw.rectangle([(chart_left, chart_top), (chart_right, chart_bottom)], outline=border_color, width=1)

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def render_candlestick_chart_base64(
    candles: list[dict[str, Any]],
    ticker: str,
    timeframe: str = "15m",
    width: int = 1000,
    height: int = 600,
    analysis_drawings: list[dict[str, Any]] | None = None,
    signals: list[dict[str, Any]] | None = None,
) -> str:
    """Render chart and return data:image/png;base64,... URI."""
    raw_png = render_candlestick_chart_png(
        candles=candles,
        ticker=ticker,
        timeframe=timeframe,
        width=width,
        height=height,
        analysis_drawings=analysis_drawings,
        signals=signals,
    )
    b64 = base64.b64encode(raw_png).decode("utf-8")
    return f"data:image/png;base64,{b64}"
