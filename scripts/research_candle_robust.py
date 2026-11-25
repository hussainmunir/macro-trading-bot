"""Robustness checks for candle swing candidates: regime baseline + per-quarter stability.

Run: .venv/Scripts/python.exe scripts/research_candle_robust.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import research_candle_swing as rs  # noqa: E402

ROOT = rs.ROOT
CANDS = json.loads(rs.OUT.read_text())["passing"]


def prep(sym, hours):
    a = rs.resample(rs.load(sym), hours)
    o, h, l, c, v = a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5]
    tr = np.maximum(h - l, np.maximum(np.abs(h - rs.shift(c)), np.abs(l - rs.shift(c))))
    atr = rs.ema(np.nan_to_num(tr, nan=0.0), 14)
    return a, o, h, l, c, v, atr


def trades_for(cand, collect_times=True):
    hours = {"1h": 1, "4h": 4, "1d": 24}[cand["tf"]]
    out = []  # (entry_time_ms, ret)
    for sym in sorted(p.stem for p in rs.CACHE.glob("*.json")):
        a, o, h, l, c, v, atr = prep(sym, hours)
        pats, ctx = rs.patterns(o, h, l, c), rs.context(o, h, l, c, v)
        bull, bear = pats[cand["pattern"]]
        cb, cs = ctx[cand["filter"]]
        mask = (bull & cb) if cand["form"] == "bull" else (bear & cs)
        mask = mask.copy()
        mask[:210 if hours < 24 else 60] = False
        side = (1 if cand["form"] == "bull" else -1) * (1 if cand["mode"] == "natural" else -1)
        last = -1
        for i in np.flatnonzero(mask):
            if i <= last or i + 2 >= len(c):
                continue
            r = rs.simulate(o, h, l, c, atr, [i], side, cand["hold"])
            if r:
                out.append((a[i + 1, 0], r[0]))
                last = i + cand["hold"]
    return out


def baseline(tf_hours, hold, side, cut_ms):
    res = {"train": [], "test": []}
    for sym in sorted(p.stem for p in rs.CACHE.glob("*.json")):
        a, o, h, l, c, v, atr = prep(sym, tf_hours)
        idx = np.arange(60, len(c) - hold - 2, hold)  # non-overlapping periodic entries
        for part, sel in (("train", idx[a[idx, 0] < cut_ms]), ("test", idx[a[idx, 0] >= cut_ms])):
            res[part] += rs.simulate(o, h, l, c, atr, sel, side, hold)
    return {k: rs.stats(v) for k, v in res.items()}


def main():
    a = rs.resample(rs.load("BTCUSDT"), 24)
    cut = a[len(a) // 2, 0]
    t0, t1 = a[0, 0], a[-1, 0]
    print("window:", np.datetime64(int(t0), "ms"), "->", np.datetime64(int(t1), "ms"), "split at", np.datetime64(int(cut), "ms"))
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT"):
        d = rs.resample(rs.load(sym), 24)
        print(sym, "buy&hold return train/test:", f"{(d[len(d)//2,4]/d[0,4]-1)*100:.0f}% / {(d[-1,4]/d[len(d)//2,4]-1)*100:.0f}%")
    print("== regime baselines (daily, periodic entries, net of costs) ==")
    for hold in (5, 10):
        for side in (1, -1):
            print(f"1d hold{hold} {'LONG' if side == 1 else 'SHORT'}", baseline(24, hold, side, cut))
    print("== per-quarter stability of top candidates ==")
    keep = []
    seen = set()
    for cand in CANDS:
        k = (cand["pattern"], cand["form"], cand["mode"], cand["filter"])
        if k in seen:
            continue
        seen.add(k)
        keep.append(cand)
        if len(keep) >= 30:
            break
    q_edges = np.linspace(t0, t1 + 1, 5)
    robust = []
    for cand in keep:
        tr = trades_for(cand)
        qs = []
        for q in range(4):
            r = [x for t, x in tr if q_edges[q] <= t < q_edges[q + 1]]
            qs.append(rs.stats(r))
        pos = sum(1 for s in qs if s["n"] >= 5 and s["pf"] > 1.0)
        side_txt = f"{cand['tf']} {cand['pattern']} {cand['form']}/{cand['mode']} {cand['filter']} hold{cand['hold']}"
        print(side_txt, "| test PF", cand["test"]["pf"], "| quarters PF>1:", pos, "/4", [(s["n"], s["pf"]) for s in qs])
        if pos >= 3:
            robust.append(cand)
    (ROOT / "data" / "research" / "candle_swing_robust.json").write_text(json.dumps(robust, indent=1))
    print("robust (>=3/4 quarters profitable):", len(robust))


if __name__ == "__main__":
    main()
