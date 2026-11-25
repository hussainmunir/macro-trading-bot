"""Ideas from Bui & Nguyen (arXiv 2602.11708, "AdaptiveTrend") tested on the bot's lane (SMA10/50 + profit tiers).

  sel{N}_{thr}  : trade a coin only while the rule's own trailing N-day Sharpe (annualised, daily returns of the rule
                  net of cost) is >= thr  (their "Sharpe ratio selection": +0.49 Sharpe in their ablation)
  asym70        : long positions sized 70/30 vs shorts (their "asymmetric allocation": +0.29 Sharpe)
  longonly      : the extreme of asym (previously rejected; re-checked with tiers)
All on top of the live rule (pct_tiers=True), walk-forward periods and costs as v2/v3.
Output: data/research/daily_trend_v4.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from research_daily_trend_v2 import COST, PERIODS, R, daily_returns, load, port_stats, stats, trades_from  # noqa: E402
from research_daily_trend_v3 import simulate  # noqa: E402


def trailing_sharpe(pos: pd.Series, ret: pd.Series, n: int) -> pd.Series:
    r = daily_returns(pos, ret)
    return (r.rolling(n).mean() / r.rolling(n).std().replace(0, np.nan) * np.sqrt(365)).shift(1)


def apply(pos: pd.Series, ret: pd.Series, sel_n: int = 0, sel_thr: float = 0.0, long_w: float = 1.0, short_w: float = 1.0) -> pd.Series:
    out = pos.copy()
    if sel_n:
        ok = trailing_sharpe(pos, ret, sel_n) >= sel_thr
        # gate only new entries: positions already open keep running until their own exit
        gated, cur = np.zeros(len(pos)), 0.0
        pv, okv = pos.to_numpy(), ok.fillna(False).to_numpy()
        for i in range(len(pv)):
            if pv[i] == 0:
                cur = 0.0
            elif cur == 0 or np.sign(pv[i]) != np.sign(cur):
                cur = pv[i] if okv[i] else 0.0
            gated[i] = cur
        out = pd.Series(gated, index=pos.index)
    return out.where(out <= 0, out * long_w).where(out >= 0, out * short_w)


RULES: dict[str, dict] = {
    "tiers": {},
    "sel60_0": {"sel_n": 60, "sel_thr": 0.0}, "sel90_0": {"sel_n": 90, "sel_thr": 0.0},
    "sel90_0.5": {"sel_n": 90, "sel_thr": 0.5}, "sel180_0": {"sel_n": 180, "sel_thr": 0.0},
    "sel180_0.5": {"sel_n": 180, "sel_thr": 0.5}, "sel365_0": {"sel_n": 365, "sel_thr": 0.0},
    "asym70": {"long_w": 1.4, "short_w": 0.6}, "asym60": {"long_w": 1.2, "short_w": 0.8},
    "longonly": {"long_w": 1.0, "short_w": 0.0},
}


def main() -> None:
    data = load()
    base = {k: simulate(df, pct_tiers=True) for k, df in data.items()}
    results = []
    for rule, kw in RULES.items():
        row: dict = {"rule": rule, "params": kw}
        for per, (a, b) in PERIODS.items():
            ta, tb = pd.Timestamp(a, tz="UTC"), pd.Timestamp(b, tz="UTC")
            pooled, coin_pf, dailies = [], [], {}
            for k, df in data.items():
                ret = df["c"].pct_change().fillna(0)
                pos = apply(base[k], ret, **kw)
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
    fmt = lambda s: f"n={s['n']:3d} pf={s['pf']:5.2f} wr={s['wr']*100:4.0f}% mean={s['mean']*100:+6.2f}% coins>1={s['coins_pf_gt1']:.2f} sharpe={s['sharpe']:5.2f} dd={s['maxdd']*100:6.1f}% tot={s['total']*100:+7.1f}%"
    for r in results:
        print(f"{r['rule']:11s}| D {fmt(r['discover'])}\n{'':11s}| V {fmt(r['validate'])}\n{'':11s}| F {fmt(r['final'])}")
    ok = [r["rule"] for r in results if all(r[p]["pf"] > 1.2 and r[p]["n"] >= 15 for p in PERIODS)]
    print("pass all periods (PF>1.2):", ok)
    (R / "daily_trend_v4.json").write_text(json.dumps({"cost": COST, "results": results, "pass_all": ok}, indent=1, default=float))


if __name__ == "__main__":
    main()
