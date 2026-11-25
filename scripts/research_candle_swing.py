"""Walk-forward test of Bulkowski-style candlestick patterns on 1h/4h/1d bars, net of costs.

~2y of Binance 1h bars (data/research/klines_1h_long) resampled to 4h and 1d. For each
(timeframe, pattern, direction-mode, context filter, hold) the first 50% of history ranks and the
second 50% is the verdict. Time-based exit after `hold` bars with a 3xATR protective stop,
entry at next bar open, one position at a time per symbol. Costs 0.26% round trip.
Pass = train PF>1.2 & n>=30, test PF>1.2 & n>=30, and test PF>1 on >=60% of symbols traded.
Run: .venv/Scripts/python.exe scripts/research_candle_swing.py
"""
from __future__ import annotations

import itertools
import json
import os
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "research" / "klines_1h_long"
OUT = ROOT / "data" / "research" / "candle_swing.json"
COST = float(os.environ.get("CANDLE_COST", 2 * (0.0010 + 0.0003)))
HOLDS = (1, 3, 5, 10, 20)
STOP_ATR = 3.0


def load(sym: str) -> np.ndarray:
    return np.array(json.loads((CACHE / f"{sym}.json").read_text()), dtype=float)[:, :6]


def resample(a: np.ndarray, hours: int) -> np.ndarray:
    if hours == 1:
        return a
    g = (a[:, 0] // (hours * 3_600_000)).astype(np.int64)
    out = []
    for key in np.unique(g):
        b = a[g == key]
        if len(b) < hours:  # incomplete bucket
            continue
        out.append([b[0, 0], b[0, 1], b[:, 2].max(), b[:, 3].min(), b[-1, 4], b[:, 5].sum()])
    return np.array(out)


def ema(x, n):
    a = 2 / (n + 1)
    out = np.empty_like(x)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def shift(x, k=1):
    out = np.full(len(x), np.nan)
    out[k:] = x[:-k]
    return out


def patterns(o, h, l, c):
    """{name: (bullish_form, bearish_form)} boolean arrays, evaluated at bar close."""
    body = np.abs(c - o)
    rng = np.maximum(h - l, 1e-12)
    up, dn = c > o, c < o
    upper, lower = h - np.maximum(o, c), np.minimum(o, c) - l
    b = lambda m: np.nan_to_num(m.astype(float), nan=0.0) > 0  # noqa: E731
    po, pc, ph, pl, pbody = shift(o), shift(c), shift(h), shift(l), shift(body)
    p2o, p2c, p2h, p2l = shift(o, 2), shift(c, 2), shift(h, 2), shift(l, 2)
    p3o, p3c = shift(o, 3), shift(c, 3)
    pup, pdn = shift(up.astype(float)) == 1, shift(dn.astype(float)) == 1
    p2up, p2dn = shift(up.astype(float), 2) == 1, shift(dn.astype(float), 2) == 1
    p3up, p3dn = shift(up.astype(float), 3) == 1, shift(dn.astype(float), 3) == 1
    avg_body = np.nan_to_num(np.convolve(body, np.ones(14) / 14, mode="full")[: len(body)])
    P = {}
    P["engulfing"] = (b(pdn & up & (c >= po) & (o <= pc) & (body > pbody)),
                      b(pup & dn & (c <= po) & (o >= pc) & (body > pbody)))
    P["three_line_strike"] = (  # three same-colour bars then an opposite bar that engulfs them
        b(p3dn & p2dn & pdn & up & (c > p3o)),  # bullish strike after 3 black bars
        b(p3up & p2up & pup & dn & (c < p3o)))
    P["three_soldiers_crows"] = (b(up & pup & p2up & (c > pc) & (pc > p2c) & (o > po)),
                                 b(dn & pdn & p2dn & (c < pc) & (pc < p2c) & (o < po)))
    P["mat_hold"] = (  # rising/falling three methods (long candle, 3 small counter bars inside, breakout)
        b(shift(up.astype(float), 4) == 1) & b(shift(body, 4) > 1.2 * avg_body) & b(p3dn & p2dn & pdn) & b(up & (c > shift(h, 4))),
        b(shift(dn.astype(float), 4) == 1) & b(shift(body, 4) > 1.2 * avg_body) & b(p3up & p2up & pup) & b(dn & (c < shift(l, 4))))
    P["hammer_star"] = (b((lower > 2 * body) & (lower > 0.6 * rng) & (upper < 0.25 * rng)),
                        b((upper > 2 * body) & (upper > 0.6 * rng) & (lower < 0.25 * rng)))
    P["harami"] = (b(pdn & up & (o > pc) & (c < po) & (body < 0.6 * pbody) & (shift(body) > 1.0 * avg_body)),
                   b(pup & dn & (o < pc) & (c > po) & (body < 0.6 * pbody) & (shift(body) > 1.0 * avg_body)))
    P["piercing_darkcloud"] = (b(pdn & up & (o < pc) & (c > (po + pc) / 2) & (c < po)),
                               b(pup & dn & (o > pc) & (c < (po + pc) / 2) & (c > po)))
    P["morning_evening_star"] = (b(p2dn & (pbody < 0.3 * np.abs(p2c - p2o)) & up & (c > (p2o + p2c) / 2)),
                                 b(p2up & (pbody < 0.3 * np.abs(p2c - p2o)) & dn & (c < (p2o + p2c) / 2)))
    P["inside_bar_break"] = (b((ph < p2h) & (pl > p2l) & (c > ph) & up), b((ph < p2h) & (pl > p2l) & (c < pl) & dn))
    P["marubozu"] = (b(up & (body > 0.85 * rng) & (body > 1.5 * avg_body)), b(dn & (body > 0.85 * rng) & (body > 1.5 * avg_body)))
    P["tweezer"] = (b((np.abs(l - pl) < 0.05 * rng) & up & pdn), b((np.abs(h - ph) < 0.05 * rng) & dn & pup))
    P["doji_reversal"] = (b((pbody < 0.1 * shift(rng)) & up & p2dn), b((pbody < 0.1 * shift(rng)) & dn & p2up))
    return P


def context(o, h, l, c, v):
    e50, e200 = ema(c, 50), ema(c, 200)
    n = len(c)
    lo20 = np.full(n, np.nan)
    hi20 = np.full(n, np.nan)
    vma = np.full(n, np.nan)
    for i in range(20, n):
        lo20[i], hi20[i], vma[i] = l[i - 20:i].min(), h[i - 20:i].max(), v[i - 20:i].mean()
    ret5 = c / shift(c, 5) - 1
    volx = v > 1.5 * vma
    ones = np.ones(n, bool)
    # filters are expressed for the BULLISH form; bearish form uses the mirror
    return {
        "none": (ones, ones),
        "with_trend": (c > e50, c < e50),
        "counter_trend": (c < e50, c > e50),
        "level": (l <= lo20 * 1.002, h >= hi20 * 0.998),
        "after_move": (ret5 < -0.03, ret5 > 0.03),
        "volume": (volx, volx),
        "level+volume": ((l <= lo20 * 1.002) & volx, (h >= hi20 * 0.998) & volx),
    }


def simulate(o, h, l, c, atr, idx, side, hold):
    rets, last = [], -1
    n = len(c)
    for i in idx:
        if i <= last or i + 2 >= n or not np.isfinite(atr[i]) or atr[i] <= 0:
            continue
        entry = o[i + 1]
        stop = entry - side * STOP_ATR * atr[i]
        exit_px, j = None, i + 1
        end = min(i + hold, n - 1)
        for j in range(i + 1, end + 1):
            if (l[j] <= stop) if side == 1 else (h[j] >= stop):
                exit_px = stop
                break
        if exit_px is None:
            exit_px = c[end]
            j = end
        rets.append(side * (exit_px - entry) / entry - COST)
        last = j
    return rets


def stats(r):
    if not r:
        return {"n": 0, "wr": 0.0, "avg_pct": 0.0, "pf": 0.0}
    a = np.array(r)
    w, ls = a[a > 0].sum(), -a[a < 0].sum()
    return {"n": len(a), "wr": round(float((a > 0).mean() * 100), 1), "avg_pct": round(float(a.mean() * 100), 3),
            "pf": round(float(w / ls) if ls > 0 else 99.0, 3)}


def main():
    syms = sorted(p.stem for p in CACHE.glob("*.json"))
    print("symbols:", syms)
    agg: dict = {}
    per_sym: dict = {}
    for hours, tf in ((1, "1h"), (4, "4h"), (24, "1d")):
        for sym in syms:
            a = resample(load(sym), hours)
            if len(a) < 300:
                continue
            o, h, l, c, v = a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5]
            tr = np.maximum(h - l, np.maximum(np.abs(h - shift(c)), np.abs(l - shift(c))))
            atr = ema(np.nan_to_num(tr, nan=0.0), 14)
            pats, ctx = patterns(o, h, l, c), context(o, h, l, c, v)
            half = len(c) // 2
            for (pn, (bull, bear)), (fn, (cb, cs)) in itertools.product(pats.items(), ctx.items()):
                forms = {"bull": bull & cb, "bear": bear & cs}
                for form, mask in forms.items():
                    mask = mask.copy()
                    mask[:210 if hours < 24 else 60] = False
                    idx = np.flatnonzero(mask)
                    for mode, side in (("natural", 1 if form == "bull" else -1), ("contrarian", -1 if form == "bull" else 1)):
                        for hold in HOLDS:
                            key = (tf, pn, form, mode, fn, hold)
                            for part, sel in (("train", idx[idx < half]), ("test", idx[idx >= half])):
                                r = simulate(o, h, l, c, atr, sel, side, hold)
                                agg.setdefault(key, {"train": [], "test": []})[part] += r
                                if part == "test":
                                    per_sym.setdefault(key, {})[sym] = per_sym.setdefault(key, {}).get(sym, []) + r
    rows = []
    for key, d in agg.items():
        tr, te = stats(d["train"]), stats(d["test"])
        ps = [stats(r) for r in per_sym.get(key, {}).values() if len(r) >= 3]
        good = sum(1 for s in ps if s["pf"] > 1.0)
        rows.append({"tf": key[0], "pattern": key[1], "form": key[2], "mode": key[3], "filter": key[4], "hold": key[5],
                     "train": tr, "test": te, "symbols_traded": len(ps), "symbols_pf_gt1": good})
    passing = [r for r in rows if r["train"]["n"] >= 30 and r["train"]["pf"] > 1.2 and r["test"]["n"] >= 30
               and r["test"]["pf"] > 1.2 and r["symbols_traded"] >= 3 and r["symbols_pf_gt1"] >= 0.6 * r["symbols_traded"]]
    passing.sort(key=lambda r: r["test"]["pf"], reverse=True)
    tr_pos = sorted([r for r in rows if r["train"]["n"] >= 30 and r["train"]["pf"] > 1.2], key=lambda r: r["train"]["pf"], reverse=True)
    OUT.write_text(json.dumps({"tested": len(rows), "train_pf_gt1.2": len(tr_pos), "passing": passing,
                               "top_train": tr_pos[:30]}, indent=1))
    print(f"tested {len(rows)}; train PF>1.2: {len(tr_pos)}; passing all gates: {len(passing)}")
    for r in passing[:25]:
        print("PASS", r["tf"], r["pattern"], r["form"], r["mode"], r["filter"], f"hold{r['hold']}", "train", r["train"],
              "test", r["test"], f"{r['symbols_pf_gt1']}/{r['symbols_traded']} syms")
    print("-- best by train (with OOS) --")
    for r in tr_pos[:8]:
        print(r["tf"], r["pattern"], r["form"], r["mode"], r["filter"], f"hold{r['hold']}", "train", r["train"], "test", r["test"])


if __name__ == "__main__":
    main()
