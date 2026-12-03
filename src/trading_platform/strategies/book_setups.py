"""Setups extracted from the trading ebooks (Dec 2026), shared by the research scripts and the live shadow logger.

Every generator takes CLOSED bars as tuples ``(ts_ms, open, high, low, close)`` and yields
``(bar_index, direction, entry, stop, natural_target, max_bars)`` with direction +1 long / -1 short.
Signals only use information known at the close of ``bar_index`` (swing points are confirmed ``k`` bars late).
Limit-style entries (OTE, IFVG) are yielded on the bar whose range touched the limit price.

Sources (page numbers in docs/ebook_strategy_research.md):
  S4  CHoCH + OTE pullback ........ ICT guide p.10-11, p.28; Trading Hub SMC part 3
  N1  Inversion FVG (IFVG) ........ ICT guide (inversion / failed FVG notion); SMC part 2 (FVG)
  N2  SMT divergence (crypto) ..... ICT guide (SMT divergence); applied to BTC/ETH/SOL instead of XAU/XAG
  N3  Inducement sweep (IDM) ...... Trading Hub SMC (inducement before the point of interest)

None of these trade live. They run in shadow (learning/shadow_setups.py) until they earn promotion.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

Bar = tuple  # (ts_ms, open, high, low, close)
Signal = tuple[int, int, float, float, float, int]


def atr(bars: list[Bar], i: int, n: int = 14) -> float:
    if i < n:
        return 0.0
    s = 0.0
    for k in range(i - n + 1, i + 1):
        s += max(bars[k][2] - bars[k][3], abs(bars[k][2] - bars[k - 1][4]), abs(bars[k][3] - bars[k - 1][4]))
    return s / n


def swings(bars: list[Bar], k: int = 2) -> tuple[list[int], list[int]]:
    hs, ls = [], []
    for i in range(k, len(bars) - k):
        if all(bars[i][2] >= bars[j][2] for j in range(i - k, i + k + 1)):
            hs.append(i)
        if all(bars[i][3] <= bars[j][3] for j in range(i - k, i + k + 1)):
            ls.append(i)
    return hs, ls


def structure(bars: list[Bar], k: int = 3) -> Iterator[tuple[int, int, int | None, int | None]]:
    """Yield (i, trend, last_low_idx, last_high_idx) using only swings confirmed by bar i.

    trend flips to +1 on a close above the last confirmed swing high (BOS/CHoCH up), -1 on a close below the
    last confirmed swing low.
    """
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


def displacement_fvg(bars: list[Bar], i: int, a: float, mult: float = 1.5) -> tuple[int, float, float] | None:
    """(direction, zone_low, zone_high) for an FVG completed at bar i with a displacement middle candle."""
    if i < 2 or a <= 0:
        return None
    b0, b1, b2 = bars[i - 2], bars[i - 1], bars[i]
    disp = abs(b1[4] - b1[1]) > mult * a
    if disp and b2[3] > b0[2] and b1[4] > b1[1]:
        return 1, b0[2], b2[3]
    if disp and b2[2] < b0[3] and b1[4] < b1[1]:
        return -1, b2[2], b0[3]
    return None


# ----------------------------------------------------------------------------- S4
def sig_choch_ote(bars: list[Bar]) -> Iterator[Signal]:
    """S4: after a structure flip, limit entry at 70.5% of the impulse leg; stop beyond the leg, target its end."""
    cool = -1
    for i, trend, ll, lh in structure(bars):
        if i <= cool or ll is None or lh is None:
            continue
        a = atr(bars, i)
        if a <= 0:
            continue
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


# ----------------------------------------------------------------------------- N1
def sig_inversion_fvg(bars: list[Bar], invert_within: int = 20, retest_within: int = 12) -> Iterator[Signal]:
    """N1 IFVG: a displacement FVG that price later CLOSES through flips polarity. Fade the retest of the zone.

    Bullish FVG closed below -> resistance -> short at the zone midpoint on the retest (and the mirror for longs).
    Stop: far edge of the zone + 0.5 ATR. Target: 2R (the books give no measured target for IFVGs).
    """
    gaps: list[list[Any]] = []     # [created_i, dir, lo, hi, inverted_i or None]
    for i in range(20, len(bars)):
        a = atr(bars, i)
        if a <= 0:
            continue
        c, h, l = bars[i][4], bars[i][2], bars[i][3]
        keep = []
        fired = False
        for g in gaps:
            created, d, lo, hi, inv = g
            if inv is None:
                if i - created > invert_within:
                    continue
                if (d == 1 and c < lo) or (d == -1 and c > hi):
                    g[4] = i
                keep.append(g)
                continue
            if i - inv > retest_within:
                continue
            mid = (lo + hi) / 2
            if not fired and i > inv:
                if d == 1 and h >= mid and c < hi:            # bullish gap inverted -> short the retest
                    stop = hi + 0.5 * a
                    yield i, -1, mid, stop, mid - 2.0 * (stop - mid), 48
                    fired = True
                    continue
                if d == -1 and l <= mid and c > lo:           # bearish gap inverted -> long the retest
                    stop = lo - 0.5 * a
                    yield i, 1, mid, stop, mid + 2.0 * (mid - stop), 48
                    fired = True
                    continue
            keep.append(g)
        gaps = keep
        f = displacement_fvg(bars, i, a)
        if f:
            gaps.append([i, f[0], f[1], f[2], None])


# ----------------------------------------------------------------------------- N2
def sig_smt_divergence(bars: list[Bar], ref: list[Bar], n: int = 20) -> Iterator[Signal]:
    """N2 SMT divergence: this coin sweeps its n-bar low (high) while the correlated reference coin does NOT,
    and this coin closes back inside its range -> reversal entry at the close.

    ``ref`` is the reference coin's bars; they are matched by timestamp. Stop beyond the sweep wick + 0.1 ATR,
    natural target the opposite side of the n-bar range.
    """
    ref_by_ts = {b[0]: idx for idx, b in enumerate(ref)}
    cool = -1
    for i in range(n + 15, len(bars)):
        if i <= cool:
            continue
        j = ref_by_ts.get(bars[i][0])
        if j is None or j < n:
            continue
        prior = bars[i - n:i]
        rprior = ref[j - n:j]
        lo, hi = min(b[3] for b in prior), max(b[2] for b in prior)
        rlo, rhi = min(b[3] for b in rprior), max(b[2] for b in rprior)
        _, o, h, l, c = bars[i]
        a = atr(bars, i)
        if a <= 0:
            continue
        if l < lo and c > lo and ref[j][3] > rlo:          # we swept lows, reference held -> bullish SMT
            yield i, 1, c, l - 0.1 * a, hi, 48
            cool = i + 4
        elif h > hi and c < hi and ref[j][2] < rhi:        # we swept highs, reference failed to -> bearish SMT
            yield i, -1, c, h + 0.1 * a, lo, 48
            cool = i + 4


# ----------------------------------------------------------------------------- N3
def sig_inducement_sweep(bars: list[Bar]) -> Iterator[Signal]:
    """N3 Inducement: in an established trend, the first minor pullback swing after the break of structure is
    the inducement (retail stops). A wick through it that closes back inside -> continuation entry at the close.

    Long: trend up, minor (k=1) swing low formed after the last BOS high, still above the protected major low;
    bar wicks below the minor low and closes above it. Stop below the wick, target the last major high (natural).
    """
    minor_h, minor_l = swings(bars, 1)
    mh, ml = set(minor_h), set(minor_l)
    last_minor_low = last_minor_high = None
    used: set[int] = set()
    for i, trend, ll, lh in structure(bars):
        if i - 1 in ml:
            last_minor_low = i - 1
        if i - 1 in mh:
            last_minor_high = i - 1
        if ll is None or lh is None:
            continue
        a = atr(bars, i)
        if a <= 0:
            continue
        _, o, h, l, c = bars[i]
        if (trend == 1 and last_minor_low is not None and last_minor_low > lh and last_minor_low not in used
                and bars[last_minor_low][3] > bars[ll][3]):
            idm = bars[last_minor_low][3]
            if l < idm < c and l > bars[ll][3] and bars[lh][2] > c:
                used.add(last_minor_low)
                yield i, 1, c, l - 0.1 * a, bars[lh][2], 48
        elif (trend == -1 and last_minor_high is not None and last_minor_high > ll and last_minor_high not in used
              and bars[last_minor_high][2] < bars[lh][2]):
            idm = bars[last_minor_high][2]
            if h > idm > c and h < bars[lh][2] and bars[ll][3] < c:
                used.add(last_minor_high)
                yield i, -1, c, h + 0.1 * a, bars[ll][3], 48


# ----------------------------------------------------------------------------- registry
# Walk-forward results (scripts/research_book_setups_v3.py, 730d, after costs): S4 +0.113R (n=342, PF 1.16),
# N1 -0.028R (n=402, gross +0.23R), N2 -0.285R, N3 -0.30R. "shadow": False keeps a rejected setup out of the logger.
SHADOW_SETUPS: dict[str, dict[str, Any]] = {
    "Book_S4_CHoCH_OTE": {"fn": sig_choch_ote, "tf": "15m", "symbols": ["BTCUSDT", "ETHUSDT", "SOLUSDT"],
                          "min_stop": 0.006},
    "Book_N1_InversionFVG": {"fn": sig_inversion_fvg, "tf": "15m",
                             "symbols": ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"], "min_stop": 0.003},
    "Book_N2_SMTDivergence": {"fn": sig_smt_divergence, "tf": "15m",
                              "symbols": ["ETHUSDT", "SOLUSDT", "BTCUSDT"], "ref": {"ETHUSDT": "BTCUSDT",
                              "SOLUSDT": "BTCUSDT", "BTCUSDT": "ETHUSDT"}, "min_stop": 0.003,
                              "shadow": False},   # walk-forward OOS -0.285R after costs (gross +0.03R): rejected
    "Book_N3_InducementSweep": {"fn": sig_inducement_sweep, "tf": "15m",
                                "symbols": ["BTCUSDT", "ETHUSDT", "SOLUSDT", "BNBUSDT", "XRPUSDT"], "min_stop": 0.003,
                                "shadow": False},  # walk-forward OOS -0.30R after costs (gross +0.02R): rejected
}


def run_setup(name: str, bars: list[Bar], ref: list[Bar] | None = None) -> list[Signal]:
    spec = SHADOW_SETUPS[name]
    fn = spec["fn"]
    out = list(fn(bars, ref)) if spec.get("ref") else list(fn(bars))
    min_stop = float(spec.get("min_stop", 0.0))
    return [s for s in out if s[2] > 0 and abs(s[2] - s[3]) / s[2] >= min_stop and abs(s[4] - s[2]) >= abs(s[2] - s[3])]
