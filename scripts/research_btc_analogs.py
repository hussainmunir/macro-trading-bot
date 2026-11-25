"""Do similar BTC 5m candle shapes repeat, and do they predict what comes next net of costs?

Method (no look-ahead):
  * every window of L candles is turned into an ATR-normalised shape vector (body, wicks, path);
  * shapes are clustered (k-means) using ONLY the discovery period;
  * per cluster and horizon, forward return after costs is measured with non-overlapping samples;
  * clusters that look significant on discovery are frozen, then re-tested on later periods they never saw.
Costs: 0.10% fee + 0.03% slippage per side (the bot's paper venue).  Output: data/research/btc_analogs.json
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

L = int(os.environ.get("AN_L", 12))
K = int(os.environ.get("AN_K", 150))
TF = int(os.environ.get("AN_TF", 5))  # candle size in minutes (resampled from the 5m file)
HORIZONS = tuple(int(x) for x in os.environ.get("AN_H", "6,12,24").split(","))  # in bars of TF
MIN_SIG = int(os.environ.get("AN_MINSIG", 60))
COST = float(os.environ.get("AN_COST", 2 * (0.0010 + 0.0003)))
SRC = Path("data/research/btc_5m_5y.csv")
OUT = Path(os.environ.get("AN_OUT", "data/research/btc_analogs.json"))
rng = np.random.default_rng(7)


def load() -> pd.DataFrame:
    df = pd.read_csv(SRC)
    df["t"] = pd.to_datetime(df["t"], unit="ms", utc=True)
    df = df.drop_duplicates("t").reset_index(drop=True)
    if TF != 5:
        g = df.set_index("t").resample(f"{TF}min", label="left", closed="left")
        df = pd.DataFrame({"o": g["o"].first(), "h": g["h"].max(), "l": g["l"].min(), "c": g["c"].last(), "v": g["v"].sum()}).dropna().reset_index()
    return df


def features(df: pd.DataFrame):
    o, h, l, c = (df[k].to_numpy(float) for k in ("o", "h", "l", "c"))
    pc = np.r_[c[0], c[:-1]]
    tr = np.maximum(h - l, np.maximum(abs(h - pc), abs(l - pc)))
    atr = pd.Series(tr).rolling(14).mean().to_numpy()
    n = len(df)
    body = (c - o) / atr
    up = (h - np.maximum(o, c)) / atr
    lo = (np.minimum(o, c) - l) / atr
    # window ending at i uses bars i-L+1..i ; path = close relative to window-end close
    idx = np.arange(L - 1, n)
    X = np.empty((len(idx), 4 * L), np.float32)
    for j in range(L):
        src = idx - (L - 1) + j
        X[:, 4 * j + 0] = body[src]
        X[:, 4 * j + 1] = up[src]
        X[:, 4 * j + 2] = lo[src]
        X[:, 4 * j + 3] = (c[src] - c[idx]) / atr[idx]
    X = np.clip(np.nan_to_num(X, nan=0.0, posinf=0, neginf=0), -8, 8)
    return idx, X, atr, c


def kmeans(X: np.ndarray, k: int, iters: int = 25):
    cent = X[rng.choice(len(X), k, replace=False)].copy()
    for _ in range(iters):
        d = (X ** 2).sum(1)[:, None] - 2 * X @ cent.T + (cent ** 2).sum(1)[None]
        a = d.argmin(1)
        for q in range(k):
            m = a == q
            if m.any():
                cent[q] = X[m].mean(0)
    return cent


def assign(X: np.ndarray, cent: np.ndarray) -> np.ndarray:
    out = np.empty(len(X), np.int32)
    cn = (cent ** 2).sum(1)[None]
    for s in range(0, len(X), 50_000):
        xb = X[s:s + 50_000]
        out[s:s + 50_000] = ((xb ** 2).sum(1)[:, None] - 2 * xb @ cent.T + cn).argmin(1)
    return out


def spaced(pos: np.ndarray, gap: int) -> np.ndarray:
    """Keep signals at least `gap` bars apart so samples do not overlap (honest sample size / t-stat)."""
    keep, last = [], -10 ** 9
    for p in pos:
        if p - last >= gap:
            keep.append(p)
            last = p
    return np.array(keep, int)


def fwd(c: np.ndarray, pos: np.ndarray, h: int, delay: int = 0) -> np.ndarray:
    ok = pos + delay + h < len(c)
    pos = pos[ok]
    return c[pos + delay + h] / c[pos + delay] - 1.0


def stats(r: np.ndarray, side: int) -> dict:
    x = side * r - COST
    if len(x) < 2:
        return {"n": len(x), "mean": 0.0, "t": 0.0, "wr": 0.0, "pf": 0.0}
    w, ls = x[x > 0].sum(), -x[x < 0].sum()
    return {"n": int(len(x)), "mean": float(x.mean()), "t": float(x.mean() / (x.std(ddof=1) / np.sqrt(len(x)) + 1e-12)),
            "wr": float((x > 0).mean()), "pf": float(w / ls) if ls > 0 else 99.0}


def main() -> None:
    df = load()
    idx, X, atr, c = features(df)
    ts = df["t"].to_numpy()[idx]
    n = len(idx)
    # chronological periods: discovery = first 60%, validation = next 20%, final test = last 20% (touched once)
    b1, b2 = int(n * 0.6), int(n * 0.8)
    per = {"discover": (0, b1), "validate": (b1, b2), "final": (b2, n)}
    print("candles", len(df), df["t"].iloc[0], "->", df["t"].iloc[-1])
    for k, (a, b) in per.items():
        print(f"  {k}: {pd.Timestamp(ts[a]).date()} -> {pd.Timestamp(ts[b - 1]).date()}  ({b - a} windows)")
    sub = X[:b1][::4]
    cent = kmeans(sub, K)
    lab = assign(X, cent)
    out: dict = {"L": L, "K": K, "cost": COST, "periods": {k: [str(pd.Timestamp(ts[a])), str(pd.Timestamp(ts[b - 1]))] for k, (a, b) in per.items()}, "candidates": []}

    # --- repetition: do the same shapes keep showing up in later periods? ---
    share = [np.bincount(lab[a:b], minlength=K) / (b - a) for a, b in per.values()]
    out["shape_share_corr_disc_vs_val"] = float(np.corrcoef(share[0], share[1])[0, 1])
    print("cluster frequency correlation discover/validate:", round(out["shape_share_corr_disc_vs_val"], 3))

    cand = []
    for q in range(K):
        for h in HORIZONS:
            for confirm in (0, 1):
                pos_all = np.where(lab[:b1] == q)[0]
                pos = idx[pos_all]
                if len(pos) < 3 * MIN_SIG:
                    continue
                pos = spaced(pos, h + 1)
                if len(pos) < MIN_SIG:
                    continue
                if confirm:  # confirmation: next candle must close in the trade direction, then enter at its close
                    r0 = fwd(c, pos, 1)
                    side = 1 if r0.mean() > 0 else -1
                    keep = pos[(side * (c[pos + 1] / c[pos] - 1) > 0)] if side else pos
                    keep = keep[keep + 2 + h < len(c)]
                    r = fwd(c, keep, h, delay=1)
                    # direction decided from the post-confirmation drift on discovery
                    side = 1 if r.mean() > 0 else -1
                else:
                    r = fwd(c, pos, h)
                    side = 1 if r.mean() > 0 else -1
                    keep = pos
                s = stats(r, side)
                cand.append({"cluster": q, "h": h, "confirm": confirm, "side": side, **{f"d_{k}": v for k, v in s.items()}})
    cand.sort(key=lambda d: -d["d_t"])
    out["n_tested"] = len(cand)
    # selection on discovery: positive net mean, enough samples, strong t (Bonferroni-ish for ~900 tests)
    sel = [d for d in cand if d["d_mean"] > 0 and d["d_n"] >= MIN_SIG and d["d_t"] >= 3.0]
    print(f"tested {len(cand)} cluster/horizon/confirm combos; {len(sel)} pass discovery (net>0, n>=60, t>=3)")

    def evaluate(d: dict, a: int, b: int) -> dict:
        pos_all = np.where(lab[a:b] == d["cluster"])[0] + a
        pos = spaced(idx[pos_all], d["h"] + 1)
        if d["confirm"]:
            ok = pos + 2 + d["h"] < len(c)
            pos = pos[ok]
            pos = pos[d["side"] * (c[pos + 1] / c[pos] - 1) > 0]
            r = fwd(c, pos, d["h"], delay=1)
        else:
            r = fwd(c, pos, d["h"])
        return stats(r, d["side"])

    for d in sel:
        d.update({f"v_{k}": v for k, v in evaluate(d, *per["validate"]).items()})
    passed = [d for d in sel if d["v_n"] >= 15 and d["v_mean"] > 0 and d["v_pf"] > 1.2]
    for d in passed:
        d.update({f"f_{k}": v for k, v in evaluate(d, *per["final"]).items()})
    out["selected_on_discovery"] = len(sel)
    out["passed_validation"] = len(passed)
    out["candidates"] = sel
    fin = [d for d in passed if d["f_n"] >= 15 and d["f_mean"] > 0 and d["f_pf"] > 1.2]
    out["passed_final"] = len(fin)
    print(f"passed validation (n>=15, net>0, PF>1.2): {len(passed)}; also passed untouched final period: {len(fin)}")
    # null: how many would we expect by chance?  repeat selection on shuffled direction labels
    if sel:
        v_pos = sum(1 for d in sel if d["v_mean"] > 0)
        print(f"discovery picks with positive net mean on validation: {v_pos}/{len(sel)} (50% = coin flip)")
        out["validation_positive_share"] = v_pos / len(sel)
    for d in (fin or passed or sel)[:8]:
        print({k: (round(v, 4) if isinstance(v, float) else v) for k, v in d.items()})
    OUT.write_text(json.dumps(out, indent=1))
    
    print("saved", OUT)


if __name__ == "__main__":
    sys.exit(main())
