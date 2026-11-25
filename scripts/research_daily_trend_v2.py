"""Candidate upgrades to the daily trend lane, tested the same honest way as research_daily_trend.py.

Ideas from the literature (Zarattini/Pagani/Barbon "Catching Crypto Trends" 2025: Donchian ensembles + volatility
targeting; Han/Kang/Ryu: TSMOM robust, cross-sectional momentum weak; Liu/Tsyvinski/Wu weekly momentum):
  base         : SMA10/50 cross, long+short (what the bot runs now)
  tsmom60      : sign of 60-day return
  vote4        : majority of {SMA10/50, TSMOM60, Donchian40, SMA20/100}; flat unless >= 2 net votes
  donch_ens    : mean state of Donchian 10/20/40/55 channels (fractional size)
  *_vt         : any of the above x volatility targeting (50% annual target, 20-day realised vol, clamp 0.25..2)
  base_btcflt  : alts may only hold a position in BTC's own SMA10/50 direction
  xs_mom       : weekly cross-sectional momentum, long top-3 / short bottom-3 by 28-day return
Metrics per walk-forward period: trades, PF, mean trade, share of coins with PF>1, Sharpe and max drawdown of
the equal-weight daily portfolio (turnover charged at 0.13% per unit traded).  Output: data/research/daily_trend_v2.json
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
VOL_TARGET = 0.50


def load() -> dict[str, pd.DataFrame]:
    out = {}
    for f in sorted(SRC.glob("*.json")):
        a = np.array(json.load(open(f)), dtype=float)
        df = pd.DataFrame(a[:, :6], columns=["t", "o", "h", "l", "c", "v"])
        df["ts"] = pd.to_datetime(df["t"], unit="ms", utc=True)
        out[f.stem] = df.drop_duplicates("ts").set_index("ts").sort_index()
    return out


def donch(df: pd.DataFrame, n: int) -> pd.Series:
    c, m = df["c"], max(2, n // 2)
    hi, lo = df["h"].rolling(n).max().shift(1), df["l"].rolling(n).min().shift(1)
    xhi, xlo = df["h"].rolling(m).max().shift(1), df["l"].rolling(m).min().shift(1)
    vals, cur = np.zeros(len(df)), 0
    cv, hv, lv, xhv, xlv = c.to_numpy(), hi.to_numpy(), lo.to_numpy(), xhi.to_numpy(), xlo.to_numpy()
    for i in range(len(df)):
        if cur == 0:
            if cv[i] > hv[i]:
                cur = 1
            elif cv[i] < lv[i]:
                cur = -1
        elif cur == 1 and cv[i] < xlv[i]:
            cur = 0
        elif cur == -1 and cv[i] > xhv[i]:
            cur = 0
        vals[i] = cur
    return pd.Series(vals, index=df.index)


def ma(df: pd.DataFrame, f: int, s: int) -> pd.Series:
    return np.sign(df["c"].rolling(f).mean() - df["c"].rolling(s).mean()).fillna(0)


def tsmom(df: pd.DataFrame, n: int) -> pd.Series:
    return np.sign(df["c"].pct_change(n)).fillna(0)


def vol_scale(df: pd.DataFrame) -> pd.Series:
    rv = df["c"].pct_change().rolling(20).std() * np.sqrt(365)
    return (VOL_TARGET / rv).clip(0.25, 2.0).fillna(0)


def signals(df: pd.DataFrame, btc: pd.DataFrame | None) -> dict[str, pd.Series]:
    base = ma(df, 10, 50)
    votes = base + tsmom(df, 60) + donch(df, 40) + ma(df, 20, 100)
    vote4 = pd.Series(np.where(votes.abs() >= 2, np.sign(votes), 0.0), index=df.index)
    dens = (donch(df, 10) + donch(df, 20) + donch(df, 40) + donch(df, 55)) / 4.0
    vs = vol_scale(df)
    out = {"base": base, "tsmom60": tsmom(df, 60), "vote4": vote4, "donch_ens": dens,
           "base_vt": base * vs, "tsmom60_vt": tsmom(df, 60) * vs, "vote4_vt": vote4 * vs, "donch_ens_vt": dens * vs}
    if btc is not None:
        b = ma(btc, 10, 50).reindex(df.index).ffill().fillna(0)
        out["base_btcflt"] = base.where(np.sign(base) == np.sign(b), 0.0)
    else:
        out["base_btcflt"] = base
    return out


def trades_from(pos: pd.Series, ret: pd.Series) -> pd.DataFrame:
    p = pos.shift(1).fillna(0)
    rows, cur, start, acc, sizes = [], 0, None, 1.0, []
    pv, rv = p.to_numpy(), ret.to_numpy()
    for i in range(len(p)):
        s = np.sign(pv[i])
        if s != cur:
            if cur != 0:
                rows.append((start, p.index[i], cur, acc - 1.0 - COST * float(np.mean(sizes))))
            cur, start, acc, sizes = s, p.index[i], 1.0, []
        if cur != 0:
            acc *= 1.0 + pv[i] * rv[i]
            sizes.append(abs(pv[i]))
    if cur != 0:
        rows.append((start, p.index[-1], cur, acc - 1.0 - COST * float(np.mean(sizes))))
    return pd.DataFrame(rows, columns=["entry", "exit", "side", "net"])


def daily_returns(pos: pd.Series, ret: pd.Series) -> pd.Series:
    p = pos.shift(1).fillna(0)
    return p * ret - p.diff().abs().fillna(0) * COST / 2.0


def stats(tr: pd.DataFrame) -> dict:
    if len(tr) == 0:
        return {"n": 0, "pf": 0.0, "mean": 0.0, "wr": 0.0}
    w, l = tr.net[tr.net > 0].sum(), -tr.net[tr.net < 0].sum()
    return {"n": int(len(tr)), "pf": float(w / l) if l > 0 else 99.0, "mean": float(tr.net.mean()), "wr": float((tr.net > 0).mean())}


def port_stats(daily: pd.DataFrame) -> dict:
    r = daily.mean(axis=1).dropna()
    if len(r) < 30 or r.std() == 0:
        return {"sharpe": 0.0, "maxdd": 0.0, "total": 0.0}
    eq = (1 + r).cumprod()
    return {"sharpe": float(r.mean() / r.std() * np.sqrt(365)), "maxdd": float((eq / eq.cummax() - 1).min()), "total": float(eq.iloc[-1] - 1)}


def xs_momentum(data: dict[str, pd.DataFrame]) -> dict[str, pd.Series]:
    closes = pd.DataFrame({k: v["c"] for k, v in data.items()})
    mom = closes.pct_change(28)
    pos = pd.DataFrame(0.0, index=closes.index, columns=closes.columns)
    cur = pd.Series(0.0, index=closes.columns)
    for i, ts in enumerate(closes.index):
        if i % 7 == 0:
            row = mom.loc[ts].dropna()
            cur = pd.Series(0.0, index=closes.columns)
            if len(row) >= 6:
                cur[row.nlargest(3).index] = 1.0
                cur[row.nsmallest(3).index] = -1.0
        pos.loc[ts] = cur
    return {k: pos[k].reindex(data[k].index).fillna(0) for k in data}


def main() -> None:
    data = load()
    btc = data.get("BTCUSDT")
    per_coin = {k: signals(df, btc if k != "BTCUSDT" else None) for k, df in data.items()}
    xs = xs_momentum(data)
    for k in data:
        per_coin[k]["xs_mom"] = xs[k]
    rules = list(next(iter(per_coin.values())).keys())
    results = []
    for rule in rules:
        row: dict = {"rule": rule}
        for per, (a, b) in PERIODS.items():
            ta, tb = pd.Timestamp(a, tz="UTC"), pd.Timestamp(b, tz="UTC")
            pooled, coin_pf, dailies = [], [], {}
            for k, df in data.items():
                pos, ret = per_coin[k][rule], df["c"].pct_change().fillna(0)
                tr = trades_from(pos, ret)
                tr = tr[(tr.entry >= ta) & (tr.entry <= tb)]
                pooled.append(tr)
                if len(tr) >= 3:
                    coin_pf.append(stats(tr)["pf"])
                dailies[k] = daily_returns(pos, ret)[ta:tb]
            s = stats(pd.concat(pooled))
            s["coins_pf_gt1"] = float(np.mean([x > 1 for x in coin_pf])) if coin_pf else 0.0
            s.update(port_stats(pd.DataFrame(dailies)))
            row[per] = s
        results.append(row)
    fmt = lambda s: f"n={s['n']:3d} pf={s['pf']:5.2f} mean={s['mean']*100:+6.2f}% coins>1={s['coins_pf_gt1']:.2f} sharpe={s['sharpe']:5.2f} dd={s['maxdd']*100:6.1f}%"
    for r in results:
        print(f"{r['rule']:13s}| D {fmt(r['discover'])}\n{'':13s}| V {fmt(r['validate'])}\n{'':13s}| F {fmt(r['final'])}")
    ok = [r["rule"] for r in results if all(r[p]["pf"] > 1.2 and r[p]["n"] >= 15 for p in PERIODS)]
    print("pass all periods (PF>1.2):", ok)
    (R / "daily_trend_v2.json").write_text(json.dumps({"cost": COST, "vol_target": VOL_TARGET, "results": results, "pass_all": ok}, indent=1, default=float))


if __name__ == "__main__":
    main()
