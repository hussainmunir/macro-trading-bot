"""Fee-Aware Sniper Scalping Engine (Fast In & Out).

Combines live Order Book Imbalance (OBI), Cumulative Volume Delta (CVD),
and rolling Micro-VWAP with a strict fee-clearing volatility gate:
1. SniperScalp_OBICVD_Long / SniperScalp_OBICVD_Short:
   - Passive OBI pressure + Aggressive CVD confirmation + Micro-VWAP momentum cross
2. SniperScalp_MicroVWAP_SnapLong / SniperScalp_MicroVWAP_SnapShort:
   - Fast mean-reversion snapback from >= 2.0-sigma Micro-VWAP stretch
"""
from __future__ import annotations

import math
from typing import Any


def _micro_vwap_and_std(closes: list[float], highs: list[float], lows: list[float], window: int = 20) -> tuple[float, float]:
    n = min(len(closes), len(highs), len(lows), window)
    if n < 5:
        return (closes[-1] if closes else 0.0), 0.0
    tps = [(highs[-i] + lows[-i] + closes[-i]) / 3.0 for i in range(1, n + 1)]
    mean = sum(tps) / n
    var = sum((x - mean) ** 2 for x in tps) / n
    return mean, math.sqrt(var)


def evaluate_sniper_scalp(
    *,
    closes: list[float],
    highs: list[float],
    lows: list[float],
    opens: list[float] | None = None,
    atr: float = 0.0,
    rsi_14: float = 50.0,
    obi_ratio: float = 1.0,
    cvd_bias: str = "NEUTRAL",
    htf_1h_trend: str = "NEUTRAL",
    min_atr_pct: float = 0.0028,
) -> list[dict[str, Any]]:
    """Evaluate fee-aware fast sniper scalp setups on recent OHLC + microstructure inputs."""
    n = len(closes)
    if n < 20 or len(highs) != n or len(lows) != n:
        return []

    cur_c = float(closes[-1])
    prev_c = float(closes[-2])
    cur_o = float(opens[-1]) if (opens and len(opens) == n) else prev_c
    if cur_c <= 0:
        return []

    if atr <= 0:
        trs = [abs(highs[i] - lows[i]) for i in range(max(0, n - 14), n)]
        atr = sum(trs) / max(1, len(trs))

    # Fee-awareness guardrail: skip dead/flat markets where micro-moves cannot clear round-trip fees
    r_hi = max(highs[-12:])
    r_lo = min(lows[-12:])
    r_span = r_hi - r_lo
    if (atr / cur_c) < min_atr_pct and (r_span / cur_c) < 0.0025:
        return []

    m_vwap, m_std = _micro_vwap_and_std(closes, highs, lows, window=20)
    cvd_up = str(cvd_bias or "NEUTRAL").upper()
    htf_up = str(htf_1h_trend or "NEUTRAL").upper()
    cvd_bull = any(k in cvd_up for k in ("BULL", "BUY", "ACCUM"))
    cvd_bear = any(k in cvd_up for k in ("BEAR", "SELL", "DIST"))
    signals: list[dict[str, Any]] = []

    # 1. OBI + CVD + Micro-VWAP Momentum Burst (or clean Micro-VWAP momentum cross)
    if (atr / cur_c) >= min_atr_pct:
        obi_bull_burst = obi_ratio >= 1.15 and cvd_bull and cur_c > m_vwap and cur_c > cur_o and cur_c > prev_c
        vwap_bull_cross = prev_c <= m_vwap and cur_c > m_vwap and cur_c > cur_o and 50.0 <= rsi_14 <= 68.0
        obi_bear_burst = obi_ratio <= 0.87 and cvd_bear and cur_c < m_vwap and cur_c < cur_o and cur_c < prev_c
        vwap_bear_cross = prev_c >= m_vwap and cur_c < m_vwap and cur_c < cur_o and 32.0 <= rsi_14 <= 50.0

        if (obi_bull_burst or vwap_bull_cross) and "BEAR" not in htf_up:
            signals.append({
                "setup_name": "SniperScalp_OBICVD_Long",
                "direction": "LONG",
                "suggested_entry_price": cur_c,
                "reason": f"Sniper LONG burst: OBI={obi_ratio:.2f} CVD={cvd_up} Micro-VWAP={m_vwap:.4g} RSI={rsi_14:.1f}",
            })
        elif (obi_bear_burst or vwap_bear_cross) and "BULL" not in htf_up:
            signals.append({
                "setup_name": "SniperScalp_OBICVD_Short",
                "direction": "SHORT",
                "suggested_entry_price": cur_c,
                "reason": f"Sniper SHORT burst: OBI={obi_ratio:.2f} CVD={cvd_up} Micro-VWAP={m_vwap:.4g} RSI={rsi_14:.1f}",
            })

    # 2. Micro-VWAP 2-Sigma Snapback (fast mean-reversion scalp)
    if (atr / cur_c) >= min_atr_pct and m_std > 0:
        z_score = (cur_c - m_vwap) / m_std
        if z_score <= -2.0 and cur_c > cur_o and rsi_14 <= 36.0:
            signals.append({
                "setup_name": "SniperScalp_MicroVWAP_SnapLong",
                "direction": "LONG",
                "suggested_entry_price": cur_c,
                "reason": f"Sniper Micro-VWAP snapback LONG (z={z_score:.2f}, RSI={rsi_14:.1f})",
            })
        elif z_score >= 2.0 and cur_c < cur_o and rsi_14 >= 64.0:
            signals.append({
                "setup_name": "SniperScalp_MicroVWAP_SnapShort",
                "direction": "SHORT",
                "suggested_entry_price": cur_c,
                "reason": f"Sniper Micro-VWAP snapback SHORT (z={z_score:.2f}, RSI={rsi_14:.1f})",
            })

    # 3. Small-Range Micro-Move Scalper (quick few-pips bounce/rejection inside 12-bar range)
    if r_span > 0 and (r_span / cur_c) >= 0.0025:
        pos_in_range = (cur_c - r_lo) / r_span
        if pos_in_range <= 0.30 and cur_c > cur_o and cur_c > prev_c and rsi_14 <= 48.0:
            signals.append({
                "setup_name": "SniperScalp_SmallRange_Long",
                "direction": "LONG",
                "suggested_entry_price": cur_c,
                "reason": f"Small-range support bounce LONG ({pos_in_range*100:.0f}% of [{r_lo:.4g}-{r_hi:.4g}], RSI={rsi_14:.1f})",
            })
        elif pos_in_range >= 0.70 and cur_c < cur_o and cur_c < prev_c and rsi_14 >= 52.0:
            signals.append({
                "setup_name": "SniperScalp_SmallRange_Short",
                "direction": "SHORT",
                "suggested_entry_price": cur_c,
                "reason": f"Small-range resistance rejection SHORT ({pos_in_range*100:.0f}% of [{r_lo:.4g}-{r_hi:.4g}], RSI={rsi_14:.1f})",
            })

    return signals
