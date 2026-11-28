"""Offline validation of live entry+exit setup logic on real Binance spot history.

Replays bar-by-bar using the SAME skills_adapter / chandelier_exit functions the live
server calls (server.analyze_skills_for_market / evaluate_and_manage_positions), with
indicator *values* computed via fast vectorized formulas that are numerically identical
to features/indicators.py (same Wilder smoothing, same SMA/EMA seeding). Order-book /
CVD / whale / funding / news inputs are not available offline and are treated as neutral
(see LIMITATIONS printed in the report). The live consensus orchestrator (regime veto +
>=2 confirmation quorum) is NOT replayed here -- only entry trigger + regime gate + exit
plan, so trade counts here are an upper bound vs. live.

Usage:
    python scripts/validate_setups.py
"""
from __future__ import annotations

import json
import math
import sys
import time
import urllib.request
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC = REPO_ROOT / "src"
sys.path.insert(0, str(SRC))

from trading_platform.agents import skills_adapter as sa  # noqa: E402
from trading_platform.execution.chandelier_exit import (  # noqa: E402
    evaluate_chandelier_trailing_stop,
)
from trading_platform.data.adapters.htf_volume_profile import (  # noqa: E402
    evaluate_htf_confluence,
)

SYMBOLS = [
    "BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT",
    "ADAUSDT", "DOGEUSDT", "LINKUSDT", "NEARUSDT", "AVAXUSDT",
]
KLINES_DIR = REPO_ROOT / "data" / "research" / "klines"
OUT_JSON = REPO_ROOT / "data" / "research" / "setup_validation.json"
OUT_MD = REPO_ROOT / "data" / "research" / "setup_validation.md"
OUT_TRADES_JSON = REPO_ROOT / "data" / "research" / "setup_validation_trades.json"

TAKER_FEE = 0.001
SLIP_HALF_SPREAD = 0.0005
COST_PER_SIDE = TAKER_FEE + SLIP_HALF_SPREAD  # 0.15%/side
ROUND_TRIP_COST_PCT = 2 * COST_PER_SIDE  # 0.30%

RISK_USD_PER_TRADE = 5.0  # 0.5% of $1000
from trading_platform.features.pattern_engine import chart_pattern_scanner as _PATTERN_SCANNER  # noqa: E402

PRIMARY_INTERVAL = "15m"
PRIMARY_BAR_SEC = 900
PRIMARY_DAYS = 90
HTF_DAYS = 120
MAX_HOLD_MIN = 240
EVAL_STEP = 1  # evaluate every closed 15m bar when flat to match live 15m primary scanner

BINANCE_BASE = "https://api.binance.com/api/v3/klines"
UA = "research-bot/1.0 (+offline validation script)"
# A cache older than this is treated as stale: the window is rolled forward by fetching only
# the missing newest candles, so a periodic/scheduled run (e.g. the research service) actually
# sees fresh market data over time instead of re-grading the exact same frozen window forever.
# A manual run within this age reuses the cache as-is, so repeated quick runs stay fast.
CACHE_MAX_AGE_HOURS = 4.0


# ---------------------------------------------------------------------------
# Data download / cache
# ---------------------------------------------------------------------------
def _download_klines_since(symbol: str, interval: str, since_ms: int, until_ms: int) -> list[list]:
    """Download every kline with open time in [since_ms, until_ms], paginating backwards."""
    out: list[list] = []
    cursor = until_ms
    while True:
        url = f"{BINANCE_BASE}?symbol={symbol}&interval={interval}&endTime={cursor}&limit=1000"
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as resp:
            batch = json.loads(resp.read().decode())
        if not batch:
            break
        out = batch + out
        first_open = batch[0][0]
        if first_open <= since_ms:
            break
        cursor = first_open - 1
        time.sleep(0.15)
    return [row for row in out if row[0] >= since_ms]


def _fetch_klines(symbol: str, interval: str, days: int) -> list[list]:
    cache_path = KLINES_DIR / f"{symbol}_{interval}.json"
    end_ms = int(time.time() * 1000)
    start_ms = end_ms - days * 86400 * 1000

    existing: list[list] = []
    if cache_path.exists():
        age_hours = (time.time() - cache_path.stat().st_mtime) / 3600.0
        try:
            existing = json.loads(cache_path.read_text())
        except (json.JSONDecodeError, OSError):
            existing = []
        if existing and age_hours < CACHE_MAX_AGE_HOURS:
            return existing

    # Incremental: only fetch candles newer than the last cached one (fast on a rolling
    # schedule); fall back to the full window on first run or a corrupt/empty cache.
    fetch_start = (existing[-1][0] + 1) if existing else start_ms
    fresh = _download_klines_since(symbol, interval, fetch_start, end_ms)
    merged = existing + fresh if existing else fresh
    merged = [row for row in merged if row[0] >= start_ms]  # roll the window forward
    dedup: dict[int, list] = {row[0]: row for row in merged}
    out = [dedup[k] for k in sorted(dedup)]

    KLINES_DIR.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(json.dumps(out))
    return out


def load_symbol_data(symbol: str) -> tuple[dict, dict]:
    print(f"[{symbol}] loading klines...", flush=True)
    m1 = _fetch_klines(symbol, PRIMARY_INTERVAL, PRIMARY_DAYS)
    h1 = _fetch_klines(symbol, "1h", HTF_DAYS)

    def to_arrays(rows: list[list]) -> dict:
        o = np.array([float(r[1]) for r in rows], dtype=np.float64)
        h = np.array([float(r[2]) for r in rows], dtype=np.float64)
        l = np.array([float(r[3]) for r in rows], dtype=np.float64)
        c = np.array([float(r[4]) for r in rows], dtype=np.float64)
        v = np.array([float(r[5]) for r in rows], dtype=np.float64)
        close_time = np.array([int(r[6]) for r in rows], dtype=np.int64)
        return {"open": o, "high": h, "low": l, "close": c, "volume": v, "close_time": close_time}

    return to_arrays(m1), to_arrays(h1)


# ---------------------------------------------------------------------------
# Vectorized indicators (numerically identical formulas to features/indicators.py)
# ---------------------------------------------------------------------------
def wilder_rma(x: np.ndarray, period: int) -> np.ndarray:
    """Wilder smoothing identical to compute_atr/compute_rsi/compute_adx recurrences."""
    n = len(x)
    out = np.full(n, np.nan)
    if n <= period:
        return out
    seed = x[1 : period + 1].mean()
    out[period] = seed
    val = seed
    for i in range(period + 1, n):
        val = (val * (period - 1) + x[i]) / period
        out[i] = val
    return out


def ema_series(x: np.ndarray, period: int) -> np.ndarray:
    n = len(x)
    out = np.full(n, np.nan)
    if n < period:
        return out
    k = 2.0 / (period + 1.0)
    val = x[:period].mean()
    out[period - 1] = val
    for i in range(period, n):
        val = x[i] * k + val * (1.0 - k)
        out[i] = val
    return out


def sma_series(x: np.ndarray, period: int) -> np.ndarray:
    n = len(x)
    out = np.full(n, np.nan)
    if n < period:
        return out
    csum = np.cumsum(x)
    out[period - 1] = csum[period - 1] / period
    out[period:] = (csum[period:] - csum[:-period]) / period
    return out


def rsi_series(close: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(close)
    out = np.full(n, np.nan)
    if n <= period:
        return out
    delta = np.diff(close)
    gains = np.where(delta >= 0, delta, 0.0)
    losses = np.where(delta < 0, -delta, 0.0)
    avg_gain = gains[:period].mean()
    avg_loss = losses[:period].mean()
    out[period] = 100.0 - 100.0 / (1.0 + (avg_gain / avg_loss)) if avg_loss > 0 else (100.0 if avg_gain > 0 else 50.0)
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
        idx = i + 1
        if avg_loss == 0.0:
            out[idx] = 100.0 if avg_gain > 0 else 50.0
        else:
            rs = avg_gain / avg_loss
            out[idx] = 100.0 - 100.0 / (1.0 + rs)
    return out


def true_range(high: np.ndarray, low: np.ndarray, close: np.ndarray) -> np.ndarray:
    prev_close = np.roll(close, 1)
    tr = np.maximum(high - low, np.maximum(np.abs(high - prev_close), np.abs(low - prev_close)))
    tr[0] = high[0] - low[0]
    return tr


def atr_series(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    tr = true_range(high, low, close)[1:]
    n = len(close)
    out = np.full(n, np.nan)
    if n <= period:
        return out
    val = tr[:period].mean()
    out[period] = val
    for i in range(period, len(tr)):
        val = (val * (period - 1) + tr[i]) / period
        out[i + 1] = val
    return out


def bollinger(close: np.ndarray, period: int = 20, mult: float = 2.0):
    n = len(close)
    mid = np.full(n, np.nan)
    upper = np.full(n, np.nan)
    lower = np.full(n, np.nan)
    pctb = np.full(n, np.nan)
    for i in range(period - 1, n):
        window = close[i - period + 1 : i + 1]
        m = window.mean()
        sd = window.std()
        u = m + mult * sd
        lo = m - mult * sd
        mid[i], upper[i], lower[i] = m, u, lo
        ulr = u - lo
        pctb[i] = (close[i] - lo) / ulr if ulr > 1e-9 else 0.5
    return mid, upper, lower, pctb


def macd_hist_series(close: np.ndarray, fast=12, slow=26, signal=9) -> np.ndarray:
    ema_f = ema_series(close, fast)
    ema_s = ema_series(close, slow)
    macd_line = ema_f - ema_s
    n = len(close)
    hist = np.full(n, np.nan)
    valid_start = slow - 1
    if n <= valid_start:
        return hist
    macd_valid = macd_line[valid_start:]
    k = 2.0 / (signal + 1.0)
    sig = np.full(len(macd_valid), np.nan)
    if len(macd_valid) < signal:
        return hist
    val = np.nanmean(macd_valid[:signal])
    sig[signal - 1] = val
    for i in range(signal, len(macd_valid)):
        val = macd_valid[i] * k + val * (1.0 - k)
        sig[i] = val
    full_sig = np.full(n, np.nan)
    full_sig[valid_start:] = sig
    hist = macd_line - full_sig
    return hist


def adx_series(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(close)
    out = np.full(n, np.nan)
    if n <= period * 2:
        return out
    up_move = high[1:] - high[:-1]
    down_move = low[:-1] - low[1:]
    pdm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    mdm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    tr = true_range(high, low, close)[1:]

    tr_s = tr[:period].sum()
    p_s = pdm[:period].sum()
    m_s = mdm[:period].sum()
    dx_list = []
    for i in range(period, len(tr)):
        tr_s = tr_s - tr_s / period + tr[i]
        p_s = p_s - p_s / period + pdm[i]
        m_s = m_s - m_s / period + mdm[i]
        pdi = 100.0 * p_s / tr_s if tr_s > 0 else 0.0
        mdi = 100.0 * m_s / tr_s if tr_s > 0 else 0.0
        ds = pdi + mdi
        dx = 100.0 * abs(pdi - mdi) / ds if ds > 0 else 0.0
        dx_list.append(dx)
    if len(dx_list) < period:
        return out
    adx_val = sum(dx_list[:period]) / period
    idx0 = 1 + period + period  # first dx corresponds to close index (period+1); adx ready after `period` dx values
    out_idx = period + period  # index into close array (0-based) where first adx value lands
    adx_vals = [adx_val]
    for dx in dx_list[period:]:
        adx_val = (adx_val * (period - 1) + dx) / period
        adx_vals.append(adx_val)
    start = 2 * period
    for j, v in enumerate(adx_vals):
        idx = start + j
        if idx < n:
            out[idx] = v
    return out


def vwap_series(high: np.ndarray, low: np.ndarray, close: np.ndarray, volume: np.ndarray) -> np.ndarray:
    tp = (high + low + close) / 3.0
    cum_pv = np.cumsum(tp * volume)
    cum_v = np.cumsum(volume)
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(cum_v > 0, cum_pv / np.where(cum_v > 0, cum_v, 1.0), close)
    return out


def ttm_squeeze(close: np.ndarray, high: np.ndarray, low: np.ndarray):
    _, bb_u, bb_l, _ = bollinger(close, 20, 2.0)
    ema_mid = ema_series(close, 20)
    atr20 = atr_series(high, low, close, 20)
    kc_u = ema_mid + atr20 * 1.5
    kc_l = ema_mid - atr20 * 1.5
    fired = (bb_l <= kc_l) | (bb_u >= kc_u)
    bb_mid, _, _, _ = bollinger(close, 20, 2.0)
    momentum = close - (ema_mid + bb_mid) / 2.0
    return fired, momentum


def supertrend_direction_series(high: np.ndarray, low: np.ndarray, close: np.ndarray, period=14, mult=3.0) -> np.ndarray:
    n = len(close)
    out = np.full(n, 0.0)
    tr = true_range(high, low, close)[1:]
    if n <= period:
        return out
    atr = tr[:period].mean()
    atrs = [atr]
    for i in range(period, len(tr)):
        atr = (atr * (period - 1) + tr[i]) / period
        atrs.append(atr)
    start_idx = period
    upper_band = lower_band = 0.0
    direction = 1
    for k, curr_atr in enumerate(atrs):
        idx = start_idx + k
        hl2 = (high[idx] + low[idx]) / 2.0
        curr_upper = hl2 + mult * curr_atr
        curr_lower = hl2 - mult * curr_atr
        if k == 0:
            upper_band, lower_band = curr_upper, curr_lower
            out[idx] = 1.0
            continue
        prev_close = close[idx - 1]
        lower_band = curr_lower if (curr_lower > lower_band or prev_close < lower_band) else lower_band
        upper_band = curr_upper if (curr_upper < upper_band or prev_close > upper_band) else upper_band
        curr_close = close[idx]
        if direction == 1:
            if curr_close < lower_band:
                direction = -1
        else:
            if curr_close > upper_band:
                direction = 1
        out[idx] = float(direction)
    return out


def compute_indicator_arrays(bars: dict) -> dict:
    c, h, l, v = bars["close"], bars["high"], bars["low"], bars["volume"]
    bb_mid, bb_upper, bb_lower, bb_pctb = bollinger(c, 20, 2.0)
    fired, ttm_mom = ttm_squeeze(c, h, l)
    return {
        "sma_9": sma_series(c, 9),
        "sma_21": sma_series(c, 21),
        "rsi_14": rsi_series(c, 14),
        "atr_14": atr_series(h, l, c, 14),
        "vwap": vwap_series(h, l, c, v),
        "bb_upper": bb_upper,
        "bb_percent_b": bb_pctb,
        "macd_hist": macd_hist_series(c),
        "adx_14": adx_series(h, l, c, 14),
        "ttm_squeeze_fired": fired.astype(float),
        "ttm_squeeze_momentum": ttm_mom,
        "supertrend_direction": supertrend_direction_series(h, l, c),
    }


# ---------------------------------------------------------------------------
# Replay engine
# ---------------------------------------------------------------------------
class Trade:
    __slots__ = ("symbol", "setup", "regime", "direction", "entry_idx", "entry_time",
                 "entry_price", "stop", "take_profit", "initial_risk", "exit_idx",
                 "exit_time", "exit_price", "exit_reason", "r_multiple")


def nan_to(val, default):
    return default if (val is None or (isinstance(val, float) and math.isnan(val))) else val


def run_symbol(symbol: str) -> list[dict]:
    m1, h1 = load_symbol_data(symbol)
    n = len(m1["close"])
    if n < 200:
        print(f"[{symbol}] insufficient 1m data ({n} bars), skipping")
        return []
    ind = compute_indicator_arrays(m1)

    h1_close_time = h1["close_time"]
    h1_candles_all = [
        {"close": float(h1["close"][i]), "volume": float(h1["volume"][i])}
        for i in range(len(h1["close"]))
    ]

    trades: list[dict] = []
    in_position = False
    pos = None  # type: ignore
    cooldown_until_idx = -1
    h1_ptr = 0

    MIN_WARMUP = 120

    i = MIN_WARMUP
    while i < n - 1:
        cur_time = m1["close_time"][i]
        if in_position:
            # manage exit using bar i (OHLC of this closed bar)
            bar_o, bar_h, bar_l, bar_c = m1["open"][i], m1["high"][i], m1["low"][i], m1["close"][i]
            direction = pos["direction"]
            is_long = direction == "LONG"
            entry_price = pos["entry_price"]
            stop = pos["stop"]
            tp = pos["take_profit"]
            risk = pos["initial_risk"]
            pos["highest"] = max(pos["highest"], bar_h)
            pos["lowest"] = min(pos["lowest"], bar_l)
            atr_val = nan_to(ind["atr_14"][i], risk / 1.5)

            ch = evaluate_chandelier_trailing_stop(
                direction=direction,
                entry_price=entry_price,
                current_price=bar_c,
                highest_price=pos["highest"],
                lowest_price=pos["lowest"],
                current_stop=stop,
                take_profit=tp,
                atr_14=atr_val,
                # ticks_held is compared against harvest_after_ticks/stagnant_after_ticks,
                # which live increments ~once/second. Our "ticks" here are 1-min closed
                # bars, so scale by 60 to keep the same wall-clock thresholds as live.
                ticks_held=int(pos["ticks"]) * PRIMARY_BAR_SEC,
                initial_risk=risk,
                round_trip_cost_pct=ROUND_TRIP_COST_PCT,
            )
            if ch.new_trailing_stop != stop:
                stop = pos["stop"] = ch.new_trailing_stop

            exit_reason = None
            exit_price = None
            # conservative intrabar check: did bar touch stop or tp? (stop first if both)
            if is_long:
                stop_hit_bar = bar_l <= stop
                tp_hit_bar = tp > 0 and bar_h >= tp
            else:
                stop_hit_bar = bar_h >= stop
                tp_hit_bar = tp > 0 and bar_l <= tp

            if stop_hit_bar and tp_hit_bar:
                exit_reason = "STOP_LOSS_HIT"
                exit_price = min(stop, bar_o) if is_long else max(stop, bar_o)
            elif stop_hit_bar:
                exit_reason = "STOP_LOSS_HIT"
                exit_price = min(stop, bar_o) if is_long else max(stop, bar_o)
            elif tp_hit_bar:
                exit_reason = "TAKE_PROFIT_HIT"
                exit_price = tp
            elif ch.trigger_reason and ("HARVEST" in ch.trigger_reason or "RECYCLE" in ch.trigger_reason):
                exit_reason = ch.trigger_reason
                exit_price = bar_c

            pos["ticks"] += 1
            held_sec = pos["ticks"] * float(PRIMARY_BAR_SEC)
            sign = 1.0 if is_long else -1.0
            unreal_r = sign * (bar_c - entry_price) / risk
            mfe_r = ((pos["highest"] - entry_price) if is_long else (entry_price - pos["lowest"])) / risk
            max_hold = MAX_HOLD_MIN * 60.0

            if not exit_reason and held_sec >= max_hold and unreal_r < 0.3:
                exit_reason = "TIME_STOP_NO_PROGRESS"
                exit_price = bar_c
            elif not exit_reason and held_sec >= max_hold / 2 and mfe_r < 0.3:
                tight = entry_price - 0.5 * risk if is_long else entry_price + 0.5 * risk
                if (is_long and tight > stop) or (not is_long and tight < stop):
                    stop = pos["stop"] = tight
                    if (is_long and bar_c <= stop) or (not is_long and bar_c >= stop):
                        exit_reason = "TIME_TIGHTENED_STOP_HIT"
                        exit_price = bar_c

            if exit_reason:
                cost_adj = -COST_PER_SIDE if is_long else COST_PER_SIDE
                fill = exit_price * (1 + cost_adj)
                pnl_r = (sign * (fill - entry_price)) / risk
                trades.append({
                    "symbol": symbol, "setup": pos["setup"], "regime": pos["regime"],
                    "direction": direction, "entry_time": pos["entry_time"], "exit_time": int(cur_time),
                    "entry_price": entry_price, "exit_price": fill, "r_multiple": pnl_r,
                    "exit_reason": exit_reason,
                })
                in_position = False
                pos = None
                cooldown_until_idx = i + (3 if pnl_r < 0 else 1)
            i += 1
            continue

        # flat: maybe evaluate entry (every EVAL_STEP bars)
        if i < cooldown_until_idx or (i % EVAL_STEP != 0):
            i += 1
            continue

        closes = m1["close"][max(0, i - 119): i + 1].tolist()
        highs = m1["high"][max(0, i - 119): i + 1].tolist()
        lows = m1["low"][max(0, i - 119): i + 1].tolist()
        current_price = closes[-1]

        # Window excludes the current bar i: a bar's own high/low is >= / <= its own
        # close, so including it makes "current_price > opening_range_high" (or the
        # symmetric low check) structurally impossible -- this setup measured zero
        # trades for that reason until this fix, not because the signal failed.
        rolling_lo = max(0, i - 15)
        op_high = float(m1["high"][rolling_lo: i].max()) if i > rolling_lo else current_price
        op_low = float(m1["low"][rolling_lo: i].min()) if i > rolling_lo else current_price

        vals = {k: nan_to(arr[i], 0.0) for k, arr in ind.items()}
        vals["close"] = current_price

        while h1_ptr < len(h1_close_time) and h1_close_time[h1_ptr] <= cur_time:
            h1_ptr += 1
        htf_candles = h1_candles_all[:h1_ptr]
        htf_res = evaluate_htf_confluence(symbol, current_price, "NEUTRAL", htf_candles)
        htf_dict = {
            "poc_price": htf_res.volume_profile.poc_price,
            "vah_price": htf_res.volume_profile.vah_price,
            "val_price": htf_res.volume_profile.val_price,
            "htf_1h_trend": htf_res.htf_1h_trend,
        }

        vol = vals.get("atr_14", 1.0) / max(1e-9, current_price)
        adx_val = vals.get("adx_14", 20.0)
        regime_data = sa.detect_market_regime(closes[-100:], vol, adx_trend_strength=adx_val)
        regime = str(regime_data.get("regime", "NEUTRAL"))

        # Replay the live chart-pattern scanner (same class, same 120-bar window as the live
        # candle buffer) so ChartPattern_* setups -- the ones that actually produce live
        # trades -- get measured instead of being structurally invisible (pattern_data=None).
        lo_i = max(0, i - 119)
        pat_candles = [
            {"high": float(h), "low": float(l), "close": float(c), "time": int(t)}
            for h, l, c, t in zip(
                m1["high"][lo_i: i + 1], m1["low"][lo_i: i + 1],
                m1["close"][lo_i: i + 1], m1["close_time"][lo_i: i + 1],
            )
        ]
        pat_res = _PATTERN_SCANNER.scan_patterns(symbol, pat_candles, current_price)
        pp = pat_res.primary_pattern
        pattern_data = {
            "detected_count": len(pat_res.detected_patterns),
            "primary_pattern": {
                "pattern_name": pp.pattern_name, "direction": pp.direction,
                "quality_score": pp.quality_score, "confidence_pct": pp.confidence_pct,
                "neckline_or_boundary": pp.neckline_or_boundary,
                "measured_target_price": pp.measured_target_price,
                "breakout_confirmed": pp.breakout_confirmed,
            } if pp else None,
        }

        # NOTE: evaluate_entry_timing's candidates list includes the SMC setups
        # (OrderBlockRetest*, LiquiditySweepReversal*, FairValueGapFill*,
        # BreakOfStructure*) alongside Donchian/TSMom whenever closes/highs/lows
        # are supplied, so no separate call is needed here -- they get the exact
        # same cost model, exit logic, and KEEP/DISABLE/INSUFFICIENT flagging
        # below via the by_setup grouping keyed on entry_eval.setup_name.
        # ignore_policy=True: the research validator must keep measuring a currently-disabled
        # setup's hypothetical outcomes, or it can never gather the fresh evidence needed to
        # legitimately restore it -- the live trading path never passes this, only this script.
        entry_eval = sa.evaluate_entry_timing(
            instrument_id=symbol, current_price=current_price, indicators=vals,
            opening_range_high=op_high, opening_range_low=op_low, regime=regime,
            pattern_data=pattern_data, cvd_data=None, htf_data=htf_dict,
            closes=closes, highs=highs, lows=lows, regime_bias=regime_data.get("bias"),
            ignore_policy=True,
        )

        if entry_eval.triggered:
            atr = vals.get("atr_14", current_price * 0.008) or current_price * 0.008
            # Replicate the REAL execution-path call (server.py structured_exit_plan,
            # not the unused preliminary analysis-response call): pass regime,
            # round_trip_cost_pct, htf_vah/htf_val, and a reward_risk_target.
            # Supervisor state can't be replayed offline, so we use its documented
            # default (1.8) rather than a live-tuned value -- this is a limitation,
            # not a bug (see LIMITATIONS in the report).
            exit_plan = sa.plan_exit_levels(
                entry_price=current_price, atr=atr, risk_reward_multiple=2.2,
                direction=entry_eval.direction, regime=regime,
                round_trip_cost_pct=ROUND_TRIP_COST_PCT,
                reward_risk_target=1.8,
                htf_vah=htf_dict.get("vah_price"), htf_val=htf_dict.get("val_price"),
            )
            if exit_plan.rr_ok and exit_plan.risk_reward_ratio >= 1.8:
                next_open = m1["open"][i + 1]
                cost_adj = COST_PER_SIDE if entry_eval.direction == "LONG" else -COST_PER_SIDE
                fill_entry = next_open * (1 + cost_adj)
                risk_dist = abs(current_price - exit_plan.stop_loss_price)
                pos = {
                    "setup": entry_eval.setup_name, "regime": regime, "direction": entry_eval.direction,
                    "entry_price": fill_entry, "stop": exit_plan.stop_loss_price,
                    "take_profit": exit_plan.take_profit_price, "initial_risk": risk_dist,
                    "highest": fill_entry, "lowest": fill_entry, "ticks": 0,
                    "entry_time": int(m1["close_time"][i + 1]),
                }
                in_position = True
        i += 1

    if in_position and pos is not None:
        pass  # drop open-at-end position (no forced close)
    return trades


# ---------------------------------------------------------------------------
# Stats aggregation
# ---------------------------------------------------------------------------
def stats_for(trades: list[dict]) -> dict:
    n = len(trades)
    if n == 0:
        return {"trades": 0, "win_rate": None, "avg_r": None, "expectancy_r": None,
                "expectancy_usd": None, "profit_factor": None, "max_consec_losses": 0}
    rs = [t["r_multiple"] for t in trades]
    wins = [r for r in rs if r > 0]
    losses = [r for r in rs if r <= 0]
    win_rate = len(wins) / n
    avg_r = sum(rs) / n
    gross_win = sum(wins)
    gross_loss = -sum(losses)
    pf = (gross_win / gross_loss) if gross_loss > 0 else (float("inf") if gross_win > 0 else 0.0)
    max_consec = 0
    cur = 0
    for r in rs:
        if r <= 0:
            cur += 1
            max_consec = max(max_consec, cur)
        else:
            cur = 0
    return {
        "trades": n, "win_rate": round(win_rate, 4), "avg_r": round(avg_r, 4),
        "expectancy_r": round(avg_r, 4), "expectancy_usd": round(avg_r * RISK_USD_PER_TRADE, 2),
        "profit_factor": (round(pf, 3) if pf != float("inf") else None),
        "max_consec_losses": max_consec,
    }


def split_halves(trades: list[dict]) -> tuple[list[dict], list[dict]]:
    if not trades:
        return [], []
    times = sorted(t["entry_time"] for t in trades)
    mid = times[len(times) // 2]
    first = [t for t in trades if t["entry_time"] < mid]
    second = [t for t in trades if t["entry_time"] >= mid]
    return first, second


def walk_forward_folds(trades: list[dict], n_folds: int = 4) -> dict:
    """Split trades into N consecutive time-ordered folds and report each fold's
    expectancy. These setups have no fitted parameters, so this isn't classic
    train/optimize-then-test walk-forward -- it's the out-of-sample-consistency
    half of that idea: a real edge should hold up across different time slices,
    not just the one lucky window the overall number came from."""
    n = len(trades)
    if n < n_folds * 5:
        return {"n_folds": 0, "fold_expectancies": [], "folds_positive": None}
    ordered = sorted(trades, key=lambda t: t["entry_time"])
    fold_size = len(ordered) // n_folds
    fold_exps = []
    for f in range(n_folds):
        start = f * fold_size
        end = len(ordered) if f == n_folds - 1 else (f + 1) * fold_size
        fold = ordered[start:end]
        if fold:
            rs = [t["r_multiple"] for t in fold]
            fold_exps.append(round(sum(rs) / len(rs), 4))
    positive = sum(1 for e in fold_exps if e > 0)
    return {"n_folds": len(fold_exps), "fold_expectancies": fold_exps, "folds_positive": positive}


def monte_carlo_stats(trades: list[dict], n_sims: int = 1000, seed: int = 42) -> dict:
    """Bootstrap-resample (with replacement) the trade R-multiples n_sims times to see
    the range of outcomes this exact edge could have produced by the luck of trade
    ordering alone, not just the one sequence that actually happened. Reports the 5th
    percentile total return (a bad-luck case) and the 95th percentile max drawdown
    (a bad-luck drawdown). Seeded for reproducibility across runs."""
    n = len(trades)
    if n < 10:
        return {"n_sims": 0, "p5_total_r": None, "p50_total_r": None, "p95_max_drawdown_r": None}
    rs = np.array([t["r_multiple"] for t in trades], dtype=float)
    rng = np.random.default_rng(seed)
    totals = np.empty(n_sims)
    max_dds = np.empty(n_sims)
    for i in range(n_sims):
        sample = rng.choice(rs, size=n, replace=True)
        cum = np.cumsum(sample)
        totals[i] = cum[-1]
        running_max = np.maximum.accumulate(cum)
        max_dds[i] = float((running_max - cum).max())
    return {
        "n_sims": n_sims,
        "p5_total_r": round(float(np.percentile(totals, 5)), 3),
        "p50_total_r": round(float(np.percentile(totals, 50)), 3),
        "p95_max_drawdown_r": round(float(np.percentile(max_dds, 95)), 3),
    }


def jackpot_test(trades: list[dict], trim_pct: float = 0.03) -> dict:
    """Remove the top 2-3% of winning trades by R and recompute expectancy. If the
    edge only exists because of a handful of outlier wins, it was luck, not a real
    edge -- this is the check Kevin Davey calls the jackpot test."""
    n = len(trades)
    if n < 10:
        return {"trades_removed": 0, "expectancy_r_after": None}
    rs_sorted = sorted((t["r_multiple"] for t in trades), reverse=True)
    k = max(1, round(n * trim_pct))
    remaining = rs_sorted[k:]
    exp_after = (sum(remaining) / len(remaining)) if remaining else None
    return {"trades_removed": k, "expectancy_r_after": round(exp_after, 4) if exp_after is not None else None}


def flag_setup(
    overall: dict, first: dict, second: dict,
    mc: dict | None = None, jackpot: dict | None = None, walk_forward: dict | None = None,
) -> str:
    n = overall["trades"]
    if n < 30:
        return "INSUFFICIENT"
    exp = overall["expectancy_r"] or 0.0
    pf = overall.get("profit_factor")
    f_exp = first.get("expectancy_r")
    s_exp = second.get("expectancy_r")
    if exp < 0:
        return "DISABLE"
    if pf is not None and pf > 1.2 and f_exp is not None and s_exp is not None and f_exp > 0 and s_exp > 0:
        # Additional robustness gates -- each can only make KEEP harder to earn, never
        # easier, and each defaults to "pass" only when the stat couldn't be computed
        # (too few trades), never silently waiving a real failure.
        mc_ok = mc is None or mc.get("p5_total_r") is None or mc["p5_total_r"] >= 0
        jackpot_ok = (
            jackpot is None or jackpot.get("expectancy_r_after") is None or jackpot["expectancy_r_after"] > 0
        )
        wf = walk_forward or {}
        n_folds = wf.get("n_folds") or 0
        wf_ok = n_folds == 0 or (wf.get("folds_positive") or 0) >= n_folds / 2.0
        if mc_ok and jackpot_ok and wf_ok:
            return "KEEP"
        return "WATCH"
    return "WATCH"


def main() -> None:
    t0 = time.time()
    all_trades: list[dict] = []
    for sym in SYMBOLS:
        try:
            trades = run_symbol(sym)
            print(f"[{sym}] {len(trades)} trades", flush=True)
            all_trades.extend(trades)
        except Exception as exc:
            print(f"[{sym}] ERROR {exc}", flush=True)

    runtime_s = time.time() - t0

    report: dict = {"runtime_seconds": round(runtime_s, 1), "primary_timeframe": PRIMARY_INTERVAL,
                     "eval_step": EVAL_STEP, "total_trades": len(all_trades),
                     "by_setup": {}, "by_setup_regime": {}, "by_symbol": {}}

    def group(keyfn):
        groups: dict[str, list[dict]] = {}
        for t in all_trades:
            k = keyfn(t)
            groups.setdefault(k, []).append(t)
        out = {}
        for k, trs in groups.items():
            first, second = split_halves(trs)
            overall = stats_for(trs)
            fstats, sstats = stats_for(first), stats_for(second)
            mc = monte_carlo_stats(trs)
            jackpot = jackpot_test(trs)
            wf = walk_forward_folds(trs)
            flag = flag_setup(overall, fstats, sstats, mc=mc, jackpot=jackpot, walk_forward=wf)
            out[k] = {
                "overall": overall, "first_half": fstats, "second_half": sstats,
                "monte_carlo": mc, "jackpot_test": jackpot, "walk_forward": wf,
                "flag": flag,
            }
        return out

    report["by_setup"] = group(lambda t: t["setup"])
    report["by_setup_regime"] = group(lambda t: f"{t['setup']}::{t['regime']}")
    report["by_symbol"] = group(lambda t: t["symbol"])

    KLINES_DIR.parent.mkdir(parents=True, exist_ok=True)
    OUT_JSON.write_text(json.dumps(report, indent=2))

    # Persist the individual trade log (dashboard: "which trades it took"). epoch-ms ->
    # ISO8601 UTC for readability; capped to the most recent 5000 trades to bound file size.
    from datetime import UTC, datetime

    def _iso(ms: int) -> str:
        return datetime.fromtimestamp(ms / 1000.0, UTC).isoformat()

    trades_for_dashboard = sorted(all_trades, key=lambda t: t["entry_time"], reverse=True)[:5000]
    OUT_TRADES_JSON.write_text(json.dumps(
        {
            "generated_at": datetime.now(UTC).isoformat(),
            "total_trades": len(all_trades),
            "shown_trades": len(trades_for_dashboard),
            "trades": [
                {
                    "symbol": t["symbol"],
                    "setup": t["setup"],
                    "regime": t["regime"],
                    "direction": t["direction"],
                    "entry_time": _iso(t["entry_time"]),
                    "exit_time": _iso(t["exit_time"]),
                    "entry_price": round(t["entry_price"], 6),
                    "exit_price": round(t["exit_price"], 6),
                    "r_multiple": round(float(t["r_multiple"]), 4),
                    "pnl_usd": round(float(t["r_multiple"]) * RISK_USD_PER_TRADE, 2),
                    "is_win": bool(t["r_multiple"] > 0),
                    "exit_reason": t["exit_reason"],
                }
                for t in trades_for_dashboard
            ],
        },
        indent=0,
    ))

    md_lines = [
        "# Setup Validation Report", "",
        f"Runtime: {runtime_s/60:.1f} min. Total trades: {len(all_trades)}. "
        f"Eval step: every {EVAL_STEP} closed {PRIMARY_INTERVAL} bar(s) when flat.",
        "",
        "## Limitations",
        "- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.",
        "- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only "
        "entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. "
        "Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.",
        "- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based "
        "chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.",
        "- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not "
        "fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a "
        "training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of "
        "outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge "
        "isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half "
        "checks -- see flag_setup() in this script.",
        "", "## By Setup", "",
        "| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for k, v in sorted(report["by_setup"].items(), key=lambda kv: -kv[1]["overall"]["trades"]):
        o = v["overall"]
        mc = v.get("monte_carlo", {})
        jk = v.get("jackpot_test", {})
        wf = v.get("walk_forward", {})
        wf_str = f"{wf.get('folds_positive')}/{wf.get('n_folds')}" if wf.get("n_folds") else "n/a"
        md_lines.append(
            f"| {k} | {o['trades']} | {o['win_rate']} | {o['avg_r']} | {o['expectancy_r']} | "
            f"{o['expectancy_usd']} | {o['profit_factor']} | {o['max_consec_losses']} | "
            f"{mc.get('p5_total_r')} | {mc.get('p95_max_drawdown_r')} | {jk.get('expectancy_r_after')} | "
            f"{wf_str} | {v['flag']} |"
        )
    md_lines += ["", "## By Setup::Regime", "",
                 "| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |",
                 "|---|---|---|---|---|---|---|---|"]
    for k, v in sorted(report["by_setup_regime"].items(), key=lambda kv: -kv[1]["overall"]["trades"]):
        o = v["overall"]
        md_lines.append(
            f"| {k} | {o['trades']} | {o['win_rate']} | {o['avg_r']} | {o['expectancy_r']} | "
            f"{o['expectancy_usd']} | {o['profit_factor']} | {v['flag']} |"
        )
    md_lines += ["", "## By Symbol", "",
                 "| Symbol | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |",
                 "|---|---|---|---|---|---|---|---|"]
    for k, v in sorted(report["by_symbol"].items(), key=lambda kv: -kv[1]["overall"]["trades"]):
        o = v["overall"]
        md_lines.append(
            f"| {k} | {o['trades']} | {o['win_rate']} | {o['avg_r']} | {o['expectancy_r']} | "
            f"{o['expectancy_usd']} | {o['profit_factor']} | {v['flag']} |"
        )
    OUT_MD.write_text("\n".join(md_lines))
    print(f"DONE in {runtime_s:.1f}s. Wrote {OUT_JSON} and {OUT_MD}")


if __name__ == "__main__":
    main()
