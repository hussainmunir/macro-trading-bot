"""Fundamental read, keyless public data (Dec 2026).

Gold (gold framework ebook, p.17-25, 42: gold is priced against real yields and the dollar):
  real_yield_chg_20d   change of the 10y TIPS real yield (FRED DFII10) over 20 business days; falling = bullish
  dollar_chg_20d       % change of the broad trade-weighted dollar (FRED DTWEXBGS); falling = bullish
  breakeven_chg_20d    change of 10y breakeven inflation (FRED T10YIE); rising = bullish
FRED values are lagged (1 day for yields, 7 days for the dollar index) so nothing is used before it was published.

Crypto positioning (Binance USD-M futures, public endpoints):
  funding_7d           mean funding rate over the last 21 funding intervals (crowded longs pay)
  funding_z            latest 7d funding vs its 90-day mean / std
  long_short_ratio     global account long/short ratio (display only: only 30 days of history exist)
  oi_change_24h_pct    open-interest change over 24h (display only)
  taker_imb            taker-buy share of 24h spot volume, z-scored vs the last 30 days (order flow)
  flow_tilt            taker_imb / 2 clipped to [-1, 1]; + = aggressive buyers dominate
  top_ratio_z          top-trader long/short POSITION ratio vs its own last ~20 days (1h points)
  whale_tilt           -top_ratio_z / 2 clipped: contrarian (research_whale_liq.py, 30 days only: higher
                       top-trader long ratio preceded weaker 4h/24h returns on 9 of 10 coins in both halves).
                       Telemetry for the win model, not a gate, until more history accumulates.

Every signed score is "+ = bullish for the asset".
"""
from __future__ import annotations

import csv
import io
import json
import ssl
import statistics
import time
import urllib.request
from datetime import date, datetime, timedelta, UTC
from typing import Any

_CTX = ssl.create_default_context()
_cache: dict[str, tuple[float, Any]] = {}
FRED_LAG_DAYS = {"DGS2": 1, "DFII10": 1, "T10YIE": 1, "DTWEXBGS": 7}


def _get(url: str, ttl: float = 3600.0) -> Any:
    hit = _cache.get(url)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    req = urllib.request.Request(url, headers={"User-Agent": "trading-research/1.0"})
    with urllib.request.urlopen(req, timeout=20, context=_CTX) as r:
        raw = r.read().decode("utf-8")
    val = json.loads(raw) if raw[:1] in "[{" else raw
    _cache[url] = (time.time(), val)
    return val


# ----------------------------------------------------------------------------- FRED
def fred_series(series_id: str) -> list[tuple[date, float]]:
    """(available_date, value): the date the value could first be known (observation date + publication lag)."""
    text = _get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}", ttl=6 * 3600)
    out = []
    lag = timedelta(days=FRED_LAG_DAYS.get(series_id, 1))
    for row in list(csv.reader(io.StringIO(text)))[1:]:
        try:
            out.append((date.fromisoformat(row[0]) + lag, float(row[1])))
        except (ValueError, IndexError):
            continue
    return out


def value_asof(series: list[tuple[date, float]], d: date, back: int = 0) -> float | None:
    """Value known on day d, `back` observations earlier."""
    lo, hi = 0, len(series)
    while lo < hi:
        mid = (lo + hi) // 2
        if series[mid][0] <= d:
            lo = mid + 1
        else:
            hi = mid
    k = lo - 1 - back
    return series[k][1] if k >= 0 else None


def gold_features(d: date, ry: list, usd: list, be: list) -> dict[str, float] | None:
    vals = [value_asof(ry, d), value_asof(ry, d, 20), value_asof(usd, d), value_asof(usd, d, 20),
            value_asof(be, d), value_asof(be, d, 20)]
    if any(v is None for v in vals):
        return None
    r0, r20, u0, u20, b0, b20 = vals
    return {"real_yield_chg_20d": r0 - r20, "dollar_chg_20d": (u0 / u20 - 1) * 100, "breakeven_chg_20d": b0 - b20,
            "real_yield_level": r0}


def gold_read() -> dict[str, Any]:
    try:
        ry, usd, be = fred_series("DFII10"), fred_series("DTWEXBGS"), fred_series("T10YIE")
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": f"FRED unavailable: {exc}"}
    f = gold_features(datetime.now(UTC).date(), ry, usd, be)
    if not f:
        return {"available": False, "reason": "not enough FRED history"}
    try:
        y2 = fred_series("DGS2")
        a, b = value_asof(y2, datetime.now(UTC).date()), value_asof(y2, datetime.now(UTC).date(), 20)
        if a is not None and b is not None:
            # research_gold_cot.py (PAXG 2021-26): rising 2y yields preceded weaker gold in all three time thirds
            # at 5d and 20d (20d IC -0.04 / -0.10 / -0.16). The only gold macro read with a stable sign.
            f["y2_chg_20d"] = a - b
            f["y2_tilt"] = max(-1.0, min(1.0, -(a - b) / 0.25))
    except Exception:  # noqa: BLE001
        pass
    score = -f["real_yield_chg_20d"] * 2 - f["dollar_chg_20d"] + f["breakeven_chg_20d"] * 2
    lines = [
        f"10y real yield {f['real_yield_level']:.2f}% ({f['real_yield_chg_20d']:+.2f} over 20d): "
        + ("falling - supportive for gold" if f["real_yield_chg_20d"] < 0 else "rising - headwind for gold"),
        f"Broad dollar {f['dollar_chg_20d']:+.2f}% over 20d: " + ("weaker - supportive" if f["dollar_chg_20d"] < 0 else "stronger - headwind"),
        f"Breakeven inflation {f['breakeven_chg_20d']:+.2f} over 20d",
    ]
    if "y2_chg_20d" in f:
        lines.insert(0, f"2y Treasury yield {f['y2_chg_20d']:+.2f} over 20d: "
                     + ("falling - supportive (validated read)" if f["y2_chg_20d"] < 0 else "rising - headwind (validated read)"))
    return {"available": True, "features": {k: round(v, 4) for k, v in f.items()}, "macro_score": round(score, 3),
            "bias": "BULLISH" if score > 0.25 else "BEARISH" if score < -0.25 else "NEUTRAL", "summary": lines,
            "source": "FRED DFII10 / DTWEXBGS / T10YIE (lagged to publication)"}


# ----------------------------------------------------------------------------- crypto positioning
def funding_history(symbol: str, days: int) -> list[tuple[int, float]]:
    end = int(time.time() * 1000)
    start = end - days * 86_400_000
    out: list[tuple[int, float]] = []
    while start < end:
        rows = _get(f"https://fapi.binance.com/fapi/v1/fundingRate?symbol={symbol}&startTime={start}&limit=1000",
                    ttl=3600)
        if not rows:
            break
        out += [(int(r["fundingTime"]), float(r["fundingRate"])) for r in rows]
        start = int(rows[-1]["fundingTime"]) + 1
        if len(rows) < 1000:
            break
    return out


def funding_features(hist: list[tuple[int, float]], k: int) -> dict[str, float] | None:
    """Features at funding index k (inclusive). Needs 90 days (270 intervals) of history."""
    if k < 270:
        return None
    last7 = [r for _, r in hist[k - 20:k + 1]]
    f7 = sum(last7) / len(last7)
    roll = [sum(r for _, r in hist[j - 20:j + 1]) / 21 for j in range(k - 249, k + 1, 3)]
    mu, sd = statistics.fmean(roll), statistics.pstdev(roll) or 1e-9
    return {"funding_7d": f7 * 10_000, "funding_z": (f7 - mu) / sd}


def taker_imbalance(rows: list[list]) -> float | None:
    """z-score of the 24h taker-buy share of quote volume vs its own last 30 days (Binance kline rows).

    research_direction_v2.py (730d, 5 coins): the only new feature positive on all 5 coins in both halves
    for the next 24h return (IC +0.047 / +0.029) - stronger than any chart-read feature, still small.
    """
    if len(rows) < 744:
        return None
    vol = [float(r[7]) for r in rows]
    buy = [float(r[10]) for r in rows]
    share = []
    for i in range(23, len(rows)):
        v = sum(vol[i - 23:i + 1])
        share.append(sum(buy[i - 23:i + 1]) / v if v > 0 else 0.5)
    seg = share[-721:]
    sd = statistics.pstdev(seg)
    return max(-4.0, min(4.0, (seg[-1] - statistics.fmean(seg)) / sd)) if sd > 0 else 0.0


def crypto_positioning_read(symbol: str) -> dict[str, Any]:
    try:
        hist = funding_history(symbol, 100)
        f = funding_features(hist, len(hist) - 1) or {}
        ls = _get(f"https://fapi.binance.com/futures/data/globalLongShortAccountRatio?symbol={symbol}&period=1h&limit=1",
                  ttl=900)
        oi = _get(f"https://fapi.binance.com/futures/data/openInterestHist?symbol={symbol}&period=1h&limit=25", ttl=900)
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "reason": f"Binance futures unavailable: {exc}"}
    if ls:
        f["long_short_ratio"] = float(ls[-1]["longShortRatio"])
    if oi and len(oi) >= 25:
        f["oi_change_24h_pct"] = (float(oi[-1]["sumOpenInterest"]) / float(oi[0]["sumOpenInterest"]) - 1) * 100
    # Research (scripts/research_fundamentals.py, 730d): high 7d funding preceded WEAKER returns over the next
    # 1-3 days on BTC/ETH/XRP/SOL in both halves (BTC 3d IC -0.13 / -0.13); BNB disagreed. Contrarian tilt only.
    try:
        rows = _get(f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval=1h&limit=1000", ttl=900)
        ti = taker_imbalance([r for r in rows[:-1]])        # closed bars only
        if ti is not None:
            f["taker_imb"] = ti
            f["flow_tilt"] = max(-1.0, min(1.0, ti / 2.0))
    except Exception:  # noqa: BLE001 - order flow is optional
        pass
    try:
        top = _get(f"https://fapi.binance.com/futures/data/topLongShortPositionRatio?symbol={symbol}&period=1h"
                   f"&limit=500", ttl=900)
        vals = [float(r["longShortRatio"]) for r in top or []]
        if len(vals) >= 200:
            sd = statistics.pstdev(vals)
            z = (vals[-1] - statistics.fmean(vals)) / sd if sd > 0 else 0.0
            f["top_ratio"] = vals[-1]
            f["top_ratio_z"] = max(-4.0, min(4.0, z))
            f["whale_tilt"] = max(-1.0, min(1.0, -f["top_ratio_z"] / 2.0))
    except Exception:  # noqa: BLE001 - optional
        pass
    if "funding_7d" in f:
        f["crowding_tilt"] = -max(-1.0, min(1.0, f["funding_z"] / 2.0))
    lines = []
    if "funding_7d" in f:
        lines.append(f"Funding 7d avg {f['funding_7d']:+.2f} bp/8h (z {f['funding_z']:+.1f} vs 90d): "
                     + ("longs crowded" if f["funding_z"] > 1 else "shorts crowded" if f["funding_z"] < -1 else "normal"))
    if "taker_imb" in f:
        lines.append(f"Taker flow 24h z {f['taker_imb']:+.1f}: "
                     + ("aggressive buyers" if f["taker_imb"] > 1 else "aggressive sellers" if f["taker_imb"] < -1
                        else "balanced"))
    if "top_ratio_z" in f:
        lines.append(f"Top traders long/short {f['top_ratio']:.2f} (z {f['top_ratio_z']:+.1f} vs 20d): "
                     + ("whales unusually long" if f["top_ratio_z"] > 1 else "whales unusually short"
                        if f["top_ratio_z"] < -1 else "normal"))
    if "long_short_ratio" in f:
        lines.append(f"Accounts long/short {f['long_short_ratio']:.2f}")
    if "oi_change_24h_pct" in f:
        lines.append(f"Open interest {f['oi_change_24h_pct']:+.1f}% over 24h")
    return {"available": bool(f), "features": {k: round(v, 4) for k, v in f.items()}, "summary": lines,
            "source": "Binance USD-M futures public data"}
