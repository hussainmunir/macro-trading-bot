"""ICT & Smart Money Concepts (SMC) institutional trading strategies.

Implements the strategies not covered by basic indicator/SMC triggers:
1. ICT Premium / Discount & Optimal Trade Entry (OTE: 61.8% - 78.6% Fib retracement)
2. ICT Liquidity Sweep + Displacement Market Structure Shift (MSS/CHoCH) + Fair Value Gap (FVG)
3. ICT Killzone Session Weighting (London Open, NY Open, NY AM Silver Bullet)
"""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def get_ict_killzone(now_utc: datetime | None = None) -> tuple[bool, str]:
    """Return (is_active, session_name) for institutional ICT Killzones (UTC)."""
    dt = now_utc or datetime.now(UTC)
    h = dt.hour
    if 7 <= h < 10:
        return True, "London_Open_KZ"
    if 12 <= h < 14:
        return True, "NY_Open_KZ"
    if h == 14:
        return True, "NY_Silver_Bullet"
    if h == 15:
        return True, "NY_PM_KZ"
    return False, "Off_Session"


def evaluate_ict_strategies(
    closes: list[float],
    highs: list[float],
    lows: list[float],
    opens: list[float] | None = None,
    atr: float = 0.0,
    htf_1h_trend: str = "NEUTRAL",
    now_utc: datetime | None = None,
) -> list[dict[str, Any]]:
    """Evaluate ICT OTE (Premium/Discount) and Sweep+MSS+FVG confluence on OHLC bars."""
    n = len(closes)
    if n < 30 or len(highs) != n or len(lows) != n:
        return []

    cur_c = float(closes[-1])
    prev_c = float(closes[-2])
    cur_h = float(highs[-1])
    cur_l = float(lows[-1])
    cur_o = float(opens[-1]) if (opens and len(opens) == n) else prev_c

    if atr <= 0:
        trs = [abs(highs[i] - lows[i]) for i in range(max(0, n - 14), n)]
        atr = sum(trs) / max(1, len(trs))
    if atr <= 0 or cur_c <= 0:
        return []

    kz_active, kz_name = get_ict_killzone(now_utc)
    kz_tag = f" [ICT {kz_name}]" if kz_active else ""
    htf_up = str(htf_1h_trend or "NEUTRAL").upper()
    signals: list[dict[str, Any]] = []

    # ------------------------------------------------------------------
    # 1. ICT Liquidity Sweep + Displacement MSS + FVG Retest
    # ------------------------------------------------------------------
    lookback = min(n - 4, 10)
    prior_ref_end = n - lookback - 1
    prior_ref_start = max(0, prior_ref_end - 15)
    if prior_ref_end > prior_ref_start + 3:
        prior_low = min(lows[prior_ref_start:prior_ref_end])
        prior_high = max(highs[prior_ref_start:prior_ref_end])

        # Bullish: sweep below prior_low -> displacement up -> bullish FVG -> current price retests FVG
        swept_low_idx = -1
        for i in range(prior_ref_end, n - 2):
            if lows[i] < prior_low and closes[i] > prior_low:
                swept_low_idx = i
                break
        if swept_low_idx != -1 and "BEAR" not in htf_up:
            for k in range(swept_low_idx + 1, n - 1):
                disp = closes[k] - closes[k - 1]
                if disp >= 1.15 * atr and k + 1 < n and lows[k + 1] > highs[k - 1]:
                    fvg_lo, fvg_hi = highs[k - 1], lows[k + 1]
                    if cur_l <= fvg_hi and cur_c >= fvg_lo and cur_c >= cur_o:
                        signals.append({
                            "setup_name": "ICT_SweepMSS_FVGLong",
                            "direction": "LONG",
                            "suggested_entry_price": cur_c,
                            "killzone": kz_name if kz_active else None,
                            "reason": (
                                f"ICT Bullish Sweep (<{prior_low:.4g}) + Displacement MSS + "
                                f"FVG retest [{fvg_lo:.4g}-{fvg_hi:.4g}]{kz_tag}"
                            ),
                        })
                        break

        # Bearish: sweep above prior_high -> displacement down -> bearish FVG -> current price retests FVG
        swept_high_idx = -1
        for i in range(prior_ref_end, n - 2):
            if highs[i] > prior_high and closes[i] < prior_high:
                swept_high_idx = i
                break
        if swept_high_idx != -1 and "BULL" not in htf_up:
            for k in range(swept_high_idx + 1, n - 1):
                disp = closes[k - 1] - closes[k]
                if disp >= 1.15 * atr and k + 1 < n and highs[k + 1] < lows[k - 1]:
                    fvg_lo, fvg_hi = highs[k + 1], lows[k - 1]
                    if cur_h >= fvg_lo and cur_c <= fvg_hi and cur_c <= cur_o:
                        signals.append({
                            "setup_name": "ICT_SweepMSS_FVGShort",
                            "direction": "SHORT",
                            "suggested_entry_price": cur_c,
                            "killzone": kz_name if kz_active else None,
                            "reason": (
                                f"ICT Bearish Sweep (>{prior_high:.4g}) + Displacement MSS + "
                                f"FVG retest [{fvg_lo:.4g}-{fvg_hi:.4g}]{kz_tag}"
                            ),
                        })
                        break

    # ------------------------------------------------------------------
    # 2. ICT Premium / Discount & OTE (61.8% - 78.6% Fib Retracement)
    # ------------------------------------------------------------------
    rng_start = max(0, n - 45)
    rng_high = max(highs[rng_start : n - 1])
    rng_low = min(lows[rng_start : n - 1])
    span = rng_high - rng_low
    if span >= 2.5 * atr:
        # Discount OTE pocket: 61.8% - 78.6% retracement down from range_high
        ote_long_hi = rng_high - 0.618 * span
        ote_long_lo = rng_high - 0.786 * span
        # Premium OTE pocket: 61.8% - 78.6% retracement up from range_low
        ote_short_lo = rng_low + 0.618 * span
        ote_short_hi = rng_low + 0.786 * span

        body = abs(cur_c - cur_o)
        lower_wick = min(cur_o, cur_c) - cur_l
        upper_wick = cur_h - max(cur_o, cur_c)

        if ote_long_lo <= cur_c <= ote_long_hi and (cur_c > cur_o or lower_wick > body) and "BEAR" not in htf_up:
            signals.append({
                "setup_name": "ICT_OTE_DiscountLong",
                "direction": "LONG",
                "suggested_entry_price": cur_c,
                "killzone": kz_name if kz_active else None,
                "reason": (
                    f"ICT Discount OTE (61.8-78.6% Fib [{ote_long_lo:.4g}-{ote_long_hi:.4g}]) "
                    f"bullish rejection{kz_tag}"
                ),
            })

        if ote_short_lo <= cur_c <= ote_short_hi and (cur_c < cur_o or upper_wick > body) and "BULL" not in htf_up:
            signals.append({
                "setup_name": "ICT_OTE_PremiumShort",
                "direction": "SHORT",
                "suggested_entry_price": cur_c,
                "killzone": kz_name if kz_active else None,
                "reason": (
                    f"ICT Premium OTE (61.8-78.6% Fib [{ote_short_lo:.4g}-{ote_short_hi:.4g}]) "
                    f"bearish rejection{kz_tag}"
                ),
            })

    return signals
