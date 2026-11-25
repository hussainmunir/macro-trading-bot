"""Backtest every entry setup in the bot on real Binance candles (no look-ahead, costs charged)."""
import json
import sys
import urllib.request
from collections import defaultdict
from datetime import UTC, datetime
from multiprocessing import Pool

from trading_platform.agents.skills_adapter import (
    _iter_entry_candidates,
    evaluate_donchian_atr_breakout,
    evaluate_ts_momentum_vol_scaled,
    plan_exit_levels,
)
from trading_platform.common.models import Instrument, MarketEvent, MarketType
from trading_platform.features.engine import FeatureEngine
from trading_platform.strategies.baseline import BaselineMomentumStrategy
from trading_platform.strategies.scalping import ScalpingParams, ScalpingStrategy

SYMBOLS = ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"]
TFS = {"15m": (6, 3), "5m": (6, 9)}  # (pages of 1000 bars, max hold bars = 45 min)
COSTS = {"bot_cost_0.35%": 0.0035, "optimistic_0.16%": 0.0016}
WARM = 60


def klines(sym, tf, pages):
    out, end = [], None
    for _ in range(pages):
        url = f"https://api.binance.com/api/v3/klines?symbol={sym}&interval={tf}&limit=1000" + (f"&endTime={end}" if end else "")
        rows = json.load(urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "bt"}), timeout=30))
        out = rows + out
        end = rows[0][0] - 1
    return out


def to_events(sym, rows):
    return [
        MarketEvent(
            venue="binance", market_type=MarketType.CRYPTO_SPOT, instrument_id=sym, event_type="candle",
            event_time=datetime.fromtimestamp(r[6] / 1000, UTC),
            payload={"open": float(r[1]), "high": float(r[2]), "low": float(r[3]), "close": float(r[4]), "volume": float(r[5])},
        )
        for r in rows
    ]


def simulate(bars, i_entry, direction, entry, stop, target, max_hold):
    """Walk forward from the bar after the signal. Stop is checked first when both are hit (conservative)."""
    for k in range(i_entry, min(len(bars), i_entry + max_hold)):
        hi, lo = bars[k]["high"], bars[k]["low"]
        if direction == "LONG":
            if lo <= stop:
                return k, (stop - entry) / entry
            if hi >= target:
                return k, (target - entry) / entry
        else:
            if hi >= stop:
                return k, (entry - stop) / entry
            if lo <= target:
                return k, (entry - target) / entry
    k = min(len(bars), i_entry + max_hold) - 1
    px = bars[k]["close"]
    return k, ((px - entry) / entry if direction == "LONG" else (entry - px) / entry)


def run_one(args):
    sym, tf = args
    pages, max_hold = TFS[tf]
    rows = klines(sym, tf, pages)
    events = to_events(sym, rows)
    bars = [e.payload for e in events]
    inst = Instrument(instrument_id=sym, venue="paper", base_asset=sym[:-4], quote_asset="USDT", tick_size=0.0001,
                      lot_size=0.0001, min_notional=10.0, maker_fee_rate=0.0004, taker_fee_rate=0.0005)
    fe = FeatureEngine()
    scalper = ScalpingStrategy()
    baseline = BaselineMomentumStrategy()
    trades = defaultdict(list)  # name -> [(entry_idx, gross_ret)]
    busy_until = defaultdict(int)  # one open trade per setup per series

    def take(name, i, direction, stop, target, hold=max_hold):
        if i + 1 >= len(bars) or i < busy_until[name]:
            return
        entry = bars[i + 1]["open"]  # next bar open: no look-ahead
        if direction == "LONG" and not (stop < entry < target):
            return
        if direction == "SHORT" and not (target < entry < stop):
            return
        k, ret = simulate(bars, i + 1, direction, entry, stop, target, hold)
        busy_until[name] = k + 1
        trades[name].append((i, ret))

    closes_all = [b["close"] for b in bars]
    for i in range(WARM, len(bars) - 2):
        snap = fe.compute_snapshot(sym, events[max(0, i - 150): i + 1], events[i].event_time)
        if snap is None:
            continue
        v = snap.values
        price = v["close"]
        atr = v.get("atr_14")
        if not atr:
            continue
        window = slice(max(0, i - 199), i + 1)
        closes, highs, lows = closes_all[window], [b["high"] for b in bars[window]], [b["low"] for b in bars[window]]
        # 1h-trend proxy from the same series (live bot uses real 1h candles)
        long_ma = sum(closes_all[max(0, i - 95): i + 1]) / min(96, i + 1)
        short_ma = sum(closes_all[max(0, i - 23): i + 1]) / min(24, i + 1)
        htf = "BULLISH" if short_ma > long_ma * 1.001 else ("BEARISH" if short_ma < long_ma * 0.999 else "NEUTRAL")
        orh = max(b["high"] for b in bars[i - 12: i])
        orl = min(b["low"] for b in bars[i - 12: i])

        # Trend-only setups fire only in trending regimes; range setups only in range regimes.
        # Evaluate both so every setup is exercised, de-duplicated by name.
        seen = {}
        for rg in ("MEAN_REVERSION_RANGE", "DAY_TRADE_MOMENTUM"):
            for c in _iter_entry_candidates(sym, price, v, opening_range_high=orh, opening_range_low=orl, regime=rg):
                seen.setdefault((c.setup_name, c.direction), c)
        cands = list(seen.values())
        dc = evaluate_donchian_atr_breakout(closes, highs, lows, float(v.get("adx_14", 0.0)), htf)
        if dc:
            cands.append(dc)
        ts = evaluate_ts_momentum_vol_scaled(closes, htf)
        if ts:
            cands.append(ts)
        for c in cands:
            if not c.triggered or c.direction not in ("LONG", "SHORT"):
                continue
            plan = plan_exit_levels(price, atr, c.direction)
            take(c.setup_name, i, c.direction, plan.stop_loss_price, plan.take_profit_price)

        # Baseline SMA strategy (long-only, 1.5/3.0 ATR) and the new scalper (own stop/target/time stop)
        p = baseline.evaluate(snap, inst, 0.0)
        if p:
            take("BaselineMomentum(SMA9/21)", i, "LONG", p.stop_policy["stop_price"], p.exit_policy["target_price"], hold=max_hold * 3)
        sp = scalper.evaluate(snap, inst, 0.0)
        if sp:
            take("OrderflowScalper(new)", i, "LONG", sp.stop_policy["stop_price"], sp.exit_policy["target_price"], hold=max(3, max_hold // 3 * 3))
    return sym, tf, len(bars), dict(trades)


def stats(rets, cost):
    net = [r - cost for r in rets]
    n = len(net)
    if n == 0:
        return None
    wins = [x for x in net if x > 0]
    losses = [-x for x in net if x <= 0]
    pf = (sum(wins) / sum(losses)) if losses and sum(losses) > 0 else float("inf")
    return {"n": n, "win": 100.0 * len(wins) / n, "gross_win": 100.0 * sum(1 for r in rets if r > 0) / n,
            "pf": pf, "avg": 100.0 * sum(net) / n, "total": 100.0 * sum(net)}


if __name__ == "__main__":
    jobs = [(s, tf) for s in SYMBOLS for tf in TFS]
    with Pool(6) as pool:
        results = pool.map(run_one, jobs)
    agg = defaultdict(list)  # name -> [(global_time_rank, ret)]
    for sym, tf, nbars, tr in results:
        for name, lst in tr.items():
            for idx, ret in lst:
                agg[name].append((idx / nbars, ret, tf))  # idx/nbars = position in series (0..1) for the IS/OOS split
    out = {"bars": {f"{s}:{t}": n for s, t, n, _ in results}, "setups": {}}
    for name, lst in sorted(agg.items()):
        entry = {}
        for label, cost in COSTS.items():
            allr = [r for _, r, _ in lst]
            is_r = [r for pos, r, _ in lst if pos < 0.6]
            oos_r = [r for pos, r, _ in lst if pos >= 0.6]
            entry[label] = {"all": stats(allr, cost), "in_sample": stats(is_r, cost), "out_of_sample": stats(oos_r, cost)}
        out["setups"][name] = entry
    json.dump(out, open(sys.argv[1], "w"), indent=1)
    print("saved", len(out["setups"]), "setups")
