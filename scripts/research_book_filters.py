"""Can the ebooks' context rules improve the bot's EXISTING setups? (Dec 2026)

Takes every replayed trade the validators produced (as-live detectors, real Binance candles, costs included):
  data/research/setup_validation_trades.json           classic 15m skills setups
  data/research/setup_validation_live_mix_trades.json  PA_* / SniperScalp_* live mix
  data/research/setup_validation_mtf_trades.json       ChartSignal_* / Pattern_* multi-timeframe setups
and tags each trade with book context measured on the 15m bars CLOSED before the entry:

  discount_premium  longs from the lower half of the last 24h range, shorts from the upper half  (ICT p.27-28)
  htf_bias          entry on the same side of the 15m EMA200 (~50h) as the trade                (SMC part 1, ICT p.9)
  killzone          entry 07-10 or 12-15 UTC (London / New York opens)                          (ICT p.41-42)
  liquidity_taken   an opposite-side liquidity sweep in the last 8 bars                        (ICT p.19-20)
  displacement      a >=1.5 ATR body in the trade direction in the last 4 bars                 (ICT p.12)
  structure_aligned 15m CHoCH/BOS structure points the same way as the trade                   (ICT p.10-11)

A filter is ADOPTED for a currently-enabled setup only when, on the trades it keeps:
  expectancy is above the setup's own baseline in BOTH time halves, positive in both halves,
  and it keeps >= 20 trades. Everything else is reported, not wired.

Usage:  python scripts/research_book_filters.py   -> data/research/book_filters.json (read by the live gate)
"""
from __future__ import annotations

import bisect
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from trading_platform.strategies.book_context import FILTERS, book_context  # noqa: E402

KL = ROOT / "data" / "research" / "klines"
SOURCES = ["setup_validation_trades.json", "setup_validation_live_mix_trades.json", "setup_validation_mtf_trades.json"]
OUT = ROOT / "data" / "research" / "book_filters.json"
MIN_KEPT = 20


def _ms(v) -> int:
    if isinstance(v, (int, float)):
        return int(v) * 1000 if v < 1e12 else int(v)
    return int(datetime.fromisoformat(str(v)).timestamp() * 1000)


def _bars(sym: str, cache: dict) -> tuple[list, list] | None:
    if sym not in cache:
        f = KL / f"{sym}_15m.json"
        if not f.exists():
            cache[sym] = None
        else:
            rows = json.loads(f.read_text())
            bars = [(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4])) for r in rows]
            cache[sym] = (bars, [int(r[6]) for r in rows])
    return cache[sym]


def stats(rs: list[float]) -> dict:
    if not rs:
        return {"n": 0, "exp_r": None}
    return {"n": len(rs), "exp_r": round(sum(rs) / len(rs), 4), "win_rate": round(sum(r > 0 for r in rs) / len(rs), 3)}


def main() -> None:
    policy = json.loads((ROOT / "data" / "setup_policy.json").read_text()).get("setups", {})
    enabled = {k for k, v in policy.items() if str(v.get("status")).upper() == "ENABLE"}
    trades = []
    for name in SOURCES:
        f = ROOT / "data" / "research" / name
        if f.exists():
            trades += json.loads(f.read_text()).get("trades", [])
    cache: dict = {}
    tagged: dict[str, list] = {}
    for t in trades:
        b = _bars(t["symbol"], cache)
        if not b or t.get("r_multiple") is None:
            continue
        bars, close_ms = b
        ts = _ms(t["entry_time"])
        k = bisect.bisect_left(close_ms, ts)       # bars[:k] closed before the entry
        if k < 220:
            continue
        ctx = book_context(bars[k - 220:k], 1 if str(t["direction"]).upper() == "LONG" else -1, ts)
        tagged.setdefault(t["setup"], []).append((ts, float(t["r_multiple"]), ctx))

    report, adopted = {}, {}
    for setup, rows in sorted(tagged.items(), key=lambda kv: -len(kv[1])):
        if len(rows) < 40:
            continue
        rows.sort(key=lambda r: r[0])
        mid = rows[len(rows) // 2][0]
        halves = [[r for r in rows if r[0] < mid], [r for r in rows if r[0] >= mid]]
        base = [stats([r[1] for r in h]) for h in halves]
        entry = {"enabled": setup in enabled, "baseline": stats([r[1] for r in rows]),
                 "baseline_halves": base, "filters": {}}
        for f in FILTERS:
            kept = [[r[1] for r in h if r[2][f]] for h in halves]
            ks = [stats(x) for x in kept]
            ok = (sum(len(x) for x in kept) >= MIN_KEPT and all(x for x in kept)
                  and all(ks[i]["exp_r"] > base[i]["exp_r"] and ks[i]["exp_r"] > 0 for i in range(2)))
            entry["filters"][f] = {"kept": stats([r[1] for r in rows if r[2][f]]), "halves": ks, "passes": ok}
        best = [f for f, v in entry["filters"].items() if v["passes"]]
        best.sort(key=lambda f: -min(h["exp_r"] for h in entry["filters"][f]["halves"]))
        entry["recommended"] = best[:1]
        if setup in enabled and best:
            adopted[setup] = best[:1]
        report[setup] = entry
        b0 = entry["baseline"]
        print(f"{setup:42s} {'ON ' if setup in enabled else 'off'} n={b0['n']:4d} E={b0['exp_r']:+.3f} "
              f"halves={base[0]['exp_r']:+.3f}/{base[1]['exp_r']:+.3f}  pass={best}")
        for f, v in entry["filters"].items():
            h = v["halves"]
            print(f"      {f:18s} kept={v['kept']['n']:4d} E={v['kept']['exp_r'] if v['kept']['n'] else 0:+.3f} "
                  f"halves={h[0]['exp_r'] or 0:+.3f}/{h[1]['exp_r'] or 0:+.3f} {'PASS' if v['passes'] else ''}")
    OUT.write_text(json.dumps({"generated_at": datetime.now(UTC).isoformat(), "min_kept": MIN_KEPT,
                               "rule": "adopt only if kept expectancy > baseline and > 0 in both halves",
                               "adopted": adopted, "setups": report}, indent=2), encoding="utf-8")
    print("adopted:", adopted)


if __name__ == "__main__":
    main()
