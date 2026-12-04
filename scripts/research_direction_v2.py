"""Direction study v2: ideas from the trading books that the first chart-read study did NOT test (Dec 4 2026).

The v1 study (research_chart_read.py) used only price-shape features and got out-of-sample AUC 0.51-0.53,
no better than momentum. This study adds features that carry NEW information or come from the
evidence-backed books:

  donch_ens     Concretum "Catching Crypto Trends" p.7-10: mean channel position over 5..60-day Donchian lookbacks
  ema_cross     Gbadebo (1-straipsnis) p.5-7: mean sign of EMA 8/24, 16/48, 32/96 (daily spans)
  xs_mom        Gbadebo p.13-15 cross-sectional momentum: 7d return rank vs the other coins (-1..+1)
  ichimoku      Binance Academy ebook: close above (+1) / below (-1) the 4h-scale cloud
  vol_confirm   Binance Academy / Dow theory "volume confirms the trend": sign(ret 24h) * volume 24h vs 30d
  taker_imb     order flow: taker-buy share of volume over 24h, z-scored vs 30d
  basis_z       perp premium index (Binance fapi) 24h mean, z vs 30d (crowding, like funding)
  funding_z     7d funding vs 90d (fundamental_read.py; contrarian on 4/5 coins in v1)
  trend_x_er    momentum gated by efficiency ratio (CFI "trend strength", ADX idea): ret_7d * ER(7d)
  ret_24h ret_7d  baseline

Per feature: IC with forward 24h/72h return in each time half and per-coin sign agreement.
Then walk-forward L2 logistic (train <50% -> test 50-75%, train <75% -> test 75-100%) for
(a) momentum baseline, (b) v1 chart-read features, (c) v1 + robust new features. Also reports
the hit rate on the most confident 20% of predictions, which is what a trade gate would use.

Usage: python scripts/research_direction_v2.py   -> data/research/direction_study_v2.json
"""
from __future__ import annotations

import json
import math
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from research_chart_read import auc, fit, predict  # noqa: E402
from trading_platform.features import fundamental_read as fr  # noqa: E402
from trading_platform.features.chart_read import FEATURES as V1, chart_read_series  # noqa: E402

SYMS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"]
DAYS = 730
STEP = 4
HORIZONS = (24, 72)
CACHE = ROOT / "data" / "research_cache"
NEW = ("donch_ens", "ema_cross", "xs_mom", "ichimoku", "vol_confirm", "taker_imb", "basis_z", "funding_z",
       "trend_x_er")


def _fetch(url_tpl: str, name: str, step_ms: int) -> list[list]:
    f = CACHE / name
    if f.exists() and time.time() - f.stat().st_mtime < 86400:
        return json.loads(f.read_text())
    end = int(time.time() * 1000)
    start = end - DAYS * 86_400_000
    out: list = []
    while start < end:
        rows = json.load(urllib.request.urlopen(url_tpl.format(start=start), timeout=30))
        if not rows:
            break
        out += rows
        start = int(rows[-1][0]) + step_ms
    out = out[:-1]
    CACHE.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out))
    return out


def full_klines(sym: str) -> list[list]:
    return _fetch(f"https://api.binance.com/api/v3/klines?symbol={sym}&interval=1h&startTime={{start}}&limit=1000",
                  f"{sym}_1h_{DAYS}_full.json", 3_600_000)


def premium(sym: str) -> dict[int, float]:
    rows = _fetch(f"https://fapi.binance.com/fapi/v1/premiumIndexKlines?symbol={sym}&interval=1h"
                  f"&startTime={{start}}&limit=1000", f"{sym}_prem_1h_{DAYS}.json", 3_600_000)
    return {int(r[0]): float(r[4]) for r in rows}


def ema(x: np.ndarray, n: float) -> np.ndarray:
    k, out, e = 2 / (n + 1), np.empty_like(x), x[0]
    for i, v in enumerate(x):
        e = v * k + e * (1 - k)
        out[i] = e
    return out


def zscore(x: np.ndarray, w: int) -> np.ndarray:
    out = np.zeros_like(x)
    for i in range(w, len(x)):
        seg = x[i - w:i + 1]
        sd = seg.std()
        out[i] = (x[i] - seg.mean()) / sd if sd > 0 else 0.0
    return np.clip(out, -4, 4)


def new_features(sym: str, raw: list[list]) -> dict[str, np.ndarray]:
    c = np.array([float(r[4]) for r in raw])
    h = np.array([float(r[2]) for r in raw])
    lo = np.array([float(r[3]) for r in raw])
    vol = np.array([float(r[7]) for r in raw])            # quote volume
    tbuy = np.array([float(r[10]) for r in raw])          # taker-buy quote volume
    ts = np.array([int(r[0]) for r in raw])
    n = len(c)
    f: dict[str, np.ndarray] = {k: np.zeros(n) for k in NEW}
    # Donchian ensemble: channel position in [-1, 1] averaged over lookbacks (days)
    acc = np.zeros(n)
    looks = (5, 10, 20, 30, 60)
    for d in looks:
        L = d * 24
        for i in range(L, n):
            hh, ll = h[i - L:i + 1].max(), lo[i - L:i + 1].min()
            acc[i] += 2 * (c[i] - ll) / (hh - ll) - 1 if hh > ll else 0.0
    f["donch_ens"] = acc / len(looks)
    f["ema_cross"] = np.mean([np.sign(ema(c, a * 24) - ema(c, b * 24)) for a, b in ((8, 24), (16, 48), (32, 96))], 0)
    # Ichimoku on 4h scale (9/26/52 periods of 4h), cloud plotted 26 periods ahead -> uses data 26*4h old
    def mid(w: int, i: int) -> float:
        return (h[max(0, i - w + 1):i + 1].max() + lo[max(0, i - w + 1):i + 1].min()) / 2
    ich = np.zeros(n)
    for i in range(52 * 4 + 26 * 4, n):
        j = i - 26 * 4
        sa, sb = (mid(9 * 4, j) + mid(26 * 4, j)) / 2, mid(52 * 4, j)
        ich[i] = 1.0 if c[i] > max(sa, sb) else -1.0 if c[i] < min(sa, sb) else 0.0
    f["ichimoku"] = ich
    v24 = np.convolve(vol, np.ones(24), "full")[:n]
    v30 = np.convolve(vol, np.ones(720), "full")[:n] / 30
    r24 = np.r_[np.zeros(24), np.log(c[24:] / c[:-24])]
    r7 = np.r_[np.zeros(168), np.log(c[168:] / c[:-168])]
    f["vol_confirm"] = np.sign(r24) * np.clip(np.where(v30 > 0, v24 / np.maximum(v30, 1e-9), 1) - 1, -2, 2)
    share = np.convolve(tbuy, np.ones(24), "full")[:n] / np.maximum(v24, 1e-9)
    f["taker_imb"] = zscore(share, 720)
    prem = premium(sym)
    p = np.array([prem.get(int(t), np.nan) for t in ts])
    p = np.where(np.isnan(p), np.nanmean(p), p)
    f["basis_z"] = zscore(np.convolve(p, np.ones(24) / 24, "full")[:n], 720)
    hist = fr.funding_history(sym, DAYS + 100)
    fts = np.array([t for t, _ in hist])
    fz = np.zeros(n)
    cache: dict[int, float] = {}
    for i in range(n):
        k = int(np.searchsorted(fts, ts[i] + 3_600_000, "right")) - 1     # funding known by bar close
        if k not in cache:
            ff = fr.funding_features(hist, k) if k >= 0 else None
            cache[k] = ff["funding_z"] if ff else 0.0
        fz[i] = cache[k]
    f["funding_z"] = fz
    er = np.zeros(n)
    for i in range(168, n):
        path = np.abs(np.diff(c[i - 168:i + 1])).sum()
        er[i] = abs(c[i] - c[i - 168]) / path if path > 0 else 0
    f["trend_x_er"] = r7 * 5 * er
    f["_r7"] = r7
    return f


def ic_halves(x: np.ndarray, y: np.ndarray, ts: np.ndarray, q50: float) -> list[float]:
    out = []
    for m in (ts < q50, ts >= q50):
        out.append(round(float(np.corrcoef(x[m], y[m])[0, 1]), 4) if x[m].std() > 0 else 0.0)
    return out


def main() -> None:
    per: dict[str, dict] = {}
    for sym in SYMS:
        raw = full_klines(sym)
        bars = [(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4])) for r in raw]
        v1 = chart_read_series(bars)
        nf = new_features(sym, raw)
        per[sym] = {"raw": raw, "v1": v1, "nf": nf}
        print(sym, len(raw), flush=True)
    # cross-sectional momentum on aligned timestamps
    tsets = [{int(r[0]): i for i, r in enumerate(per[s]["raw"])} for s in SYMS]
    for si, sym in enumerate(SYMS):
        xs = np.zeros(len(per[sym]["raw"]))
        for i, r in enumerate(per[sym]["raw"]):
            t = int(r[0])
            vals = []
            for sj, s2 in enumerate(SYMS):
                k = tsets[sj].get(t)
                if k is not None and k >= 168:
                    vals.append(per[s2]["nf"]["_r7"][k])
            if len(vals) == len(SYMS) and i >= 168:
                rank = sorted(vals).index(per[sym]["nf"]["_r7"][i])
                xs[i] = 2 * rank / (len(SYMS) - 1) - 1
        per[sym]["nf"]["xs_mom"] = xs
    rows = []
    start = 96 * 24 + 26 * 4                                 # all features warmed up
    for sym in SYMS:
        raw, v1, nf = per[sym]["raw"], per[sym]["v1"], per[sym]["nf"]
        c = [float(r[4]) for r in raw]
        for i in range(start, len(raw) - max(HORIZONS), STEP):
            if v1[i] is None:
                continue
            feats = dict(v1[i])
            feats.update({k: float(nf[k][i]) for k in NEW})
            rows.append((int(raw[i][0]), sym, feats, {hz: math.log(c[i + hz] / c[i]) for hz in HORIZONS}))
    rows.sort(key=lambda r: r[0])
    ts = np.array([r[0] for r in rows])
    q50, q75 = np.quantile(ts, 0.5), np.quantile(ts, 0.75)
    ALL = list(V1) + list(NEW)
    X = np.array([[r[2][k] for k in ALL] for r in rows])
    syms = np.array([r[1] for r in rows])
    study = {"generated_at": datetime.now(UTC).isoformat(), "samples": len(rows), "features": {}, "models": {}}
    for hz in HORIZONS:
        fwd = np.array([r[3][hz] for r in rows])
        y = (fwd > 0).astype(float)
        robust = []
        print(f"\n=== {hz}h  (IC halves, coins +/-) ===")
        for j, k in enumerate(ALL):
            ic = ic_halves(X[:, j], fwd, ts, q50)
            signs = [np.sign(np.corrcoef(X[syms == s, j], fwd[syms == s])[0, 1]) if X[syms == s, j].std() > 0 else 0
                     for s in SYMS]
            pos, neg = int(sum(s > 0 for s in signs)), int(sum(s < 0 for s in signs))
            stable = (ic[0] * ic[1] > 0) and max(pos, neg) >= 4 and min(abs(ic[0]), abs(ic[1])) >= 0.015
            study["features"].setdefault(k, {})[f"{hz}h"] = {"ic_halves": ic, "coins_pos": pos, "coins_neg": neg,
                                                            "stable": stable}
            if stable and k in NEW:
                robust.append(k)
            print(f"  {k:20s} {ic}  +{pos}/-{neg} {'STABLE' if stable else ''}")
        mu, sd = X[ts < q50].mean(0), X[ts < q50].std(0) + 1e-9
        Z = (X - mu) / sd
        sets = {"momentum": ["ret_24h", "ret_7d"], "v1_chart_read": list(V1),
                "v1_plus_robust_new": list(V1) + robust, "robust_new_plus_mom": robust + ["ret_24h", "ret_7d"],
                "all": ALL}
        res = {}
        for name, cols in sets.items():
            idx = [ALL.index(k) for k in cols]
            folds = []
            for tr_end, te_end in ((q50, q75), (q75, ts.max() + 1)):
                tr, te = ts < tr_end, (ts >= tr_end) & (ts < te_end)
                w = fit(Z[tr][:, idx], y[tr])
                p = predict(w, Z[te][:, idx])
                conf = np.abs(p - 0.5)
                top = conf >= np.quantile(conf, 0.8)
                hit = float(((p[top] > 0.5) == (y[te][top] == 1)).mean())
                folds.append({"auc": round(auc(y[te], p), 4), "top20_hit": round(hit, 4),
                              "top20_mean_signed_ret_bp": round(float((np.sign(p[top] - 0.5) * fwd[te][top]).mean()
                                                                       * 1e4), 1)})
            res[name] = {"features": cols, "folds": folds}
            print(f"  model {name:22s} {folds}")
        study["models"][f"{hz}h"] = {"robust_new": robust, "sets": res}
    out = ROOT / "data" / "research" / "direction_study_v2.json"
    out.write_text(json.dumps(study, indent=2), encoding="utf-8")
    print("wrote", out)


if __name__ == "__main__":
    main()
