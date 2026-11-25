"""Test literature-backed candidate edges on ~2y of real Binance 1h bars, net of costs.

Protocol (anti-overfit): parameters are chosen on the first 50% of history only;
the reported number is the untouched second 50%. Costs: 0.10%/side fee + 0.03% slippage.
Run: .venv/Scripts/python.exe scripts/research_slow_edges.py
"""
from __future__ import annotations

import itertools
import json
import time
import urllib.request
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "research" / "klines_1h_long"
OUT = ROOT / "data" / "research" / "slow_edges.json"
SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT",
           "ADAUSDT", "DOGEUSDT", "LINKUSDT", "AVAXUSDT", "NEARUSDT"]
HOURS = 24 * 730
COST = 2 * (0.0010 + 0.0003)  # round trip fraction


def fetch(sym: str) -> np.ndarray:
    CACHE.mkdir(parents=True, exist_ok=True)
    p = CACHE / f"{sym}.json"
    if p.exists() and time.time() - p.stat().st_mtime < 24 * 3600:
        return np.array(json.loads(p.read_text()), dtype=float)
    end = int(time.time() * 1000)
    start = end - HOURS * 3600_000
    rows: list = []
    while start < end:
        url = (f"https://api.binance.com/api/v3/klines?symbol={sym}&interval=1h"
               f"&startTime={start}&limit=1000")
        with urllib.request.urlopen(url, timeout=30) as r:
            batch = json.loads(r.read())
        if not batch:
            break
        rows += [[b[0], float(b[1]), float(b[2]), float(b[3]), float(b[4]), float(b[5])] for b in batch]
        start = batch[-1][0] + 3600_000
    p.write_text(json.dumps(rows))
    return np.array(rows, dtype=float)


def ema(x, n):
    a = 2 / (n + 1)
    out = np.empty_like(x)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1 - a) * out[i - 1]
    return out


def trade_stats(rets: list[float]) -> dict:
    if not rets:
        return {"n": 0, "wr": 0.0, "avg": 0.0, "pf": 0.0}
    r = np.array(rets)
    w, l = r[r > 0].sum(), -r[r < 0].sum()
    return {"n": len(r), "wr": round(float((r > 0).mean()) * 100, 1),
            "avg": round(float(r.mean()) * 100, 3), "pf": round(float(w / l) if l > 0 else 9.99, 3)}


# --- strategies: each returns list of net trade returns on bars[lo:hi] ---
def strat_trend(c, lo, hi, fast, slow, long_only=True):
    """EMA trend: hold while fast>slow. Reports per-trade net return."""
    f, s = ema(c, fast), ema(c, slow)
    rets, pos, entry = [], 0, 0.0
    for i in range(max(lo, slow), hi):
        want = 1 if f[i] > s[i] else (0 if long_only else -1)
        if want != pos:
            if pos != 0:
                rets.append(pos * (c[i] / entry - 1) - COST)
            pos, entry = want, c[i]
    return rets


def strat_donchian(c, lo, hi, n, exit_n):
    rets, pos, entry = [], 0, 0.0
    for i in range(max(lo, n + 1, exit_n + 1), hi):
        if pos == 0 and c[i] > c[i - n:i].max():
            pos, entry = 1, c[i]
        elif pos == 1 and c[i] < c[i - exit_n:i].min():
            rets.append(c[i] / entry - 1 - COST)
            pos = 0
    return rets


def strat_intraday_mom(c, ts, lo, hi, h_start, h_end, hold):
    """Sign of return from hour h_start->h_end (UTC) predicts next `hold` hours."""
    rets = []
    hours = ((ts // 3600_000) % 24).astype(int)
    for i in range(max(lo, 24), hi - hold):
        if hours[i] == h_end:
            j = i - ((h_end - h_start) % 24)
            if j < 0:
                continue
            sig = np.sign(c[i] / c[j] - 1)
            if sig != 0:
                rets.append(sig * (c[i + hold] / c[i] - 1) - COST)
    return rets


def strat_rsi_revert(c, lo, hi, period, lo_th, hold):
    d = np.diff(c, prepend=c[0])
    up, dn = np.where(d > 0, d, 0), np.where(d < 0, -d, 0)
    au, ad = ema(up, period), ema(dn, period)
    rsi = 100 - 100 / (1 + au / np.maximum(ad, 1e-12))
    ma = ema(c, 200)
    rets, i = [], max(lo, 200)
    while i < hi - hold:
        if rsi[i] < lo_th and c[i] > ma[i]:  # buy dip only inside uptrend
            rets.append(c[i + hold] / c[i] - 1 - COST)
            i += hold
        else:
            i += 1
    return rets


def search(name, grid, runner, data, split=0.5):
    """Pick params on first half pooled across symbols; evaluate on second half."""
    best, best_pf = None, -1
    for params in grid:
        pooled = []
        for sym, (c, ts) in data.items():
            pooled += runner(c, ts, 0, int(len(c) * split), *params)
        s = trade_stats(pooled)
        if s["n"] >= 60 and s["pf"] > best_pf:
            best, best_pf = params, s["pf"]
    if best is None:
        return {"name": name, "params": None, "train": None, "test": None}
    test, per_sym, halves = [], {}, [[], []]
    for sym, (c, ts) in data.items():
        n = len(c)
        r = runner(c, ts, int(n * split), n, *best)
        test += r
        per_sym[sym] = trade_stats(r)["avg"]
        mid = int(n * (split + (1 - split) / 2))
        halves[0] += runner(c, ts, int(n * split), mid, *best)
        halves[1] += runner(c, ts, mid, n, *best)
    train = []
    for sym, (c, ts) in data.items():
        train += runner(c, ts, 0, int(len(c) * split), *best)
    return {"name": name, "params": best, "train": trade_stats(train), "test": trade_stats(test),
            "test_first_quarter": trade_stats(halves[0]), "test_last_quarter": trade_stats(halves[1]),
            "per_symbol_avg_pct": per_sym}


def main():
    data = {}
    for s in SYMBOLS:
        a = fetch(s)
        data[s] = (a[:, 4], a[:, 0])
        print(s, len(a), "bars")
    bh = []
    for s, (c, _) in data.items():
        n = len(c)
        bh.append(c[-1] / c[n // 2] - 1)
    print("buy&hold test-half avg across symbols: %.1f%%" % (np.mean(bh) * 100))

    exps = [
        search("EMA trend long-only", list(itertools.product([12, 24, 48], [96, 168, 336])),
               lambda c, ts, lo, hi, f, s: strat_trend(c, lo, hi, f, s), data),
        search("Donchian breakout long", list(itertools.product([48, 96, 168, 336], [24, 48, 96])),
               lambda c, ts, lo, hi, n, e: strat_donchian(c, lo, hi, n, e), data),
        search("Intraday momentum (hour window -> hold)",
               list(itertools.product([0, 6, 12], [4, 8, 14, 20], [1, 2, 4])),
               lambda c, ts, lo, hi, a, b, h: strat_intraday_mom(c, ts, lo, hi, a, b, h)
               if a != b else [], data),
        search("RSI dip-buy in uptrend", list(itertools.product([2, 4, 6], [10, 20, 30], [4, 12, 24])),
               lambda c, ts, lo, hi, p, t, h: strat_rsi_revert(c, lo, hi, p, t, h), data),
    ]
    OUT.write_text(json.dumps({"cost_round_trip_pct": COST * 100, "experiments": exps}, indent=2, default=float))
    for e in exps:
        print("\n==", e["name"], "params", e["params"])
        print("  train", e["train"])
        print("  TEST ", e["test"])
        print("  test Q1", e.get("test_first_quarter"), " Q2", e.get("test_last_quarter"))


if __name__ == "__main__":
    main()
