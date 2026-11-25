"""Walk-forward test of candlestick patterns (+ context filters) for scalping, net of costs.

Protocol: for every (pattern, filter, exit, timeframe) the first 50% of each symbol's history
selects/ranks; the number that matters is the untouched second 50%. One position at a time per
symbol. Costs 0.10%/side fee + 0.03% slippage. Entry at next bar open.
Run: .venv/Scripts/python.exe scripts/research_candle_patterns.py
"""
from __future__ import annotations

import itertools
import json
import os
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
KL = ROOT / "data" / "research" / "klines"
OUT = ROOT / "data" / "research" / ("candle_patterns_gross.json" if os.environ.get("CANDLE_COST") == "0" else "candle_patterns.json")
COST = float(os.environ.get("CANDLE_COST", 2 * (0.0010 + 0.0003)))
EXITS = {"sl1_tp1": (1.0, 1.0), "sl1_tp1.5": (1.0, 1.5), "sl1_tp2": (1.0, 2.0), "sl1.5_tp1": (1.5, 1.0)}
MAX_HOLD = 30


def load(sym: str) -> np.ndarray:
    return np.array(json.loads((KL / f"{sym}_1m.json").read_text()), dtype=float)[:, :6]  # t,o,h,l,c,v


def resample(a: np.ndarray, k: int) -> np.ndarray:
    if k == 1:
        return a
    n = len(a) // k * k
    b = a[:n].reshape(-1, k, 6)
    return np.column_stack([b[:, 0, 0], b[:, 0, 1], b[:, :, 2].max(1), b[:, :, 3].min(1), b[:, -1, 4], b[:, :, 5].sum(1)])


def ema(x, n):
    a = 2 / (n + 1)
    out = np.empty_like(x)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def rolling(x, n, fn):
    out = np.full(len(x), np.nan)
    for i in range(n, len(x)):
        out[i] = fn(x[i - n:i])
    return out


def patterns(o, h, l, c):
    """Boolean arrays (signal known at bar close). Returns {name: (long_mask, short_mask)}."""
    body = np.abs(c - o)
    rng = np.maximum(h - l, 1e-12)
    up, dn = c > o, c < o
    upper = h - np.maximum(o, c)
    lower = np.minimum(o, c) - l
    s = lambda x, k=1: np.concatenate([np.full(k, np.nan), x[:-k]])  # noqa: E731
    po, pc, ph, pl, pb = s(o), s(c), s(h), s(l), s(body)
    p2o, p2c = s(o, 2), s(c, 2)
    f = lambda m: np.nan_to_num(m, nan=0).astype(bool)  # noqa: E731
    out = {}
    out["engulfing"] = (f(dn.astype(float) * 0 + (s(dn.astype(float)) == 1) * up * (c >= po) * (o <= pc) * (body > pb)),
                        f((s(up.astype(float)) == 1) * dn * (c <= po) * (o >= pc) * (body > pb)))
    out["pinbar"] = (f((lower > 2 * body) * (lower > 0.6 * rng) * (upper < 0.25 * rng)),
                     f((upper > 2 * body) * (upper > 0.6 * rng) * (lower < 0.25 * rng)))
    out["morning_evening_star"] = (
        f((p2c < p2o) * (s(body) < 0.3 * np.abs(p2c - p2o)) * up * (c > (p2o + p2c) / 2)),
        f((p2c > p2o) * (s(body) < 0.3 * np.abs(p2c - p2o)) * dn * (c < (p2o + p2c) / 2)))
    out["inside_bar_break"] = (f((s(h) < s(h, 2)) * (s(l) > s(l, 2)) * (c > s(h)) * up),
                               f((s(h) < s(h, 2)) * (s(l) > s(l, 2)) * (c < s(l)) * dn))
    out["three_soldiers_crows"] = (f(up * (s(up.astype(float)) == 1) * (s(up.astype(float), 2) == 1) * (c > pc) * (pc > p2c)),
                                   f(dn * (s(dn.astype(float)) == 1) * (s(dn.astype(float), 2) == 1) * (c < pc) * (pc < p2c)))
    out["marubozu_cont"] = (f(up * (body > 0.85 * rng)), f(dn * (body > 0.85 * rng)))
    out["tweezer"] = (f((np.abs(l - pl) < 0.05 * rng) * up * (s(dn.astype(float)) == 1)),
                      f((np.abs(h - ph) < 0.05 * rng) * dn * (s(up.astype(float)) == 1)))
    out["doji_reversal"] = (f((s(body) < 0.1 * s(rng)) * up * (s(dn.astype(float), 2) == 1)),
                            f((s(body) < 0.1 * s(rng)) * dn * (s(up.astype(float), 2) == 1)))
    return out


def filters(o, h, l, c, v, atr):
    """Context masks (long_ok, short_ok)."""
    e50, e200 = ema(c, 50), ema(c, 200)
    lo20 = rolling(l, 20, np.min)
    hi20 = rolling(h, 20, np.max)
    vol_ma = rolling(v, 20, np.mean)
    near_low = (l <= lo20 + 0.5 * atr)
    near_high = (h >= hi20 - 0.5 * atr)
    volx = v > 1.5 * vol_ma
    all_ = np.ones(len(c), bool)
    return {
        "none": (all_, all_),
        "trend": (e50 > e200, e50 < e200),
        "level": (near_low, near_high),
        "volume": (volx, volx),
        "level+volume": (near_low & volx, near_high & volx),
        "trend+level": ((e50 > e200) & near_low, (e50 < e200) & near_high),
        "trend+volume": ((e50 > e200) & volx, (e50 < e200) & volx),
        "trend+level+volume": ((e50 > e200) & near_low & volx, (e50 < e200) & near_high & volx),
    }


def simulate(o, h, l, c, atr, idx, side, sl_m, tp_m):
    rets, last_exit = [], -1
    n = len(c)
    for i in idx:
        if i <= last_exit or i + 2 >= n or not np.isfinite(atr[i]) or atr[i] <= 0:
            continue
        entry = o[i + 1]
        sl_d, tp_d = sl_m * atr[i], tp_m * atr[i]
        sl = entry - side * sl_d
        tp = entry + side * tp_d
        res, j = None, i + 1
        for j in range(i + 1, min(i + 1 + MAX_HOLD, n)):
            hit_sl = l[j] <= sl if side == 1 else h[j] >= sl
            hit_tp = h[j] >= tp if side == 1 else l[j] <= tp
            if hit_sl:  # conservative: stop first when both touched
                res = -sl_d
                break
            if hit_tp:
                res = tp_d
                break
        if res is None:
            res = side * (c[j] - entry)
        rets.append(res / entry - COST)
        last_exit = j
    return rets


def stats(r):
    if not r:
        return {"n": 0, "wr": 0.0, "avg_pct": 0.0, "pf": 0.0}
    a = np.array(r)
    w, ls = a[a > 0].sum(), -a[a < 0].sum()
    return {"n": len(a), "wr": round(float((a > 0).mean() * 100), 1), "avg_pct": round(float(a.mean() * 100), 4),
            "pf": round(float(w / ls) if ls > 0 else 99.0, 3)}


def main():
    syms = sorted({p.name.split("_")[0] for p in KL.glob("*_1m.json")})
    print("symbols:", syms)
    agg: dict = {}
    for k in (1, 5):
        for sym in syms:
            a = resample(load(sym), k)
            o, h, l, c, v = a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5]
            tr = np.maximum(h - l, np.maximum(np.abs(h - np.roll(c, 1)), np.abs(l - np.roll(c, 1))))
            atr = ema(tr, 14)
            pats, flt = patterns(o, h, l, c), filters(o, h, l, c, v, atr)
            half = len(c) // 2
            for (pn, (pl_, ps_)), (fn, (fl, fs)) in itertools.product(pats.items(), flt.items()):
                for en, (slm, tpm) in EXITS.items():
                    for side, pm, fm in ((1, pl_, fl), (-1, ps_, fs)):
                        mask = pm & fm
                        mask[:210] = False
                        idx = np.flatnonzero(mask)
                        for half_name, sel in (("train", idx[idx < half]), ("test", idx[idx >= half])):
                            r = simulate(o, h, l, c, atr, sel, side, slm, tpm)
                            key = (f"{k}m", pn, "LONG" if side == 1 else "SHORT", fn, en)
                            agg.setdefault(key, {"train": [], "test": []})[half_name] += r
    rows = []
    for key, d in agg.items():
        tr_s, te_s = stats(d["train"]), stats(d["test"])
        rows.append({"tf": key[0], "pattern": key[1], "side": key[2], "filter": key[3], "exit": key[4],
                     "train": tr_s, "test": te_s})
    cand = [r for r in rows if r["train"]["n"] >= 30 and r["train"]["pf"] > 1.0]
    cand.sort(key=lambda r: r["train"]["pf"], reverse=True)
    passing = [r for r in cand if r["test"]["n"] >= 30 and r["test"]["pf"] > 1.2]
    best_wr = sorted([r for r in rows if r["test"]["n"] >= 30], key=lambda r: r["test"]["wr"], reverse=True)[:10]
    OUT.write_text(json.dumps({"tested": len(rows), "train_pf_gt1": len(cand), "passing_oos": passing,
                               "top_train_candidates": cand[:25], "highest_test_winrate": best_wr}, indent=1))
    print(f"tested {len(rows)} combos; train PF>1: {len(cand)}; passing OOS PF>1.2 & n>=30: {len(passing)}")
    for r in passing[:15]:
        print("PASS", r["tf"], r["pattern"], r["side"], r["filter"], r["exit"], r["train"], r["test"])
    print("-- top train candidates and their OOS --")
    for r in cand[:10]:
        print(r["tf"], r["pattern"], r["side"], r["filter"], r["exit"], "train", r["train"], "test", r["test"])
    print("-- highest OOS win rate (n>=30) --")
    for r in best_wr[:5]:
        print(r["tf"], r["pattern"], r["side"], r["filter"], r["exit"], "test", r["test"])


if __name__ == "__main__":
    main()
