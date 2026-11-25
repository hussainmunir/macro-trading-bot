"""Smart-money / order-flow indicators inspired by the public Flux Charts TradingView scripts.

These are independent re-implementations of the *publicly described concepts* (the TradingView
sources are separate, often protected, code): fair value gaps with a quality grade, liquidity
sweeps, anchored VWAP from swings, Kalman-smoothed Bollinger bands, SuperTrend flips confirmed by
relative volume, and rolling ATR bands. Everything is look-ahead free: a pattern only counts once
the bars that define it have closed.
"""

from __future__ import annotations

from collections.abc import Sequence

from trading_platform.features.indicators import compute_atr


def _atr_series(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 14) -> list[float]:
    """Wilder ATR per bar (0.0 during warm-up)."""
    n = len(closes)
    out = [0.0] * n
    if n <= period:
        return out
    trs = [max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1])) for i in range(1, n)]
    atr = sum(trs[:period]) / period
    out[period] = atr
    for i in range(period, len(trs)):
        atr = (atr * (period - 1) + trs[i]) / period
        out[i + 1] = atr
    return out


def compute_fair_value_gaps(
    opens: Sequence[float], highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
    volumes: Sequence[float], lookback: int = 120,
) -> dict[str, float] | None:
    """Nearest unmitigated bullish/bearish FVG and its quality grade (3=A ... 0=D).

    Bullish FVG at bar i: low[i] > high[i-2]. Bearish: high[i] < low[i-2]. Quality adds one point each
    for: gap >= 0.5 ATR, middle-candle body >= 60% of its range (displacement), middle-candle volume
    >= 1.5x the 20-bar average.
    """
    n = len(closes)
    if n < 25:
        return None
    atrs = _atr_series(highs, lows, closes)
    atr_now = atrs[-1] or compute_atr(highs, lows, closes, 14) or 0.0
    if atr_now <= 0:
        return None
    price = closes[-1]
    start = max(2, n - lookback)
    best: dict[str, tuple[float, float, int]] = {}  # side -> (distance, quality, bars_ago)
    inside = {"bull": 0.0, "bear": 0.0}
    for i in range(start, n):
        a = atrs[i] or atr_now
        mid = i - 1
        rng = highs[mid] - lows[mid]
        body_ok = rng > 0 and abs(closes[mid] - opens[mid]) / rng >= 0.6
        vols = volumes[max(0, mid - 20):mid]
        vol_ok = bool(vols) and sum(vols) > 0 and volumes[mid] >= 1.5 * (sum(vols) / len(vols))
        for side, lo, hi in (
            ("bull", highs[i - 2], lows[i]) if lows[i] > highs[i - 2] else ("bull", 0.0, 0.0),
            ("bear", highs[i], lows[i - 2]) if highs[i] < lows[i - 2] else ("bear", 0.0, 0.0),
        ):
            if hi <= lo:
                continue
            # Mitigated once any later bar traded fully through the gap.
            later_lows = lows[i + 1:]
            later_highs = highs[i + 1:]
            if side == "bull" and later_lows and min(later_lows) <= lo:
                continue
            if side == "bear" and later_highs and max(later_highs) >= hi:
                continue
            quality = float((hi - lo) >= 0.5 * a) + float(body_ok) + float(vol_ok)
            if lo <= price <= hi:
                inside[side] = 1.0
            dist = (price - hi) / atr_now if side == "bull" else (lo - price) / atr_now
            if dist < 0:
                dist = 0.0
            cur = best.get(side)
            if cur is None or dist < cur[0]:
                best[side] = (dist, quality, n - 1 - i)
    out: dict[str, float] = {"fvg_in_bull": inside["bull"], "fvg_in_bear": inside["bear"]}
    for side in ("bull", "bear"):
        if side in best:
            out[f"fvg_{side}_dist_atr"] = round(best[side][0], 4)
            out[f"fvg_{side}_quality"] = best[side][1]
    return out


def _pivots(highs: Sequence[float], lows: Sequence[float], width: int = 5) -> tuple[list[int], list[int]]:
    """Confirmed swing highs/lows (need `width` bars on each side, so no look-ahead)."""
    ph: list[int] = []
    pl: list[int] = []
    for i in range(width, len(highs) - width):
        if highs[i] == max(highs[i - width:i + width + 1]):
            ph.append(i)
        if lows[i] == min(lows[i - width:i + width + 1]):
            pl.append(i)
    return ph, pl


def compute_liquidity_sweep(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], width: int = 5, lookback: int = 80,
) -> dict[str, float] | None:
    """Latest bar wicked through a confirmed swing level and closed back inside = a liquidity grab.

    liq_sweep_bull=1: swept a swing low and closed above it (long-side reversal fuel).
    liq_sweep_bear=1: swept a swing high and closed below it.
    """
    n = len(closes)
    if n < 2 * width + 5:
        return None
    ph, pl = _pivots(highs[:-1], lows[:-1], width)
    ph = [i for i in ph if i >= n - lookback]
    pl = [i for i in pl if i >= n - lookback]
    bull = any(lows[-1] < lows[i] and closes[-1] > lows[i] for i in pl)
    bear = any(highs[-1] > highs[i] and closes[-1] < highs[i] for i in ph)
    return {"liq_sweep_bull": 1.0 if bull else 0.0, "liq_sweep_bear": 1.0 if bear else 0.0}


def compute_anchored_vwaps(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], volumes: Sequence[float],
    width: int = 5, lookback: int = 200,
) -> dict[str, float] | None:
    """VWAP anchored at the most recent confirmed swing low and swing high (price in same units)."""
    n = len(closes)
    if n < 2 * width + 5:
        return None
    ph, pl = _pivots(highs, lows, width)
    out: dict[str, float] = {}
    for name, idxs in (("avwap_swing_low", pl), ("avwap_swing_high", ph)):
        idxs = [i for i in idxs if i >= n - lookback]
        if not idxs:
            continue
        a = idxs[-1]
        pv = sum(((highs[k] + lows[k] + closes[k]) / 3.0) * volumes[k] for k in range(a, n))
        v = sum(volumes[a:])
        if v > 0:
            out[name] = pv / v
    return out or None


def compute_kalman_bollinger(closes: Sequence[float], period: int = 20, mult: float = 2.0, q: float = 1e-3) -> dict[str, float] | None:
    """Bollinger bands around a Kalman-smoothed mean (less lag/whipsaw than the plain SMA mid)."""
    n = len(closes)
    if n < period + 2:
        return None
    # 1-D Kalman on price; process noise scaled by recent variance so it adapts to the asset.
    x = closes[0]
    p = 1.0
    xs: list[float] = []
    for i, c in enumerate(closes):
        win = closes[max(0, i - period + 1):i + 1]
        m = sum(win) / len(win)
        var = sum((w - m) ** 2 for w in win) / len(win) or 1e-12
        p += q * var
        k = p / (p + var)
        x = x + k * (c - x)
        p = (1 - k) * p
        xs.append(x)
    win = closes[-period:]
    m = sum(win) / period
    std = (sum((w - m) ** 2 for w in win) / period) ** 0.5
    mid = xs[-1]
    up, lo = mid + mult * std, mid - mult * std
    pos = (closes[-1] - lo) / (up - lo) if up > lo else 0.5
    return {"kalman_mid": mid, "kalman_bb_upper": up, "kalman_bb_lower": lo, "kalman_bb_pos": pos}


def compute_supertrend_rvol(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], volumes: Sequence[float],
    period: int = 14, mult: float = 3.0, rvol_min: float = 1.2, flip_window: int = 3,
) -> dict[str, float] | None:
    """SuperTrend direction plus whether a recent flip was backed by above-average volume.

    st_dir: +1 up / -1 down. st_flip_confirmed: +1/-1 if a flip to that side happened within the last
    `flip_window` bars on rvol >= rvol_min, else 0.
    """
    n = len(closes)
    if n < period + 25:
        return None
    atrs = _atr_series(highs, lows, closes, period)
    fu = fl = 0.0
    direction = 1
    dirs: list[int] = []
    for i in range(n):
        if atrs[i] <= 0:
            dirs.append(direction)
            continue
        hl2 = (highs[i] + lows[i]) / 2.0
        bu, bl = hl2 + mult * atrs[i], hl2 - mult * atrs[i]
        pf_u, pf_l = fu, fl
        fu = bu if (pf_u == 0.0 or bu < pf_u or closes[i - 1] > pf_u) else pf_u
        fl = bl if (pf_l == 0.0 or bl > pf_l or closes[i - 1] < pf_l) else pf_l
        if direction == 1 and closes[i] < fl:
            direction = -1
        elif direction == -1 and closes[i] > fu:
            direction = 1
        dirs.append(direction)
    confirmed = 0.0
    for i in range(max(1, n - flip_window), n):
        if dirs[i] != dirs[i - 1]:
            vols = volumes[max(0, i - 20):i]
            avg = sum(vols) / len(vols) if vols else 0.0
            if avg > 0 and volumes[i] / avg >= rvol_min:
                confirmed = float(dirs[i])
    return {"st_dir": float(dirs[-1]), "st_flip_confirmed": confirmed}


def compute_rolling_atr_bands(
    highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], period: int = 20, mult: float = 2.0,
) -> dict[str, float] | None:
    """EMA mid with ATR-scaled bands; `ratr_pos` is 0 at the lower band and 1 at the upper band."""
    n = len(closes)
    if n < period + 2:
        return None
    atr = compute_atr(highs, lows, closes, period)
    if not atr:
        return None
    alpha = 2.0 / (period + 1)
    ema = closes[0]
    for c in closes[1:]:
        ema = alpha * c + (1 - alpha) * ema
    up, lo = ema + mult * atr, ema - mult * atr
    return {"ratr_upper": up, "ratr_lower": lo, "ratr_pos": (closes[-1] - lo) / (up - lo) if up > lo else 0.5}


def compute_flux_suite(
    opens: Sequence[float], highs: Sequence[float], lows: Sequence[float], closes: Sequence[float], volumes: Sequence[float],
) -> dict[str, float]:
    """All flux-style features that have enough data; never raises."""
    out: dict[str, float] = {}
    for fn in (
        lambda: compute_fair_value_gaps(opens, highs, lows, closes, volumes),
        lambda: compute_liquidity_sweep(highs, lows, closes),
        lambda: compute_anchored_vwaps(highs, lows, closes, volumes),
        lambda: compute_kalman_bollinger(closes),
        lambda: compute_supertrend_rvol(highs, lows, closes, volumes),
        lambda: compute_rolling_atr_bands(highs, lows, closes),
    ):
        try:
            res = fn()
        except Exception:  # an indicator bug must never break the feature snapshot
            res = None
        if res:
            out.update(res)
    return out
