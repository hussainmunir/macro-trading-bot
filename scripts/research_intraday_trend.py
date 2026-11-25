"""Two questions, answered on FULL history (2018 -> now, bull and bear years), 10 coins, real costs.

A. Is the live multi-timeframe pattern lane (agents/mtf_pattern_strategy.py: five SHORT-only candle
   patterns, 2xATR stop / 4xATR target / 24-bar horizon) an edge, or just "being short in a bear
   market"?  The exact live detector is replayed on 1h and 4h bars (10 coins) and on BTC 5m/15m,
   and compared with a RANDOM short using the same exits in the same period.

B. Does the one rule family that survived on daily bars (symmetric long/short trend following)
   also survive on faster bars (1h / 4h), which would trade more often?  Always-in SMA crosses and
   time-series momentum, net of the round-trip cost per trade, walk-forward:
   discover 2018-2022, validate 2023-2024, final 2025-now.

Bar for adoption (same as every other setup in this bot): PF > 1.2, n >= 30, in every period, with
most coins profitable.  Output: data/research/intraday_trend.json
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from trading_platform.agents.mtf_pattern_strategy import OHLCVBar, detect_closed_bar_pattern  # noqa: E402

R = ROOT / "data" / "research"
SRC = R / "klines_1h_full"
COST = float(os.environ.get("IT_COST", 2 * (0.0010 + 0.0003)))  # 0.26% round trip, the bot's standing assumption
PERIODS = {"discover": ("2018-01-01", "2022-12-31"), "validate": ("2023-01-01", "2024-12-31"), "final": ("2025-01-01", "2030-01-01")}


def load_1h() -> dict[str, pd.DataFrame]:
    out = {}
    for f in sorted(SRC.glob("*.json")):
        a = np.array(json.load(open(f)), dtype=float)
        df = pd.DataFrame(a[:, :6], columns=["t", "o", "h", "l", "c", "v"])
        df["ts"] = pd.to_datetime(df["t"], unit="ms", utc=True)
        out[f.stem] = df.drop_duplicates("ts").set_index("ts").sort_index()
    return out


def resample(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    g = df.resample(rule, label="left", closed="left")
    out = pd.DataFrame({"o": g["o"].first(), "h": g["h"].max(), "l": g["l"].min(), "c": g["c"].last(), "v": g["v"].sum()})
    return out.dropna()


def period_of(ts: pd.Timestamp) -> str | None:
    for name, (a, b) in PERIODS.items():
        if pd.Timestamp(a, tz="UTC") <= ts <= pd.Timestamp(b, tz="UTC"):
            return name
    return None


def stats(nets: np.ndarray) -> dict:
    if len(nets) == 0:
        return {"n": 0, "pf": 0.0, "mean": 0.0, "wr": 0.0, "total": 0.0}
    w, l = nets[nets > 0].sum(), -nets[nets < 0].sum()
    return {"n": int(len(nets)), "pf": float(w / l) if l > 0 else 99.0, "mean": float(nets.mean()),
            "wr": float((nets > 0).mean()), "total": float(nets.sum())}


# ---------------------------------------------------------------- A. live pattern lane vs random short

def short_exit(h: np.ndarray, l: np.ndarray, c: np.ndarray, i: int, risk: float, tp_dist: float, horizon: int = 24) -> tuple[float, int]:
    """Short at close[i]; stop first if a bar touches both. Returns (net return, exit index)."""
    entry = c[i]
    sl, tp = entry + risk, entry - tp_dist
    end = min(len(c) - 1, i + horizon)
    for j in range(i + 1, end + 1):
        if h[j] >= sl:
            return (entry - sl) / entry - COST, j
        if l[j] <= tp:
            return (entry - tp) / entry - COST, j
    return (entry - c[end]) / entry - COST, end


def wilder_atr(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int = 14) -> np.ndarray:
    pc = np.roll(c, 1)
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    tr[0] = h[0] - l[0]
    atr = np.full(len(c), np.nan)
    atr[period - 1] = tr[:period].mean()
    for i in range(period, len(c)):
        atr[i] = (atr[i - 1] * (period - 1) + tr[i]) / period
    return atr


def pattern_lane(df: pd.DataFrame, tf: str, window: int = 120) -> tuple[list[tuple], list[tuple]]:
    """Replay the live detector bar by bar (one position at a time) + a random-short benchmark."""
    o, h, l, c, v = (df[k].to_numpy() for k in "ohlcv")
    ts = df.index
    bars = [OHLCVBar(ts=int(ts[i].timestamp()), open=o[i], high=h[i], low=l[i], close=c[i], volume=v[i]) for i in range(len(df))]
    sig: list[tuple] = []
    busy_until = -1
    for i in range(window, len(df) - 1):
        if i <= busy_until:
            continue
        m = detect_closed_bar_pattern(bars[i - window + 1: i + 1], timeframe=tf, current_price=c[i])
        if m is None:
            continue
        net, j = short_exit(h, l, c, i, m.stop_loss - c[i], c[i] - m.take_profit)
        sig.append((ts[i], m.setup_name, net))
        busy_until = j
    atr = wilder_atr(h, l, c)
    rnd: list[tuple] = []
    for i in range(window, len(df) - 25, 5):  # every 5th bar: same exits, no signal
        risk = max(2.0 * atr[i], 0.008 * c[i])
        tpd = max(4.0 * atr[i], 0.015 * c[i])
        net, _ = short_exit(h, l, c, i, risk, tpd)
        rnd.append((ts[i], net))
    return sig, rnd


def part_a(data: dict[str, pd.DataFrame]) -> dict:
    out: dict = {}
    frames: dict[str, dict[str, pd.DataFrame]] = {"1h": data, "4h": {k: resample(d, "4h") for k, d in data.items()}}
    btc5 = R / "btc_5m_5y.csv"
    if btc5.exists():
        raw = pd.read_csv(btc5)
        cols = {x.lower(): x for x in raw.columns}
        tcol = cols.get("open_time") or cols.get("t") or cols.get("timestamp") or raw.columns[0]
        t = raw[tcol]
        idx = pd.to_datetime(t, unit="ms", utc=True) if np.issubdtype(t.dtype, np.number) else pd.to_datetime(t, utc=True)
        pick = lambda *names: next(raw[cols[n]] for n in names if n in cols)
        b = pd.DataFrame({"o": pick("open", "o").to_numpy(float), "h": pick("high", "h").to_numpy(float), "l": pick("low", "l").to_numpy(float),
                          "c": pick("close", "c").to_numpy(float), "v": pick("volume", "v").to_numpy(float)}, index=idx).sort_index()
        frames["5m"] = {"BTCUSDT": b}
        frames["15m"] = {"BTCUSDT": resample(b, "15min")}
    for tf, coins in frames.items():
        sig_all, rnd_all = [], []
        for sym, df in coins.items():
            s, r = pattern_lane(df, tf)
            sig_all += [(sym, *x) for x in s]
            rnd_all += r
        row: dict = {"coins": len(coins)}
        for per in PERIODS:
            sn = np.array([x[3] for x in sig_all if period_of(x[1]) == per])
            rn = np.array([x[1] for x in rnd_all if period_of(x[0]) == per])
            st, rt = stats(sn), stats(rn)
            se = np.sqrt(sn.var(ddof=1) / len(sn) + rn.var(ddof=1) / len(rn)) if len(sn) > 2 and len(rn) > 2 else np.nan
            row[per] = {"pattern": st, "random_short": rt, "edge_over_random": float(st["mean"] - rt["mean"]),
                        "t_edge": float((st["mean"] - rt["mean"]) / se) if se and se > 0 else 0.0}
        by_setup: dict = {}
        for name in sorted({x[2] for x in sig_all}):
            by_setup[name] = {per: stats(np.array([x[3] for x in sig_all if x[2] == name and period_of(x[1]) == per])) for per in PERIODS}
        row["by_setup"] = by_setup
        out[tf] = row
        print(f"\n[A] pattern lane on {tf} ({len(coins)} coin(s)), cost {COST * 100:.2f}%")
        for per in PERIODS:
            p, q = row[per]["pattern"], row[per]["random_short"]
            print(f"  {per:8s} pattern n={p['n']:5d} wr={p['wr']:.2f} pf={p['pf']:.2f} mean={p['mean'] * 100:+.3f}%"
                  f" | random short n={q['n']:6d} wr={q['wr']:.2f} pf={q['pf']:.2f} mean={q['mean'] * 100:+.3f}%"
                  f" | edge {row[per]['edge_over_random'] * 100:+.3f}% (t={row[per]['t_edge']:+.1f})")
    return out


# ---------------------------------------------------------------- B. symmetric trend on fast bars

def positions(df: pd.DataFrame, rule: str) -> np.ndarray:
    c = df["c"]
    kind, *p = rule.split("_")
    if kind == "macross":
        d = c.rolling(int(p[0])).mean() - c.rolling(int(p[1])).mean()
        return np.sign(d).fillna(0).to_numpy()
    if kind == "tsmom":
        return np.sign(c.pct_change(int(p[0]))).fillna(0).to_numpy()
    raise ValueError(rule)


def trades(pos: np.ndarray, c: np.ndarray, ts: pd.DatetimeIndex) -> pd.DataFrame:
    """Signal on the close of bar i is filled at that close; held until the signal changes."""
    chg = np.flatnonzero(np.diff(pos) != 0) + 1
    idx = np.concatenate(([0], chg, [len(pos) - 1]))
    rows = []
    for a, b in zip(idx[:-1], idx[1:]):
        side = pos[a]
        if side == 0 or b <= a:
            continue
        rows.append((ts[a], side, side * (c[b] - c[a]) / c[a] - COST, b - a))
    return pd.DataFrame(rows, columns=["entry", "side", "net", "bars"])


def part_b(data: dict[str, pd.DataFrame]) -> dict:
    grids = {
        "4h": ["macross_10_50", "macross_20_100", "macross_5_20", "macross_30_150", "tsmom_30", "tsmom_60", "tsmom_120", "tsmom_180"],
        "1h": ["macross_24_120", "macross_48_240", "macross_12_48", "tsmom_24", "tsmom_72", "tsmom_168"],
        "1d": ["macross_10_50"],  # reference: the already-accepted daily rule, rebuilt from the same 1h data
    }
    res_rule = {"4h": "4h", "1h": None, "1d": "1D"}
    results = []
    for tf, rules in grids.items():
        frames = {k: (resample(d, res_rule[tf]) if res_rule[tf] else d) for k, d in data.items()}
        for rule in rules:
            row: dict = {"tf": tf, "rule": rule}
            per_coin = {k: trades(positions(df, rule), df["c"].to_numpy(), df.index) for k, df in frames.items()}
            for per, (a, b) in PERIODS.items():
                pooled, coin_pf = [], []
                for k, tr in per_coin.items():
                    t = tr[(tr.entry >= pd.Timestamp(a, tz="UTC")) & (tr.entry <= pd.Timestamp(b, tz="UTC"))]
                    pooled.append(t)
                    if len(t) >= 5:
                        coin_pf.append(stats(t.net.to_numpy())["pf"])
                allt = pd.concat(pooled)
                s = stats(allt.net.to_numpy())
                s["coins_pf_gt1"] = float(np.mean([x > 1 for x in coin_pf])) if coin_pf else 0.0
                s["avg_hold_bars"] = float(allt.bars.mean()) if len(allt) else 0.0
                for side, nm in ((1, "long"), (-1, "short")):
                    s[nm] = stats(allt.net[allt.side == side].to_numpy())
                row[per] = s
            row["passes"] = all(row[p]["n"] >= 30 and row[p]["pf"] > 1.2 and row[p]["coins_pf_gt1"] >= 0.6 for p in PERIODS)
            results.append(row)
    print(f"\n[B] symmetric trend rules, cost {COST * 100:.2f}% per round trip")
    fmt = lambda s: f"n={s['n']:5d} pf={s['pf']:.2f} mean={s['mean'] * 100:+.2f}% wr={s['wr']:.2f} coins>1={s['coins_pf_gt1']:.1f} L{s['long']['pf']:.2f}/S{s['short']['pf']:.2f}"
    for r in results:
        print(f"  {r['tf']:3s} {r['rule']:15s} {'PASS' if r['passes'] else '    '} | D {fmt(r['discover'])} | V {fmt(r['validate'])} | F {fmt(r['final'])}")
    return {"results": results, "passed": [f"{r['tf']}:{r['rule']}" for r in results if r["passes"]]}


def main() -> None:
    data = load_1h()
    print("coins", {k: (len(v), str(v.index[0].date())) for k, v in data.items()})
    which = os.environ.get("IT_PART", "AB")
    out: dict = {"cost": COST, "periods": PERIODS}
    if "B" in which:
        out["trend"] = part_b(data)
    if "A" in which:
        out["pattern_lane"] = part_a(data)
    name = "intraday_trend.json" if which == "AB" else f"intraday_trend_{which}.json"
    (R / name).write_text(json.dumps(out, indent=1, default=float))


if __name__ == "__main__":
    main()
