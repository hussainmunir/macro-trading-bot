"""Can any config reach >=80% win rate AND positive expectancy after costs? (1h bars, 2y, 10 symbols)

Entries: generic signals. Exits: TP=k*ATR, SL=m*ATR, time limit. Config picked on first half
(highest PF among configs with train WR>=75%, n>=100); reported on untouched second half.
Run: .venv/Scripts/python.exe scripts/research_high_winrate.py
"""
from __future__ import annotations

import itertools
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
from research_slow_edges import COST, SYMBOLS, ema, fetch  # noqa: E402

OUT = Path(__file__).resolve().parents[1] / "data" / "research" / "high_winrate.json"


def atr_pct(h, l, c, n=14):
    pc = np.roll(c, 1)
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    return ema(tr, n) / c


def signals(c, h, l):
    d = np.diff(c, prepend=c[0])
    au, ad = ema(np.where(d > 0, d, 0), 2), ema(np.where(d < 0, -d, 0), 2)
    rsi2 = 100 - 100 / (1 + au / np.maximum(ad, 1e-12))
    up = c > ema(c, 200)
    idx = np.arange(len(c))
    return {
        "every12": idx % 12 == 0,
        "rsi2<10 uptrend": (rsi2 < 10) & up,
        "rsi2<5 any": rsi2 < 5,
    }


def sim(c, h, l, a, sig, lo, hi, k, m, hold):
    rets, i = [], max(lo, 210)
    while i < hi - hold - 1:
        if sig[i]:
            e = c[i]
            tp, sl = e * (1 + k * a[i]), e * (1 - m * a[i])
            r = None
            for j in range(i + 1, i + hold + 1):
                if l[j] <= sl:      # stop first when both touched (conservative)
                    r = sl / e - 1
                    break
                if h[j] >= tp:
                    r = tp / e - 1
                    break
            if r is None:
                r = c[i + hold] / e - 1
            rets.append(r - COST)
            i += hold
        else:
            i += 1
    return rets


def st(r):
    if not r:
        return {"n": 0}
    r = np.array(r)
    w, ls = r[r > 0].sum(), -r[r < 0].sum()
    return {"n": len(r), "wr": round(float((r > 0).mean()) * 100, 1),
            "avg_pct": round(float(r.mean()) * 100, 3), "pf": round(float(w / ls) if ls else 9.99, 3)}


def main():
    D = {}
    for s in SYMBOLS:
        a = fetch(s)
        D[s] = (a[:, 2], a[:, 3], a[:, 4])
    sigs = {s: signals(D[s][2], D[s][0], D[s][1]) for s in SYMBOLS}
    atrs = {s: atr_pct(*D[s]) for s in SYMBOLS}
    grid = list(itertools.product([0.25, 0.5, 1.0, 2.0], [1, 2, 3, 5, 8], [12, 24, 48]))
    res = {}
    for name in ["every12", "rsi2<10 uptrend", "rsi2<5 any"]:
        table = []
        for k, m, hold in grid:
            tr, te = [], []
            for s in SYMBOLS:
                h, l, c = D[s]
                n = len(c)
                tr += sim(c, h, l, atrs[s], sigs[s][name], 0, n // 2, k, m, hold)
                te += sim(c, h, l, atrs[s], sigs[s][name], n // 2, n, k, m, hold)
            table.append({"k": k, "m": m, "hold": hold, "train": st(tr), "test": st(te)})
        hi_wr = [t for t in table if t["train"].get("n", 0) >= 100 and t["train"]["wr"] >= 75]
        pick = max(hi_wr, key=lambda t: t["train"]["pf"]) if hi_wr else None
        best_test_wr80 = [t for t in table if t["test"].get("n", 0) >= 100 and t["test"]["wr"] >= 80]
        prof = [t for t in table if t["test"].get("n", 0) >= 100 and t["test"]["pf"] > 1.0]
        res[name] = {"picked_on_train": pick, "configs_test_wr>=80": len(best_test_wr80),
                     "of_those_pf>1": sum(1 for t in best_test_wr80 if t["test"]["pf"] > 1),
                     "max_test_pf": max((t["test"]["pf"] for t in table if t["test"].get("n", 0) >= 100), default=None),
                     "configs_test_pf>1": len(prof),
                     "top_wr_rows": sorted([t for t in table if t["test"].get("n", 0) >= 100],
                                           key=lambda t: -t["test"]["wr"])[:3]}
    OUT.write_text(json.dumps(res, indent=1))
    print(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
