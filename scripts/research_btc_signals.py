"""Non-candle BTC signals (order-flow imbalance, funding, volume spikes, momentum, fear&greed) vs forward returns.

Same honesty rules as research_btc_analogs: thresholds + direction chosen on the discovery period only,
non-overlapping trades, 0.26% round-trip cost, then validate (next year) and final (untouched last year).
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

R = Path("data/research")
COST = 2 * (0.0010 + 0.0003)
HORIZONS = (4, 12, 24, 72)   # hours
QUANTILES = (0.05, 0.10)
MIN_N = 40


def build() -> pd.DataFrame:
    k = pd.read_csv(R / "btc_1h_flow_5y.csv")
    k["ts"] = pd.to_datetime(k["t"], unit="ms", utc=True)
    k = k.set_index("ts")
    f = pd.read_csv(R / "btc_funding_5y.csv")
    f["ts"] = pd.to_datetime(f["t"], unit="ms", utc=True)
    k["funding"] = f.set_index("ts")["funding"].reindex(k.index, method="ffill")
    g = pd.read_csv(R / "btc_fng.csv")
    g["ts"] = pd.to_datetime(g["t"], unit="ms", utc=True) + pd.Timedelta(hours=24)  # known only after the day ends
    k["fng"] = g.set_index("ts")["fng"].reindex(k.index, method="ffill")
    c = k["c"]
    r1 = c.pct_change()
    vol = r1.rolling(168).std()
    ratio = k["taker_buy_v"] / k["v"]
    feats = pd.DataFrame(index=k.index)
    feats["mom24"] = c.pct_change(24) / (vol * np.sqrt(24))
    feats["mom72"] = c.pct_change(72) / (vol * np.sqrt(72))
    feats["mom168"] = c.pct_change(168) / (vol * np.sqrt(168))
    feats["flow6"] = (ratio.rolling(6).mean() - ratio.rolling(720).mean()) / ratio.rolling(720).std()
    feats["flow24"] = (ratio.rolling(24).mean() - ratio.rolling(720).mean()) / ratio.rolling(720).std()
    feats["flow1"] = (ratio - ratio.rolling(720).mean()) / ratio.rolling(720).std()
    vs = k["v"] / k["v"].rolling(168).mean()
    feats["volspike_dir"] = np.sign(r1) * np.log(vs)
    feats["funding"] = k["funding"]
    feats["funding_z"] = (k["funding"] - k["funding"].rolling(24 * 90).mean()) / k["funding"].rolling(24 * 90).std()
    feats["fng"] = k["fng"]
    feats["dist_ma200h"] = c / c.rolling(200).mean() - 1
    feats["range_pos"] = (c - c.rolling(168).min()) / (c.rolling(168).max() - c.rolling(168).min())
    feats["c"] = c
    return feats.dropna()


def spaced(pos: np.ndarray, gap: int) -> np.ndarray:
    keep, last = [], -10 ** 9
    for p in pos:
        if p - last >= gap:
            keep.append(p)
            last = p
    return np.array(keep, int)


def stats(r: np.ndarray, side: int) -> dict:
    x = side * r - COST
    if len(x) < 2:
        return {"n": len(x), "mean": 0.0, "t": 0.0, "wr": 0.0, "pf": 0.0}
    w, ls = x[x > 0].sum(), -x[x < 0].sum()
    return {"n": int(len(x)), "mean": float(x.mean()), "t": float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)) + 1e-12)),
            "wr": float((x > 0).mean()), "pf": float(w / ls) if ls > 0 else 99.0}


def main() -> None:
    F = build()
    c = F["c"].to_numpy()
    n = len(F)
    b1, b2 = int(n * 0.6), int(n * 0.8)
    per = {"discover": (0, b1), "validate": (b1, b2), "final": (b2, n)}
    print("hourly rows", n, F.index[0].date(), "->", F.index[-1].date())
    names = [x for x in F.columns if x != "c"]
    out = []

    def trades(mask: np.ndarray, a: int, b: int, h: int) -> np.ndarray:
        pos = np.where(mask[a:b])[0] + a
        pos = spaced(pos, h)
        pos = pos[pos + h < n]
        return c[pos + h] / c[pos] - 1.0

    for name in names:
        x = F[name].to_numpy()
        disc = x[:b1]
        for q in QUANTILES:
            lo, hi = np.quantile(disc, q), np.quantile(disc, 1 - q)
            for tail, mask in (("low", x <= lo), ("high", x >= hi)):
                for h in HORIZONS:
                    r = trades(mask, 0, b1, h)
                    if len(r) < MIN_N:
                        continue
                    side = 1 if r.mean() > 0 else -1
                    out.append({"signal": name, "tail": tail, "q": q, "h": h, "side": side, "lo": float(lo), "hi": float(hi),
                                **{f"d_{k}": v for k, v in stats(r, side).items()},
                                **{f"v_{k}": v for k, v in stats(trades(mask, *per["validate"], h), side).items()},
                                **{f"f_{k}": v for k, v in stats(trades(mask, *per["final"], h), side).items()}})
    print("tested", len(out), "rules")
    sel = [d for d in out if d["d_mean"] > 0 and d["d_t"] >= 3.0]
    val = [d for d in sel if d["v_n"] >= 15 and d["v_mean"] > 0 and d["v_pf"] > 1.2]
    fin = [d for d in val if d["f_n"] >= 15 and d["f_mean"] > 0 and d["f_pf"] > 1.2]
    print(f"discovery t>=3 & net>0: {len(sel)}   passed validation: {len(val)}   passed final: {len(fin)}")
    # gross view (no cost) for context: does ANY signal carry information?
    gross_t = sorted(((abs((d["d_mean"] + COST) / max(1e-9, (d["d_mean"] + COST) / max(d["d_t"], 1e-9))) if False else d["d_t"], d) for d in out), key=lambda z: -z[0])
    for d in sorted(out, key=lambda d: -d["d_t"])[:10]:
        print({k: (round(v, 4) if isinstance(v, float) else v) for k, v in d.items() if k in ("signal", "tail", "q", "h", "side", "d_n", "d_mean", "d_t", "v_n", "v_mean", "v_pf", "f_n", "f_mean", "f_pf")})
    (R / "btc_signals.json").write_text(json.dumps({"tested": len(out), "selected": sel, "validated": val, "final": fin, "top_by_discovery": sorted(out, key=lambda d: -d["d_t"])[:25]}, indent=1))


if __name__ == "__main__":
    main()
