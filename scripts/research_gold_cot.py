"""Gold: do COT positioning and the 2-year yield predict direction? (Dec 4 2026)

Gold trading framework (gold-trading-framework-en-v2.pdf):
  p.21-22  "Real yields and two-year yields" are the cyclical opportunity-cost layer
  p.22     tactical COT factor = change in non-commercial net position over 3 weekly reports,
           divided by total open interest at that earlier report
Data (keyless, public):
  CFTC Legacy Futures-Only report, COMEX gold (publicreporting.cftc.gov 6dca-aqww). Positions are as of
  Tuesday and published Friday 15:30 ET, so each report is used from the following Saturday (date + 4 days).
  FRED DGS2 (2-year Treasury yield), lagged 1 day to publication.
Target: PAXG daily log return over the next 5 and 20 days, sampled every 5 days, ~5.5 years.

Each feature's IC is reported per time half (and per third, as a stricter check). A feature is "useful" only
if the sign is the same in every segment. The framework's expected sign is noted per feature.

Usage: python scripts/research_gold_cot.py   -> data/research/gold_cot_study.json
"""
from __future__ import annotations

import json
import math
import sys
import urllib.request
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))

from research_ebook_concepts import klines  # noqa: E402
from trading_platform.features import fundamental_read as fr  # noqa: E402

COT_URL = ("https://publicreporting.cftc.gov/resource/6dca-aqww.json?$where=market_and_exchange_names"
           "%20like%20'GOLD%20-%20COMMODITY%20EXCHANGE%25'&$order=report_date_as_yyyy_mm_dd&$limit=5000")
COT_LAG = timedelta(days=4)


def cot_series() -> list[tuple[date, float, float]]:
    """(available_date, noncomm_net, open_interest) per weekly report."""
    rows = json.load(urllib.request.urlopen(COT_URL, timeout=60))
    out = []
    for r in rows:
        d = date.fromisoformat(r["report_date_as_yyyy_mm_dd"][:10])
        net = float(r["noncomm_positions_long_all"]) - float(r["noncomm_positions_short_all"])
        out.append((d + COT_LAG, net, float(r["open_interest_all"])))
    return out


def cot_features(cot: list, d: date) -> dict[str, float] | None:
    k = max((i for i, r in enumerate(cot) if r[0] <= d), default=-1)
    if k < 52:
        return None
    net, oi = cot[k][1], cot[k][2]
    nets = [r[1] / r[2] for r in cot[k - 52:k + 1]]
    mu, sd = float(np.mean(nets)), float(np.std(nets)) or 1e-9
    return {"cot_chg_3w": (net - cot[k - 3][1]) / cot[k - 3][2],      # framework definition (p.22)
            "cot_net_oi": net / oi,
            "cot_net_z_1y": (net / oi - mu) / sd}


def seg_ic(x: np.ndarray, y: np.ndarray, parts: int) -> list[float]:
    out = []
    for idx in np.array_split(np.arange(len(x)), parts):
        xs, ys = x[idx], y[idx]
        out.append(round(float(np.corrcoef(xs, ys)[0, 1]), 4) if xs.std() > 0 else 0.0)
    return out


def main() -> None:
    cot = cot_series()
    y2 = fr.fred_series("DGS2")
    ry, usd, be = fr.fred_series("DFII10"), fr.fred_series("DTWEXBGS"), fr.fred_series("T10YIE")
    bars = klines("PAXGUSDT", "1d", 2000)
    rows = []
    for i in range(0, len(bars) - 20, 5):
        d = datetime.fromtimestamp(bars[i][0] / 1000, UTC).date()
        c = cot_features(cot, d)
        g = fr.gold_features(d, ry, usd, be)
        a, b = fr.value_asof(y2, d), fr.value_asof(y2, d, 20)
        if not c or not g or a is None or b is None:
            continue
        f = {**c, "y2_chg_20d": a - b, "real_yield_chg_20d": g["real_yield_chg_20d"],
             "dollar_chg_20d": g["dollar_chg_20d"]}
        f["price_vs_120d"] = math.log(bars[i - 1][4] / np.mean([x[4] for x in bars[max(0, i - 120):i]])) if i >= 120 else 0.0
        rows.append((d, f, math.log(bars[i + 5][1] / bars[i][1]), math.log(bars[i + 20][1] / bars[i][1])))
    expected = {"cot_chg_3w": "+ (framework: rising spec longs confirm)", "cot_net_oi": "? (crowding vs trend)",
                "cot_net_z_1y": "- if contrarian / + if trend", "y2_chg_20d": "- (rising yields = headwind)",
                "real_yield_chg_20d": "-", "dollar_chg_20d": "-", "price_vs_120d": "+ (framework price factor)"}
    res = {"generated_at": datetime.now(UTC).isoformat(), "samples": len(rows),
           "period": [str(rows[0][0]), str(rows[-1][0])], "features": {}}
    print(f"{len(rows)} samples {rows[0][0]} .. {rows[-1][0]}")
    for k in expected:
        x = np.array([r[1][k] for r in rows])
        out = {}
        for hz, col in (("5d", 2), ("20d", 3)):
            y = np.array([r[col] for r in rows])
            halves, thirds = seg_ic(x, y, 2), seg_ic(x, y, 3)
            consistent = all(v > 0 for v in thirds) or all(v < 0 for v in thirds)
            out[hz] = {"ic_halves": halves, "ic_thirds": thirds, "consistent_all_thirds": consistent}
        res["features"][k] = {"expected": expected[k], **out}
        print(f"  {k:20s} 5d halves {out['5d']['ic_halves']} thirds {out['5d']['ic_thirds']}"
              f" | 20d halves {out['20d']['ic_halves']} thirds {out['20d']['ic_thirds']}"
              f" {'CONSISTENT20d' if out['20d']['consistent_all_thirds'] else ''}")
    (ROOT / "data" / "research" / "gold_cot_study.json").write_text(json.dumps(res, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
