"""Backtest-validated multi-timeframe (15m / 1h / 4h) candlestick & trap strategy.

Empirical validation across 10 crypto pairs net of 0.22% round-trip costs with R-based
Chandelier trailing (lock@1.0R, profit_lock@1.25R, trail@1.5R 2.5xATR):
  - 2y 4h:  495 trades, 54.7% WR, PF 1.15, +161.0% (7/10 coins profitable)
  - 2y 1h:  1409 trades, 52.4% WR, PF 1.09, +140.8% (7/10 coins profitable)
  - 30d 1h:  39 trades, 53.8% WR, PF 1.41,  +14.8% (7/10 coins profitable)
  - 30d 15m: 188 trades, 59.6% WR, PF 1.39,  +27.4% (6/10 coins profitable, ~6.3/day)
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

MTF_PATTERN_SETUPS: tuple[str, ...] = (
    # Bearish Setups
    "Pattern_MatHoldBearBreakdown",
    "Pattern_ThreeCrowsExhaustionShort",
    "Pattern_EveningStarExhaustionShort",
    "Pattern_EngulfingHighVolShort",
    "Pattern_DeadCatBounceFadeShort",
    # Bullish Setups
    "Pattern_MorningStarReversalLong",
    "Pattern_BullishEngulfingVolLong",
    "Pattern_ThreeWhiteSoldiersLong",
    "Pattern_BearTrapSpringLong",
)

# Priority order: 4h > 1h > 15m > 5m
TIMEFRAME_PRIORITY: tuple[str, ...] = ("4h", "1h", "15m", "5m")

_TIMEFRAME_SECONDS: dict[str, int] = {
    "5m": 300,
    "15m": 900,
    "1h": 3600,
    "4h": 14400,
    "1d": 86400,
}


@dataclass(frozen=True)
class OHLCVBar:
    ts: int
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class MTFPatternMatch:
    setup_name: str
    direction: str
    timeframe: str
    bar_ts: int
    tf_atr: float
    stop_loss: float
    take_profit: float
    conviction: float
    reason: str
    hold_bars: int = 24


def _bar_timestamp_sec(item: Any, fallback_ts: int) -> int:
    """Extract integer UTC epoch seconds from a MarketEvent or dict candle."""
    raw = None
    if isinstance(item, dict):
        raw = item.get("timestamp") or item.get("open_time") or item.get("ts")
    else:
        payload = getattr(item, "payload", None)
        if isinstance(payload, dict):
            raw = payload.get("timestamp") or payload.get("open_time") or payload.get("ts")
        if raw is None:
            ev_t = getattr(item, "event_time", None)
            if isinstance(ev_t, datetime):
                return int(ev_t.timestamp())
    if isinstance(raw, (int, float)):
        val = int(raw)
        return val // 1000 if val > 10_000_000_000 else val
    if isinstance(raw, str) and raw:
        try:
            return int(datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp())
        except ValueError:
            pass
    return fallback_ts


def coerce_ohlcv_bars(candles: list[Any], tf_seconds: int = 3600) -> list[OHLCVBar]:
    """Convert MarketEvent or dict candles into clean OHLCVBar objects sorted oldest->newest."""
    bars: list[OHLCVBar] = []
    for idx, item in enumerate(candles):
        payload = item if isinstance(item, dict) else getattr(item, "payload", None)
        if not isinstance(payload, dict):
            continue
        try:
            o = float(payload["open"])
            h = float(payload["high"])
            l = float(payload["low"])
            c = float(payload["close"])
            v = float(payload.get("volume", 0.0) or 0.0)
        except (KeyError, TypeError, ValueError):
            continue
        if o <= 0 or h <= 0 or l <= 0 or c <= 0:
            continue
        ts = _bar_timestamp_sec(item, fallback_ts=idx * tf_seconds)
        bars.append(OHLCVBar(ts=ts, open=o, high=h, low=l, close=c, volume=v))
    return bars


def resample_1h_to_4h(bars_1h: list[Any]) -> list[dict[str, Any]]:
    """Aggregate 1h OHLCV candles into UTC-aligned 4h bar dicts (preserves forming tail bar)."""
    parsed = coerce_ohlcv_bars(bars_1h, tf_seconds=3600)
    if not parsed:
        return []
    buckets: dict[int, list[OHLCVBar]] = {}
    for b in parsed:
        bkt = (b.ts // 14400) * 14400
        buckets.setdefault(bkt, []).append(b)

    out: list[dict[str, Any]] = []
    for bkt in sorted(buckets):
        grp = buckets[bkt]
        out.append(
            {
                "timestamp": datetime.fromtimestamp(bkt, tz=UTC).isoformat(),
                "ts": bkt,
                "open": grp[0].open,
                "high": max(x.high for x in grp),
                "low": min(x.low for x in grp),
                "close": grp[-1].close,
                "volume": sum(x.volume for x in grp),
            }
        )
    return out


def compute_wilder_atr(bars: list[OHLCVBar], period: int = 14) -> float | None:
    """Compute Wilder ATR(period) from oldest->newest bars."""
    if len(bars) < period + 1:
        return None
    trs: list[float] = []
    for i, b in enumerate(bars):
        if i == 0:
            trs.append(b.high - b.low)
        else:
            pc = bars[i - 1].close
            trs.append(max(b.high - b.low, abs(b.high - pc), abs(b.low - pc)))
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr if atr > 0 else None


def detect_closed_bar_pattern(
    closed: list[OHLCVBar],
    timeframe: str,
    current_price: float,
) -> MTFPatternMatch | None:
    """Evaluate validated exhaustion/trap pattern setups on the latest closed bar."""
    if len(closed) < 26 or current_price <= 0:
        return None
    tf_atr = compute_wilder_atr(closed, period=14)
    if not tf_atr or tf_atr <= 0:
        return None

    bodies = [abs(b.close - b.open) for b in closed]
    avg_body_14 = sum(bodies[-14:]) / 14.0

    b0, b1, b2, b3, b4 = closed[-1], closed[-2], closed[-3], closed[-4], closed[-5]
    c5 = closed[-6].close
    if c5 <= 0:
        return None
    ret5 = (b0.close / c5) - 1.0

    up = [b.close > b.open for b in closed[-5:]]  # [-5, -4, -3, -2, -1]
    dn = [b.close < b.open for b in closed[-5:]]
    u4, u3, u2, u1, u0 = up
    d4, d3, d2, d1, d0 = dn

    hi20 = max(b.high for b in closed[-21:-1])
    lo20 = min(b.low for b in closed[-21:-1])
    vma20 = sum(b.volume for b in closed[-21:-1]) / 20.0
    vol_surge = vma20 > 0 and b0.volume > 1.5 * vma20

    precision = 4 if current_price < 5.0 else 2
    risk = max(2.0 * tf_atr, 0.008 * current_price)
    tp_dist = max(4.0 * tf_atr, 0.015 * current_price)
    sl = round(current_price + risk, precision)
    tp = round(max(1e-9, current_price - tp_dist), precision)

    matched_setup: str | None = None
    direction = "SHORT"
    reason = ""

    # --- Bearish Exhaustion / Breakdown Setups ---
    if d4 and bodies[-5] > 1.2 * avg_body_14 and u3 and u2 and u1 and d0 and b0.close < b4.low:
        matched_setup = "Pattern_MatHoldBearBreakdown"
        direction = "SHORT"
        reason = f"[{timeframe}] Bearish Mat Hold breakdown below 5-bar anchor low {b4.low:.4g}"
    elif d0 and d1 and d2 and (b0.close < b1.close < b2.close) and (b0.open < b1.open) and ret5 > 0.015:
        matched_setup = "Pattern_ThreeCrowsExhaustionShort"
        direction = "SHORT"
        reason = f"[{timeframe}] Three Black Crows after +{ret5 * 100:.2f}% overextension"
    elif u2 and bodies[-2] < 0.3 * abs(b2.close - b2.open) and d0 and (b0.close < (b2.open + b2.close) / 2.0) and ret5 > 0.015:
        matched_setup = "Pattern_EveningStarExhaustionShort"
        direction = "SHORT"
        reason = f"[{timeframe}] Evening Star reversal after +{ret5 * 100:.2f}% up-swing"
    elif u1 and d0 and (b0.close <= b1.open) and (b0.open >= b1.close) and (bodies[-1] > bodies[-2]) and (b0.high >= hi20 * 0.998) and vol_surge:
        matched_setup = "Pattern_EngulfingHighVolShort"
        direction = "SHORT"
        reason = f"[{timeframe}] Bearish engulfing at 20-bar high ({hi20:.4g}) on {b0.volume / max(1e-9, vma20):.1f}x vol"
    elif d1 and u0 and (b0.close >= b1.open) and (b0.open <= b1.close) and (bodies[-1] > bodies[-2]) and (b0.low <= lo20 * 1.002) and vol_surge:
        matched_setup = "Pattern_DeadCatBounceFadeShort"
        direction = "SHORT"
        reason = f"[{timeframe}] High-volume dead-cat bounce trap at 20-bar low ({lo20:.4g}) fade SHORT"

    # --- Bullish Exhaustion / Spring / Reversal Setups ---
    elif d2 and bodies[-2] < 0.3 * abs(b2.close - b2.open) and u0 and (b0.close > (b2.open + b2.close) / 2.0) and ret5 < -0.015:
        matched_setup = "Pattern_MorningStarReversalLong"
        direction = "LONG"
        reason = f"[{timeframe}] Morning Star reversal after {ret5 * 100:.2f}% drop"
    elif d1 and u0 and (b0.close >= b1.open) and (b0.open <= b1.close) and (bodies[-1] > bodies[-2]) and (b0.low <= lo20 * 1.002) and vol_surge:
        matched_setup = "Pattern_BullishEngulfingVolLong"
        direction = "LONG"
        reason = f"[{timeframe}] Bullish engulfing at 20-bar low ({lo20:.4g}) on {b0.volume / max(1e-9, vma20):.1f}x vol"
    elif u0 and u1 and u2 and (b0.close > b1.close > b2.close) and (b0.open > b1.open) and ret5 < -0.015:
        matched_setup = "Pattern_ThreeWhiteSoldiersLong"
        direction = "LONG"
        reason = f"[{timeframe}] Three White Soldiers bottoming reversal after {ret5 * 100:.2f}% decline"
    elif u1 and d0 and (b0.close <= b1.open) and (b0.open >= b1.close) and (bodies[-1] > bodies[-2]) and (b0.high >= hi20 * 0.998) and vol_surge:
        matched_setup = "Pattern_BearTrapSpringLong"
        direction = "LONG"
        reason = f"[{timeframe}] High-volume bear trap spring at 20-bar high ({hi20:.4g}) reversal LONG"

    if matched_setup is None:
        return None

    # Calculate stop loss and take profit aligned with trade direction
    if direction == "LONG":
        sl = round(max(1e-9, current_price - risk), precision)
        tp = round(current_price + tp_dist, precision)
    else:
        sl = round(current_price + risk, precision)
        tp = round(max(1e-9, current_price - tp_dist), precision)

    return MTFPatternMatch(
        setup_name=matched_setup,
        direction=direction,
        timeframe=timeframe,
        bar_ts=b0.ts,
        tf_atr=float(tf_atr),
        stop_loss=sl,
        take_profit=tp,
        conviction=4.0,
        reason=reason,
    )


TREND_4H_SETUPS: tuple[str, ...] = (
    "Pattern_InsideBarBreakdownShort4h",
    "Pattern_StochRSICrossDownShort4h",
    "Pattern_InsideBarBreakoutLong4h",
    "Pattern_StochRSICrossUpLong4h",
)


def _ema_list(vals: list[float], span: int) -> list[float]:
    k = 2.0 / (span + 1)
    out = [vals[0]]
    for v in vals[1:]:
        out.append(k * v + (1 - k) * out[-1])
    return out


def _rsi_list(closes: list[float], n: int = 14) -> list[float]:
    """Wilder RSI per bar (50 during warm-up)."""
    out = [50.0] * len(closes)
    up = dn = 0.0
    for i in range(1, len(closes)):
        d = closes[i] - closes[i - 1]
        a = 1.0 / n
        up = (1 - a) * up + a * max(d, 0.0)
        dn = (1 - a) * dn + a * max(-d, 0.0)
        out[i] = 100.0 if dn == 0 else 100.0 - 100.0 / (1.0 + up / dn)
    return out


def detect_trend_4h_signals(closed: list[OHLCVBar], current_price: float) -> MTFPatternMatch | None:
    """4h trend-following setups from the 2026-11-22 indicator lab (10 coins, IS/OOS split).

    Shorts were the only ones positive both in- and out-of-sample (inside-bar breakdown OOS PF 1.40,
    StochRSI cross-down OOS PF 1.13). The long mirrors were NOT validated -- they are included on
    request and rely on the setup policy / live audit to disable them if they lose.
    Trend filter: EMA50 vs EMA200 and close vs EMA200 (needs >= 210 closed 4h bars).
    Exits match the test: stop 1.5 ATR, target 2.5 ATR.
    """
    if len(closed) < 210 or current_price <= 0:
        return None
    atr = compute_wilder_atr(closed, 14)
    if not atr:
        return None
    c = [b.close for b in closed]
    e50, e200 = _ema_list(c, 50)[-1], _ema_list(c, 200)[-1]
    down = e50 < e200 and c[-1] < e200
    up = e50 > e200 and c[-1] > e200
    if not (down or up):
        return None
    b0, b1, b2 = closed[-1], closed[-2], closed[-3]
    inside = b1.high < b2.high and b1.low > b2.low
    r = _rsi_list(c)
    st = []
    for i in range(len(r)):
        w = r[max(0, i - 13):i + 1]
        lo, hi = min(w), max(w)
        st.append((r[i] - lo) / (hi - lo) if hi > lo else 0.5)
    k = [sum(st[max(0, i - 2):i + 1]) / len(st[max(0, i - 2):i + 1]) for i in range(len(st))]
    d = [sum(k[max(0, i - 2):i + 1]) / len(k[max(0, i - 2):i + 1]) for i in range(len(k))]
    name = reason = None
    direction = "SHORT" if down else "LONG"
    if down and inside and b0.close < b1.low:
        name, reason = "Pattern_InsideBarBreakdownShort4h", f"[4h] Inside-bar breakdown below {b1.low:.4g} in downtrend (EMA50<EMA200)"
    elif down and k[-1] < d[-1] and k[-2] >= d[-2] and k[-1] > 0.7:
        name, reason = "Pattern_StochRSICrossDownShort4h", f"[4h] StochRSI cross down from {k[-1]:.2f} in downtrend"
    elif up and inside and b0.close > b1.high:
        name, reason = "Pattern_InsideBarBreakoutLong4h", f"[4h] Inside-bar breakout above {b1.high:.4g} in uptrend (EMA50>EMA200)"
    elif up and k[-1] > d[-1] and k[-2] <= d[-2] and k[-1] < 0.3:
        name, reason = "Pattern_StochRSICrossUpLong4h", f"[4h] StochRSI cross up from {k[-1]:.2f} in uptrend"
    if name is None:
        return None
    precision = 4 if current_price < 5.0 else 2
    risk, tp = 1.5 * atr, 2.5 * atr
    if direction == "LONG":
        sl, tpp = round(max(1e-9, current_price - risk), precision), round(current_price + tp, precision)
    else:
        sl, tpp = round(current_price + risk, precision), round(max(1e-9, current_price - tp), precision)
    return MTFPatternMatch(setup_name=name, direction=direction, timeframe="4h", bar_ts=b0.ts, tf_atr=float(atr),
                           stop_loss=sl, take_profit=tpp, conviction=4.0, reason=reason or "")


def detect_chart_indicator_signals_on_bars(
    closed: list[OHLCVBar],
    timeframe: str,
    current_price: float,
) -> MTFPatternMatch | None:
    """Evaluate TradingView ProChart BUY/SELL indicator signals on the latest closed or live bar."""
    n = len(closed)
    if n < 25 or current_price <= 0:
        return None
    tf_atr = compute_wilder_atr(closed, period=14)
    if not tf_atr or tf_atr <= 0:
        tf_atr = current_price * 0.012

    closes = [b.close for b in closed]
    highs = [b.high for b in closed]
    lows = [b.low for b in closed]
    opens = [b.open for b in closed]

    e9 = _ema_list(closes, 9)
    e21 = _ema_list(closes, 21)
    r14 = _rsi_list(closes, 14)

    precision = 4 if current_price < 5.0 else 2
    risk = max(1.5 * tf_atr, 0.010 * current_price)
    tp_dist = max(3.0 * tf_atr, 0.020 * current_price)

    # Check latest closed bar (and second-latest bar if recently triggered)
    matched_name: str | None = None
    direction: str = "LONG"
    reason: str = ""
    target_bar_ts = closed[-1].ts

    for i in (n - 1, n - 2):
        if i < 21:
            continue
        rv = r14[i] if i < len(r14) else None
        w = closes[max(0, i - 19) : i + 1]
        mid = sum(w) / len(w)
        sd = (sum((c - mid) ** 2 for c in w) / len(w)) ** 0.5
        bb_up = mid + 2.0 * sd
        bb_lo = mid - 2.0 * sd
        tag = "closed bar" if i == n - 1 else "prior closed bar"

        # 1. EMA 9/21 cross + RSI
        if i >= 1 and e9[i - 1] is not None and e21[i - 1] is not None and e9[i] is not None and e21[i] is not None:
            if e9[i - 1] <= e21[i - 1] and e9[i] > e21[i] and (rv is None or 46.0 <= rv <= 70.0):
                matched_name = f"ChartSignal_{timeframe}_EMACrossLong"
                direction = "LONG"
                reason = f"[{timeframe}] Chart BUY Indicator ({tag}): EMA(9) crossed above EMA(21) (RSI={(rv if rv is not None else 50.0):.1f})"
                target_bar_ts = closed[i].ts
                break
            elif e9[i - 1] >= e21[i - 1] and e9[i] < e21[i] and (rv is None or 30.0 <= rv <= 54.0):
                matched_name = f"ChartSignal_{timeframe}_EMACrossShort"
                direction = "SHORT"
                reason = f"[{timeframe}] Chart SELL Indicator ({tag}): EMA(9) crossed below EMA(21) (RSI={(rv if rv is not None else 50.0):.1f})"
                target_bar_ts = closed[i].ts
                break

        # 2. Bollinger Band (20, 2) + RSI Snapback
        if rv is not None:
            if lows[i] <= bb_lo * 1.001 and closes[i] > opens[i] and rv <= 38.0:
                matched_name = f"ChartSignal_{timeframe}_BBReversionLong"
                direction = "LONG"
                reason = f"[{timeframe}] Chart BUY Indicator ({tag}): Lower BB (${bb_lo:.4g}) rejection bounce (RSI={rv:.1f})"
                target_bar_ts = closed[i].ts
                break
            elif highs[i] >= bb_up * 0.999 and closes[i] < opens[i] and rv >= 62.0:
                matched_name = f"ChartSignal_{timeframe}_BBReversionShort"
                direction = "SHORT"
                reason = f"[{timeframe}] Chart SELL Indicator ({tag}): Upper BB (${bb_up:.4g}) rejection snapback (RSI={rv:.1f})"
                target_bar_ts = closed[i].ts
                break

        # 3. Engulfing Reversal
        if rv is not None and i >= 1:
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
                matched_name = f"ChartSignal_{timeframe}_EngulfingLong"
                direction = "LONG"
                reason = f"[{timeframe}] Chart BUY Indicator ({tag}): Bullish Engulfing reversal candle (RSI={rv:.1f})"
                target_bar_ts = closed[i].ts
                break
            elif (
                closes[i - 1] > opens[i - 1]
                and closes[i] < opens[i]
                and closes[i] < opens[i - 1]
                and opens[i] >= closes[i - 1]
                and body > prev_body * 1.15
                and rv >= 55.0
            ):
                matched_name = f"ChartSignal_{timeframe}_EngulfingShort"
                direction = "SHORT"
                reason = f"[{timeframe}] Chart SELL Indicator ({tag}): Bearish Engulfing reversal candle (RSI={rv:.1f})"
                target_bar_ts = closed[i].ts
                break

    if matched_name is None:
        return None

    if direction == "LONG":
        sl = round(max(1e-9, current_price - risk), precision)
        tp = round(current_price + tp_dist, precision)
    else:
        sl = round(current_price + risk, precision)
        tp = round(max(1e-9, current_price - tp_dist), precision)

    return MTFPatternMatch(
        setup_name=matched_name,
        direction=direction,
        timeframe=timeframe,
        bar_ts=target_bar_ts,
        tf_atr=float(tf_atr),
        stop_loss=sl,
        take_profit=tp,
        conviction=4.5,
        reason=reason,
    )


def evaluate_mtf_pattern_signals(
    candles_by_tf: dict[str, list[Any]],
    current_price: float,
    instrument_id: str = "",
    consumed_keys: set[tuple[str, str, int]] | None = None,
    drop_forming_bar: bool = True,
) -> MTFPatternMatch | None:
    """Scan 4h -> 1h -> 15m closed bars for the highest-priority validated pattern match or chart indicator signal.

    Priority:
      1) 4h trend setups (detect_trend_4h_signals)
      2) 5-year walk-forward auto-promoted strategies (Hist5Y_*)
      3) Validated exhaustion & trap candlestick patterns (detect_closed_bar_pattern)
      4) 15m / 1h / 4h chart-indicator BUY/SELL signals (EMA cross, BB snapback, engulfing; not edge-validated,
         so they only fire when no validated pattern is present)
    """
    raw_tr = candles_by_tf.get("4h_trend") or []
    if raw_tr:
        parsed = coerce_ohlcv_bars(raw_tr, tf_seconds=14400)
        closed = parsed[:-1] if drop_forming_bar and len(parsed) > 1 else parsed
        m = detect_trend_4h_signals(closed, current_price)
        if m is not None and not (consumed_keys is not None and instrument_id and (instrument_id, "4h", m.bar_ts) in consumed_keys):
            return m

    try:
        from trading_platform.learning.historical_pattern_engine import evaluate_promoted_5y_strategies_on_bars

        hist5y_match = evaluate_promoted_5y_strategies_on_bars(
            candles_by_tf=candles_by_tf,
            current_price=current_price,
            instrument_id=instrument_id,
            consumed_keys=consumed_keys,
            drop_forming_bar=drop_forming_bar,
        )
        if hist5y_match is not None:
            return hist5y_match
    except Exception:
        pass

    for tf in TIMEFRAME_PRIORITY:
        raw = candles_by_tf.get(tf) or []
        parsed = coerce_ohlcv_bars(raw, tf_seconds=_TIMEFRAME_SECONDS.get(tf, 900))
        closed = parsed[:-1] if drop_forming_bar and len(parsed) > 1 else parsed
        match = detect_closed_bar_pattern(closed, timeframe=tf, current_price=current_price)
        if match is None:
            continue
        if consumed_keys is not None and instrument_id:
            if (instrument_id, tf, match.bar_ts) in consumed_keys:
                continue
        return match

    # Check 15m and 1h chart indicator signals (EMA cross, BB snapback, Engulfing)
    for tf in ("15m", "1h", "4h"):
        raw = candles_by_tf.get(tf) or []
        parsed = coerce_ohlcv_bars(raw, tf_seconds=_TIMEFRAME_SECONDS.get(tf, 900))
        closed = parsed[:-1] if drop_forming_bar and len(parsed) > 1 else parsed
        chart_match = detect_chart_indicator_signals_on_bars(closed, timeframe=tf, current_price=current_price)
        if chart_match is not None:
            if not (consumed_keys is not None and instrument_id and (instrument_id, tf, chart_match.bar_ts) in consumed_keys):
                return chart_match

    return None
