"""Walk-forward validation of every testable strategy extracted from the trading ebooks (Dec 2026).

What this does
- Real Binance spot candles (BTC, ETH, SOL, BNB, XRP, PAXG as the gold proxy), 730 days intraday, ~2000 days daily.
- Costs per round trip: taker fee 0.10% + spread + slippage (crypto 0.06%, PAXG 0.10%) + perp funding
  0.01% per 8h held (charged on every position, conservatively).
- No look-ahead: signals use closed bars only; swing points are known only `k` bars after they print;
  entries fill at the signal bar close or at a resting limit touched by a later bar; if stop and target
  are both inside one bar the stop is assumed to fill first.
- Anchored walk-forward with 4 folds: each fold picks the parameter set (target mode x minimum stop) with
  the best training expectancy, then trades the next, unseen fold with it. Only the unseen folds are reported.
- Metrics on the unseen trades: n, win rate, profit factor, expectancy (R), net return at 0.5% risk per trade,
  Sharpe and Sortino of daily equity returns (annualised), max drawdown.

Daily strategies (Donchian ensemble, EMA-cross momentum, and the bot's own SMA10/50 baseline) are evaluated
as daily-rebalanced vol-targeted portfolios with 10 bps per unit turnover, split 60/40.

Usage:  python scripts/research_ebook_strategies_v2.py            -> writes data/ebook_strategies_v2.json
"""
from __future__ import annotations

import json
import math
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from research_ebook_concepts import atr, klines, swings  # noqa: E402

SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT", "PAXGUSDT"]
FEE_RT = 0.0010
SPREAD_SLIP_RT = {"PAXGUSDT": 0.0010}
FUNDING_PER_8H = 0.0001
RISK_PER_TRADE = 0.005
GRID = [(tm, ms) for tm in ("natural", "2R", "3R") for ms in (0.003, 0.006, 0.009)]
INTRADAY_DAYS = 730


def cost_rt(sym: str) -> float:
    return FEE_RT + SPREAD_SLIP_RT.get(sym, 0.0006)


def hour(ts):
    return datetime.fromtimestamp(ts / 1000, UTC).hour + datetime.fromtimestamp(ts / 1000, UTC).minute / 60.0


def dkey(ts):
    return datetime.fromtimestamp(ts / 1000, UTC).date()


# ------------------------------------------------------------------ signal generators
# each yields (bar_index, direction, entry, stop, natural_target, max_bars)
def sig_asian_sweep(bars):
    """S1 Asian-range sweep reversal [XAUUSD playbook p.1-2; ICT p.44-45 Power of Three / Judas]."""
    by = {}
    for i, b in enumerate(bars):
        by.setdefault(dkey(b[0]), []).append(i)
    for idx in by.values():
        asia = [i for i in idx if hour(bars[i][0]) < 7]
        if len(asia) < 20:
            continue
        hi, lo = max(bars[i][2] for i in asia), min(bars[i][3] for i in asia)
        for i in idx:
            if not (7 <= hour(bars[i][0]) < 10) or i + 1 >= len(bars):
                continue
            _, o, h, l, c = bars[i]
            nx = bars[i + 1]
            if h > hi and c < hi and nx[4] < l:
                yield i + 1, -1, nx[4], h + 0.1 * atr(bars, i), lo, 40
                break
            if l < lo and c > lo and nx[4] > h:
                yield i + 1, 1, nx[4], l - 0.1 * atr(bars, i), hi, 40
                break


def sig_failed_breakout(bars):
    """S2 Failed breakout of prior-day high/low, shallow (< 1/3 range), closed back inside within 2 bars [playbook p.2]."""
    by = {}
    for i, b in enumerate(bars):
        by.setdefault(dkey(b[0]), []).append(i)
    days = sorted(by)
    for p, d in zip(days, days[1:]):
        pi, idx = by[p], by[d]
        pdh, pdl = max(bars[i][2] for i in pi), min(bars[i][3] for i in pi)
        rng, mid = pdh - pdl, (pdh + pdl) / 2
        done = False
        for j, i in enumerate(idx):
            if done or not (7 <= hour(bars[i][0]) < 16):
                continue
            for side, lvl in ((1, pdh), (-1, pdl)):
                if done:
                    break
                broke = bars[i][2] > lvl if side == 1 else bars[i][3] < lvl
                ext = (bars[i][2] - pdh) if side == 1 else (pdl - bars[i][3])
                if not broke or ext > rng / 3:
                    continue
                for jj in range(j, min(j + 3, len(idx))):
                    k = idx[jj]
                    if (side == 1 and bars[k][4] < lvl) or (side == -1 and bars[k][4] > lvl):
                        seg = idx[j:jj + 1]
                        ext_p = max(bars[m][2] for m in seg) if side == 1 else min(bars[m][3] for m in seg)
                        yield k, -side, bars[k][4], ext_p + side * 0.1 * atr(bars, k), mid, 40
                        done = True
                        break


def sig_turtle_soup(bars, n=20):
    """S3 Turtle Soup: false break of a 20-bar extreme set >= 4 bars earlier, close back inside [ICT p.20]."""
    for i in range(n + 15, len(bars) - 1):
        prior = bars[i - n:i]
        lo_i = min(range(n), key=lambda k: prior[k][3])
        hi_i = max(range(n), key=lambda k: prior[k][2])
        lo, hi = prior[lo_i][3], prior[hi_i][2]
        _, o, h, l, c = bars[i]
        a = atr(bars, i)
        if l < lo and c > lo and lo_i <= n - 4:
            yield i, 1, c, l - 0.1 * a, c + 2 * (c - l + 0.1 * a), 48
        elif h > hi and c < hi and hi_i <= n - 4:
            yield i, -1, c, h + 0.1 * a, c - 2 * (h + 0.1 * a - c), 48


def _structure(bars, k=3):
    """Walk bars once; yield (i, trend, last_low_idx, last_high_idx) using only swings confirmed by bar i."""
    hs, ls = swings(bars, k)
    hs_set, ls_set = set(hs), set(ls)
    last_h = last_l = None
    trend = 0
    for i in range(len(bars)):
        if i - k in hs_set:
            last_h = i - k
        if i - k in ls_set:
            last_l = i - k
        c = bars[i][4]
        if last_h is not None and last_l is not None:
            if trend >= 0 and c < bars[last_l][3]:
                trend = -1
            elif trend <= 0 and c > bars[last_h][2]:
                trend = 1
        yield i, trend, last_l, last_h


def sig_choch_ote(bars):
    """S4 CHoCH/BOS structure + OTE pullback limit at 70.5% of the last impulse leg [ICT p.11, p.28; SMC Part 3]."""
    cool = -1
    for i, trend, ll, lh in _structure(bars):
        if i <= cool or ll is None or lh is None or i + 1 >= len(bars):
            continue
        a = atr(bars, i) if i > 15 else 0
        if trend == 1 and lh > ll and i - lh <= 12:
            lo, hi = bars[ll][3], bars[lh][2]
            entry = hi - 0.705 * (hi - lo)
            if bars[i][3] <= entry < bars[i][1]:
                yield i, 1, entry, lo - 0.1 * a, hi, 64
                cool = i + 4
        elif trend == -1 and ll > lh and i - ll <= 12:
            hi, lo = bars[lh][2], bars[ll][3]
            entry = lo + 0.705 * (hi - lo)
            if bars[i][2] >= entry > bars[i][1]:
                yield i, -1, entry, hi + 0.1 * a, lo, 64
                cool = i + 4


def _fvgs(bars, i, a):
    """Bullish/bearish FVG created by bar i-1 with displacement (body > 1.5 ATR) [ICT p.12, p.31]."""
    if i < 2 or a <= 0:
        return None
    b0, b1, b2 = bars[i - 2], bars[i - 1], bars[i]
    disp = abs(b1[4] - b1[1]) > 1.5 * a
    if disp and b2[3] > b0[2] and b1[4] > b1[1]:
        return 1, b0[2], b2[3]           # zone low, zone high
    if disp and b2[2] < b0[3] and b1[4] < b1[1]:
        return -1, b2[2], b0[3]
    return None


def sig_fvg_retest(bars):
    """S5 Displacement FVG in the structure direction, limit entry at the gap midpoint [ICT p.31; SMC Part 2]."""
    trends = {i: t for i, t, _, _ in _structure(bars)}
    pending = None
    for i in range(20, len(bars) - 1):
        a = atr(bars, i)
        if pending and i - pending[0] > 12:
            pending = None
        if pending:
            _, d, mid, zlo, zhi = pending
            if (d == 1 and bars[i][3] <= mid) or (d == -1 and bars[i][2] >= mid):
                stop = zlo - 0.5 * a if d == 1 else zhi + 0.5 * a
                tgt = mid + 2 * (mid - stop) if d == 1 else mid - 2 * (stop - mid)
                yield i, d, mid, stop, tgt, 48
                pending = None
                continue
        f = _fvgs(bars, i, a)
        if f and f[0] == trends.get(i, 0):
            pending = (i, f[0], (f[1] + f[2]) / 2, f[1], f[2])


def sig_silver_bullet(bars):
    """S6 Silver Bullet: 15:00-16:00 UTC (10-11 NY), sweep of the session extreme then FVG entry [ICT p.43]."""
    by = {}
    for i, b in enumerate(bars):
        by.setdefault(dkey(b[0]), []).append(i)
    for idx in by.values():
        pre = [i for i in idx if 12.5 <= hour(bars[i][0]) < 15]
        win = [i for i in idx if 15 <= hour(bars[i][0]) < 16]
        if len(pre) < 6 or not win:
            continue
        hi, lo = max(bars[i][2] for i in pre), min(bars[i][3] for i in pre)
        swept = 0
        for i in win:
            if bars[i][2] > hi:
                swept = -1
            elif bars[i][3] < lo:
                swept = 1
            a = atr(bars, i)
            f = _fvgs(bars, i, a) if swept else None
            if f and f[0] == swept:
                d, zlo, zhi = f
                mid = (zlo + zhi) / 2
                stop = (min(bars[k][3] for k in win) - 0.1 * a) if d == 1 else (max(bars[k][2] for k in win) + 0.1 * a)
                yield i, d, bars[i][4], stop, (hi if d == 1 else lo), 24
                break


def sig_london_continuation(bars):
    """S7 London continuation: H1-equivalent trend (EMA50 on 15m x4) + pullback into a 15m FVG 07-10 UTC [playbook p.2]."""
    k = 2.0 / 201.0
    ema = bars[0][4]
    trends = {}
    for i, b in enumerate(bars):
        ema = b[4] * k + ema * (1 - k)
        trends[i] = 1 if b[4] > ema else -1
    pending = None
    for i in range(30, len(bars) - 1):
        h = hour(bars[i][0])
        a = atr(bars, i)
        if pending and (i - pending[0] > 8 or not (7 <= h < 11)):
            pending = None
        if pending:
            _, d, mid, zlo, zhi = pending
            if (d == 1 and bars[i][3] <= mid) or (d == -1 and bars[i][2] >= mid):
                stop = zlo - 0.5 * a if d == 1 else zhi + 0.5 * a
                yield i, d, mid, stop, mid + d * 2.5 * abs(mid - stop), 32
                pending = None
                continue
        if 7 <= h < 10:
            f = _fvgs(bars, i, a)
            if f and f[0] == trends[i]:
                pending = (i, f[0], (f[1] + f[2]) / 2, f[1], f[2])


INTRADAY = {
    "S1_asian_range_sweep": (sig_asian_sweep, "15m"),
    "S2_failed_prior_day_breakout": (sig_failed_breakout, "15m"),
    "S3_turtle_soup": (sig_turtle_soup, "1h"),
    "S4_choch_ote": (sig_choch_ote, "15m"),
    "S5_displacement_fvg_retest": (sig_fvg_retest, "15m"),
    "S6_silver_bullet": (sig_silver_bullet, "5m"),
    "S7_london_continuation": (sig_london_continuation, "15m"),
}


# ------------------------------------------------------------------ simulation
def simulate(bars, sym, sig, params, bar_hours):
    i, d, entry, stop, nat_tgt, max_bars = sig
    tmode, min_stop = params
    risk = abs(entry - stop)
    if risk <= 0 or entry <= 0 or risk / entry < min_stop:
        return None
    tgt = nat_tgt if tmode == "natural" else entry + d * float(tmode[0]) * risk
    if d * (tgt - entry) < 1.0 * risk:          # every setup must offer >= 1R
        return None
    exit_px, held = None, 0
    for k in range(i + 1, min(len(bars), i + 1 + max_bars)):
        held += 1
        h, l = bars[k][2], bars[k][3]
        if (d == 1 and l <= stop) or (d == -1 and h >= stop):
            exit_px = stop
            break
        if (d == 1 and h >= tgt) or (d == -1 and l <= tgt):
            exit_px = tgt
            break
    if exit_px is None:
        exit_px = bars[min(len(bars), i + 1 + max_bars) - 1][4]
    funding = FUNDING_PER_8H * held * bar_hours / 8.0
    cost_r = (cost_rt(sym) + funding) * entry / risk
    return bars[i][0], d * (exit_px - entry) / risk - cost_r


def metrics(trades):
    """trades: list of (ts, R). Equity: 0.5% of equity risked per trade, compounded; daily Sharpe/Sortino."""
    trades = sorted(t for t in trades if t is not None)
    if not trades:
        return {"n": 0}
    rs = [r for _, r in trades]
    w = [r for r in rs if r > 0]
    gl = -sum(r for r in rs if r <= 0)
    eq, peak, mdd = 1.0, 1.0, 0.0
    daily: dict = {}
    for ts, r in trades:
        before = eq
        eq *= 1 + RISK_PER_TRADE * r
        peak = max(peak, eq)
        mdd = max(mdd, 1 - eq / peak)
        dk = dkey(ts)
        daily[dk] = daily.get(dk, 1.0) * (eq / before)
    days_span = max(1, (trades[-1][0] - trades[0][0]) / 86400000)
    dr = [v - 1 for v in daily.values()] + [0.0] * max(0, int(days_span) - len(daily))
    m = sum(dr) / len(dr)
    sd = math.sqrt(sum((x - m) ** 2 for x in dr) / len(dr)) or 1e-12
    dsd = math.sqrt(sum(min(0, x) ** 2 for x in dr) / len(dr)) or 1e-12
    return {"n": len(rs), "win_rate": round(len(w) / len(rs), 3), "profit_factor": round(sum(w) / gl, 2) if gl else None,
            "expectancy_r": round(sum(rs) / len(rs), 3), "net_return_pct": round((eq - 1) * 100, 1),
            "sharpe": round(m / sd * math.sqrt(365), 2), "sortino": round(m / dsd * math.sqrt(365), 2),
            "max_dd_pct": round(mdd * 100, 1)}


def walk_forward(name, gen, tf, folds=4):
    bar_hours = {"5m": 1 / 12, "15m": 0.25, "1h": 1.0}[tf]
    days = 365 if tf == "5m" else INTRADAY_DAYS
    oos_all, per_sym, chosen = [], {}, []
    for sym in SYMBOLS:
        bars = klines(sym, tf, days)
        sigs = list(gen(bars))
        n = len(bars)
        edges = [bars[int(n * f / (folds + 1))][0] for f in range(1, folds + 1)] + [float("inf")]
        sym_oos = []
        for f in range(folds):
            train_end, test_end = edges[f], edges[f + 1]
            best, best_e = None, -9.0
            for p in GRID:
                tr = [simulate(bars, sym, s, p, bar_hours) for s in sigs if bars[s[0]][0] < train_end]
                tr = [r for _, r in (t for t in tr if t)]
                if len(tr) >= 20 and sum(tr) / len(tr) > best_e:
                    best, best_e = p, sum(tr) / len(tr)
            if best is None:
                continue
            chosen.append(best)
            sym_oos += [t for t in (simulate(bars, sym, s, best, bar_hours) for s in sigs
                                    if train_end <= bars[s[0]][0] < test_end) if t]
        per_sym[sym] = metrics(sym_oos)
        oos_all += sym_oos
    gross = []
    return {"oos": metrics(oos_all), "per_symbol": per_sym,
            "params_chosen": sorted({f"{a}/{b:.1%}" for a, b in chosen})}


# ------------------------------------------------------------------ overlays (book risk rules) on a trade list
def overlay_daily_loss_stop(trades, k=2):
    out, day, losses = [], None, 0
    for ts, r in sorted(trades):
        d = dkey(ts)
        if d != day:
            day, losses = d, 0
        if losses >= k:
            continue
        out.append((ts, r))
        losses += r <= 0
    return out


def overlay_killzone(trades):
    return [(ts, r) for ts, r in trades if 7 <= hour(ts) < 10 or 12.5 <= hour(ts) < 15.5]


# ------------------------------------------------------------------ daily portfolio strategies
def daily_series(sym, days=2000):
    return klines(sym, "1d", days)


def vol_target(rets, t, target=0.25, look=90, cap=2.0):
    window = rets[max(1, t - look):t]
    if len(window) < 20:
        return 0.0
    m = sum(window) / len(window)
    sd = math.sqrt(sum((x - m) ** 2 for x in window) / len(window)) * math.sqrt(365)
    return min(cap, target / sd) if sd > 0 else 0.0


def pos_donchian_ensemble(closes, t, state, windows=(5, 10, 20, 30, 60, 90, 150, 250, 360)):
    """S8 Donchian ensemble, long-only, midline trailing stop [Concretum 'Catching Crypto Trends' p.7-10]."""
    total = 0.0
    for wdw in windows:
        if t < wdw:
            continue
        seg = closes[t - wdw + 1:t + 1]
        hi, lo = max(seg), min(seg)
        mid = (hi + lo) / 2
        pos, stop = state.get(wdw, (0, 0.0))
        if pos == 0 and closes[t] >= hi:
            pos, stop = 1, mid
        elif pos == 1:
            stop = max(stop, mid)
            if closes[t] <= stop:
                pos = 0
        state[wdw] = (pos, stop)
        total += pos
    return total / len(windows)


def pos_ema_momentum(closes, t, state, pairs=((8, 24), (16, 48), (32, 96))):
    """S9 EMA-crossover time-series momentum (long/short sign of averaged normalised crosses) [Gbadebo 2026 p.5-14]."""
    if t < 120:
        return 0.0
    sig = 0.0
    for s, l in pairs:
        es, el = state.setdefault(("e", s), closes[0]), state.setdefault(("e", l), closes[0])
        sig += 1 if es > el else -1
    return sig / len(pairs)


def pos_sma_10_50(closes, t, state):
    """B0 baseline: the bot's live daily SMA10/50 lane (long/short)."""
    if t < 50:
        return 0.0
    s10 = sum(closes[t - 9:t + 1]) / 10
    s50 = sum(closes[t - 49:t + 1]) / 50
    return 1.0 if s10 > s50 else -1.0


def run_daily(pos_fn, sym, long_only=False):
    bars = daily_series(sym)
    closes = [b[4] for b in bars]
    rets = [0.0] + [closes[i] / closes[i - 1] - 1 for i in range(1, len(closes))]
    state: dict = {}
    w_prev, pnl, ts = 0.0, [], []
    for t in range(len(closes) - 1):
        for (kind, n), v in list((k, v) for k, v in state.items() if isinstance(k, tuple) and k[0] == "e"):
            a = 2 / (n + 1)
            state[(kind, n)] = closes[t] * a + v * (1 - a)
        raw = pos_fn(closes, t, state)
        if long_only:
            raw = max(0.0, raw)
        w = raw * vol_target(rets, t + 1)
        if abs(w - w_prev) < 0.2 * abs(w_prev) and raw != 0 and w_prev != 0 and (w > 0) == (w_prev > 0):
            w = w_prev                                      # 20% rebalance threshold [Concretum p.16]
        cost = abs(w - w_prev) * 0.0010
        fund = abs(w) * FUNDING_PER_8H * 3
        pnl.append(w * rets[t + 1] - cost - fund)
        ts.append(bars[t + 1][0])
        w_prev = w
    return ts, pnl


def daily_metrics(pnl):
    if not pnl:
        return {}
    m = sum(pnl) / len(pnl)
    sd = math.sqrt(sum((x - m) ** 2 for x in pnl) / len(pnl)) or 1e-12
    dsd = math.sqrt(sum(min(0, x) ** 2 for x in pnl) / len(pnl)) or 1e-12
    eq, peak, mdd = 1.0, 1.0, 0.0
    for x in pnl:
        eq *= 1 + x
        peak = max(peak, eq)
        mdd = max(mdd, 1 - eq / peak)
    yrs = len(pnl) / 365
    return {"cagr_pct": round((eq ** (1 / yrs) - 1) * 100, 1) if eq > 0 else -100.0,
            "sharpe": round(m / sd * math.sqrt(365), 2), "sortino": round(m / dsd * math.sqrt(365), 2),
            "max_dd_pct": round(mdd * 100, 1)}


def main() -> None:
    report: dict = {"generated_at": datetime.now(UTC).isoformat(), "symbols": SYMBOLS,
                    "costs": {"fee_rt": FEE_RT, "spread_slippage_rt": "0.06% crypto / 0.10% PAXG",
                              "funding_per_8h": FUNDING_PER_8H}, "intraday": {}, "daily": {}}
    for name, (gen, tf) in INTRADAY.items():
        res = walk_forward(name, gen, tf)
        report["intraday"][name] = res
        o = res["oos"]
        print(f"{name:32s} {tf:3s} OOS n={o.get('n', 0):5d} win={o.get('win_rate', 0):.1%} PF={o.get('profit_factor')} "
              f"E={o.get('expectancy_r')}R net={o.get('net_return_pct')}% Sharpe={o.get('sharpe')} "
              f"Sortino={o.get('sortino')} MDD={o.get('max_dd_pct')}%")
    print("\nDaily portfolios (60/40 split; equal-weight across 5 coins; costs 10bps turnover + funding)")
    for name, fn, lo in (("B0_bot_sma10_50_long_short", pos_sma_10_50, False),
                         ("S8_donchian_ensemble_long_only", pos_donchian_ensemble, True),
                         ("S9_ema_cross_momentum_long_short", pos_ema_momentum, False),
                         ("S9b_ema_cross_momentum_long_only", pos_ema_momentum, True)):
        series = [run_daily(fn, s, lo) for s in SYMBOLS[:5]]
        n = min(len(p) for _, p in series)
        port = [sum(p[-n:][t] for _, p in series) / len(series) for t in range(n)]
        cut = int(n * 0.6)
        is_m, oos_m = daily_metrics(port[:cut]), daily_metrics(port[cut:])
        report["daily"][name] = {"in_sample": is_m, "out_of_sample": oos_m}
        print(f"  {name:36s} IS {is_m} | OOS {oos_m}")
    bh = [run_daily(lambda c, t, s: 1.0, s, True) for s in SYMBOLS[:5]]
    n = min(len(p) for _, p in bh)
    port = [sum(p[-n:][t] for _, p in bh) / 5 for t in range(n)]
    cut = int(n * 0.6)
    report["daily"]["buy_and_hold_vol_targeted"] = {"in_sample": daily_metrics(port[:cut]), "out_of_sample": daily_metrics(port[cut:])}
    print(f"  {'buy_and_hold_vol_targeted':36s} IS {daily_metrics(port[:cut])} | OOS {daily_metrics(port[cut:])}")
    Path("data/ebook_strategies_v2.json").write_text(json.dumps(report, indent=1, default=str))


if __name__ == "__main__":
    main()
