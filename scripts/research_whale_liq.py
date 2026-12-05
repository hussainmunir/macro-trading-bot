"""Do the whale / liquidation-positioning feeds predict direction? (Dec 5 2026)

The live whale adapter (data/adapters/whale_intelligence.py) and the liquidation heatmap
(data/adapters/liquidation_heatmap.py) are built from four Binance futures series. Binance only keeps
30 days of them, so this is a 30-day test on 10 coins at 1h resolution:

  top_pos_ratio     top-trader long/short POSITION ratio   (whale adapter "whale positioning")
  global_ls_ratio   all-account long/short ratio           (heatmap "retail crowding")
  smart_vs_retail   top_pos_ratio / global_ls_ratio         (heatmap dominant-side rule)
  taker_ratio       futures taker buy/sell volume ratio     (whale adapter "aggressor flow")
  oi_chg_24h        open-interest change over 24h

plus the two rules exactly as the bot applies them:
  whale_rule        +1 BULLISH_WHALE_ACCUMULATION (top>=1.35 & taker>=1.05), -1 BEARISH (top<=0.75 & taker<=0.95)
  heatmap_rule      +1 SHORT_POOLS_UPSIDE (short%>=52 & smart/retail>=1.5), -1 LONG_POOLS_DOWNSIDE
                    (long%>=80 & smart/retail<=0.65); the bot boosts trades in that direction.

Reports IC vs forward 4h / 24h log return per time half and per-coin sign agreement, and for the rules the
mean forward return when the rule fires. Usage: python scripts/research_whale_liq.py
"""
from __future__ import annotations

import json
import math
import urllib.request
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SYMS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "DOGEUSDT", "ADAUSDT", "LINKUSDT", "AVAXUSDT",
        "LTCUSDT"]
F = "https://fapi.binance.com"


def get(url: str) -> list:
    return json.load(urllib.request.urlopen(url, timeout=30))


def series(path: str, sym: str, key: str) -> dict[int, float]:
    """30 days of 1h points; the API returns at most 500 per call."""
    out: dict[int, float] = {}
    end = None
    for _ in range(3):
        url = f"{F}{path}?symbol={sym}&period=1h&limit=500" + (f"&endTime={end}" if end else "")
        try:
            rows = get(url)
        except Exception:  # noqa: BLE001 - older than the 30-day window
            break
        if not rows:
            break
        for r in rows:
            out[int(r["timestamp"])] = float(r[key])
        end = int(rows[0]["timestamp"]) - 1
    return out


def main() -> None:
    feats = ("top_pos_ratio", "global_ls_ratio", "smart_vs_retail", "taker_ratio", "oi_chg_24h", "whale_rule",
             "heatmap_rule")
    rows = []
    for sym in SYMS:
        top = series("/futures/data/topLongShortPositionRatio", sym, "longShortRatio")
        glob = series("/futures/data/globalLongShortAccountRatio", sym, "longShortRatio")
        gacc = series("/futures/data/globalLongShortAccountRatio", sym, "longAccount")
        taker = series("/futures/data/takerlongshortRatio", sym, "buySellRatio")
        oi = series("/futures/data/openInterestHist", sym, "sumOpenInterest")
        kl = get(f"{F}/fapi/v1/klines?symbol={sym}&interval=1h&limit=1000")
        close = {int(k[0]): float(k[4]) for k in kl}       # keyed by open time
        ts = sorted(set(top) & set(glob) & set(taker) & set(oi))
        n0 = len(rows)
        for t in ts:
            # ratio stamped t covers the hour ending at t; trade from the close of the bar opening at t
            c0, c4, c24 = close.get(t), close.get(t + 4 * 3_600_000), close.get(t + 24 * 3_600_000)
            o24 = oi.get(t - 24 * 3_600_000)
            if not (c0 and c4 and c24 and o24):
                continue
            svr = top[t] / glob[t] if glob[t] else 1.0
            lp = gacc[t]
            whale = 1 if top[t] >= 1.35 and taker[t] >= 1.05 else -1 if top[t] <= 0.75 and taker[t] <= 0.95 else 0
            heat = 1 if (1 - lp) >= 0.52 and svr >= 1.5 else -1 if lp >= 0.80 and svr <= 0.65 else 0
            rows.append((t, sym, {"top_pos_ratio": top[t], "global_ls_ratio": glob[t], "smart_vs_retail": svr,
                                  "taker_ratio": taker[t], "oi_chg_24h": oi[t] / o24 - 1, "whale_rule": whale,
                                  "heatmap_rule": heat},
                         math.log(c4 / c0), math.log(c24 / c0)))
        print(sym, len(rows) - n0, "samples", flush=True)
    rows.sort(key=lambda r: r[0])
    ts = np.array([r[0] for r in rows])
    q50 = np.quantile(ts, 0.5)
    syms = np.array([r[1] for r in rows])
    out = {"samples": len(rows), "days": round((ts.max() - ts.min()) / 86_400_000, 1), "features": {}}
    for k in feats:
        x = np.array([r[2][k] for r in rows], dtype=float)
        res = {}
        for hz, col in (("4h", 3), ("24h", 4)):
            y = np.array([r[col] for r in rows])
            ic = [round(float(np.corrcoef(x[m], y[m])[0, 1]), 4) if x[m].std() > 0 else 0.0
                  for m in (ts < q50, ts >= q50)]
            signs = [np.sign(np.corrcoef(x[syms == s], y[syms == s])[0, 1]) if x[syms == s].std() > 0 else 0
                     for s in SYMS]
            res[hz] = {"ic_halves": ic, "coins_pos": int(sum(s > 0 for s in signs)),
                       "coins_neg": int(sum(s < 0 for s in signs))}
            if k.endswith("_rule"):
                for v in (1, -1):
                    m = x == v
                    res[hz][f"fires_{v:+d}"] = {"n": int(m.sum()),
                                               "mean_fwd_bp": round(float(y[m].mean() * 1e4), 1) if m.any() else None,
                                               "hit_in_rule_direction": round(float((np.sign(y[m]) == v).mean()), 3)
                                               if m.any() else None}
        out["features"][k] = res
        print(k, json.dumps(res))
    (ROOT / "data" / "research" / "whale_liq_study.json").write_text(json.dumps(out, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
