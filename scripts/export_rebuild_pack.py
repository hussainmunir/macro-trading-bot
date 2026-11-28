"""Export an independent-rebuild pack for the daily trend lane.

Writes to docs/rebuild/:
  * daily_trend_spec.md         - plain-English spec another programmer / AI can implement from scratch
  * positions_last250.csv       - per coin, per day for the last 250 days: close, SMA10, SMA50, position
  * reference_metrics.json      - our numbers (from backtest_discipline.json) to compare against
  * REBUILD_PROMPT.md           - prompt to paste into a second AI together with the spec

Compare the rebuild with:  python scripts/export_rebuild_pack.py --compare their_positions.csv
(their CSV needs columns date, coin, position with -1/0/1).  Diagnosis guide is in the spec.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
from backtest_discipline import FAST, HOLDOUT_START, SLOW, SPEC, load, spec_hash  # noqa: E402

OUT = REPO / "docs" / "rebuild"
POS_CSV = OUT / "positions_last250.csv"

SPEC_MD = f"""# Spec: DailyTrend_MA10x50 (spec hash `{spec_hash()}`)

Rebuild this from scratch, without reading our code.

## Universe and data
- Coins: BTC, ETH, SOL, BNB, XRP, ADA, DOGE, LINK, NEAR, AVAX, all quoted in USDT.
- Data: Binance spot daily candles (UTC day, 00:00-23:59). If you can, use a different source,
  such as CoinGecko or another exchange, so data errors show up as differences.
- Use only completed daily closes.

## Signal (per coin, evaluated at each daily close t)
- SMA{FAST}(t) = the simple mean of the last {FAST} closes, including close t.
- SMA{SLOW}(t) = the simple mean of the last {SLOW} closes, including close t.
- With fewer than {SLOW} closes, the signal is 0 (flat).
- signal(t) = +1 (long) if SMA{FAST} > SMA{SLOW}, -1 (short) if SMA{FAST} < SMA{SLOW}, 0 if they are equal.

## Position and fills
- position(t+1) = signal(t). The position decided at close t is held through day t+1 and earns
  day t+1's close-to-close return. It never earns day t's own return; doing so is look-ahead.
- Fill price: the close of day t, the day the signal was computed.
- The strategy is always in the market once warmed up, and flips straight from long to short.

## Costs
- 0.13% of notional per side: 0.10% fee plus 0.03% slippage. A flip is 2 sides.
- Daily net return = position * return - |position change| * 0.0013.
- Uninvested cash earns 0%.

## Portfolio
- Equal weight: each day, take the mean of the daily net returns of the coins that have data that day.

## Periods
- Build: everything before {HOLDOUT_START}. Holdout: {HOLDOUT_START} to the last date.

## Report
- Per period: CAGR, max drawdown, worst calendar year, time in market, number of trades, win rate,
  average trade.
- A trade is one continuous non-zero position run. Its net return is the compounded return minus
  2 x 0.13%.

## Edge cases
- If SMA{FAST} equals SMA{SLOW} exactly, the signal is 0.
- Duplicate days: keep the first. Missing days: do not fill them; the return spans the gap.

## Not in this spec (live-only overlays)
- Volatility sizing (target 50% / realised 20-day volatility, clamped to 0.25-2x).
- 20% disaster stop, profit locks, and a maximum of 3 positions.

## Diagnosing differences
- Different trade count: the spec is ambiguous. Find the first differing day.
- Same trades, different returns: check costs, fill timing or cash yield.
- Positions off by exactly one day: look-ahead or lag bug, on one side or the other.
- A few isolated days: a value exactly on the threshold, or a difference between data sources.
"""

PROMPT = """You are an independent quant developer. Build a backtest from scratch in Python that
implements the attached spec exactly. Do not use or ask for any other code.

1. Download the data yourself. Use a different source than Binance if you can.
2. Report the metrics listed in the spec for the build period and the holdout period, at 1x and 2x costs.
3. Export your position for each coin on each of the last 250 days as a CSV with columns date,
   coin, position, where position is -1, 0 or 1.
4. List every day where your positions differ from the attached positions_last250.csv, and say why.
"""


def export() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for coin, df in load().items():
        d = df[~df.index.duplicated()]
        c = d.c
        f, s = c.rolling(FAST).mean(), c.rolling(SLOW).mean()
        sig = (f > s).astype(int) - (f < s).astype(int)
        sig[s.isna()] = 0
        pos = sig.shift(1).fillna(0).astype(int)
        part = pd.DataFrame({"date": d.index.strftime("%Y-%m-%d"), "coin": coin, "close": c.values,
                             f"sma{FAST}": f.round(8).values, f"sma{SLOW}": s.round(8).values,
                             "signal_at_close": sig.values, "position": pos.values}).tail(250)
        rows.append(part)
    pd.concat(rows).to_csv(POS_CSV, index=False)
    (OUT / "daily_trend_spec.md").write_text(SPEC_MD, encoding="utf-8")
    (OUT / "REBUILD_PROMPT.md").write_text(PROMPT, encoding="utf-8")
    ref = {"spec": SPEC, "spec_hash": spec_hash()}
    try:
        d = json.loads((REPO / "data" / "research" / "backtest_discipline.json").read_text(encoding="utf-8"))
        ref["periods"] = d.get("periods")
    except (OSError, ValueError):
        ref["periods"] = "run scripts/backtest_discipline.py first"
    (OUT / "reference_metrics.json").write_text(json.dumps(ref, indent=2), encoding="utf-8")
    print(f"Wrote rebuild pack to {OUT} ({sum(len(r) for r in rows)} position rows)")


def compare(path: str) -> None:
    ours = pd.read_csv(POS_CSV)[["date", "coin", "position"]]
    theirs = pd.read_csv(path)[["date", "coin", "position"]]
    theirs["coin"] = theirs["coin"].str.upper().str.replace("-", "").str.replace("/", "")
    m = ours.merge(theirs, on=["date", "coin"], how="inner", suffixes=("_ours", "_theirs"))
    diff = m[m.position_ours != m.position_theirs]
    print(f"Compared {len(m)} coin-days: {len(diff)} differ ({len(diff) / max(1, len(m)) * 100:.2f}%)")
    if len(diff):
        shifted = 0
        for coin, g in diff.groupby("coin"):
            o = ours[ours.coin == coin].set_index("date").position
            t = theirs[theirs.coin == coin].set_index("date").position
            if o.shift(1).reindex(t.index).eq(t).mean() > 0.99 or o.shift(-1).reindex(t.index).eq(t).mean() > 0.99:
                shifted += 1
                print(f"  {coin}: positions are offset by one day -> look-ahead / lag bug on one side")
        print(diff.head(40).to_string(index=False))
        if not shifted and len(diff) <= 5:
            print("  Few isolated days: likely a threshold tie or a data-source difference.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--compare", help="CSV from the independent rebuild (date, coin, position)")
    a = ap.parse_args()
    compare(a.compare) if a.compare else export()
