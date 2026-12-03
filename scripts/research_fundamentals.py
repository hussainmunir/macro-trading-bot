"""Do the fundamental reads predict direction? (Dec 2026)

Gold: FRED real-yield / dollar / breakeven changes (publication-lagged) vs PAXG forward 5d and 20d returns,
      ~5 years daily, sampled every 5 days (non-overlapping for 5d).
Crypto: funding-rate level and z-score vs forward 1d / 3d returns, BTC ETH SOL BNB XRP, 730 days, daily samples.

Reports the information coefficient in each time half and the per-coin sign agreement. A read is called
"useful" only if its IC has the same sign in both halves (and, for crypto, on >= 4 of 5 coins).

Usage: python scripts/research_fundamentals.py  -> data/research/fundamentals_study.json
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
from trading_platform.features import fundamental_read as fr  # noqa: E402


def ic_halves(x: np.ndarray, y: np.ndarray) -> list[float]:
    h = len(x) // 2
    out = []
    for a, b in ((0, h), (h, len(x))):
        xs, ys = x[a:b], y[a:b]
        out.append(round(float(np.corrcoef(xs, ys)[0, 1]), 4) if xs.std() > 0 and len(xs) > 10 else 0.0)
    return out


def gold() -> dict:
    ry, usd, be = fr.fred_series("DFII10"), fr.fred_series("DTWEXBGS"), fr.fred_series("T10YIE")
    bars = klines("PAXGUSDT", "1d", 2000)
    rows = []
    for i in range(0, len(bars) - 20, 5):
        d = datetime.fromtimestamp(bars[i][0] / 1000, UTC).date()
        f = fr.gold_features(d, ry, usd, be)       # known by the OPEN of day d; trade from bar i open
        if not f:
            continue
        rows.append((f, math.log(bars[i + 5][1] / bars[i][1]), math.log(bars[i + 20][1] / bars[i][1])))
    res = {"samples": len(rows), "features": {}}
    for k in ("real_yield_chg_20d", "dollar_chg_20d", "breakeven_chg_20d", "real_yield_level"):
        x = np.array([r[0][k] for r in rows])
        res["features"][k] = {"ic_5d": ic_halves(x, np.array([r[1] for r in rows])),
                              "ic_20d": ic_halves(x, np.array([r[2] for r in rows]))}
    score = np.array([-2 * r[0]["real_yield_chg_20d"] - r[0]["dollar_chg_20d"] + 2 * r[0]["breakeven_chg_20d"]
                      for r in rows])
    res["macro_score"] = {"ic_5d": ic_halves(score, np.array([r[1] for r in rows])),
                          "ic_20d": ic_halves(score, np.array([r[2] for r in rows]))}
    return res


def crypto() -> dict:
    res = {"features": {}}
    per = {}
    for sym in ("BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"):
        hist = fr.funding_history(sym, 730)
        bars = klines(sym, "1h", 730)
        ts = np.array([b[0] for b in bars])
        rows = []
        for k in range(270, len(hist), 3):          # one sample per day (3 funding intervals)
            f = fr.funding_features(hist, k)
            i = int(np.searchsorted(ts, hist[k][0]))  # first 1h bar opening at/after the funding print
            if not f or i + 72 >= len(bars):
                continue
            rows.append((f, math.log(bars[i + 24][1] / bars[i][1]), math.log(bars[i + 72][1] / bars[i][1])))
        per[sym] = {}
        for key in ("funding_7d", "funding_z"):
            x = np.array([r[0][key] for r in rows])
            per[sym][key] = {"ic_1d": ic_halves(x, np.array([r[1] for r in rows])),
                             "ic_3d": ic_halves(x, np.array([r[2] for r in rows])), "n": len(rows)}
        print(sym, per[sym], flush=True)
    res["per_symbol"] = per
    for key in ("funding_7d", "funding_z"):
        for hz in ("ic_1d", "ic_3d"):
            pos = sum(1 for s in per.values() if all(v > 0 for v in s[key][hz]))
            neg = sum(1 for s in per.values() if all(v < 0 for v in s[key][hz]))
            res["features"].setdefault(key, {})[hz] = {"coins_positive_both_halves": pos,
                                                       "coins_negative_both_halves": neg}
    return res


def main() -> None:
    out = {"generated_at": datetime.now(UTC).isoformat(), "gold": gold(), "crypto": crypto()}
    print(json.dumps(out["gold"], indent=1))
    print(json.dumps(out["crypto"]["features"], indent=1))
    (ROOT / "data" / "research" / "fundamentals_study.json").write_text(json.dumps(out, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
