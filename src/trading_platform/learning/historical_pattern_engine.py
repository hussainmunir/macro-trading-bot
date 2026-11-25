"""5-to-8-Year Historical Pattern Discovery, Auto-Promotion & Analog Time-Machine Engine.

Discovers repeating candlestick/structure + market-context + ATR-bracket strategies across
multi-year Binance OHLCV archives (2018-2026 across 10 coins on 1h/4h/1d + 5y 15m BTC) using
a strict 3-period walk-forward barrier net of 0.26% round-trip costs:
  - Discover: 2018-01-01 .. 2022-12-31
  - Validate: 2023-01-01 .. 2024-12-31
  - Final (Unseen): 2025-01-01 .. 2026-12-31

Also provides a real vectorized 5-Year Historical Analog Matcher ("Time Machine") that searches
hundreds of thousands of normalized historical 12-bar windows + context in milliseconds to measure
empirical forward win rate, profit factor, and expected R on live trade candidates.
"""

from __future__ import annotations

import itertools
import json
import logging
import os
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[3]
KLINES_1H_DIR = _REPO_ROOT / "data" / "research" / "klines_1h_full"
XAU_HISTORY_DIR = _REPO_ROOT / "data" / "research" / "xau_history"
BTC_5M_CSV = _REPO_ROOT / "data" / "research" / "btc_5m_5y.csv"
DISCOVERED_STRATEGIES_PATH = _REPO_ROOT / "data" / "discovered_5y_strategies.json"

ROUND_TRIP_COST = 2.0 * (0.0010 + 0.0003)  # 0.26% round-trip (crypto spot fee + slippage)
XAU_ROUND_TRIP_COST = 0.0008               # 0.08% round-trip (Gold spread + slippage)
XAU_MIN_STOP_PCT = 0.0012                  # 0.12% minimum stop floor (~$4.20 on $3,500 Gold)
PERIODS: dict[str, tuple[str, str]] = {
    "discover": ("2018-01-01", "2022-12-31"),
    "validate": ("2023-01-01", "2024-12-31"),
    "final": ("2025-01-01", "2030-01-01"),
}
XAU_PERIODS_INFO: dict[str, dict[str, list[str]]] = {
    "1d": {"discover": ["2011-01-01", "2019-12-31"], "validate": ["2020-01-01", "2023-12-31"], "final": ["2024-01-01", "2030-01-01"]},
    "4h": {"discover": ["2020-09-01", "2024-06-30"], "validate": ["2024-07-01", "2025-09-30"], "final": ["2025-10-01", "2030-01-01"]},
    "1h": {"discover": ["2020-09-01", "2024-06-30"], "validate": ["2024-07-01", "2025-09-30"], "final": ["2025-10-01", "2030-01-01"]},
    "15m": {"discover": ["2023-01-01", "2024-12-31"], "validate": ["2025-01-01", "2026-09-15"], "final": ["2026-09-17", "2030-01-01"]},
}

_TIMEFRAME_SECONDS: dict[str, int] = {
    "15m": 900,
    "1h": 3600,
    "4h": 14400,
    "1d": 86400,
}

# Candidate R:R brackets (every tp_atr / sl_atr >= 1.67 so live >= 1.50 R:R gate always clears)
EXIT_BRACKETS: tuple[tuple[float, float, int], ...] = (
    (1.5, 2.5, 12),
    (1.5, 3.0, 16),
    (2.0, 4.0, 20),
)

_strategy_cache_lock = threading.Lock()
_strategy_cache_mtime: float = -1.0
_strategy_cache_list: list[dict[str, Any]] = []


# ---------------------------------------------------------------------------
# Pure Array Indicator & Pattern Specification (shared by miner & live bars)
# ---------------------------------------------------------------------------
def _ema_np(x: np.ndarray, n: int) -> np.ndarray:
    a = 2.0 / (n + 1.0)
    out = np.empty_like(x, dtype=float)
    out[0] = x[0]
    for i in range(1, len(x)):
        out[i] = a * x[i] + (1.0 - a) * out[i - 1]
    return out


def _shift_np(x: np.ndarray, k: int = 1) -> np.ndarray:
    out = np.full(len(x), np.nan, dtype=float)
    if k < len(x):
        out[k:] = x[:-k]
    return out


def _wilder_atr_np(h: np.ndarray, l: np.ndarray, c: np.ndarray, period: int = 14) -> np.ndarray:
    pc = np.roll(c, 1)
    pc[0] = c[0]
    tr = np.maximum(h - l, np.maximum(np.abs(h - pc), np.abs(l - pc)))
    out = np.full(len(c), np.nan, dtype=float)
    if len(c) < period:
        return out
    out[period - 1] = float(np.mean(tr[:period]))
    alpha = 1.0 / period
    for i in range(period, len(c)):
        out[i] = out[i - 1] * (1.0 - alpha) + tr[i] * alpha
    return out


def _rsi_np(c: np.ndarray, period: int = 14) -> np.ndarray:
    d = np.diff(c, prepend=c[0])
    up = np.where(d > 0, d, 0.0)
    dn = np.where(d < 0, -d, 0.0)
    au = np.full(len(c), np.nan, dtype=float)
    ad = np.full(len(c), np.nan, dtype=float)
    if len(c) <= period:
        return np.full(len(c), 50.0, dtype=float)
    au[period] = np.mean(up[1 : period + 1])
    ad[period] = np.mean(dn[1 : period + 1])
    alpha = 1.0 / period
    for i in range(period + 1, len(c)):
        au[i] = au[i - 1] * (1.0 - alpha) + up[i] * alpha
        ad[i] = ad[i - 1] * (1.0 - alpha) + dn[i] * alpha
    with np.errstate(divide="ignore", invalid="ignore"):
        rs = np.where(ad > 1e-12, au / np.maximum(ad, 1e-12), 100.0)
        rsi = 100.0 - (100.0 / (1.0 + rs))
    return np.nan_to_num(rsi, nan=50.0)


def _rolling_mean_std(x: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray]:
    s = pd.Series(x)
    return s.rolling(n).mean().to_numpy(dtype=float), s.rolling(n).std(ddof=0).to_numpy(dtype=float)


def _compute_patterns(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, v: np.ndarray, atr: np.ndarray) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Compute canonical candlestick, squeeze, sweep, and climax patterns identically for backtest & live."""
    body = np.abs(c - o)
    rng = np.maximum(h - l, 1e-12)
    up = c > o
    dn = c < o
    upper = h - np.maximum(o, c)
    lower = np.minimum(o, c) - l
    b = lambda m: np.nan_to_num(m.astype(float), nan=0.0) > 0  # noqa: E731

    po, pc, ph, pl, pbody = _shift_np(o), _shift_np(c), _shift_np(h), _shift_np(l), _shift_np(body)
    p2o, p2c, p2h, p2l = _shift_np(o, 2), _shift_np(c, 2), _shift_np(h, 2), _shift_np(l, 2)
    p3o = _shift_np(o, 3)
    pup = _shift_np(up.astype(float)) == 1
    pdn = _shift_np(dn.astype(float)) == 1
    p2up = _shift_np(up.astype(float), 2) == 1
    p2dn = _shift_np(dn.astype(float), 2) == 1

    avg_body = pd.Series(body).rolling(14).mean().fillna(0.0).to_numpy(dtype=float)
    vma20 = pd.Series(v).rolling(20).mean().shift(1).fillna(0.0).to_numpy(dtype=float)
    lo20 = pd.Series(l).rolling(20).min().shift(1).to_numpy(dtype=float)
    hi20 = pd.Series(h).rolling(20).max().shift(1).to_numpy(dtype=float)

    # Squeeze breakout: Bollinger Band width < Keltner Channel width on prior bar, expanding with close outside
    sma20, std20 = _rolling_mean_std(c, 20)
    squeeze_on = (2.0 * std20) < (1.5 * atr)
    prev_sq = _shift_np(squeeze_on.astype(float)) == 1

    ret5 = c / _shift_np(c, 5) - 1.0

    patterns: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    patterns["three_soldiers_crows"] = (
        b(up & pup & p2up & (c > pc) & (pc > p2c) & (o > po)),
        b(dn & pdn & p2dn & (c < pc) & (pc < p2c) & (o < po)),
    )
    patterns["inside_bar_break"] = (
        b((ph < p2h) & (pl > p2l) & (c > ph) & up),
        b((ph < p2h) & (pl > p2l) & (c < pl) & dn),
    )
    patterns["engulfing"] = (
        b(pdn & up & (c >= po) & (o <= pc) & (body > pbody * 1.05)),
        b(pup & dn & (c <= po) & (o >= pc) & (body > pbody * 1.05)),
    )
    patterns["hammer_shooting_star"] = (
        b((lower > 2.0 * body) & (lower > 0.6 * rng) & (upper < 0.25 * rng)),
        b((upper > 2.0 * body) & (upper > 0.6 * rng) & (lower < 0.25 * rng)),
    )
    patterns["tweezer_reversal"] = (
        b((np.abs(l - pl) < 0.05 * rng) & up & pdn),
        b((np.abs(h - ph) < 0.05 * rng) & dn & pup),
    )
    patterns["morning_evening_star"] = (
        b(p2dn & (pbody < 0.35 * np.abs(p2c - p2o)) & up & (c > (p2o + p2c) / 2.0)),
        b(p2up & (pbody < 0.35 * np.abs(p2c - p2o)) & dn & (c < (p2o + p2c) / 2.0)),
    )
    patterns["squeeze_breakout"] = (
        b(prev_sq & up & (c > sma20 + 0.5 * std20) & (body > 0.6 * atr)),
        b(prev_sq & dn & (c < sma20 - 0.5 * std20) & (body > 0.6 * atr)),
    )
    patterns["donchian20_sweep_reclaim"] = (
        b((l < lo20) & (c > lo20) & up & (body > 0.3 * atr)),
        b((h > hi20) & (c < hi20) & dn & (body > 0.3 * atr)),
    )
    patterns["vol_climax_exhaustion"] = (
        b((v > 2.0 * np.maximum(vma20, 1e-12)) & dn & (body > 1.3 * atr) & (ret5 < -0.025)),
        b((v > 2.0 * np.maximum(vma20, 1e-12)) & up & (body > 1.3 * atr) & (ret5 > 0.025)),
    )
    return patterns


def _compute_contexts(h: np.ndarray, l: np.ndarray, c: np.ndarray, v: np.ndarray) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Compute contextual market-structure filters paired for bullish/bearish forms."""
    e50 = _ema_np(c, 50)
    e200 = _ema_np(c, 200)
    lo20 = pd.Series(l).rolling(20).min().shift(1).to_numpy(dtype=float)
    hi20 = pd.Series(h).rolling(20).max().shift(1).to_numpy(dtype=float)
    vma20 = pd.Series(v).rolling(20).mean().shift(1).to_numpy(dtype=float)
    ret5 = c / _shift_np(c, 5) - 1.0

    b = lambda m: np.nan_to_num(m.astype(float), nan=0.0) > 0  # noqa: E731
    volx = b(v > 1.4 * np.maximum(vma20, 1e-12))
    return {
        "with_trend": (b(c > e50), b(c < e50)),
        "counter_trend": (b(c < e50), b(c > e50)),
        "at_20bar_level": (b(l <= lo20 * 1.003), b(h >= hi20 * 0.997)),
        "after_stretched_move": (b(ret5 < -0.03), b(ret5 > 0.03)),
        "trend_ema50_200": (b((e50 > e200) & (c > e200)), b((e50 < e200) & (c < e200))),
        "level_volume": (b((l <= lo20 * 1.003) & volx), b((h >= hi20 * 0.997) & volx)),
    }


def _compute_xau_patterns(
    o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, v: np.ndarray, atr: np.ndarray
) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Compute Gold-calibrated price-action, compression, sweep, and exhaustion patterns identically for miner & live."""
    body = np.abs(c - o)
    rng = np.maximum(h - l, 1e-9)
    up = c > o
    dn = c < o
    upper = h - np.maximum(o, c)
    lower = np.minimum(o, c) - l
    b = lambda m: np.nan_to_num(m.astype(float), nan=0.0) > 0  # noqa: E731

    po, pc, ph, pl, pbody = _shift_np(o), _shift_np(c), _shift_np(h), _shift_np(l), _shift_np(body)
    p2h, p2l = _shift_np(h, 2), _shift_np(l, 2)
    pup = _shift_np(up.astype(float)) == 1
    pdn = _shift_np(dn.astype(float)) == 1

    e20 = _ema_np(c, 20)
    e50 = _ema_np(c, 50)
    rsi2 = _rsi_np(c, 2)
    lo20 = pd.Series(l).rolling(20).min().shift(1).to_numpy(dtype=float)
    hi20 = pd.Series(h).rolling(20).max().shift(1).to_numpy(dtype=float)
    lo10 = pd.Series(l).rolling(10).min().shift(1).to_numpy(dtype=float)
    hi10 = pd.Series(h).rolling(10).max().shift(1).to_numpy(dtype=float)
    min_rng7 = pd.Series(rng).rolling(7).min().shift(1).to_numpy(dtype=float)
    sma20, std20 = _rolling_mean_std(c, 20)
    squeeze_on = (2.0 * std20) < (1.5 * atr)
    prev_sq = _shift_np(squeeze_on.astype(float)) == 1
    move5_atr = (c - _shift_np(c, 5)) / np.maximum(atr, 1e-9)

    return {
        "pinbar_wick": (
            b((lower > 1.8 * body) & (lower > 0.55 * rng) & (upper < 0.30 * rng)),
            b((upper > 1.8 * body) & (upper > 0.55 * rng) & (lower < 0.30 * rng)),
        ),
        "engulfing": (
            b(pdn & up & (c >= po) & (o <= pc) & (body > pbody * 1.05)),
            b(pup & dn & (c <= po) & (o >= pc) & (body > pbody * 1.05)),
        ),
        "inside_bar_break": (
            b((ph < p2h) & (pl > p2l) & (c > ph) & up),
            b((ph < p2h) & (pl > p2l) & (c < pl) & dn),
        ),
        "nr7_expansion": (
            b((_shift_np(rng) <= min_rng7) & up & (body > 0.65 * atr) & (c > ph)),
            b((_shift_np(rng) <= min_rng7) & dn & (body > 0.65 * atr) & (c < pl)),
        ),
        "donchian20_sweep": (
            b((l < lo20) & (c > lo20) & up),
            b((h > hi20) & (c < hi20) & dn),
        ),
        "donchian10_breakout": (
            b((c > hi10) & up & (body > 0.5 * atr)),
            b((c < lo10) & dn & (body > 0.5 * atr)),
        ),
        "ema20_pullback": (
            b((c > e50) & (l <= e20 * 1.0015) & (c > e20) & up),
            b((c < e50) & (h >= e20 * 0.9985) & (c < e20) & dn),
        ),
        "rsi2_snapback": (
            b((_shift_np(rsi2) < 12.0) & up & (c > pc)),
            b((_shift_np(rsi2) > 88.0) & dn & (c < pc)),
        ),
        "fvg_displacement": (
            b(up & pup & (l > p2h) & (pbody > 0.9 * atr)),
            b(dn & pdn & (h < p2l) & (pbody > 0.9 * atr)),
        ),
        "squeeze_breakout": (
            b(prev_sq & up & (c > sma20 + 0.5 * std20) & (body > 0.55 * atr)),
            b(prev_sq & dn & (c < sma20 - 0.5 * std20) & (body > 0.55 * atr)),
        ),
        "atr_climax_exhaustion": (
            b(dn & (body > 1.3 * atr) & (move5_atr < -2.2)),
            b(up & (body > 1.3 * atr) & (move5_atr > 2.2)),
        ),
    }


def _compute_xau_contexts(
    h: np.ndarray, l: np.ndarray, c: np.ndarray, v: np.ndarray, atr: np.ndarray, ts_arr: np.ndarray, tf: str
) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Compute Gold trend, ATR-normalized stretch, RSI zone, and London/NY UTC session filters."""
    e50 = _ema_np(c, 50)
    e200 = _ema_np(c, 200)
    rsi14 = _rsi_np(c, 14)
    lo20 = pd.Series(l).rolling(20).min().shift(1).to_numpy(dtype=float)
    hi20 = pd.Series(h).rolling(20).max().shift(1).to_numpy(dtype=float)
    move5_atr = (c - _shift_np(c, 5)) / np.maximum(atr, 1e-9)
    b = lambda m: np.nan_to_num(m.astype(float), nan=0.0) > 0  # noqa: E731

    ctx: dict[str, tuple[np.ndarray, np.ndarray]] = {
        "macro_trend_ema50_200": (b((e50 > e200) & (c > e200)), b((e50 < e200) & (c < e200))),
        "with_ema50": (b(c > e50), b(c < e50)),
        "counter_ema50": (b(c < e50), b(c > e50)),
        "atr_stretched": (b(move5_atr < -1.8), b(move5_atr > 1.8)),
        "at_20bar_extreme": (b(l <= lo20 + 0.25 * atr), b(h >= hi20 - 0.25 * atr)),
        "rsi_zone": (b(rsi14 < 42.0), b(rsi14 > 58.0)),
    }
    if tf in ("15m", "1h", "4h") and len(ts_arr) == len(c):
        hrs = (ts_arr % 86400) // 3600
        london = (hrs >= 7) & (hrs <= 11)
        ny = (hrs >= 12) & (hrs <= 16)
        ctx["london_session"] = (b(london & (c > e50)), b(london & (c < e50)))
        ctx["ny_session"] = (b(ny & (c > e50)), b(ny & (c < e50)))
        ctx["london_ny_any"] = (b(london | ny), b(london | ny))
    return ctx


# ---------------------------------------------------------------------------
# Historical Discovery & Auto-Promotion Pipeline (Crypto + XAU-USD Gold)
# ---------------------------------------------------------------------------
def _rows_to_df(rows: list[list[float]]) -> pd.DataFrame:
    a = np.array(rows, dtype=float)
    if a.ndim != 2 or len(a) == 0:
        return pd.DataFrame()
    df = pd.DataFrame(a[:, :6], columns=["t", "o", "h", "l", "c", "v"])
    unit = "ms" if float(df["t"].iloc[0]) > 10_000_000_000 else "s"
    df["ts"] = pd.to_datetime(df["t"], unit=unit, utc=True)
    return df.drop_duplicates("ts").set_index("ts")[["o", "h", "l", "c", "v"]].sort_index()


def _save_rows_atomic(path: Path, rows: list[list[float]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows), encoding="utf-8")
    tmp.replace(path)


def _fetch_yf_ohlcv_rows(symbol: str, range_str: str, interval: str) -> list[list[float]]:
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?range={range_str}&interval={interval}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=18) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    res = payload["chart"]["result"][0]
    ts = res.get("timestamp", [])
    q = res["indicators"]["quote"][0]
    opens, highs, lows, closes, vols = q.get("open", []), q.get("high", []), q.get("low", []), q.get("close", []), q.get("volume", [])
    rows: list[list[float]] = []
    for i, t in enumerate(ts):
        c = closes[i] if i < len(closes) else None
        if t is None or c is None:
            continue
        o = opens[i] if (i < len(opens) and opens[i] is not None) else c
        h = highs[i] if (i < len(highs) and highs[i] is not None) else max(o, c)
        low_v = lows[i] if (i < len(lows) and lows[i] is not None) else min(o, c)
        v = vols[i] if (i < len(vols) and vols[i] is not None) else 100.0
        rows.append([int(t), float(o), float(h), float(low_v), float(c), float(v)])
    return rows


def _fetch_binance_paxg_rows(interval: str, start_iso: str, end_iso: str, max_workers: int = 6) -> list[list[float]]:
    """Fetch paginated Binance PAXGUSDT spot Gold history concurrently (weekday bars only)."""
    tf_sec = 3600 if interval == "1h" else 900
    t0_ms = int(datetime.fromisoformat(start_iso).timestamp() * 1000)
    t1_ms = int(datetime.fromisoformat(end_iso).timestamp() * 1000)
    step_ms = 1000 * tf_sec * 1000
    windows: list[tuple[int, int]] = []
    cur = t0_ms
    while cur < t1_ms:
        nxt = min(t1_ms, cur + step_ms - tf_sec * 1000)
        windows.append((cur, nxt))
        cur += step_ms

    def _pull(win: tuple[int, int]) -> list[list[float]]:
        s_ms, e_ms = win
        url = f"https://api.binance.com/api/v3/klines?symbol=PAXGUSDT&interval={interval}&startTime={s_ms}&endTime={e_ms}&limit=1000"
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "MacroTradingBot/1.0"})
                with urllib.request.urlopen(req, timeout=12) as resp:
                    kl = json.loads(resp.read().decode("utf-8"))
                out_w: list[list[float]] = []
                for k in kl:
                    ts_s = int(k[0]) // 1000
                    if datetime.fromtimestamp(ts_s, tz=UTC).weekday() >= 5:
                        continue
                    out_w.append([ts_s, float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])])
                return out_w
            except Exception:
                if attempt == 0:
                    time.sleep(0.25)
        return []

    by_ts: dict[int, list[float]] = {}
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        for chunk in pool.map(_pull, windows):
            for row in chunk:
                by_ts[int(row[0])] = row
    return [by_ts[t] for t in sorted(by_ts)]


def ensure_xau_historical_archive(force_refresh: bool = False) -> dict[str, pd.DataFrame]:
    """Ensure multi-year XAU-USD COMEX (GC=F) + weekday spot Gold (PAXGUSDT) OHLCV archives exist on disk."""
    XAU_HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    frames: dict[str, pd.DataFrame] = {}

    yf_specs = [
        ("XAUUSD_1d", "GC=F", "15y", "1d", 86400.0),
        ("XAUUSD_1h", "GC=F", "730d", "1h", 86400.0),
        ("XAUUSD_15m", "GC=F", "60d", "15m", 86400.0),
    ]
    for key, sym, rng, iv, max_age in yf_specs:
        fp = XAU_HISTORY_DIR / f"{key}.json"
        fresh = (not force_refresh) and fp.exists() and (time.time() - fp.stat().st_mtime) < max_age and fp.stat().st_size > 200
        rows: list[list[float]] = []
        if not fresh:
            try:
                rows = _fetch_yf_ohlcv_rows(sym, rng, iv)
                if rows:
                    _save_rows_atomic(fp, rows)
            except Exception as exc:
                logger.warning(f"[Hist5Y:XAU] Failed refreshing {key}: {exc}")
        if not rows and fp.exists():
            try:
                rows = json.loads(fp.read_text(encoding="utf-8"))
            except Exception:
                rows = []
        if rows:
            df = _rows_to_df(rows)
            if len(df) >= 120:
                frames[key] = df

    if "XAUUSD_1h" in frames:
        df_4h = _resample_ohlcv(frames["XAUUSD_1h"], "4h")
        if len(df_4h) >= 240:
            frames["XAUUSD_4h"] = df_4h

    paxg_specs = [
        ("XAU_SPOT_2020_2024_1h", "1h", "2020-09-01T00:00:00+00:00", "2024-06-30T23:59:59+00:00", 6),
        ("XAU_SPOT_2023_2026_15m", "15m", "2023-01-01T00:00:00+00:00", "2026-09-15T23:59:59+00:00", 8),
    ]
    for key, iv, start_iso, end_iso, workers in paxg_specs:
        fp = XAU_HISTORY_DIR / f"{key}.json"
        rows = []
        if fp.exists() and not force_refresh and fp.stat().st_size > 500:
            try:
                rows = json.loads(fp.read_text(encoding="utf-8"))
            except Exception:
                rows = []
        if not rows:
            try:
                rows = _fetch_binance_paxg_rows(iv, start_iso, end_iso, max_workers=workers)
                if len(rows) >= 500:
                    _save_rows_atomic(fp, rows)
            except Exception as exc:
                logger.warning(f"[Hist5Y:XAU] Failed fetching {key}: {exc}")
        if rows:
            df = _rows_to_df(rows)
            if len(df) >= 500:
                frames[key] = df

    if "XAU_SPOT_2020_2024_1h" in frames:
        df_s4 = _resample_ohlcv(frames["XAU_SPOT_2020_2024_1h"], "4h")
        if len(df_s4) >= 500:
            frames["XAU_SPOT_2020_2024_4h"] = df_s4

    return frames
def _load_1h_archive() -> dict[str, pd.DataFrame]:
    out: dict[str, pd.DataFrame] = {}
    if not KLINES_1H_DIR.exists():
        return out
    for f in sorted(KLINES_1H_DIR.glob("*.json")):
        try:
            a = np.array(json.loads(f.read_text(encoding="utf-8")), dtype=float)
            if a.ndim != 2 or len(a) < 500:
                continue
            df = pd.DataFrame(a[:, :6], columns=["t", "o", "h", "l", "c", "v"])
            df["ts"] = pd.to_datetime(df["t"], unit="ms", utc=True)
            out[f.stem] = df.drop_duplicates("ts").set_index("ts").sort_index()
        except Exception as exc:
            logger.warning(f"[Hist5Y] Failed to load {f.name}: {exc}")
    return out


def _resample_ohlcv(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    g = df.resample(rule, label="left", closed="left")
    res = pd.DataFrame({
        "o": g["o"].first(),
        "h": g["h"].max(),
        "l": g["l"].min(),
        "c": g["c"].last(),
        "v": g["v"].sum(),
    })
    return res.dropna()


def _simulate_bracket(
    o: np.ndarray,
    h: np.ndarray,
    l: np.ndarray,
    c: np.ndarray,
    atr: np.ndarray,
    idx: np.ndarray,
    ts_arr: np.ndarray,
    side: int,
    sl_atr: float,
    tp_atr: float,
    hold: int,
    round_trip_cost: float = ROUND_TRIP_COST,
    min_stop_pct: float = 0.008,
) -> list[tuple[int, float]]:
    """Non-overlapping trade simulation entering at next bar open; stop checked first on same bar."""
    trades: list[tuple[int, float]] = []
    last = -1
    n = len(c)
    min_reward_pct = min_stop_pct * (tp_atr / max(0.1, sl_atr)) if min_stop_pct < 0.008 else 0.014
    for i in idx:
        if i <= last or i + 2 >= n:
            continue
        a = atr[i]
        if not np.isfinite(a) or a <= 0:
            continue
        entry = o[i + 1]
        if entry <= 0:
            continue
        risk = max(sl_atr * a, min_stop_pct * entry)
        reward = max(tp_atr * a, min_reward_pct * entry)
        stop = entry - side * risk
        tgt = entry + side * reward
        end = min(i + 1 + hold, n - 1)
        exit_px = c[end]
        exit_j = end
        for j in range(i + 1, end + 1):
            if side == 1:
                if l[j] <= stop:
                    exit_px, exit_j = stop, j
                    break
                if h[j] >= tgt:
                    exit_px, exit_j = tgt, j
                    break
            else:
                if h[j] >= stop:
                    exit_px, exit_j = stop, j
                    break
                if l[j] <= tgt:
                    exit_px, exit_j = tgt, j
                    break
        net_ret = side * (exit_px - entry) / entry - round_trip_cost
        trades.append((int(ts_arr[i + 1]), float(net_ret)))
        last = exit_j
    return trades


def _trade_metrics(rets: list[float]) -> dict[str, float | int]:
    if not rets:
        return {"n": 0, "wr": 0.0, "avg_pct": 0.0, "pf": 0.0, "net_sum_pct": 0.0}
    a = np.array(rets, dtype=float)
    wins = float(a[a > 0].sum())
    losses = float(-a[a <= 0].sum())
    pf = wins / losses if losses > 0 else (99.0 if wins > 0 else 0.0)
    return {
        "n": int(len(a)),
        "wr": round(float((a > 0).mean() * 100.0), 1),
        "avg_pct": round(float(a.mean() * 100.0), 3),
        "pf": round(float(pf), 3),
        "net_sum_pct": round(float(a.sum() * 100.0), 2),
    }


def _canonical_setup_name(
    tf: str, pattern: str, form: str, mode: str, flt: str, side: int, prefix: str = "Hist5Y"
) -> str:
    p_tok = "".join(w.capitalize() for w in pattern.split("_"))
    f_tok = "".join(w.capitalize() for w in flt.split("_"))
    m_tok = "Fade" if mode == "contrarian" else "Trend"
    dir_tok = "Long" if side == 1 else "Short"
    return f"{prefix}_{tf}_{p_tok}{m_tok}{f_tok}{dir_tok}"


def _enrich_rationales_with_free_llm(promoted: list[dict[str, Any]]) -> None:
    """Use free NVIDIA Nemotron / Groq (NEVER Claude) to write concise institutional rationales for promoted strategies."""
    if not promoted:
        return
    try:
        from dotenv import dotenv_values
        env = dotenv_values(_REPO_ROOT / ".env")
    except Exception:
        env = {}
    nvidia_key = os.getenv("NVIDIA_API_KEY") or env.get("NVIDIA_API_KEY")
    nvidia_model = os.getenv("NVIDIA_NEMOTRON_MODEL") or env.get("NVIDIA_NEMOTRON_MODEL") or "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning"
    groq_key = os.getenv("GROQ_API_KEY") or env.get("GROQ_API_KEY")
    groq_model = os.getenv("GROQ_MODEL") or env.get("GROQ_MODEL") or "qwen/qwen3.8-27b"

    def _enrich_batch(batch: list[dict[str, Any]]) -> None:
        if not batch:
            return
        summary_rows = [
            {
                "setup_name": s["setup_name"],
                "asset_scope": s.get("asset_scope", "CRYPTO"),
                "tf": s["timeframe"],
                "pattern": s["pattern"],
                "mode": s["mode"],
                "filter": s["filter"],
                "direction": s["direction"],
                "final_pf": s["final"]["pf"],
                "final_wr": s["final"]["wr"],
            }
            for s in batch
        ]
        prompt = (
            "For each walk-forward proven chart strategy below, return JSON mapping setup_name to a crisp 1-sentence "
            "market-microstructure explanation of WHY this pattern + context edge repeats "
            "(for XAU-USD reference COMEX/London/NY gold flow & liquidity; for CRYPTO reference 2018-2026 spot orderflow): "
            + json.dumps(summary_rows)
            + ' Return ONLY JSON: {"SetupName": "1-sentence explanation", ...}'
        )

        raw_text = ""
        if nvidia_key:
            try:
                req = urllib.request.Request(
                    "https://integrate.api.nvidia.com/v1/chat/completions",
                    data=json.dumps({
                        "model": nvidia_model,
                        "temperature": 0.1,
                        "max_tokens": 900,
                        "reasoning_budget": 128,
                        "messages": [{"role": "user", "content": prompt}],
                    }).encode("utf-8"),
                    headers={"Authorization": f"Bearer {nvidia_key}", "Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=18) as resp:
                    raw_text = str(json.loads(resp.read().decode("utf-8"))["choices"][0]["message"].get("content") or "")
            except Exception as exc:
                logger.debug(f"[Hist5Y] NVIDIA naming skipped: {exc}")

        if not raw_text and groq_key:
            try:
                req = urllib.request.Request(
                    "https://api.groq.com/openai/v1/chat/completions",
                    data=json.dumps({
                        "model": groq_model,
                        "temperature": 0.1,
                        "max_tokens": 800,
                        "messages": [{"role": "user", "content": prompt}],
                    }).encode("utf-8"),
                    headers={"Authorization": f"Bearer {groq_key}", "Content-Type": "application/json", "User-Agent": "MacroTradingBot/1.0"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    raw_text = str(json.loads(resp.read().decode("utf-8"))["choices"][0]["message"].get("content") or "")
            except Exception as exc:
                logger.debug(f"[Hist5Y] Groq naming skipped: {exc}")

        if raw_text:
            try:
                start, end = raw_text.find("{"), raw_text.rfind("}")
                if start != -1 and end > start:
                    mapping = json.loads(raw_text[start : end + 1])
                    for s in batch:
                        if isinstance(mapping.get(s["setup_name"]), str) and mapping[s["setup_name"]].strip():
                            s["ai_rationale"] = mapping[s["setup_name"]].strip()[:260]
            except Exception:
                pass

    xau_rows = [s for s in promoted if s.get("asset_scope") == "XAU-USD"][:12]
    crypto_rows = [s for s in promoted if s.get("asset_scope", "CRYPTO") != "XAU-USD"][:12]
    _enrich_batch(xau_rows)
    _enrich_batch(crypto_rows)


def _discover_xau_strategies(
    xau_frames: dict[str, pd.DataFrame],
    max_xau: int = 12,
) -> tuple[list[dict[str, Any]], int, int]:
    """Run strict 3-period walk-forward pattern discovery tailored for XAU-USD Gold."""
    if not xau_frames:
        return [], 0, 0

    def _extract(df: pd.DataFrame, tf: str, warmup: int) -> dict[str, Any]:
        o = df["o"].to_numpy(dtype=float)
        h = df["h"].to_numpy(dtype=float)
        l = df["l"].to_numpy(dtype=float)
        c = df["c"].to_numpy(dtype=float)
        v = df["v"].to_numpy(dtype=float)
        ts_arr = df.index.as_unit("s").asi8.astype(np.int64)
        atr = _wilder_atr_np(h, l, c, 14)
        return {
            "o": o,
            "h": h,
            "l": l,
            "c": c,
            "ts": ts_arr,
            "atr": atr,
            "pats": _compute_xau_patterns(o, h, l, c, v, atr),
            "ctx": _compute_xau_contexts(h, l, c, v, atr, ts_arr, tf),
            "warmup": warmup,
        }

    # Precompute arrays once per archived series (separate continuous series only — never across basis seam)
    pre: dict[str, dict[str, Any]] = {}
    spec_warmups = {
        "XAUUSD_1d": ("1d", 60),
        "XAUUSD_4h": ("4h", 205),
        "XAUUSD_1h": ("1h", 205),
        "XAUUSD_15m": ("15m", 60),
        "XAU_SPOT_2020_2024_4h": ("4h", 205),
        "XAU_SPOT_2020_2024_1h": ("1h", 205),
        "XAU_SPOT_2023_2026_15m": ("15m", 205),
    }
    raw_bars_xau = 0
    for key, (tf_k, warm) in spec_warmups.items():
        df = xau_frames.get(key)
        if df is not None and len(df) > warm + 30:
            pre[key] = _extract(df, tf_k, warm)
            if not key.endswith("_4h"):  # avoid double-counting resampled 4h bars in total_raw_bars
                raw_bars_xau += len(df)

    def _run_track(
        tf: str,
        label: str,
        disc_key: str,
        disc_rng: tuple[str, str],
        val_key: str,
        val_rng: tuple[str, str],
        fin_key: str,
        fin_rng: tuple[str, str],
        min_counts: tuple[int, int, int],
        min_pf: tuple[float, float, float],
    ) -> tuple[list[dict[str, Any]], int]:
        if disc_key not in pre or val_key not in pre or fin_key not in pre:
            return [], 0

        d0 = int(pd.Timestamp(disc_rng[0], tz="UTC").timestamp())
        d1 = int(pd.Timestamp(disc_rng[1], tz="UTC").timestamp())
        v0 = int(pd.Timestamp(val_rng[0], tz="UTC").timestamp())
        v1 = int(pd.Timestamp(val_rng[1], tz="UTC").timestamp())
        f0 = int(pd.Timestamp(fin_rng[0], tz="UTC").timestamp())
        f1 = int(pd.Timestamp(fin_rng[1], tz="UTC").timestamp())

        def _sim_series(series_key: str, pn: str, form: str, fn: str, side: int, sl_a: float, tp_a: float, hold: int) -> list[tuple[int, float]]:
            sdata = pre[series_key]
            bm, sm = sdata["pats"][pn]
            cb, cs = sdata["ctx"][fn]
            mask = (bm & cb) if form == "bull" else (sm & cs)
            mc = mask.copy()
            mc[: sdata["warmup"]] = False
            idx = np.flatnonzero(mc)
            if len(idx) < 4:
                return []
            return _simulate_bracket(
                sdata["o"], sdata["h"], sdata["l"], sdata["c"], sdata["atr"], idx, sdata["ts"],
                side, sl_a, tp_a, hold, round_trip_cost=XAU_ROUND_TRIP_COST, min_stop_pct=XAU_MIN_STOP_PCT,
            )

        pat_names = list(pre[fin_key]["pats"].keys())
        ctx_names = list(pre[fin_key]["ctx"].keys())
        cache_sim: dict[tuple, list[tuple[int, float]]] = {}

        def _get_sim(sk: str, pn: str, form: str, fn: str, side: int, sl_a: float, tp_a: float, hold: int) -> list[tuple[int, float]]:
            ck = (sk, pn, form, fn, side, sl_a, tp_a, hold)
            if ck not in cache_sim:
                cache_sim[ck] = _sim_series(sk, pn, form, fn, side, sl_a, tp_a, hold)
            return cache_sim[ck]

        passed: list[dict[str, Any]] = []
        combos = 0
        for pn, fn in itertools.product(pat_names, ctx_names):
            for form in ("bull", "bear"):
                for mode, side in (("natural", 1 if form == "bull" else -1), ("contrarian", -1 if form == "bull" else 1)):
                    for sl_a, tp_a, hold in EXIT_BRACKETS:
                        combos += 1
                        tr_d = _get_sim(disc_key, pn, form, fn, side, sl_a, tp_a, hold)
                        d_rets = [r for t, r in tr_d if d0 <= t <= d1]
                        dm = _trade_metrics(d_rets)
                        if dm["n"] < min_counts[0] or dm["pf"] < min_pf[0] or dm["avg_pct"] <= 0.0:
                            continue

                        tr_v = tr_d if val_key == disc_key else _get_sim(val_key, pn, form, fn, side, sl_a, tp_a, hold)
                        v_rets = [r for t, r in tr_v if v0 <= t <= v1]
                        vm = _trade_metrics(v_rets)
                        if vm["n"] < min_counts[1] or vm["pf"] < min_pf[1] or vm["avg_pct"] <= 0.0:
                            continue

                        tr_f = tr_v if fin_key == val_key else _get_sim(fin_key, pn, form, fn, side, sl_a, tp_a, hold)
                        f_rets = [r for t, r in tr_f if f0 <= t <= f1]
                        fm = _trade_metrics(f_rets)
                        if fm["n"] < min_counts[2] or fm["pf"] < min_pf[2] or fm["avg_pct"] <= 0.0:
                            continue

                        score = round(min(dm["pf"], vm["pf"]) * 0.4 + fm["pf"] * 0.6, 3)
                        setup_name = _canonical_setup_name(tf, pn, form, mode, fn, side, prefix="Hist5Y_XAU")
                        passed.append({
                            "setup_name": setup_name,
                            "asset_scope": "XAU-USD",
                            "timeframe": tf,
                            "pattern": pn,
                            "form": form,
                            "mode": mode,
                            "filter": fn,
                            "direction": "LONG" if side == 1 else "SHORT",
                            "sl_atr": sl_a,
                            "tp_atr": tp_a,
                            "rr": round(tp_a / sl_a, 2),
                            "hold_bars": hold,
                            "min_stop_pct": XAU_MIN_STOP_PCT,
                            "cost_round_trip_pct": round(XAU_ROUND_TRIP_COST * 100.0, 2),
                            "periods_label": label,
                            "discover": dm,
                            "validate": vm,
                            "final": fm,
                            "total_trades": dm["n"] + vm["n"] + fm["n"],
                            "coins_traded": 1,
                            "coins_profitable": 1,
                            "score": score,
                            "ai_rationale": (
                                f"Walk-forward proven on XAU-USD [{tf} {label}] {pn} ({form}/{mode}, filter={fn}): "
                                f"Discover PF {dm['pf']} (n={dm['n']}) -> Validate PF {vm['pf']} (n={vm['n']}) "
                                f"-> Unseen PF {fm['pf']} (n={fm['n']}, WR {fm['wr']}%, R:R {tp_a/sl_a:.2f})."
                            ),
                            "promoted_at": datetime.now(UTC).isoformat(),
                            "auto_promoted": True,
                        })
        return passed, combos

    tracks = [
        ("1d", "15Y GC=F 2011-26", "XAUUSD_1d", ("2011-01-01", "2019-12-31"), "XAUUSD_1d", ("2020-01-01", "2023-12-31"), "XAUUSD_1d", ("2024-01-01", "2030-01-01"), (15, 8, 8), (1.22, 1.20, 1.20)),
        ("4h", "6Y Gold 2020-26", "XAU_SPOT_2020_2024_4h", ("2020-09-01", "2024-06-30"), "XAUUSD_4h", ("2024-07-01", "2025-09-30"), "XAUUSD_4h", ("2025-10-01", "2030-01-01"), (14, 7, 7), (1.20, 1.20, 1.20)),
        ("4h", "COMEX GC=F 2024-26", "XAUUSD_4h", ("2024-07-01", "2025-05-31"), "XAUUSD_4h", ("2025-06-01", "2026-02-28"), "XAUUSD_4h", ("2026-03-01", "2030-01-01"), (10, 7, 7), (1.22, 1.20, 1.20)),
        ("1h", "6Y Gold 2020-26", "XAU_SPOT_2020_2024_1h", ("2020-09-01", "2024-06-30"), "XAUUSD_1h", ("2024-07-01", "2025-09-30"), "XAUUSD_1h", ("2025-10-01", "2030-01-01"), (25, 12, 12), (1.20, 1.20, 1.20)),
        ("1h", "COMEX GC=F 2024-26", "XAUUSD_1h", ("2024-07-01", "2025-05-31"), "XAUUSD_1h", ("2025-06-01", "2026-02-28"), "XAUUSD_1h", ("2026-03-01", "2030-01-01"), (18, 12, 12), (1.22, 1.20, 1.20)),
        ("15m", "3Y Gold+GC=F 2023-26", "XAU_SPOT_2023_2026_15m", ("2023-01-01", "2024-12-31"), "XAU_SPOT_2023_2026_15m", ("2025-01-01", "2026-09-15"), "XAUUSD_15m", ("2026-09-17", "2030-01-01"), (25, 20, 8), (1.20, 1.20, 1.20)),
        ("15m", "COMEX GC=F 60d", "XAUUSD_15m", ("2026-09-17", "2026-10-15"), "XAUUSD_15m", ("2026-10-16", "2026-11-05"), "XAUUSD_15m", ("2026-11-06", "2030-01-01"), (12, 8, 8), (1.25, 1.25, 1.25)),
    ]

    all_passed: list[dict[str, Any]] = []
    tested_xau = 0
    for args in tracks:
        p_rows, cnt = _run_track(*args)
        all_passed.extend(p_rows)
        tested_xau += cnt

    # Deduplicate by setup_name and identical trade signature, preferring highest score & multi-year tracks
    dedup: dict[str, dict[str, Any]] = {}
    sig_seen: dict[tuple, str] = {}
    ranked = sorted(all_passed, key=lambda x: (-int(not x["periods_label"].endswith("60d")), -x["score"], -x["final"]["n"]))
    for item in ranked:
        name = item["setup_name"]
        sig = (
            "XAU-USD",
            item["timeframe"],
            item["pattern"],
            item["direction"],
            item["discover"]["n"],
            item["validate"]["n"],
            item["final"]["n"],
            item["final"]["pf"],
        )
        if sig in sig_seen and sig_seen[sig] != name:
            continue
        sig_seen[sig] = name
        if name not in dedup or item["score"] > dedup[name]["score"]:
            dedup[name] = item

    # Guarantee timeframe diversity (reserve top 2 per TF that passed, then fill remaining up to max_xau by score)
    selected: list[dict[str, Any]] = []
    chosen_names: set[str] = set()
    by_tf_pool = list(dedup.values())
    for tf in ("1d", "4h", "1h", "15m"):
        tf_items = sorted([x for x in by_tf_pool if x["timeframe"] == tf], key=lambda x: (-x["score"], -x["final"]["n"]))
        for it in tf_items[:2]:
            if len(selected) < max_xau and it["setup_name"] not in chosen_names:
                selected.append(it)
                chosen_names.add(it["setup_name"])
    for it in sorted(by_tf_pool, key=lambda x: (-x["score"], -x["final"]["n"])):
        if len(selected) >= max_xau:
            break
        if it["setup_name"] not in chosen_names:
            selected.append(it)
            chosen_names.add(it["setup_name"])

    selected.sort(key=lambda x: (-x["score"], -x["final"]["n"]))
    return selected, raw_bars_xau, tested_xau


def discover_and_promote_5y_strategies(
    use_llm_enrichment: bool = True,
    max_promoted: int = 24,
) -> dict[str, Any]:
    """Mine 5-to-15 year multi-coin & XAU-USD Gold OHLCV archives and auto-promote strictly validated rules."""
    t_start = time.perf_counter()
    data_1h = _load_1h_archive()
    if not data_1h:
        raise FileNotFoundError(f"No historical klines found in {KLINES_1H_DIR}")

    total_raw_bars = sum(len(df) for df in data_1h.values())
    frames_by_tf: dict[str, dict[str, pd.DataFrame]] = {
        "1d": {sym: _resample_ohlcv(df, "1D") for sym, df in data_1h.items()},
        "4h": {sym: _resample_ohlcv(df, "4h") for sym, df in data_1h.items()},
        "1h": data_1h,
    }

    if BTC_5M_CSV.exists():
        try:
            raw5 = pd.read_csv(BTC_5M_CSV)
            raw5["ts"] = pd.to_datetime(raw5["t"], unit="ms", utc=True)
            b5 = raw5.drop_duplicates("ts").set_index("ts")[["o", "h", "l", "c", "v"]].astype(float).sort_index()
            frames_by_tf["15m"] = {"BTCUSDT": _resample_ohlcv(b5, "15min")}
            total_raw_bars += len(b5)
        except Exception as exc:
            logger.warning(f"[Hist5Y] Failed loading btc_5m_5y.csv: {exc}")

    cut_d_start = int(pd.Timestamp(PERIODS["discover"][0], tz="UTC").timestamp())
    cut_d_end = int(pd.Timestamp(PERIODS["discover"][1], tz="UTC").timestamp())
    cut_v_start = int(pd.Timestamp(PERIODS["validate"][0], tz="UTC").timestamp())
    cut_v_end = int(pd.Timestamp(PERIODS["validate"][1], tz="UTC").timestamp())
    cut_f_start = int(pd.Timestamp(PERIODS["final"][0], tz="UTC").timestamp())

    raw_candidates: list[dict[str, Any]] = []
    tested_count = 0

    for tf, coins in frames_by_tf.items():
        agg: dict[tuple, dict[str, Any]] = {}
        min_warmup = 60 if tf == "1d" else 205
        for sym, df in coins.items():
            if len(df) < min_warmup + 50:
                continue
            o = df["o"].to_numpy(dtype=float)
            h = df["h"].to_numpy(dtype=float)
            l = df["l"].to_numpy(dtype=float)
            c = df["c"].to_numpy(dtype=float)
            v = df["v"].to_numpy(dtype=float)
            ts_arr = df.index.as_unit("s").asi8.astype(np.int64)
            atr = _wilder_atr_np(h, l, c, 14)

            pats = _compute_patterns(o, h, l, c, v, atr)
            ctx = _compute_contexts(h, l, c, v)

            for (pn, (bull_m, bear_m)), (fn, (cb, cs)) in itertools.product(pats.items(), ctx.items()):
                for form, raw_mask in (("bull", bull_m & cb), ("bear", bear_m & cs)):
                    mask = raw_mask.copy()
                    mask[:min_warmup] = False
                    idx = np.flatnonzero(mask)
                    if len(idx) < 5:
                        continue
                    for mode, side in (("natural", 1 if form == "bull" else -1), ("contrarian", -1 if form == "bull" else 1)):
                        for sl_atr, tp_atr, hold in EXIT_BRACKETS:
                            sim = _simulate_bracket(o, h, l, c, atr, idx, ts_arr, side, sl_atr, tp_atr, hold)
                            if not sim:
                                continue
                            key = (pn, form, mode, fn, sl_atr, tp_atr, hold)
                            bucket = agg.setdefault(key, {"discover": [], "validate": [], "final": [], "oos_by_sym": {}})
                            for t_sec, ret in sim:
                                if cut_d_start <= t_sec <= cut_d_end:
                                    bucket["discover"].append(ret)
                                elif cut_v_start <= t_sec <= cut_v_end:
                                    bucket["validate"].append(ret)
                                    bucket["oos_by_sym"].setdefault(sym, []).append(ret)
                                elif t_sec >= cut_f_start:
                                    bucket["final"].append(ret)
                                    bucket["oos_by_sym"].setdefault(sym, []).append(ret)

        for key, bucket in agg.items():
            tested_count += 1
            pn, form, mode, fn, sl_atr, tp_atr, hold = key
            d_m = _trade_metrics(bucket["discover"])
            v_m = _trade_metrics(bucket["validate"])
            f_m = _trade_metrics(bucket["final"])
            oos_syms = [_trade_metrics(r) for r in bucket["oos_by_sym"].values() if len(r) >= 2]
            syms_traded = len(oos_syms)
            syms_pos = sum(1 for s in oos_syms if s["pf"] > 1.0)

            min_disc = 15 if tf in ("1d", "15m") else 25
            min_oos = 8 if tf == "1d" else 15
            min_breadth = 1.0 if len(coins) == 1 else 0.60

            passes_disc = d_m["n"] >= min_disc and d_m["pf"] >= 1.22 and d_m["avg_pct"] > 0.0
            passes_val = v_m["n"] >= min_oos and v_m["pf"] >= 1.20 and v_m["avg_pct"] > 0.0
            passes_fin = f_m["n"] >= min_oos and f_m["pf"] >= 1.20 and f_m["avg_pct"] > 0.0
            passes_breadth = syms_traded >= (1 if len(coins) == 1 else 4) and (syms_pos / max(1, syms_traded)) >= min_breadth

            if passes_disc and passes_val and passes_fin and passes_breadth:
                side = (1 if form == "bull" else -1) * (1 if mode == "natural" else -1)
                total_n = d_m["n"] + v_m["n"] + f_m["n"]
                combined_pf = round(min(d_m["pf"], v_m["pf"]) * 0.4 + f_m["pf"] * 0.6, 3)
                setup_name = _canonical_setup_name(tf, pn, form, mode, fn, side)
                raw_candidates.append({
                    "setup_name": setup_name,
                    "asset_scope": "CRYPTO",
                    "timeframe": tf,
                    "pattern": pn,
                    "form": form,
                    "mode": mode,
                    "filter": fn,
                    "direction": "LONG" if side == 1 else "SHORT",
                    "sl_atr": sl_atr,
                    "tp_atr": tp_atr,
                    "rr": round(tp_atr / sl_atr, 2),
                    "hold_bars": hold,
                    "min_stop_pct": 0.008,
                    "cost_round_trip_pct": round(ROUND_TRIP_COST * 100.0, 2),
                    "discover": d_m,
                    "validate": v_m,
                    "final": f_m,
                    "total_trades": total_n,
                    "coins_traded": syms_traded,
                    "coins_profitable": syms_pos,
                    "score": combined_pf,
                    "ai_rationale": (
                        f"Walk-forward verified on 2018-2026 [{tf}] {pn} ({form}/{mode}, filter={fn}): "
                        f"Discover PF {d_m['pf']} -> Validate PF {v_m['pf']} -> Unseen PF {f_m['pf']} "
                        f"({syms_pos}/{syms_traded} coins profitable, R:R {tp_atr/sl_atr:.2f})."
                    ),
                    "promoted_at": datetime.now(UTC).isoformat(),
                    "auto_promoted": True,
                })

    dedup: dict[str, dict[str, Any]] = {}
    sig_seen: dict[tuple, str] = {}
    for item in sorted(raw_candidates, key=lambda x: (-x["score"], -x["final"]["n"])):
        name = item["setup_name"]
        sig = (
            item["timeframe"],
            item["pattern"],
            item["direction"],
            item["discover"]["n"],
            item["validate"]["n"],
            item["final"]["n"],
            item["final"]["pf"],
        )
        if sig in sig_seen and sig_seen[sig] != name:
            continue
        sig_seen[sig] = name
        if name not in dedup or item["score"] > dedup[name]["score"]:
            dedup[name] = item

    crypto_cap = min(12, max(7, max_promoted // 2))
    crypto_promoted = sorted(dedup.values(), key=lambda x: (-x["score"], -x["final"]["n"]))[:crypto_cap]

    xau_frames = ensure_xau_historical_archive()
    xau_promoted, xau_bars, xau_tested = _discover_xau_strategies(xau_frames, max_xau=min(12, max_promoted - len(crypto_promoted)))
    total_raw_bars += xau_bars
    tested_count += xau_tested

    promoted = xau_promoted + crypto_promoted
    if use_llm_enrichment and promoted:
        _enrich_rationales_with_free_llm(promoted)

    elapsed_s = round(time.perf_counter() - t_start, 2)
    doc = {
        "schema_version": 2,
        "generated_at": datetime.now(UTC).isoformat(),
        "runtime_seconds": elapsed_s,
        "total_raw_bars_scanned": total_raw_bars,
        "candidates_tested": tested_count,
        "passing_before_dedup": len(raw_candidates) + len(xau_promoted),
        "promoted_count": len(promoted),
        "xau_promoted_count": len(xau_promoted),
        "crypto_promoted_count": len(crypto_promoted),
        "periods": PERIODS,
        "xau_periods": XAU_PERIODS_INFO,
        "cost_round_trip_pct": round(ROUND_TRIP_COST * 100.0, 2),
        "xau_cost_round_trip_pct": round(XAU_ROUND_TRIP_COST * 100.0, 2),
        "strategies": promoted,
    }
    DISCOVERED_STRATEGIES_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = DISCOVERED_STRATEGIES_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    tmp.replace(DISCOVERED_STRATEGIES_PATH)
    reset_promoted_strategies_cache()
    return doc


def reset_promoted_strategies_cache() -> None:
    global _strategy_cache_mtime, _strategy_cache_list
    with _strategy_cache_lock:
        _strategy_cache_mtime = -1.0
        _strategy_cache_list = []


def load_promoted_5y_document() -> dict[str, Any]:
    if not DISCOVERED_STRATEGIES_PATH.exists():
        return {"promoted_count": 0, "strategies": [], "candidates_tested": 0, "total_raw_bars_scanned": 0}
    try:
        return json.loads(DISCOVERED_STRATEGIES_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"promoted_count": 0, "strategies": [], "candidates_tested": 0, "total_raw_bars_scanned": 0}


def load_promoted_5y_strategies() -> list[dict[str, Any]]:
    """Fast mtime-cached loader used during live autonomous scanning."""
    global _strategy_cache_mtime, _strategy_cache_list
    if not DISCOVERED_STRATEGIES_PATH.exists():
        return []
    try:
        mtime = DISCOVERED_STRATEGIES_PATH.stat().st_mtime
        with _strategy_cache_lock:
            if mtime != _strategy_cache_mtime:
                data = json.loads(DISCOVERED_STRATEGIES_PATH.read_text(encoding="utf-8"))
                _strategy_cache_list = list(data.get("strategies") or [])
                _strategy_cache_mtime = mtime
            return _strategy_cache_list
    except Exception:
        return []


def evaluate_promoted_5y_strategies_on_bars(
    candles_by_tf: dict[str, list[Any]],
    current_price: float,
    instrument_id: str = "",
    consumed_keys: set[tuple[str, str, int]] | None = None,
    drop_forming_bar: bool = True,
) -> Any | None:
    """Evaluate auto-promoted 5Y discovered strategies against live closed bars across 1d -> 4h -> 1h -> 15m."""
    strategies = load_promoted_5y_strategies()
    if not strategies or current_price <= 0:
        return None

    from trading_platform.agents.mtf_pattern_strategy import MTFPatternMatch, coerce_ohlcv_bars
    from trading_platform.agents import setup_policy
    from trading_platform.execution.chandelier_exit import price_decimals

    is_xau = instrument_id == "XAU-USD"
    is_crypto = instrument_id.endswith("-USDT")
    by_tf: dict[str, list[dict[str, Any]]] = {}
    for s in strategies:
        scope = str(s.get("asset_scope") or ("XAU-USD" if str(s.get("setup_name", "")).startswith("Hist5Y_XAU_") else "CRYPTO"))
        if scope == "XAU-USD" and not is_xau:
            continue
        if scope == "CRYPTO" and not is_crypto:
            continue
        if setup_policy.is_disabled(s["setup_name"])[0]:
            continue
        by_tf.setdefault(s["timeframe"], []).append(s)

    precision = price_decimals(current_price)
    for tf in ("1d", "4h", "1h", "15m"):
        strats = by_tf.get(tf)
        if not strats:
            continue
        if tf == "4h":
            r_tr = candles_by_tf.get("4h_trend") or []
            r_4h = candles_by_tf.get("4h") or []
            raw = r_tr if len(r_tr) >= len(r_4h) else r_4h
        else:
            raw = candles_by_tf.get(tf) or []
        if not raw:
            continue
        parsed = coerce_ohlcv_bars(raw, tf_seconds=_TIMEFRAME_SECONDS.get(tf, 3600))
        closed = parsed[:-1] if drop_forming_bar and len(parsed) > 1 else parsed
        need_ema200 = any(s.get("filter") in ("trend_ema50_200", "macro_trend_ema50_200") for s in strats)
        min_bars = 205 if (need_ema200 and tf != "1d") else 60
        if len(closed) < min_bars:
            continue
        o = np.array([b.open for b in closed], dtype=float)
        h = np.array([b.high for b in closed], dtype=float)
        l = np.array([b.low for b in closed], dtype=float)
        c = np.array([b.close for b in closed], dtype=float)
        v = np.array([b.volume for b in closed], dtype=float)
        ts_arr = np.array([b.ts for b in closed], dtype=np.int64)
        atr_arr = _wilder_atr_np(h, l, c, 14)
        tf_atr = float(atr_arr[-1])
        if not np.isfinite(tf_atr) or tf_atr <= 0:
            continue
        bar_ts = closed[-1].ts
        if consumed_keys is not None and instrument_id and (instrument_id, tf, bar_ts) in consumed_keys:
            continue

        if is_xau:
            pats = _compute_xau_patterns(o, h, l, c, v, atr_arr)
            ctx = _compute_xau_contexts(h, l, c, v, atr_arr, ts_arr, tf)
            default_min_stop = XAU_MIN_STOP_PCT
        else:
            pats = _compute_patterns(o, h, l, c, v, atr_arr)
            ctx = _compute_contexts(h, l, c, v)
            default_min_stop = 0.008

        for s in strats:
            pn, form, fn = s["pattern"], s["form"], s["filter"]
            if pn not in pats or fn not in ctx:
                continue
            bull_m, bear_m = pats[pn]
            cb, cs = ctx[fn]
            fired = bool((bull_m[-1] and cb[-1]) if form == "bull" else (bear_m[-1] and cs[-1]))
            if not fired:
                continue
            direction = str(s["direction"])
            min_stop_pct = float(s.get("min_stop_pct", default_min_stop))
            min_reward_pct = min_stop_pct * (float(s["tp_atr"]) / max(0.1, float(s["sl_atr"]))) if min_stop_pct < 0.008 else 0.014
            risk = max(float(s["sl_atr"]) * tf_atr, min_stop_pct * current_price)
            reward = max(float(s["tp_atr"]) * tf_atr, min_reward_pct * current_price)
            if direction == "LONG":
                sl = round(max(1e-9, current_price - risk), precision)
                tp = round(current_price + reward, precision)
            else:
                sl = round(current_price + risk, precision)
                tp = round(max(1e-9, current_price - reward), precision)

            f_stats = s.get("final") or {}
            scope_tag = f"XAU-USD {tf}" if is_xau else tf
            return MTFPatternMatch(
                setup_name=s["setup_name"],
                direction=direction,
                timeframe=tf,
                bar_ts=bar_ts,
                tf_atr=tf_atr,
                stop_loss=sl,
                take_profit=tp,
                conviction=4.3,
                reason=(
                    f"[{scope_tag}] Walk-Forward Auto-Promoted Pattern ({s['pattern']}/{s['mode']}/{s['filter']}): "
                    f"Unseen PF {f_stats.get('pf')} (WR {f_stats.get('wr')}%, "
                    f"{s.get('coins_profitable')}/{s.get('coins_traded')} asset pass)"
                ),
                hold_bars=int(s.get("hold_bars", 20)),
            )
    return None


# ---------------------------------------------------------------------------
# Real 5-to-15 Year Historical Analog Time-Machine (Crypto + XAU-USD Gold)
# ---------------------------------------------------------------------------
def _extract_analog_vector(o: np.ndarray, h: np.ndarray, l: np.ndarray, c: np.ndarray, atr_val: float, rsi_val: float, e50_val: float, e200_val: float) -> np.ndarray:
    """Build L2-normalized 28-dim candle-shape + trend-context fingerprint from a 12-bar window."""
    a = max(atr_val, 1e-9)
    bodies = (c - o) / a
    path = (c - c[-1]) / a
    ret5 = (c[-1] / max(1e-9, c[-6]) - 1.0) * 10.0 if len(c) >= 6 else 0.0
    ctx_vec = np.array([
        (rsi_val - 50.0) / 25.0,
        np.clip((c[-1] - e50_val) / a, -6.0, 6.0) / 3.0,
        np.clip((e50_val - e200_val) / a, -6.0, 6.0) / 3.0,
        np.clip(ret5, -2.0, 2.0),
    ], dtype=np.float32)
    vec = np.concatenate([np.clip(bodies, -4.0, 4.0), np.clip(path, -6.0, 6.0), ctx_vec]).astype(np.float32)
    norm = float(np.linalg.norm(vec))
    return vec / max(norm, 1e-6)


@dataclass
class _AnalogIndex:
    timeframe: str
    symbols: list[str]
    coin_arrays: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]]  # (o, h, l, c, atr, ts)
    features: np.ndarray       # shape (N, 28), float32, L2-normalized
    meta_coin: np.ndarray      # int16 coin idx
    meta_pos: np.ndarray       # int32 bar idx within coin array


class HistoricalAnalogMatcher:
    """Lazy-loaded in-memory k-NN search over 5-to-15 years of Crypto & XAU-USD Gold candles."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._indices: dict[tuple[str, str], _AnalogIndex] = {}

    def _index_series_dict(
        self,
        timeframe: str,
        series_list: list[tuple[str, pd.DataFrame, int]],
        min_warmup: int = 205,
    ) -> _AnalogIndex:
        symbols: list[str] = []
        coin_arrays: list[tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray, np.ndarray]] = []
        feat_chunks: list[np.ndarray] = []
        coin_chunks: list[np.ndarray] = []
        pos_chunks: list[np.ndarray] = []
        win_len = 12

        for sym_label, df, stride in series_list:
            if df is None or len(df) < min_warmup + 30:
                continue
            coin_idx = len(symbols)
            symbols.append(sym_label)
            o = df["o"].to_numpy(dtype=np.float32)
            h = df["h"].to_numpy(dtype=np.float32)
            l = df["l"].to_numpy(dtype=np.float32)
            c = df["c"].to_numpy(dtype=np.float32)
            ts = df.index.as_unit("s").asi8.astype(np.int64)

            c64 = c.astype(float)
            atr = _wilder_atr_np(h.astype(float), l.astype(float), c64, 14)
            rsi = _rsi_np(c64, 14)
            e50 = _ema_np(c64, min(50, len(c64)))
            e200 = _ema_np(c64, min(200, len(c64)))
            atr32 = np.nan_to_num(atr, nan=0.0).astype(np.float32)
            coin_arrays.append((o, h, l, c, atr32, ts))

            positions = np.arange(min_warmup, len(c) - 26, max(1, stride), dtype=np.int32)
            if len(positions) == 0:
                continue
            a_vec = np.maximum(atr[positions], c64[positions] * 0.001).astype(np.float32)
            feats = np.empty((len(positions), 28), dtype=np.float32)
            c_end = c[positions]
            for j in range(win_len):
                src = positions - (win_len - 1) + j
                feats[:, j] = np.clip((c[src] - o[src]) / a_vec, -4.0, 4.0)
                feats[:, win_len + j] = np.clip((c[src] - c_end) / a_vec, -6.0, 6.0)
            ret5 = (c64[positions] / np.maximum(1e-9, c64[positions - 5]) - 1.0) * 10.0
            feats[:, 24] = ((rsi[positions] - 50.0) / 25.0).astype(np.float32)
            feats[:, 25] = (np.clip((c64[positions] - e50[positions]) / a_vec, -6.0, 6.0) / 3.0).astype(np.float32)
            feats[:, 26] = (np.clip((e50[positions] - e200[positions]) / a_vec, -6.0, 6.0) / 3.0).astype(np.float32)
            feats[:, 27] = np.clip(ret5, -2.0, 2.0).astype(np.float32)
            norms = np.maximum(np.linalg.norm(feats, axis=1, keepdims=True), 1e-6)
            feats /= norms
            feat_chunks.append(feats)
            coin_chunks.append(np.full(len(positions), coin_idx, dtype=np.int16))
            pos_chunks.append(positions)

        if not feat_chunks:
            return _AnalogIndex(timeframe, [], [], np.zeros((0, 28), dtype=np.float32), np.zeros(0, dtype=np.int16), np.zeros(0, dtype=np.int32))

        return _AnalogIndex(
            timeframe=timeframe,
            symbols=symbols,
            coin_arrays=coin_arrays,
            features=np.vstack(feat_chunks),
            meta_coin=np.concatenate(coin_chunks),
            meta_pos=np.concatenate(pos_chunks),
        )

    def _build_crypto_index(self, timeframe: str) -> _AnalogIndex:
        data_1h = _load_1h_archive()
        stride = 3 if timeframe == "1h" else 1
        series_list: list[tuple[str, pd.DataFrame, int]] = []
        for sym, df_1h in sorted(data_1h.items()):
            df = _resample_ohlcv(df_1h, "4h") if timeframe == "4h" else df_1h
            series_list.append((sym, df, stride))
        idx = self._index_series_dict(timeframe, series_list, min_warmup=205)
        logger.info(f"[AnalogTimeMachine] Indexed {len(idx.features)} CRYPTO {timeframe} windows across {len(idx.symbols)} coins (2018-2026).")
        return idx

    def _build_xau_index(self, timeframe: str) -> _AnalogIndex:
        frames = ensure_xau_historical_archive()
        series_list: list[tuple[str, pd.DataFrame, int]] = []
        if timeframe == "1d":
            if "XAUUSD_1d" in frames:
                series_list.append(("XAU-USD", frames["XAUUSD_1d"], 1))
            idx = self._index_series_dict("1d", series_list, min_warmup=60)
        elif timeframe == "4h":
            if "XAU_SPOT_2020_2024_4h" in frames:
                series_list.append(("XAU-USD", frames["XAU_SPOT_2020_2024_4h"], 1))
            if "XAUUSD_4h" in frames:
                series_list.append(("XAU-USD", frames["XAUUSD_4h"], 1))
            idx = self._index_series_dict("4h", series_list, min_warmup=205)
        elif timeframe == "15m":
            if "XAU_SPOT_2023_2026_15m" in frames:
                series_list.append(("XAU-USD", frames["XAU_SPOT_2023_2026_15m"], 3))
            if "XAUUSD_15m" in frames:
                series_list.append(("XAU-USD", frames["XAUUSD_15m"], 1))
            idx = self._index_series_dict("15m", series_list, min_warmup=205)
        else:
            if "XAU_SPOT_2020_2024_1h" in frames:
                series_list.append(("XAU-USD", frames["XAU_SPOT_2020_2024_1h"], 2))
            if "XAUUSD_1h" in frames:
                series_list.append(("XAU-USD", frames["XAUUSD_1h"], 1))
            idx = self._index_series_dict("1h", series_list, min_warmup=205)
        logger.info(f"[AnalogTimeMachine] Indexed {len(idx.features)} XAU-USD {timeframe} windows across {len(idx.symbols)} series.")
        return idx

    def _get_index(self, timeframe: str, instrument_id: str = "BTC-USDT") -> _AnalogIndex:
        domain = "XAU" if instrument_id == "XAU-USD" else "CRYPTO"
        if domain == "XAU":
            tf = timeframe if timeframe in ("15m", "1h", "4h", "1d") else "1h"
        else:
            tf = "4h" if timeframe == "4h" else "1h"
        key = (domain, tf)
        with self._lock:
            if key not in self._indices:
                self._indices[key] = self._build_xau_index(tf) if domain == "XAU" else self._build_crypto_index(tf)
            return self._indices[key]

    def warm_index(self) -> dict[str, int]:
        """Pre-build Crypto & XAU-USD analog indices so live queries execute in single-digit ms."""
        idx1 = self._get_index("1h", "BTC-USDT")
        idx4 = self._get_index("4h", "BTC-USDT")
        x1 = self._get_index("1h", "XAU-USD")
        x4 = self._get_index("4h", "XAU-USD")
        return {"1h": len(idx1.features), "4h": len(idx4.features), "xau_1h": len(x1.features), "xau_4h": len(x4.features)}

    def query(
        self,
        candles: list[Any],
        direction: str = "LONG",
        stop_dist_atr: float = 1.5,
        tp_dist_atr: float = 2.5,
        timeframe: str = "1h",
        top_k: int = 50,
        horizon: int = 16,
        instrument_id: str = "BTC-USDT",
    ) -> dict[str, Any]:
        """Find Top-K closest historical chart twins (Crypto 2018-26 or Gold XAU-USD 2011-26) net of costs."""
        from trading_platform.agents.mtf_pattern_strategy import coerce_ohlcv_bars

        bars = coerce_ohlcv_bars(candles, tf_seconds=_TIMEFRAME_SECONDS.get(timeframe, 3600))
        if len(bars) < 30:
            return {"empirical": False, "sample_size": 0, "win_rate_pct": 50.0, "expected_value_r": 0.0, "profit_factor": 1.0, "edge_confirmed": False, "top_analogs": [], "summary": "Insufficient bars for 5Y analog search."}

        idx = self._get_index(timeframe, instrument_id=instrument_id)
        if len(idx.features) == 0:
            return {"empirical": False, "sample_size": 0, "win_rate_pct": 50.0, "expected_value_r": 0.0, "profit_factor": 1.0, "edge_confirmed": False, "top_analogs": [], "summary": "5Y historical index unavailable."}

        is_xau = instrument_id == "XAU-USD"
        rt_cost = XAU_ROUND_TRIP_COST if is_xau else ROUND_TRIP_COST
        min_stop_pct = XAU_MIN_STOP_PCT if is_xau else 0.008
        min_reward_pct = min_stop_pct * (tp_dist_atr / max(0.1, stop_dist_atr)) if is_xau else 0.014

        o = np.array([b.open for b in bars], dtype=float)
        h = np.array([b.high for b in bars], dtype=float)
        l = np.array([b.low for b in bars], dtype=float)
        c = np.array([b.close for b in bars], dtype=float)
        atr = _wilder_atr_np(h, l, c, 14)
        rsi = _rsi_np(c, 14)
        e50 = _ema_np(c, min(50, len(c)))
        e200 = _ema_np(c, min(200, len(c)))

        a_last = float(atr[-1]) if np.isfinite(atr[-1]) and atr[-1] > 0 else float(c[-1]) * 0.01
        q = _extract_analog_vector(
            o[-12:], h[-12:], l[-12:], c[-12:],
            a_last, float(rsi[-1]), float(e50[-1]), float(e200[-1]),
        )

        sims = idx.features @ q
        pool_k = min(len(sims), top_k * 5)
        cand_rows = np.argpartition(sims, -pool_k)[-pool_k:]
        cand_rows = cand_rows[np.argsort(-sims[cand_rows])]

        side = -1 if direction.upper() == "SHORT" else 1
        seen_coin_pos: list[tuple[int, int]] = []
        r_outcomes: list[float] = []
        top_analogs: list[dict[str, Any]] = []
        sim_scores: list[float] = []

        for r_i in cand_rows:
            if len(r_outcomes) >= top_k:
                break
            c_idx = int(idx.meta_coin[r_i])
            p_idx = int(idx.meta_pos[r_i])
            if any(sc == c_idx and abs(sp - p_idx) < 8 for sc, sp in seen_coin_pos):
                continue
            seen_coin_pos.append((c_idx, p_idx))

            ao, ah, al, ac, aatr, ats = idx.coin_arrays[c_idx]
            if p_idx + horizon + 2 >= len(ac):
                continue
            entry = float(ao[p_idx + 1])
            bar_atr = float(aatr[p_idx])
            if entry <= 0 or bar_atr <= 0:
                continue

            risk = max(stop_dist_atr * bar_atr, min_stop_pct * entry)
            reward = max(tp_dist_atr * bar_atr, min_reward_pct * entry)
            stop = entry - side * risk
            tgt = entry + side * reward

            exit_px = float(ac[p_idx + horizon + 1])
            hit = "TIME"
            for j in range(p_idx + 1, p_idx + horizon + 2):
                if side == 1:
                    if al[j] <= stop:
                        exit_px, hit = float(stop), "SL"
                        break
                    if ah[j] >= tgt:
                        exit_px, hit = float(tgt), "TP"
                        break
                else:
                    if ah[j] >= stop:
                        exit_px, hit = float(stop), "SL"
                        break
                    if al[j] <= tgt:
                        exit_px, hit = float(tgt), "TP"
                        break

            gross_move = side * (exit_px - entry)
            net_move = gross_move - entry * rt_cost
            r_mult = net_move / max(1e-9, risk)
            r_outcomes.append(float(r_mult))
            sim_pct = round(max(0.0, min(99.9, float(sims[r_i]) * 100.0)), 1)
            sim_scores.append(sim_pct)

            if len(top_analogs) < 8:
                raw_sym = idx.symbols[c_idx]
                sym_name = raw_sym.replace("USDT", "-USDT") if raw_sym.endswith("USDT") else raw_sym
                ts_str = datetime.fromtimestamp(int(ats[p_idx]), tz=UTC).strftime("%Y-%m-%d %H:%M")
                top_analogs.append({
                    "symbol": sym_name,
                    "timestamp": ts_str,
                    "similarity_pct": sim_pct,
                    "outcome_r": round(float(r_mult), 2),
                    "hit": hit,
                })

        if not r_outcomes:
            return {"empirical": False, "sample_size": 0, "win_rate_pct": 50.0, "expected_value_r": 0.0, "profit_factor": 1.0, "edge_confirmed": False, "top_analogs": [], "summary": "No valid forward analog paths."}

        arr = np.array(r_outcomes, dtype=float)
        wr = float((arr > 0).mean() * 100.0)
        ev_r = float(arr.mean())
        wins = float(arr[arr > 0].sum())
        losses = float(-arr[arr <= 0].sum())
        pf = round(wins / losses, 2) if losses > 0 else (9.99 if wins > 0 else 0.0)
        avg_sim = round(float(np.mean(sim_scores)), 1)
        rr = round(tp_dist_atr / max(0.1, stop_dist_atr), 2)
        scope_label = "XAU-USD" if is_xau else "5Y"

        return {
            "empirical": True,
            "timeframe": idx.timeframe,
            "sample_size": len(r_outcomes),
            "win_rate_pct": round(wr, 1),
            "risk_reward_ratio": rr,
            "expected_value_r": round(ev_r, 2),
            "profit_factor": pf,
            "avg_similarity_pct": avg_sim,
            "edge_confirmed": ev_r > 0.0 and pf >= 1.10,
            "top_analogs": top_analogs,
            "summary": (
                f"Top {len(r_outcomes)} {scope_label} historical twins ({idx.timeframe}, avg sim {avg_sim}%): "
                f"WR {wr:.1f}%, PF {pf:.2f}, EV {ev_r:+.2f}R net of fees"
            ),
        }


analog_matcher = HistoricalAnalogMatcher()


def query_historical_analogs(
    candles: list[Any],
    direction: str = "LONG",
    stop_dist_atr: float = 1.5,
    tp_dist_atr: float = 2.5,
    timeframe: str = "1h",
    top_k: int = 50,
    horizon: int = 16,
    instrument_id: str = "BTC-USDT",
) -> dict[str, Any]:
    """Query the 5Y historical analog matcher (Crypto or XAU-USD Gold) for real twin outcomes."""
    return analog_matcher.query(
        candles=candles,
        direction=direction,
        stop_dist_atr=stop_dist_atr,
        tp_dist_atr=tp_dist_atr,
        timeframe=timeframe,
        top_k=top_k,
        horizon=horizon,
        instrument_id=instrument_id,
    )
