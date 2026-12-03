"""Backtest the trading-ebook concepts the bot did not have yet, on real Binance candles, before wiring any in.

Concepts (source in brackets):
  A  Asian-range sweep reversal          [XAUUSD scalping playbook, ICT Judas swing / Power of Three]
  B  Failed breakout of prior-day H/L    [XAUUSD scalping playbook]
  C  Turtle Soup (20-bar false break)    [ICT concepts guide, notion 12]
  D  CHoCH + OTE pullback (62-79%)       [ICT notions 05/18, Trading Hub SMC entry schemes]
  E  Donchian ensemble trend, daily      [Concretum "Catching Crypto Trends"]
Each trade pays 0.12% round trip (taker fees + slippage). The first 60% of history is in-sample, the last 40%
out-of-sample; a concept only counts if both halves are positive.

Usage: python scripts/research_ebook_concepts.py [days=365]
"""
from __future__ import annotations

import json
import sys
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path

COST = float(__import__("os").environ.get("RESEARCH_COST", "0.0012"))
SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "PAXGUSDT"]
CACHE = Path("data/research_cache")


def klines(sym: str, interval: str, days: int) -> list[tuple[int, float, float, float, float]]:
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{sym}_{interval}_{days}.json"
    if f.exists() and time.time() - f.stat().st_mtime < 86400:
        return [tuple(x) for x in json.loads(f.read_text())]
    step = {"5m": 300, "15m": 900, "1h": 3600, "1d": 86400}[interval] * 1000
    end = int(time.time() * 1000)
    start = end - days * 86400 * 1000
    out: list = []
    while start < end:
        url = f"https://api.binance.com/api/v3/klines?symbol={sym}&interval={interval}&startTime={start}&limit=1000"
        rows = json.load(urllib.request.urlopen(url, timeout=20))
        if not rows:
            break
        out += [(int(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[4])) for r in rows]
        start = int(rows[-1][0]) + step
    out = out[:-1]  # drop the forming bar
    f.write_text(json.dumps(out))
    return out


def atr(bars, i, n=14):
    s = 0.0
    for k in range(i - n + 1, i + 1):
        s += max(bars[k][2] - bars[k][3], abs(bars[k][2] - bars[k - 1][4]), abs(bars[k][3] - bars[k - 1][4]))
    return s / n


def simulate(bars, i, direction, entry, stop, target, max_bars):
    """Walk forward from bar i+1; stop first if both touched in one bar. Returns R net of costs."""
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    cost_r = COST * entry / risk
    for k in range(i + 1, min(len(bars), i + 1 + max_bars)):
        _, _, h, l, c = bars[k]
        if direction == 1:
            if l <= stop:
                return -1.0 - cost_r
            if h >= target:
                return (target - entry) / risk - cost_r
        else:
            if h >= stop:
                return -1.0 - cost_r
            if l <= target:
                return (entry - target) / risk - cost_r
    last = bars[min(len(bars), i + max_bars) - 1][4]
    return direction * (last - entry) / risk - cost_r


def hour(ts):
    return datetime.fromtimestamp(ts / 1000, UTC).hour


def day(ts):
    return datetime.fromtimestamp(ts / 1000, UTC).date()


# ---------------------------------------------------------------- A: Asian range sweep reversal (15m)
def concept_a(bars):
    trades, by_day = [], {}
    for i, b in enumerate(bars):
        by_day.setdefault(day(b[0]), []).append(i)
    for d, idx in by_day.items():
        asia = [i for i in idx if hour(bars[i][0]) < 7]
        if len(asia) < 24:
            continue
        hi, lo = max(bars[i][2] for i in asia), min(bars[i][3] for i in asia)
        done = False
        for i in idx:
            if done or not (7 <= hour(bars[i][0]) < 12) or i + 1 >= len(bars):
                continue
            o, h, l, c = bars[i][1:]
            nxt = bars[i + 1]
            if h > hi and c < hi and nxt[4] < l:          # swept the high, closed back in, next bar breaks the sweep bar low
                stop = h + 0.1 * atr(bars, i)
                entry = nxt[4]
                if (entry - lo) / (stop - entry) >= 1.0:
                    trades.append((bars[i][0], simulate(bars, i + 1, -1, entry, stop, lo, 40)))
                    done = True
            elif l < lo and c > lo and nxt[4] > h:
                stop = l - 0.1 * atr(bars, i)
                entry = nxt[4]
                if (hi - entry) / (entry - stop) >= 1.0:
                    trades.append((bars[i][0], simulate(bars, i + 1, 1, entry, stop, hi, 40)))
                    done = True
    return trades


# ---------------------------------------------------------------- B: failed breakout of prior-day high/low (15m)
def concept_b(bars):
    trades, by_day = [], {}
    for i, b in enumerate(bars):
        by_day.setdefault(day(b[0]), []).append(i)
    days = sorted(by_day)
    for p, d in zip(days, days[1:]):
        pi = by_day[p]
        pdh, pdl = max(bars[i][2] for i in pi), min(bars[i][3] for i in pi)
        rng, mid = pdh - pdl, (pdh + pdl) / 2
        done = False
        idx = by_day[d]
        for j, i in enumerate(idx):
            if done or not (7 <= hour(bars[i][0]) < 16):
                continue
            h, l = bars[i][2], bars[i][3]
            for side in (1, -1):
                lvl = pdh if side == 1 else pdl
                broke = h > lvl if side == 1 else l < lvl
                if not broke or done:
                    continue
                ext = (h - pdh) if side == 1 else (pdl - l)
                if ext > rng / 3:
                    continue
                for k in idx[j:j + 3]:                    # close back inside within 2 more bars
                    if (side == 1 and bars[k][4] < lvl) or (side == -1 and bars[k][4] > lvl):
                        extreme = max(bars[m][2] for m in idx[j:idx.index(k) + 1]) if side == 1 else min(bars[m][3] for m in idx[j:idx.index(k) + 1])
                        entry = bars[k][4]
                        stop = extreme + side * 0.1 * atr(bars, k)
                        if abs(entry - mid) / abs(stop - entry) >= 1.0:
                            trades.append((bars[k][0], simulate(bars, k, -side, entry, stop, mid, 40)))
                            done = True
                        break
    return trades


# ---------------------------------------------------------------- C: Turtle Soup on 1h
def concept_c(bars, n=20):
    trades = []
    for i in range(n + 5, len(bars) - 1):
        prior = bars[i - n:i]
        lo_i = min(range(len(prior)), key=lambda k: prior[k][3])
        hi_i = max(range(len(prior)), key=lambda k: prior[k][2])
        lo, hi = prior[lo_i][3], prior[hi_i][2]
        o, h, l, c = bars[i][1:]
        a = atr(bars, i)
        if l < lo and c > lo and lo_i <= n - 4:
            stop = l - 0.1 * a
            trades.append((bars[i][0], simulate(bars, i, 1, c, stop, c + 2 * (c - stop), 48)))
        elif h > hi and c < hi and hi_i <= n - 4:
            stop = h + 0.1 * a
            trades.append((bars[i][0], simulate(bars, i, -1, c, stop, c - 2 * (stop - c), 48)))
    return trades


# ---------------------------------------------------------------- D: CHoCH + OTE pullback (1h bias, 15m legs)
def swings(bars, k=2):
    hs, ls = [], []
    for i in range(k, len(bars) - k):
        if all(bars[i][2] >= bars[j][2] for j in range(i - k, i + k + 1)):
            hs.append(i)
        if all(bars[i][3] <= bars[j][3] for j in range(i - k, i + k + 1)):
            ls.append(i)
    return hs, ls


def concept_d(bars):
    trades = []
    hs, ls = swings(bars, 3)
    hs_set, ls_set = set(hs), set(ls)
    last_h = last_l = None
    prev_h = prev_l = None
    trend = 0
    i = 0
    while i < len(bars) - 1:
        # a swing is only known 3 bars later (no look-ahead)
        if i - 3 in hs_set:
            prev_h, last_h = last_h, i - 3
        if i - 3 in ls_set:
            prev_l, last_l = last_l, i - 3
        c = bars[i][4]
        if last_l is not None and trend >= 0 and prev_l is not None and c < bars[last_l][3] and trend == 1:
            trend = -1                                    # CHoCH down
        elif last_h is not None and trend <= 0 and prev_h is not None and c > bars[last_h][2] and trend == -1:
            trend = 1                                     # CHoCH up
        elif trend == 0 and last_h and last_l:
            trend = 1 if c > bars[last_h][2] else (-1 if c < bars[last_l][3] else 0)
        # OTE on the latest impulse leg in the trend direction
        if trend == 1 and last_l is not None and last_h is not None and last_h > last_l and i - last_h <= 12:
            lo, hi = bars[last_l][3], bars[last_h][2]
            entry = hi - 0.705 * (hi - lo)
            stop = lo - 0.1 * atr(bars, i)
            if bars[i][3] <= entry < bars[i][1] and hi - entry > 0 and entry > stop:
                trades.append((bars[i][0], simulate(bars, i, 1, entry, stop, hi, 64)))
                i += 4
                continue
        if trend == -1 and last_l is not None and last_h is not None and last_l > last_h and i - last_l <= 12:
            hi, lo = bars[last_h][2], bars[last_l][3]
            entry = lo + 0.705 * (hi - lo)
            stop = hi + 0.1 * atr(bars, i)
            if bars[i][2] >= entry > bars[i][1] and entry - lo > 0 and stop > entry:
                trades.append((bars[i][0], simulate(bars, i, -1, entry, stop, lo, 64)))
                i += 4
                continue
        i += 1
    return trades


# ---------------------------------------------------------------- E: Donchian ensemble (daily, long-only, per paper)
def concept_e(bars, windows=(5, 10, 20, 30, 60, 90, 150, 250, 360)):
    """Daily returns of the equal-weight ensemble; reported as per-trade R is not meaningful, so returns Sharpe."""
    closes = [b[4] for b in bars]
    rets = [0.0] + [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))]
    n = len(closes)
    w_tot = [0.0] * n
    for win in windows:
        pos, stop = 0, 0.0
        for t in range(win, n):
            hi = max(closes[t - win + 1:t + 1])
            lo = min(closes[t - win + 1:t + 1])
            mid = (hi + lo) / 2
            if pos == 0 and closes[t] >= hi:
                pos, stop = 1, mid
            elif pos == 1:
                stop = max(stop, mid)
                if closes[t] <= stop:
                    pos = 0
            w_tot[t] += pos / len(windows)
    pnl = [w_tot[t - 1] * rets[t] - abs(w_tot[t - 1] - w_tot[t - 2]) * COST / 2 for t in range(2, n)]
    return pnl


def stats(rs):
    rs = [r for r in rs if r is not None]
    if not rs:
        return "n=0"
    w = [r for r in rs if r > 0]
    gl = -sum(r for r in rs if r <= 0)
    pf = sum(w) / gl if gl > 0 else float("inf")
    return f"n={len(rs):4d} win={len(w) / len(rs) * 100:5.1f}% avgR={sum(rs) / len(rs):+.3f} PF={pf:.2f}"


def split(trades, cut_ts):
    return [r for t, r in trades if t < cut_ts], [r for t, r in trades if t >= cut_ts]


def main() -> None:
    days = int(sys.argv[1]) if len(sys.argv) > 1 else 365
    report: dict = {}
    for name, fn, tf in (("A_asian_sweep", concept_a, "15m"), ("B_failed_breakout", concept_b, "15m"),
                         ("C_turtle_soup_1h", concept_c, "1h"), ("D_choch_ote_15m", concept_d, "15m")):
        allis, alloos = [], []
        print(f"\n== {name} ({tf}, {days}d)")
        for sym in SYMBOLS:
            bars = klines(sym, tf, days)
            cut = bars[int(len(bars) * 0.6)][0]
            tr = fn(bars)
            i_s, o_s = split(tr, cut)
            allis += i_s
            alloos += o_s
            print(f"  {sym:9s} IS {stats(i_s)} | OOS {stats(o_s)}")
        print(f"  {'ALL':9s} IS {stats(allis)} | OOS {stats(alloos)}")
        report[name] = {"is": stats(allis), "oos": stats(alloos),
                        "is_avg": sum(r for r in allis if r is not None) / max(1, len(allis)),
                        "oos_avg": sum(r for r in alloos if r is not None) / max(1, len(alloos))}
    print("\n== E_donchian_ensemble (daily, 1500d) vs buy&hold vs SMA10/50 long-only")
    for sym in SYMBOLS[:5]:
        bars = klines(sym, "1d", 1500)
        pnl = concept_e(bars)
        cut = int(len(pnl) * 0.6)
        def sh(x):
            m = sum(x) / len(x)
            sd = (sum((v - m) ** 2 for v in x) / len(x)) ** 0.5
            return m / sd * (365 ** 0.5) if sd > 0 else 0.0
        closes = [b[4] for b in bars]
        bh = [closes[i] / closes[i - 1] - 1 for i in range(2, len(closes))]
        print(f"  {sym:9s} ensemble Sharpe IS {sh(pnl[:cut]):+.2f} OOS {sh(pnl[cut:]):+.2f} | buy&hold IS {sh(bh[:cut]):+.2f} OOS {sh(bh[cut:]):+.2f}")
    Path("data/ebook_concepts_report.json").write_text(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
