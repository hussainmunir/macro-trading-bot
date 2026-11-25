"""Generate many candidate strategies, backtest on real Binance candles, select on the first half, judge on the second."""
import itertools
import json
import sys
import urllib.request
from multiprocessing import Pool

import numpy as np
import pandas as pd

SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"]
TFS = {"15m": 20, "1h": 10}  # pages of 1000 bars: ~208 days of 15m, ~416 days of 1h
COST = 0.0016  # round trip: taker fee + slippage, both legs


def klines(sym, tf, pages):
    out, end = [], None
    for _ in range(pages):
        url = f"https://api.binance.com/api/v3/klines?symbol={sym}&interval={tf}&limit=1000" + (f"&endTime={end}" if end else "")
        rows = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "bt"}), timeout=30))
        out = rows + out
        end = rows[0][0] - 1
    df = pd.DataFrame(out, columns=["t", "o", "h", "l", "c", "v", "ct", "qv", "nt", "tb", "tq", "ig"])[["o", "h", "l", "c", "v"]].astype(float)
    return df.reset_index(drop=True)


def rsi(c, n):
    d = c.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn.replace(0, np.nan))


def atr(df, n=14):
    pc = df.c.shift()
    tr = pd.concat([df.h - df.l, (df.h - pc).abs(), (df.l - pc).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def signals(df):
    """Yield (name, long_mask, short_mask) for every candidate entry rule."""
    c, h, l, v = df.c, df.h, df.l, df.v
    ema = lambda n: c.ewm(span=n, adjust=False).mean()  # noqa: E731
    sma = lambda n: c.rolling(n).mean()  # noqa: E731
    a = atr(df)
    vwap = lambda n: (c * v).rolling(n).sum() / v.rolling(n).sum()  # noqa: E731
    sigma = lambda n: c.rolling(n).std()  # noqa: E731
    rv = v / v.rolling(20).mean()

    for n, lo in itertools.product((2, 3, 7, 14), (10, 20, 30)):  # RSI reversion, optional trend filter
        r = rsi(c, n)
        yield f"RSI{n}_rev_{lo}", r < lo, r > 100 - lo
        yield f"RSI{n}_rev_{lo}_trendfilter", (r < lo) & (c > sma(200)), (r > 100 - lo) & (c < sma(200))
    for n, k in itertools.product((20, 50), (2.0, 2.5, 3.0)):  # Bollinger reversion / breakout
        m, s = sma(n), sigma(n)
        yield f"BB{n}_{k}_rev", c < m - k * s, c > m + k * s
        yield f"BB{n}_{k}_break", c > m + k * s, c < m - k * s
    for n, z in itertools.product((24, 48, 96), (1.5, 2.0, 2.5)):  # VWAP-z reversion / continuation
        zz = (c - vwap(n)) / sigma(n)
        yield f"VWAPz{n}_{z}_rev", zz < -z, zz > z
        yield f"VWAPz{n}_{z}_mom", zz > z, zz < -z
    for f, s_ in ((9, 21), (12, 26), (20, 50), (50, 200)):  # EMA cross trend
        up = (ema(f) > ema(s_)) & (ema(f).shift() <= ema(s_).shift())
        dn = (ema(f) < ema(s_)) & (ema(f).shift() >= ema(s_).shift())
        yield f"EMAcross{f}_{s_}", up, dn
    for n in (10, 20, 55):  # Donchian breakout / fade
        hh, ll = h.rolling(n).max().shift(), l.rolling(n).min().shift()
        yield f"Donchian{n}_break", c > hh, c < ll
        yield f"Donchian{n}_fade", c < ll, c > hh
    for n in (20, 50):  # trend pullback
        t_up, t_dn = ema(n) > ema(n * 2), ema(n) < ema(n * 2)
        r = rsi(c, 14)
        yield f"Pullback{n}", t_up & (r < 40) & (c > ema(n * 2)), t_dn & (r > 60) & (c < ema(n * 2))
    for m in (2.0, 3.0):  # volume spike: follow or fade the spike bar
        spike = rv > m
        body = (c - df.o) / a
        yield f"VolSpike{m}_follow", spike & (body > 0.8), spike & (body < -0.8)
        yield f"VolSpike{m}_fade", spike & (body < -0.8), spike & (body > 0.8)
    rng = (h - l).replace(0, np.nan)  # candle patterns at local extremes
    lowest, highest = l.rolling(20).min(), h.rolling(20).max()
    pin_up = ((np.minimum(c, df.o) - l) / rng > 0.65) & (l <= lowest)
    pin_dn = ((h - np.maximum(c, df.o)) / rng > 0.65) & (h >= highest)
    yield "PinBar_extreme", pin_up, pin_dn
    eng_up = (c > df.o) & (c.shift() < df.o.shift()) & (c > df.o.shift()) & (df.o < c.shift()) & (l <= lowest)
    eng_dn = (c < df.o) & (c.shift() > df.o.shift()) & (c < df.o.shift()) & (df.o > c.shift()) & (h >= highest)
    yield "Engulfing_extreme", eng_up, eng_dn
    wr = (c - l.rolling(14).min()) / (h.rolling(14).max() - l.rolling(14).min()).replace(0, np.nan)
    yield "Stoch14_extreme", wr < 0.05, wr > 0.95
    sq = (sigma(20) * 4) < (a * 1.5 * 2)  # squeeze release
    rel = sq.shift() & ~sq
    mom = c - sma(20)
    yield "SqueezeRelease", rel & (mom > 0), rel & (mom < 0)


EXITS = [(tp, sl, hold) for tp in (0.5, 1.0, 1.5, 2.0, 3.0) for sl in (1.0, 2.0, 3.0) for hold in (8, 24)]


def run_trades(o, h, l, c, a, idx, direction, tp, sl, hold):
    """Non-overlapping trades; entry at next bar open; stop is checked first when both are touched."""
    rets, pos, busy = [], [], 0
    n = len(c)
    for i in idx:
        if i < busy or i + 1 >= n or not np.isfinite(a[i]):
            continue
        e = o[i + 1]
        j = min(n, i + 1 + hold)
        hs, ls = h[i + 1:j], l[i + 1:j]
        if direction > 0:
            stop, tgt = e - sl * a[i], e + tp * a[i]
            hit_s, hit_t = ls <= stop, hs >= tgt
        else:
            stop, tgt = e + sl * a[i], e - tp * a[i]
            hit_s, hit_t = hs >= stop, ls <= tgt
        fs = hit_s.argmax() if hit_s.any() else 10**9
        ft = hit_t.argmax() if hit_t.any() else 10**9
        if fs == 10**9 and ft == 10**9:
            k, px = j - 1, c[j - 1]
        elif fs <= ft:
            k, px = i + 1 + fs, stop
        else:
            k, px = i + 1 + ft, tgt
        busy = k + 1
        rets.append((px - e) / e * direction)
        pos.append(i)
    return rets, pos


def work(args):
    sym, tf = args
    df = klines(sym, tf, TFS[tf])
    o, h, l, c = (df[x].values for x in "ohlc")
    a = atr(df).values
    n = len(df)
    res = {}
    for name, lm, sm in signals(df):
        for side, mask, d in (("L", lm, 1), ("S", sm, -1)):
            idx = np.flatnonzero(mask.fillna(False).values[60:]) + 60
            if len(idx) < 20:
                continue
            for tp, sl, hold in EXITS:
                rets, pos = run_trades(o, h, l, c, a, idx, d, tp, sl, hold)
                if rets:
                    res[(name, side, tp, sl, hold)] = (np.array(rets), np.array(pos) / n)
    return sym, tf, res


def summarize(rets, cost):
    if len(rets) == 0:
        return None
    net = rets - cost
    w = net[net > 0]
    lo = -net[net <= 0]
    return dict(n=len(net), win=100 * len(w) / len(net), pf=(w.sum() / lo.sum()) if lo.sum() > 0 else 99.0,
                avg=100 * net.mean())


if __name__ == "__main__":
    jobs = [(s, tf) for s in SYMBOLS for tf in TFS]
    with Pool(8) as p:
        out = p.map(work, jobs)
    keys = set()
    for _, _, r in out:
        keys |= set(r)
    table = []
    for k in keys:
        row = {"cfg": k, "train": [], "test": [], "per_asset_test_avg": []}
        for sym, tf, r in out:
            if k not in r:
                continue
            rets, pos = r[k]
            row["train"].append(rets[pos < 0.5])
            t = rets[pos >= 0.5]
            row["test"].append(t)
            if len(t):
                row["per_asset_test_avg"].append(float(t.mean() - COST))
        tr = np.concatenate(row["train"]) if row["train"] else np.array([])
        te = np.concatenate(row["test"]) if row["test"] else np.array([])
        table.append(dict(cfg=list(k), train=summarize(tr, COST), test=summarize(te, COST),
                          test_gross_win=float(100 * (te > 0).mean()) if len(te) else None,
                          assets_pos=sum(1 for x in row["per_asset_test_avg"] if x > 0),
                          assets_n=len(row["per_asset_test_avg"])))
    json.dump({"tested": len(table), "table": table}, open(sys.argv[1], "w"))
    print("tested", len(table))
