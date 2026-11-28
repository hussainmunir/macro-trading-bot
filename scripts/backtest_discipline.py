"""Backtest discipline report for the daily trend lane (DailyTrend_MA10x50).

What it enforces / reports (the "honest backtest" checklist):
  * Data quality per coin: first/last date, days, missing days, duplicates, zero/negative prices,
    broken OHLC bars, and one-day moves larger than ``--big-move`` (default 40% for crypto).
  * No look-ahead: the position is decided on the close of day t-1 and earns day t's return.
  * Costs on every side: base cost per side (fee + slippage) and the same run at 2x costs.
  * Locked holdout: everything from ``HOLDOUT_START`` is never used to build or tune.  The first time
    the holdout is evaluated, the strategy spec hash is written to ``data/research/holdout_lock.json``.
    If the spec changes afterwards the holdout is flagged as contaminated (you tuned on it).
  * Benchmarks: equal-weight buy-and-hold of the same coins, and BTC buy-and-hold.
  * Metrics: CAGR, max drawdown, worst calendar year, time in market, trades, win rate, average trade.
  * Kill-switch suggestion: the strategy's worst 5% of months (build period) -> monthly loss limit,
    read by ``risk/safety_monitor.py`` unless env SAFETY_MAX_MONTHLY_LOSS_PCT overrides it.

The simulation is the core signal only (equal weight, always-in long/short on the SMA10/50 cross);
the live lane's volatility sizing, 20% disaster stop and profit locks are not modelled.

Usage:  python scripts/backtest_discipline.py [--cost-per-side 0.0013] [--big-move 0.40]
Outputs: data/research/backtest_discipline.json and .md
"""
from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd

REPO = Path(__file__).resolve().parents[1]
R = REPO / "data" / "research"
SRC = R / "klines_1d_long"
OUT_JSON = R / "backtest_discipline.json"
OUT_MD = R / "backtest_discipline.md"
LOCK = R / "holdout_lock.json"

HOLDOUT_START = "2025-01-01"
FAST, SLOW = 10, 50
SPEC = {"strategy": "DailyTrend_MA10x50", "fast": FAST, "slow": SLOW, "mode": "long_short_always_in",
        "signal_timing": "close t-1 -> return t", "weighting": "equal weight across coins with data",
        "holdout_start": HOLDOUT_START}


def spec_hash() -> str:
    return hashlib.sha256(json.dumps(SPEC, sort_keys=True).encode()).hexdigest()[:16]


def load() -> dict[str, pd.DataFrame]:
    out = {}
    for f in sorted(SRC.glob("*.json")):
        a = np.array(json.load(open(f)), dtype=float)
        df = pd.DataFrame(a[:, :6], columns=["t", "o", "h", "l", "c", "v"])
        df["ts"] = pd.to_datetime(df["t"], unit="ms", utc=True).dt.normalize()
        out[f.stem] = df.set_index("ts").sort_index()
    return out


def quality(name: str, df: pd.DataFrame, big_move: float) -> dict:
    dups = int(df.index.duplicated().sum())
    d = df[~df.index.duplicated()]
    full = pd.date_range(d.index[0], d.index[-1], freq="D", tz="UTC")
    missing = full.difference(d.index)
    zero = int(((d[["o", "h", "l", "c"]] <= 0).any(axis=1)).sum())
    bad_ohlc = int(((d.h < d[["o", "c"]].max(axis=1) - 1e-12) | (d.l > d[["o", "c"]].min(axis=1) + 1e-12)).sum())
    ret = d.c.pct_change().abs()
    big = ret[ret > big_move]
    issues = []
    if dups:
        issues.append(f"{dups} duplicate days")
    if len(missing):
        issues.append(f"{len(missing)} missing days")
    if zero:
        issues.append(f"{zero} zero/negative prices")
    if bad_ohlc:
        issues.append(f"{bad_ohlc} broken OHLC bars")
    return {"coin": name, "first": str(d.index[0].date()), "last": str(d.index[-1].date()), "days": int(len(d)),
            "duplicates": dups, "missing_days": int(len(missing)),
            "missing_sample": [str(x.date()) for x in missing[:5]], "zero_prices": zero, "broken_ohlc": bad_ohlc,
            "big_moves": [{"date": str(i.date()), "move_pct": round(float(v) * 100, 1)} for i, v in big.items()][:10],
            "status": "FAIL" if (zero or bad_ohlc or dups) else ("WARN" if (len(missing) or len(big)) else "PASS"),
            "issues": issues}


def coin_returns(df: pd.DataFrame, cost: float) -> tuple[pd.Series, pd.Series, pd.Series]:
    """Daily net strategy return, position held, and daily buy-and-hold return."""
    d = df[~df.index.duplicated()]
    c = d.c
    sig = np.sign(c.rolling(FAST).mean() - c.rolling(SLOW).mean())
    sig[c.rolling(SLOW).mean().isna()] = 0
    pos = sig.shift(1).fillna(0)                      # decided at close t-1
    ret = c.pct_change().fillna(0)
    turnover = pos.diff().abs().fillna(pos.abs())      # 1 = open/close, 2 = flip
    net = pos * ret - turnover * cost
    return net, pos, ret


def trades(pos: pd.Series, ret: pd.Series, cost: float) -> list[float]:
    out, cur, acc = [], 0.0, 1.0
    for p, r in zip(pos.values, ret.values):
        if p != cur:
            if cur != 0:
                out.append(acc - 1.0 - 2 * cost)
            cur, acc = p, 1.0
        if cur != 0:
            acc *= 1.0 + cur * r
    if cur != 0:
        out.append(acc - 1.0 - 2 * cost)
    return out


def metrics(daily: pd.Series, in_market: pd.Series | None = None, trade_list: list[float] | None = None) -> dict:
    daily = daily.dropna()
    if len(daily) < 2:
        return {}
    eq = (1 + daily).cumprod()
    years = max(1e-9, (daily.index[-1] - daily.index[0]).days / 365.25)
    cagr = eq.iloc[-1] ** (1 / years) - 1
    dd = (eq / eq.cummax() - 1).min()
    yearly = (1 + daily).groupby(daily.index.year).prod() - 1
    m = {"cagr_pct": round(cagr * 100, 2), "max_drawdown_pct": round(dd * 100, 2),
         "worst_year": int(yearly.idxmin()), "worst_year_pct": round(float(yearly.min()) * 100, 2),
         "total_return_pct": round((eq.iloc[-1] - 1) * 100, 2),
         "sharpe": round(float(daily.mean() / daily.std() * np.sqrt(365)) if daily.std() > 0 else 0.0, 2)}
    if in_market is not None:
        m["time_in_market_pct"] = round(float(in_market.loc[daily.index].mean()) * 100, 1)
    if trade_list is not None:
        t = np.array(trade_list)
        m.update({"trades": int(len(t)), "win_rate_pct": round(float((t > 0).mean()) * 100, 1) if len(t) else 0.0,
                  "avg_trade_pct": round(float(t.mean()) * 100, 2) if len(t) else 0.0,
                  "profit_factor": round(float(t[t > 0].sum() / -t[t < 0].sum()), 2) if (t < 0).any() else None})
    return m


def run(data: dict[str, pd.DataFrame], cost: float, start: str | None, end: str | None) -> dict:
    nets, poss, rets, tl = {}, {}, {}, []
    for k, df in data.items():
        net, pos, ret = coin_returns(df, cost)
        sl = slice(start, end)
        net, pos, ret = net.loc[sl], pos.loc[sl], ret.loc[sl]
        if len(net) < 30:
            continue
        nets[k], poss[k], rets[k] = net, pos, ret
        tl += trades(pos, ret, cost)
    port = pd.DataFrame(nets).mean(axis=1)
    in_mkt = (pd.DataFrame(poss).abs() > 0).mean(axis=1)
    return {"metrics": metrics(port, in_mkt, tl), "daily": port}


def bench(data: dict[str, pd.DataFrame], start: str | None, end: str | None, only: str | None = None) -> dict:
    rets = {k: df[~df.index.duplicated()].c.pct_change().fillna(0).loc[slice(start, end)]
            for k, df in data.items() if only is None or k == only}
    port = pd.DataFrame(rets).mean(axis=1)
    return metrics(port, pd.Series(1.0, index=port.index))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cost-per-side", type=float, default=0.0010 + 0.0003)
    ap.add_argument("--big-move", type=float, default=0.40)
    a = ap.parse_args()
    data = load()
    if not data:
        raise SystemExit(f"No daily klines in {SRC}")

    dq = [quality(k, df, a.big_move) for k, df in data.items()]
    build_end = (pd.Timestamp(HOLDOUT_START) - pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    out: dict = {"generated_at": datetime.now(UTC).isoformat(), "spec": SPEC, "spec_hash": spec_hash(),
                 "cost_per_side": a.cost_per_side, "data_quality": dq, "periods": {}}
    for label, (s, e) in {"build": (None, build_end), "holdout": (HOLDOUT_START, None)}.items():
        r1 = run(data, a.cost_per_side, s, e)
        r2 = run(data, 2 * a.cost_per_side, s, e)
        out["periods"][label] = {
            "strategy_1x_cost": r1["metrics"], "strategy_2x_cost": r2["metrics"],
            "buy_hold_equal_weight": bench(data, s, e), "buy_hold_btc": bench(data, s, e, "BTCUSDT")}
        if label == "build":
            monthly = (1 + r1["daily"]).groupby(r1["daily"].index.tz_localize(None).to_period("M")).prod() - 1
            p5 = float(np.percentile(monthly, 5))
            out["kill_switch_suggestion"] = {
                "worst_5pct_month_return_pct": round(p5 * 100, 2),
                "worst_month_return_pct": round(float(monthly.min()) * 100, 2),
                "monthly_loss_limit_pct": round(max(5.0, -p5 * 100), 1),
                "note": "Trip when the trailing 30-day loss exceeds the backtest's worst 5% of months."}

    # Holdout lock: record the first look; flag contamination if the spec changed after that.
    lock = {}
    try:
        lock = json.loads(LOCK.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    if not lock:
        lock = {"first_viewed_at": out["generated_at"], "spec_hash": spec_hash(), "views": 0}
    lock["views"] = int(lock.get("views", 0)) + 1
    lock["last_viewed_at"] = out["generated_at"]
    contaminated = lock["spec_hash"] != spec_hash()
    lock["contaminated"] = bool(lock.get("contaminated")) or contaminated
    LOCK.write_text(json.dumps(lock, indent=2), encoding="utf-8")
    out["holdout_lock"] = lock

    h = out["periods"]["holdout"]
    s1, s2, bh = h["strategy_1x_cost"], h["strategy_2x_cost"], h["buy_hold_equal_weight"]
    verdict = []
    if lock["contaminated"]:
        verdict.append("HOLDOUT CONTAMINATED: the spec changed after the holdout was first viewed - results are not out-of-sample.")
    if s2.get("cagr_pct", -1) <= 0:
        verdict.append("Fails at 2x costs in the holdout.")
    if s1.get("cagr_pct", 0) > bh.get("cagr_pct", 0) and s1.get("max_drawdown_pct", -100) > bh.get("max_drawdown_pct", 0):
        verdict.append("Beats buy-and-hold on both return and drawdown - re-check costs and look-ahead before trusting it.")
    elif s1.get("max_drawdown_pct", -100) > bh.get("max_drawdown_pct", 0) and s1.get("cagr_pct", 0) > 0:
        verdict.append("Lower drawdown than buy-and-hold with positive return.")
    elif s1.get("cagr_pct", 0) <= 0:
        verdict.append("Loses money in the holdout - drop or re-think (do not tune on these years).")
    out["verdict"] = verdict or ["Mixed: check the table."]

    OUT_JSON.write_text(json.dumps(out, indent=2, default=str), encoding="utf-8")
    OUT_MD.write_text(render_md(out), encoding="utf-8")
    print(render_md(out))


def render_md(o: dict) -> str:
    L = [f"# Backtest discipline - {o['spec']['strategy']}", "",
         f"Generated {o['generated_at']} | spec hash `{o['spec_hash']}` | cost {o['cost_per_side'] * 100:.2f}%/side "
         f"(2x run: {o['cost_per_side'] * 200:.2f}%) | holdout from {HOLDOUT_START}", ""]
    L += ["## Verdict", *[f"- {v}" for v in o["verdict"]], ""]
    cols = ["cagr_pct", "max_drawdown_pct", "worst_year", "worst_year_pct", "time_in_market_pct", "trades",
            "win_rate_pct", "avg_trade_pct", "profit_factor", "sharpe"]
    for per, rows in o["periods"].items():
        L += [f"## {per.title()} period", "", "| | " + " | ".join(cols) + " |", "|---" * (len(cols) + 1) + "|"]
        for name, m in rows.items():
            L.append(f"| {name} | " + " | ".join("" if m.get(c) is None else str(m.get(c)) for c in cols) + " |")
        L.append("")
    k = o.get("kill_switch_suggestion", {})
    L += ["## Kill-switch suggestion",
          f"Worst 5% of months: {k.get('worst_5pct_month_return_pct')}% (worst month {k.get('worst_month_return_pct')}%) "
          f"-> monthly loss limit **{k.get('monthly_loss_limit_pct')}%**.", ""]
    L += ["## Data quality", "", "| coin | first | last | days | missing | dups | zero | bad OHLC | big moves | status |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for q in o["data_quality"]:
        L.append(f"| {q['coin']} | {q['first']} | {q['last']} | {q['days']} | {q['missing_days']} | {q['duplicates']} | "
                 f"{q['zero_prices']} | {q['broken_ohlc']} | {len(q['big_moves'])} | {q['status']} |")
    lk = o["holdout_lock"]
    L += ["", f"Holdout first viewed {lk['first_viewed_at']}, views {lk['views']}, contaminated: {lk['contaminated']}."]
    return "\n".join(L) + "\n"


if __name__ == "__main__":
    main()
