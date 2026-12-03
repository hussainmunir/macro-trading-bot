"""Does the book-style chart read predict direction? (Dec 2026)

For BTC, ETH, SOL, BNB, XRP and PAXG (730 days of 1h Binance candles) the chart read from
features/chart_read.py is computed at every 4th hourly close, and compared with the NEXT 12h / 24h return.

Reports per feature: information coefficient (correlation with forward return) in each time half, and how many
coins agree on the sign. Then fits an L2 logistic "P(up over next H hours)" model, walk-forward
(train <50% -> test 50-75%, train <75% -> test 75-100%), and compares its out-of-sample AUC with a
momentum-only baseline. The model is written to data/chart_read_model.json and marked active only when
both test folds reach AUC >= 0.53 AND beat the momentum baseline.

Usage: python scripts/research_chart_read.py   -> data/research/chart_read_study.json, data/chart_read_model.json
"""
from __future__ import annotations

import json
import math
import sys
from datetime import UTC, datetime
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from research_ebook_concepts import klines  # noqa: E402
from trading_platform.features.chart_read import FEATURES, chart_read_series  # noqa: E402

SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "PAXGUSDT"]
HORIZONS = (12, 24)
STEP = 4
MIN_AUC = 0.53
BASELINE = ("ret_24h", "ret_7d")


def auc(y: np.ndarray, p: np.ndarray) -> float:
    order = np.argsort(p)
    ranks = np.empty(len(p))
    ranks[order] = np.arange(1, len(p) + 1)
    pos = y == 1
    npos, nneg = pos.sum(), (~pos).sum()
    if not npos or not nneg:
        return 0.5
    return float((ranks[pos].sum() - npos * (npos + 1) / 2) / (npos * nneg))


def fit(X: np.ndarray, y: np.ndarray, l2: float = 5.0, iters: int = 400) -> np.ndarray:
    w = np.zeros(X.shape[1] + 1)
    Xb = np.hstack([X, np.ones((len(X), 1))])
    for _ in range(iters):                       # Newton steps
        p = 1 / (1 + np.exp(-np.clip(Xb @ w, -30, 30)))
        g = Xb.T @ (p - y) + l2 * np.r_[w[:-1], 0]
        H = (Xb * (p * (1 - p))[:, None]).T @ Xb + l2 * np.diag(np.r_[np.ones(len(w) - 1), 0])
        step = np.linalg.solve(H, g)
        w -= step
        if np.abs(step).max() < 1e-7:
            break
    return w


def predict(w: np.ndarray, X: np.ndarray) -> np.ndarray:
    return 1 / (1 + np.exp(-np.clip(np.hstack([X, np.ones((len(X), 1))]) @ w, -30, 30)))


def main() -> None:
    rows = []                                    # (ts, sym, feats, {h: fwd})
    for sym in SYMBOLS:
        bars = klines(sym, "1h", 730)
        series = chart_read_series(bars)
        for i in range(0, len(bars) - max(HORIZONS), STEP):
            f = series[i]
            if f is None:
                continue
            fwd = {h: math.log(bars[i + h][4] / bars[i][4]) for h in HORIZONS}
            rows.append((bars[i][0], sym, f, fwd))
        print(f"{sym}: {sum(1 for r in rows if r[1] == sym)} samples", flush=True)
    rows.sort(key=lambda r: r[0])
    ts = np.array([r[0] for r in rows])
    X = np.array([[r[2][k] for k in FEATURES] for r in rows])
    study = {"generated_at": datetime.now(UTC).isoformat(), "samples": len(rows), "symbols": SYMBOLS,
             "features": {}, "models": {}}
    q50, q75 = np.quantile(ts, 0.5), np.quantile(ts, 0.75)
    for h in HORIZONS:
        fwd = np.array([r[3][h] for r in rows])
        y = (fwd > 0).astype(float)
        for j, k in enumerate(FEATURES):
            ic = []
            for m in (ts < q50, ts >= q50):
                x = X[m, j]
                ic.append(round(float(np.corrcoef(x, fwd[m])[0, 1]), 4) if x.std() > 0 else 0.0)
            signs = []
            for sym in SYMBOLS:
                m = np.array([r[1] == sym for r in rows])
                x = X[m, j]
                signs.append(float(np.sign(np.corrcoef(x, fwd[m])[0, 1])) if x.std() > 0 else 0.0)
            study["features"].setdefault(k, {})[f"{h}h"] = {
                "ic_halves": ic, "coins_positive": int(sum(s > 0 for s in signs)),
                "coins_negative": int(sum(s < 0 for s in signs))}
        mu, sd = X[ts < q50].mean(0), X[ts < q50].std(0) + 1e-9
        Z = (X - mu) / sd
        bidx = [FEATURES.index(b) for b in BASELINE]
        folds = []
        for tr_end, te_end in ((q50, q75), (q75, ts.max() + 1)):
            tr, te = ts < tr_end, (ts >= tr_end) & (ts < te_end)
            w = fit(Z[tr], y[tr])
            wb = fit(Z[tr][:, bidx], y[tr])
            folds.append({"auc": round(auc(y[te], predict(w, Z[te])), 4),
                          "baseline_auc": round(auc(y[te], predict(wb, Z[te][:, bidx])), 4),
                          "n_test": int(te.sum()), "up_rate": round(float(y[te].mean()), 3)})
        active = all(f["auc"] >= MIN_AUC and f["auc"] > f["baseline_auc"] for f in folds)
        mu_all, sd_all = X.mean(0), X.std(0) + 1e-9
        w_all = fit((X - mu_all) / sd_all, y)
        study["models"][f"{h}h"] = {"folds": folds, "active": active,
                                    "weights": {k: round(float(v), 4) for k, v in zip(FEATURES, w_all[:-1])}}
        print(f"\n== horizon {h}h ==  folds={folds}  active={active}")
        for k in FEATURES:
            v = study["features"][k][f"{h}h"]
            print(f"  {k:22s} IC halves={v['ic_halves']}  coins +{v['coins_positive']}/-{v['coins_negative']}  "
                  f"w={study['models'][f'{h}h']['weights'][k]:+.3f}")
        if h == 12 or active:
            model = {"generated_at": study["generated_at"], "horizon_h": h, "active": active,
                     "oos_auc": [f["auc"] for f in folds], "baseline_auc": [f["baseline_auc"] for f in folds],
                     "bias": round(float(w_all[-1]), 4),
                     "weights": study["models"][f"{h}h"]["weights"],
                     "mean": {k: round(float(v), 6) for k, v in zip(FEATURES, mu_all)},
                     "std": {k: round(float(v), 6) for k, v in zip(FEATURES, sd_all)}}
            if active or not (ROOT / "data" / "chart_read_model.json").exists() or h == 12:
                (ROOT / "data" / "chart_read_model.json").write_text(json.dumps(model, indent=2), encoding="utf-8")
    (ROOT / "data" / "research" / "chart_read_study.json").write_text(json.dumps(study, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
