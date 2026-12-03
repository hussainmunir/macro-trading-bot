"""Replay the LIVE multi-timeframe detector (ChartSignal_*, Pattern_*, 4h trend, Hist5Y_*) on real Binance
history and grade every setup name with the same evidence bar as scripts/validate_setups.py.

Why: validate_setups.py only covers the classic 15m skills setups. The setups that actually trade today come
from agents/mtf_pattern_strategy.evaluate_mtf_pattern_signals and were never validated by anything.

As-live rules applied:
  * the real detector, called with only CLOSED bars of 15m / 1h / 4h / 1d, at every 1h close (15m signals are
    therefore sampled hourly: an unbiased subset, not every bar)
  * one position per coin, consumed-bar de-dup like the live scanner
  * stop widened to 4x round-trip cost and rejected below 1.5 reward/risk (execution/trade_rules.py)
  * daily SMA10/50 counter-trend entries are blocked (the live DAILY_TREND_COUNTER gate)
  * entry at the next 15m open, exit on stop / target / max hold (hold_bars of the signal timeframe)
  * 0.26% round-trip cost (taker fee + half spread), charged in R

Output: data/research/setup_validation_mtf.json with the same "by_setup" shape the research service applies.
"""
from __future__ import annotations

import bisect
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import validate_setups as vs  # noqa: E402  (kline cache + the shared evidence bar)
from trading_platform.agents.mtf_pattern_strategy import evaluate_mtf_pattern_signals  # noqa: E402
from trading_platform.execution import trade_rules  # noqa: E402

OUT_JSON = REPO_ROOT / "data" / "research" / "setup_validation_mtf.json"
OUT_TRADES_JSON = REPO_ROOT / "data" / "research" / "setup_validation_mtf_trades.json"
ROUND_TRIP_COST = 0.0026
DAYS = {"15m": 180, "1h": 200, "4h": 420, "1d": 700}
WINDOW = {"15m": 240, "1h": 250, "4h": 260, "1d": 260}
TF_SEC = {"15m": 900, "1h": 3600, "4h": 14400, "1d": 86400}


def _rows(symbol: str, tf: str) -> list[dict]:
    raw = vs._fetch_klines(symbol, tf, DAYS[tf])
    return [{"ts": int(r[0]) // 1000, "open": float(r[1]), "high": float(r[2]), "low": float(r[3]),
             "close": float(r[4]), "volume": float(r[5]), "close_ts": int(r[6]) // 1000 + 1} for r in raw]


def _daily_direction(d1: list[dict], upto: int) -> str | None:
    closes = [b["close"] for b in d1[max(0, upto - 50):upto]]
    if len(closes) < 50:
        return None
    s10, s50 = sum(closes[-10:]) / 10, sum(closes) / 50
    return "LONG" if s10 > s50 else "SHORT"


def run_symbol(symbol: str) -> list[dict]:
    data = {tf: _rows(symbol, tf) for tf in TF_SEC}
    close_ts = {tf: [b["close_ts"] for b in rows] for tf, rows in data.items()}
    m15 = data["15m"]
    inst = symbol.replace("USDT", "-USDT")
    consumed: set = set()
    trades: list[dict] = []
    busy_until = 0
    start = max(m15[0]["ts"], data["1h"][0]["ts"]) + 250 * 3600
    for h in data["1h"]:
        t = h["close_ts"]
        if t < start or t < busy_until:
            continue
        cmap = {}
        for tf in TF_SEC:
            k = bisect.bisect_right(close_ts[tf], t)
            cmap[tf] = data[tf][max(0, k - WINDOW[tf]):k]
        cmap["4h_trend"] = cmap["4h"]
        price = h["close"]
        m = evaluate_mtf_pattern_signals(cmap, price, instrument_id=inst, consumed_keys=consumed,
                                         drop_forming_bar=False)
        if m is None:
            continue
        consumed.add((inst, m.timeframe, m.bar_ts))
        d = m.direction.upper()
        if trade_rules.daily_trend_conflict(d, {"direction": _daily_direction(data["1d"], bisect.bisect_right(close_ts["1d"], t))}):
            continue
        i = bisect.bisect_left(close_ts["15m"], t + 1)  # first 15m bar that opens after the decision
        if i >= len(m15):
            break
        entry = m15[i]["open"]
        stop_dist = abs(entry - m.stop_loss)
        tp_dist = (m.take_profit - entry) if d == "LONG" else (entry - m.take_profit)
        stop_dist, ok, _why = trade_rules.cost_aware_stop(entry, stop_dist, tp_dist, ROUND_TRIP_COST)
        if not ok:
            continue
        stop = entry - stop_dist if d == "LONG" else entry + stop_dist
        tp = m.take_profit
        max_end = m15[i]["ts"] + max(1, int(m.hold_bars)) * TF_SEC.get(m.timeframe, 3600)
        exit_p, j = None, i
        for j in range(i, len(m15)):
            b = m15[j]
            if d == "LONG":
                if b["low"] <= stop:
                    exit_p = min(stop, b["open"])
                elif b["high"] >= tp:
                    exit_p = max(tp, b["open"]) if b["open"] > tp else tp
            else:
                if b["high"] >= stop:
                    exit_p = max(stop, b["open"])
                elif b["low"] <= tp:
                    exit_p = tp
            if exit_p is None and b["close_ts"] >= max_end:
                exit_p = b["close"]
            if exit_p is not None:
                break
        if exit_p is None:
            break  # still open at the end of the data
        move = (exit_p - entry) if d == "LONG" else (entry - exit_p)
        r = (move - ROUND_TRIP_COST * entry) / stop_dist
        trades.append({"setup": m.setup_name, "symbol": symbol, "direction": d, "timeframe": m.timeframe,
                       "entry_time": m15[i]["ts"], "r_multiple": round(r, 4)})
        busy_until = m15[j]["close_ts"]
    return trades


def main() -> None:
    t0 = time.time()
    all_trades: list[dict] = []
    for sym in vs.SYMBOLS:
        tr = run_symbol(sym)
        print(f"[{sym}] {len(tr)} trades", flush=True)
        all_trades += tr
    by: dict[str, list[dict]] = {}
    for t in all_trades:
        by.setdefault(t["setup"], []).append(t)
    out = {}
    for name, ts in sorted(by.items(), key=lambda kv: -len(kv[1])):
        overall = vs.stats_for(ts)
        a, b = vs.split_halves(ts)
        first, second = vs.stats_for(a), vs.stats_for(b)
        mc, jp, wf = vs.monte_carlo_stats(ts), vs.jackpot_test(ts), vs.walk_forward_folds(ts)
        flag = vs.flag_setup(overall, first, second, mc=mc, jackpot=jp, walk_forward=wf)
        out[name] = {"overall": overall, "first_half": first, "second_half": second, "monte_carlo": mc,
                     "jackpot": jp, "walk_forward": wf, "flag": flag}
        print(f"{name:55s} n={overall['trades']:4d} wr={overall['win_rate']} expR={overall['expectancy_r']} "
              f"PF={overall['profit_factor']} -> {flag}", flush=True)
    doc = {"generated_at": datetime.now(UTC).isoformat(), "primary_timeframe": "mtf",
           "runtime_seconds": round(time.time() - t0, 1), "total_trades": len(all_trades),
           "method": "live evaluate_mtf_pattern_signals replay at 1h closes, 4x-cost stops, daily-trend filter, "
                     f"{ROUND_TRIP_COST:.2%} round trip",
           "by_setup": out}
    OUT_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    OUT_TRADES_JSON.write_text(json.dumps({"generated_at": doc["generated_at"], "total_trades": len(all_trades),
                                           "trades": all_trades}), encoding="utf-8")
    print(f"wrote {OUT_JSON} ({len(all_trades)} trades, {time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
