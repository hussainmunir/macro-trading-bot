"""Structured chart read (ICT / SMC / classic TA from the trading ebooks) computed from 1h candles.

One function, ``chart_read_series``, produces the read for every bar causally (only bars closed at that point,
4h and 1d built from COMPLETED 1h buckets). Research (scripts/research_chart_read.py) and the live endpoint use
the same code, so what was measured is what runs.

Every feature is signed: positive = bullish read, negative = bearish read.

  struct_1h / struct_4h / struct_1d  market structure (last BOS/CHoCH direction)            ICT p.10-11
  mtf_align                          mean of the three structures                           SMC part 1
  fresh_choch                        structure flip on 1h, decaying over ~24h               ICT p.11
  premium_discount_1h / _1d          where price sits in the 48h / 20d range (+ = discount)  ICT p.27-28
  liquidity_sweep                    recent sweep of 48h lows (+) / highs (-) closed back    ICT p.19-20
  prior_day_break                    close above prior-day high (+) / below low (-)         gold playbook p.1
  asia_range_break                   close above today's 00-07 UTC range (+) / below (-)    ICT p.41, p.44
  fvg_balance                        unfilled bullish FVGs below minus bearish above        ICT p.31
  ema_stack                          EMA20 > 50 > 200 (+1) or reverse (-1)                  classic TA
  extension                          (close - EMA200) / ATR, clipped                         classic TA
  ret_24h / ret_7d                   plain momentum, the baseline every read must beat
"""
from __future__ import annotations

import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trading_platform.strategies.book_setups import structure

FEATURES = ("struct_1h", "struct_4h", "struct_1d", "mtf_align", "fresh_choch", "premium_discount_1h",
            "premium_discount_1d", "liquidity_sweep", "prior_day_break", "asia_range_break", "fvg_balance",
            "ema_stack", "extension", "ret_24h", "ret_7d")
MODEL_PATH = Path(__file__).resolve().parents[3] / "data" / "chart_read_model.json"


def _hour(ts_ms: int) -> int:
    return datetime.fromtimestamp(ts_ms / 1000, UTC).hour


def _day(ts_ms: int) -> int:
    return int(ts_ms // 86_400_000)


def _ema_series(vals: list[float], n: int) -> list[float]:
    k = 2.0 / (n + 1)
    out, e = [], vals[0] if vals else 0.0
    for v in vals:
        e = v * k + e * (1 - k)
        out.append(e)
    return out


def _resample(bars: list[tuple], hours: int) -> tuple[list[tuple], list[int]]:
    """Completed `hours`-bucket bars + for each 1h index the count of buckets completed by that bar."""
    out, done, cur = [], [], None
    for b in bars:
        key = b[0] // (hours * 3_600_000)
        if cur is None or cur[0] != key:
            cur = [key, b[0], b[1], b[2], b[3], b[4], 1]
        else:
            cur[3], cur[4], cur[5], cur[6] = max(cur[3], b[2]), min(cur[4], b[3]), b[4], cur[6] + 1
        if _hour(b[0]) % hours == hours - 1 if hours < 24 else _hour(b[0]) == 23:
            out.append((cur[1], cur[2], cur[3], cur[4], cur[5]))
            cur = None
        done.append(len(out))
    return out, done


def chart_read_series(h1: list[tuple]) -> list[dict[str, float] | None]:
    """Per-bar feature dicts for closed 1h bars ``(ts_ms, o, h, l, c)``; None until enough history (~10 days)."""
    n = len(h1)
    if n < 60:
        return [None] * n
    closes = [b[4] for b in h1]
    s1 = [t for _, t, _, _ in structure(h1, 3)]
    h4, d4 = _resample(h1, 4)
    d1, dd = _resample(h1, 24)
    s4 = [t for _, t, _, _ in structure(h4, 2)] if len(h4) > 10 else []
    sd = [t for _, t, _, _ in structure(d1, 2)] if len(d1) > 10 else []
    e20, e50, e200 = _ema_series(closes, 20), _ema_series(closes, 50), _ema_series(closes, 200)
    tr = [0.0] + [max(h1[i][2] - h1[i][3], abs(h1[i][2] - h1[i - 1][4]), abs(h1[i][3] - h1[i - 1][4]))
                  for i in range(1, n)]
    out: list[dict[str, float] | None] = []
    flip_at, last_t = 0, 0
    fvgs: list[tuple[int, int, float, float]] = []   # (created_i, dir, lo, hi)
    for i in range(n):
        if s1[i] != last_t:
            flip_at, last_t = i, s1[i]
        if i >= 2:
            a, c3 = h1[i - 2], h1[i]
            if c3[3] > a[2]:
                fvgs.append((i, 1, a[2], c3[3]))
            elif c3[2] < a[3]:
                fvgs.append((i, -1, c3[2], a[3]))
        c = closes[i]
        fvgs = [g for g in fvgs if i - g[0] <= 48 and not (g[1] == 1 and h1[i][3] <= g[2])
                and not (g[1] == -1 and h1[i][2] >= g[3])]
        if i < 200:
            out.append(None)
            continue
        atr = sum(tr[i - 13:i + 1]) / 14 or c * 0.01
        win = h1[i - 47:i + 1]
        hi48, lo48 = max(b[2] for b in win), min(b[3] for b in win)
        k4, kd = d4[i], dd[i]
        st4 = s4[k4 - 1] if k4 and s4 else 0
        std = sd[kd - 1] if kd and sd else 0
        if kd >= 20:
            dwin = d1[kd - 20:kd]
            dhi, dlo = max(b[2] for b in dwin), min(b[3] for b in dwin)
            pd_d = 0.5 - (c - dlo) / (dhi - dlo) if dhi > dlo else 0.0
        else:
            pd_d = 0.0
        pdb = 0.0
        if kd >= 1:
            pdh, pdl = d1[kd - 1][2], d1[kd - 1][3]
            pdb = 1.0 if c > pdh else -1.0 if c < pdl else 0.0
        sweep = 0.0
        for j in range(max(48, i - 5), i + 1):
            ref = h1[j - 48:j]
            rl, rh = min(b[3] for b in ref), max(b[2] for b in ref)
            if h1[j][3] < rl < h1[j][4]:
                sweep += 1
            if h1[j][2] > rh > h1[j][4]:
                sweep -= 1
        day0 = _day(h1[i][0])
        asia = [b for b in h1[max(0, i - 23):i + 1] if _day(b[0]) == day0 and _hour(b[0]) < 7]
        arb = 0.0
        if len(asia) == 7 and _hour(h1[i][0]) >= 7:
            ah, al = max(b[2] for b in asia), min(b[3] for b in asia)
            arb = 1.0 if c > ah else -1.0 if c < al else 0.0
        bull = sum(1 for g in fvgs if g[1] == 1 and g[3] < c and c - g[3] < 3 * atr)
        bear = sum(1 for g in fvgs if g[1] == -1 and g[2] > c and g[2] - c < 3 * atr)
        stack = 1.0 if e20[i] > e50[i] > e200[i] else -1.0 if e20[i] < e50[i] < e200[i] else 0.0
        out.append({
            "struct_1h": float(s1[i]), "struct_4h": float(st4), "struct_1d": float(std),
            "mtf_align": (s1[i] + st4 + std) / 3.0,
            "fresh_choch": s1[i] * math.exp(-(i - flip_at) / 24.0),
            "premium_discount_1h": 0.5 - (c - lo48) / (hi48 - lo48) if hi48 > lo48 else 0.0,
            "premium_discount_1d": pd_d,
            "liquidity_sweep": max(-2.0, min(2.0, sweep)),
            "prior_day_break": pdb, "asia_range_break": arb,
            "fvg_balance": max(-3, min(3, bull - bear)) / 3.0,
            "ema_stack": stack,
            "extension": max(-10.0, min(10.0, (c - e200[i]) / atr)) / 10.0,
            "ret_24h": math.log(c / closes[i - 24]) * 10,
            "ret_7d": math.log(c / closes[i - 168]) * 5 if i >= 168 else 0.0,
        })
    return out


def chart_read(h1: list[tuple]) -> dict[str, Any]:
    """Latest read + the learned direction probability when a validated model exists."""
    series = chart_read_series(h1)
    feats = series[-1] if series else None
    if not feats:
        return {"available": False, "reason": "need >= 200 closed 1h bars"}
    res: dict[str, Any] = {"available": True, "features": {k: round(v, 3) for k, v in feats.items()},
                           "summary": summarize(feats)}
    model = load_model()
    if model and model.get("active"):
        p = predict_up(model, feats)
        res["prob_up"] = round(p, 3)
        res["model"] = {"horizon_h": model.get("horizon_h"), "oos_auc": model.get("oos_auc")}
    return res


def summarize(f: dict[str, float]) -> list[str]:
    def side(v: float) -> str:
        return "bullish" if v > 0 else "bearish" if v < 0 else "neutral"
    lines = [f"Structure 1h {side(f['struct_1h'])}, 4h {side(f['struct_4h'])}, 1d {side(f['struct_1d'])} "
             f"(alignment {f['mtf_align']:+.2f})"]
    pd1 = f["premium_discount_1h"]
    lines.append(f"Price in the {'discount' if pd1 > 0 else 'premium'} half of the 48h range ({0.5 - pd1:.0%} of range)")
    if f["liquidity_sweep"]:
        lines.append("Recent sweep of " + ("sell-side liquidity (lows) - bullish" if f["liquidity_sweep"] > 0
                                           else "buy-side liquidity (highs) - bearish"))
    if f["prior_day_break"]:
        lines.append("Trading " + ("above the prior-day high" if f["prior_day_break"] > 0 else "below the prior-day low"))
    if f["asia_range_break"]:
        lines.append("Broke the Asian range " + ("upward" if f["asia_range_break"] > 0 else "downward"))
    if f["fvg_balance"]:
        lines.append(f"Unfilled FVG balance {side(f['fvg_balance'])} ({f['fvg_balance'] * 3:+.0f})")
    lines.append(f"EMA20/50/200 stack {side(f['ema_stack'])}, {f['extension'] * 10:+.1f} ATR from EMA200")
    return lines


_cache: dict[str, Any] = {"mtime": None, "doc": None}


def load_model(path: Path = MODEL_PATH) -> dict[str, Any] | None:
    try:
        m = path.stat().st_mtime
        if _cache["mtime"] != m:
            _cache["doc"], _cache["mtime"] = json.loads(path.read_text(encoding="utf-8")), m
        return _cache["doc"]
    except (OSError, ValueError):
        return None


def predict_up(model: dict[str, Any], feats: dict[str, float]) -> float:
    z = float(model.get("bias", 0.0))
    for k, w in (model.get("weights") or {}).items():
        mu, sd = model.get("mean", {}).get(k, 0.0), model.get("std", {}).get(k, 1.0) or 1.0
        z += float(w) * (float(feats.get(k, 0.0)) - mu) / sd
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))
