"""Win-rate upgrades to the daily trend lane (SMA10/50), tested the same walk-forward way as v1/v2.

Trend following wins rarely and pays big; the ways the literature raises its win rate without killing the payoff:
  base          : SMA10/50 cross, long+short, exit on opposite cross (what the bot runs)
  str{k}        : only enter when |SMA10-SMA50|/close >= k%  (spread confirmation; filters marginal crosses)
  er{k}         : only enter when Kaufman efficiency ratio (20d) >= k  (chop filter)
  trail{k}      : base entry, exit when price gives back k x ATR14 from the best close OR on opposite cross
  tp{k}         : base entry, exit at +k x ATR14 profit OR on opposite cross; no re-entry until a new cross
  time{n}       : base entry, exit if the trade is under water after n days OR on opposite cross
  combos        : str2 + trail4 etc.
Output: data/research/daily_trend_v3.json (per period n / PF / win rate / mean / coins>1 / Sharpe / maxdd).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_daily_trend_v2 import COST, PERIODS, R, daily_returns, load, port_stats, stats, trades_from  # noqa: E402


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    pc = df["c"].shift(1)
    tr = pd.concat([df["h"] - df["l"], (df["h"] - pc).abs(), (df["l"] - pc).abs()], axis=1).max(axis=1)
    return tr.rolling(n).mean()


def eff_ratio(c: pd.Series, n: int = 20) -> pd.Series:
    return ((c - c.shift(n)).abs() / c.diff().abs().rolling(n).sum()).fillna(0)


PCT_TIERS = ((0.018, 0.004), (0.040, 0.020), (0.080, 0.045))  # the "profit defense" tiers found in server.py


def simulate(df: pd.DataFrame, min_str: float = 0.0, min_er: float = 0.0, trail: float = 0.0, tp: float = 0.0,
             time_stop: int = 0, pct_tiers: bool = False) -> pd.Series:
    c = df["c"].to_numpy()
    f, s = df["c"].rolling(10).mean().to_numpy(), df["c"].rolling(50).mean().to_numpy()
    a, er = atr(df).to_numpy(), eff_ratio(df["c"]).to_numpy()
    pos = np.zeros(len(df))
    cur, best, entry_i, armed = 0, 0.0, 0, True  # armed: a fresh cross is required after a non-cross exit
    for i in range(50, len(df)):
        if np.isnan(f[i]) or np.isnan(s[i]) or np.isnan(a[i]):
            continue
        sig = 1 if f[i] > s[i] else -1 if f[i] < s[i] else 0
        if cur != 0 and sig != cur:  # opposite cross always closes
            cur, armed = 0, True
        if cur != 0:
            best = max(best, c[i]) if cur == 1 else min(best, c[i])
            pnl = (c[i] - c[entry_i]) * cur
            give_back = (best - c[i]) * cur
            lock_hit = False
            if pct_tiers:  # peak-based locks on close-to-close data (the live code uses intrabar prices: even tighter)
                peak_pct = (best - c[entry_i]) * cur / c[entry_i]
                lock = max([lk for trig, lk in PCT_TIERS if peak_pct >= trig], default=None)
                if peak_pct >= 0.12:
                    lock = max(lock or 0.0, (best * (1 - 0.05 * cur) - c[entry_i]) * cur / c[entry_i])
                lock_hit = lock is not None and pnl / c[entry_i] <= lock
            if (trail and give_back >= trail * a[i]) or (tp and pnl >= tp * a[i]) or (time_stop and i - entry_i >= time_stop and pnl <= 0) or lock_hit:
                cur, armed = 0, False
        if cur == 0 and sig != 0:
            prev_sig = 1 if f[i - 1] > s[i - 1] else -1 if f[i - 1] < s[i - 1] else 0
            if prev_sig != sig:
                armed = True
            strength = abs(f[i] - s[i]) / c[i] * 100.0
            if armed and strength >= min_str and er[i] >= min_er:
                cur, best, entry_i = sig, c[i], i
        pos[i] = cur
    return pd.Series(pos, index=df.index)


RULES: dict[str, dict] = {
    "base": {},
    "str1": {"min_str": 1.0}, "str2": {"min_str": 2.0}, "str3": {"min_str": 3.0},
    "er0.3": {"min_er": 0.3}, "er0.4": {"min_er": 0.4},
    "trail3": {"trail": 3.0}, "trail4": {"trail": 4.0}, "trail6": {"trail": 6.0},
    "tp4": {"tp": 4.0}, "tp6": {"tp": 6.0}, "tp8": {"tp": 8.0},
    "time10": {"time_stop": 10}, "time20": {"time_stop": 20},
    "str2_trail4": {"min_str": 2.0, "trail": 4.0}, "str1_time20": {"min_str": 1.0, "time_stop": 20},
    "trail4_time20": {"trail": 4.0, "time_stop": 20}, "str1_trail6": {"min_str": 1.0, "trail": 6.0},
    "tp10": {"tp": 10.0}, "tp12": {"tp": 12.0}, "tp8_trail3": {"tp": 8.0, "trail": 3.0},
    "er0.3_tp8": {"min_er": 0.3, "tp": 8.0}, "tp8_trail6": {"tp": 8.0, "trail": 6.0},
    "pct_tiers": {"pct_tiers": True}, "pct_tiers_tp8": {"pct_tiers": True, "tp": 8.0},
    "pct_tiers_er0.3": {"pct_tiers": True, "min_er": 0.3}, "pct_tiers_str1": {"pct_tiers": True, "min_str": 1.0},
}


def main() -> None:
    data = load()
    results = []
    for rule, kw in RULES.items():
        row: dict = {"rule": rule, "params": kw}
        per_coin = {k: simulate(df, **kw) for k, df in data.items()}
        for per, (a, b) in PERIODS.items():
            ta, tb = pd.Timestamp(a, tz="UTC"), pd.Timestamp(b, tz="UTC")
            pooled, coin_pf, dailies = [], [], {}
            for k, df in data.items():
                pos, ret = per_coin[k], df["c"].pct_change().fillna(0)
                tr = trades_from(pos, ret)
                tr = tr[(tr.entry >= ta) & (tr.entry <= tb)]
                pooled.append(tr)
                if len(tr) >= 3:
                    coin_pf.append(stats(tr)["pf"])
                dailies[k] = daily_returns(pos, ret)[ta:tb]
            st = stats(pd.concat(pooled))
            st["coins_pf_gt1"] = float(np.mean([x > 1 for x in coin_pf])) if coin_pf else 0.0
            st.update(port_stats(pd.DataFrame(dailies)))
            row[per] = st
        results.append(row)
    fmt = lambda s: f"n={s['n']:3d} pf={s['pf']:5.2f} wr={s['wr']*100:4.0f}% mean={s['mean']*100:+6.2f}% coins>1={s['coins_pf_gt1']:.2f} sharpe={s['sharpe']:5.2f} dd={s['maxdd']*100:6.1f}%"
    for r in results:
        print(f"{r['rule']:14s}| D {fmt(r['discover'])}\n{'':14s}| V {fmt(r['validate'])}\n{'':14s}| F {fmt(r['final'])}")
    ok = [r["rule"] for r in results if all(r[p]["pf"] > 1.2 and r[p]["n"] >= 15 for p in PERIODS)]
    print("pass all periods (PF>1.2):", ok)
    (R / "daily_trend_v3.json").write_text(json.dumps({"cost": COST, "results": results, "pass_all": ok}, indent=1, default=float))


if __name__ == "__main__":
    main()
