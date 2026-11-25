"""Daily trend-following / time-series momentum across the bot's 10 crypto coins (2017/18 -> now).

Why: every intraday idea tested so far loses to the 0.26% round-trip cost. Daily rules trade a few
times a year per coin with targets of several percent, so costs stop being the deciding factor.

Rules (position decided on the close of day t-1, applied to day t's return -> no look-ahead):
  donch_N      : long when close > prior N-day high, exit when close < prior N/2-day low (short mirror)
  macross_F_S  : long when SMA(F) > SMA(S), short when below (always in)
  tsmom_N      : long when the past N-day return > 0, short when < 0 (always in)
  each in modes both / long-only / short-only.
Walk-forward: discover 2018-2022, validate 2023-2024, final 2025-now (looked at once).
Stats pooled over coins; robustness = share of coins with PF > 1 on that period.
Output: data/research/daily_trend.json
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

R = Path("data/research")
SRC = R / "klines_1d_long"
COST = float(os.environ.get("DT_COST", 2 * (0.0010 + 0.0003)))
PERIODS = {"discover": ("2018-01-01", "2022-12-31"), "validate": ("2023-01-01", "2024-12-31"), "final": ("2025-01-01", "2030-01-01")}


def load() -> dict[str, pd.DataFrame]:
    out = {}
    for f in sorted(SRC.glob("*.json")):
        a = np.array(json.load(open(f)), dtype=float)
        df = pd.DataFrame(a[:, :6], columns=["t", "o", "h", "l", "c", "v"])
        df["ts"] = pd.to_datetime(df["t"], unit="ms", utc=True)
        out[f.stem] = df.drop_duplicates("ts").set_index("ts").sort_index()
    return out


def sma(x: pd.Series, n: int) -> pd.Series:
    return x.rolling(n).mean()


def rule_positions(df: pd.DataFrame, name: str) -> pd.Series:
    c = df["c"]
    kind, *p = name.split("_")
    if kind == "donch":
        n = int(p[0]); m = max(2, n // 2)
        hi, lo = df["h"].rolling(n).max().shift(1), df["l"].rolling(n).min().shift(1)
        xhi, xlo = df["h"].rolling(m).max().shift(1), df["l"].rolling(m).min().shift(1)
        cur = 0
        vals = np.zeros(len(df))
        for i in range(len(df)):
            if cur == 0:
                if c.iat[i] > hi.iat[i]:
                    cur = 1
                elif c.iat[i] < lo.iat[i]:
                    cur = -1
            elif cur == 1 and c.iat[i] < xlo.iat[i]:
                cur = 0
            elif cur == -1 and c.iat[i] > xhi.iat[i]:
                cur = 0
            vals[i] = cur
        return pd.Series(vals, index=df.index)
    if kind == "macross":
        f, s = int(p[0]), int(p[1])
        d = sma(c, f) - sma(c, s)
        return np.sign(d).fillna(0)
    if kind == "tsmom":
        n = int(p[0])
        return np.sign(c.pct_change(n)).fillna(0)
    raise ValueError(name)


def trades_from(pos: pd.Series, ret: pd.Series, mode: str) -> pd.DataFrame:
    """Position at close t-1 earns ret t. Returns one row per completed trade (entry/exit dates, net return)."""
    p = pos.shift(1).fillna(0)
    if mode == "long":
        p = p.clip(lower=0)
    elif mode == "short":
        p = p.clip(upper=0)
    rows, cur, start, acc = [], 0, None, 1.0
    for i in range(len(p)):
        v = p.iat[i]
        if v != cur:
            if cur != 0:
                rows.append((start, p.index[i], cur, acc - 1.0 - COST))
            cur, start, acc = v, p.index[i], 1.0
        if cur != 0:
            acc *= 1.0 + cur * ret.iat[i]
    if cur != 0:
        rows.append((start, p.index[-1], cur, acc - 1.0 - COST))
    return pd.DataFrame(rows, columns=["entry", "exit", "side", "net"])


def stats(tr: pd.DataFrame) -> dict:
    if len(tr) == 0:
        return {"n": 0, "pf": 0.0, "mean": 0.0, "wr": 0.0, "total": 0.0}
    w, l = tr.net[tr.net > 0].sum(), -tr.net[tr.net < 0].sum()
    return {"n": int(len(tr)), "pf": float(w / l) if l > 0 else 99.0, "mean": float(tr.net.mean()),
            "wr": float((tr.net > 0).mean()), "total": float(tr.net.sum())}


def main() -> None:
    data = load()
    rules = [f"donch_{n}" for n in (10, 20, 40, 55)] + [f"macross_{f}_{s}" for f, s in ((10, 50), (20, 100), (50, 200), (5, 20))] + [f"tsmom_{n}" for n in (20, 30, 60, 90, 120)]
    modes = ("both", "long", "short")
    print("coins", list(data), "| bars", {k: len(v) for k, v in data.items()})
    # baseline: buy & hold per period (regime context)
    base = {}
    for per, (a, b) in PERIODS.items():
        rs = []
        for k, df in data.items():
            s = df["c"][a:b]
            if len(s) > 30:
                rs.append(s.iloc[-1] / s.iloc[0] - 1)
        base[per] = {"median_coin_return": float(np.median(rs)) if rs else None, "n_coins": len(rs)}
    print("buy&hold median coin return by period:", {k: round(v["median_coin_return"], 3) for k, v in base.items()})
    results = []
    cache = {}
    for rule in rules:
        for mode in modes:
            row: dict = {"rule": rule, "mode": mode}
            for per, (a, b) in PERIODS.items():
                pooled, coin_pf = [], []
                for k, df in data.items():
                    if (k, rule) not in cache:
                        cache[(k, rule)] = rule_positions(df, rule)
                    pos = cache[(k, rule)]
                    ret = df["c"].pct_change().fillna(0)
                    tr = trades_from(pos, ret, mode)
                    tr = tr[(tr.entry >= pd.Timestamp(a, tz="UTC")) & (tr.entry <= pd.Timestamp(b, tz="UTC"))]
                    pooled.append(tr)
                    if len(tr) >= 3:
                        coin_pf.append(stats(tr)["pf"])
                allt = pd.concat(pooled) if pooled else pd.DataFrame(columns=["net"])
                s = stats(allt)
                s["coins_pf_gt1"] = float(np.mean([x > 1 for x in coin_pf])) if coin_pf else 0.0
                row[per] = s
            results.append(row)
    sel = [r for r in results if r["discover"]["n"] >= 30 and r["discover"]["pf"] > 1.2 and r["discover"]["coins_pf_gt1"] >= 0.6]
    val = [r for r in sel if r["validate"]["n"] >= 15 and r["validate"]["pf"] > 1.2]
    fin = [r for r in val if r["final"]["n"] >= 15 and r["final"]["pf"] > 1.2]
    print(f"rules tested {len(results)}; pass discovery {len(sel)}; pass validation {len(val)}; pass final {len(fin)}")
    fmt = lambda s: f"n={s['n']} pf={s['pf']:.2f} mean={s['mean']*100:+.2f}% wr={s['wr']:.2f} coins>1={s['coins_pf_gt1']:.2f}"
    for r in sorted(results, key=lambda r: -r["discover"]["pf"])[:12]:
        print(f"{r['rule']:14s} {r['mode']:5s} | D {fmt(r['discover'])} | V {fmt(r['validate'])} | F {fmt(r['final'])}")
    (R / "daily_trend.json").write_text(json.dumps({"cost": COST, "baseline": base, "results": results, "passed_discovery": [f"{r['rule']}/{r['mode']}" for r in sel],
                                                    "passed_validation": [f"{r['rule']}/{r['mode']}" for r in val], "passed_final": [f"{r['rule']}/{r['mode']}" for r in fin]}, indent=1, default=float))


if __name__ == "__main__":
    main()
