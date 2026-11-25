"""Out-of-sample check on genuinely unseen history: daily Binance bars since 2017/2018.

The candidates were selected on Nov-2024..Nov-2026. Everything before that is untouched data, and it
contains bull and bear regimes. Reports per-year stats and a regime baseline (random short/long).
Run: .venv/Scripts/python.exe scripts/research_candle_longhist.py
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).parent))
import research_candle_swing as rs  # noqa: E402

DIR = rs.ROOT / "data" / "research" / "klines_1d_long"
SYMS = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "XRPUSDT", "ADAUSDT", "DOGEUSDT", "LINKUSDT", "AVAXUSDT", "SOLUSDT", "NEARUSDT"]
CANDS = [  # (name, pattern, form, mode, filter, hold)
    ("A three_soldiers fade <EMA50 h10", "three_soldiers_crows", "bull", "contrarian", "counter_trend", 10),
    ("B inside_bar up-break fade <EMA50 h5", "inside_bar_break", "bull", "contrarian", "counter_trend", 5),
    ("C bearish engulfing <EMA50 h20", "engulfing", "bear", "natural", "with_trend", 20),
    ("D bearish tweezer <EMA50 h20", "tweezer", "bear", "natural", "with_trend", 20),
    ("E hammer fade <EMA50 h20", "hammer_star", "bull", "contrarian", "counter_trend", 20),
    ("F inside_bar dn-break <EMA50 h20", "inside_bar_break", "bear", "natural", "with_trend", 20),
]


def fetch(sym):
    DIR.mkdir(parents=True, exist_ok=True)
    p = DIR / f"{sym}.json"
    if p.exists() and time.time() - p.stat().st_mtime < 24 * 3600:
        return np.array(json.loads(p.read_text()), dtype=float)
    rows, start = [], int(time.mktime((2017, 8, 1, 0, 0, 0, 0, 0, 0)) * 1000)
    while True:
        url = f"https://api.binance.com/api/v3/klines?symbol={sym}&interval=1d&startTime={start}&limit=1000"
        with urllib.request.urlopen(url, timeout=30) as r:
            b = json.loads(r.read())
        if not b:
            break
        rows += [[x[0], float(x[1]), float(x[2]), float(x[3]), float(x[4]), float(x[5])] for x in b]
        start = b[-1][0] + 86_400_000
        if len(b) < 1000:
            break
    p.write_text(json.dumps(rows))
    return np.array(rows, dtype=float)


def year_of(ms):
    return int(np.datetime64(int(ms), "ms").astype("datetime64[Y]").astype(int) + 1970)


def main():
    data = {s: fetch(s) for s in SYMS}
    cutoff = np.datetime64("2024-11-15").astype("datetime64[ms]").astype(np.int64)
    print({s: len(d) for s, d in data.items()})
    results = {}
    for name, pat, form, mode, flt, hold in CANDS:
        side = (1 if form == "bull" else -1) * (1 if mode == "natural" else -1)
        by_year: dict = {}
        for sym, a in data.items():
            o, h, l, c, v = a[:, 1], a[:, 2], a[:, 3], a[:, 4], a[:, 5]
            tr = np.maximum(h - l, np.maximum(np.abs(h - rs.shift(c)), np.abs(l - rs.shift(c))))
            atr = rs.ema(np.nan_to_num(tr, nan=0.0), 14)
            P, C = rs.patterns(o, h, l, c), rs.context(o, h, l, c, v)
            bull, bear = P[pat]
            cb, cs = C[flt]
            mask = ((bull & cb) if form == "bull" else (bear & cs)).copy()
            mask[:210] = False
            last = -1
            for i in np.flatnonzero(mask):
                if i <= last or i + 2 >= len(c) or a[i, 0] >= cutoff:
                    continue
                r = rs.simulate(o, h, l, c, atr, [i], side, hold)
                if r:
                    by_year.setdefault(year_of(a[i + 1, 0]), []).append(r[0])
                    last = i + hold
        allr = [x for v in by_year.values() for x in v]
        results[name] = {"overall_unseen": rs.stats(allr), "by_year": {y: rs.stats(v) for y, v in sorted(by_year.items())}}
        print(f"\n{name}  UNSEEN(2018..Nov-2024) {rs.stats(allr)}")
        for y, v in sorted(by_year.items()):
            print("   ", y, rs.stats(v))
    # regime baselines on unseen data
    print("\n== baseline: periodic random entries on unseen years ==")
    for hold in (5, 10, 20):
        for side in (-1, 1):
            by_year: dict = {}
            for sym, a in data.items():
                o, h, l, c = a[:, 1], a[:, 2], a[:, 3], a[:, 4]
                tr = np.maximum(h - l, np.maximum(np.abs(h - rs.shift(c)), np.abs(l - rs.shift(c))))
                atr = rs.ema(np.nan_to_num(tr, nan=0.0), 14)
                idx = np.arange(60, len(c) - hold - 2, hold)
                idx = idx[a[idx, 0] < cutoff]
                for i in idx:
                    r = rs.simulate(o, h, l, c, atr, [i], side, hold)
                    if r:
                        by_year.setdefault(year_of(a[i + 1, 0]), []).append(r[0])
            allr = [x for v in by_year.values() for x in v]
            print(f"hold{hold} {'SHORT' if side == -1 else 'LONG '}", rs.stats(allr),
                  {y: rs.stats(v)["pf"] for y, v in sorted(by_year.items())})
    (rs.ROOT / "data" / "research" / "candle_longhist.json").write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
