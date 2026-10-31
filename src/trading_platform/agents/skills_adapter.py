"""Safe vendored day-trading tools adapted from external skill repositories.

These functions provide isolated calculations (scanner filters, ATR position sizing)
with strict type safety, zero external network access, and zero authority to execute live trades.
"""

from trading_platform.common.models import FeatureSnapshot, Instrument


def scan_breakout_candidates(
    snapshots: list[FeatureSnapshot],
    min_rsi: float = 55.0,
) -> list[str]:
    """Scan feature snapshots for momentum breakout setups."""
    candidates: list[str] = []
    for s in snapshots:
        vals = s.values
        if "close" in vals and "sma_21" in vals and "rsi_14" in vals:
            if vals["close"] > vals["sma_21"] and vals["rsi_14"] >= min_rsi:
                candidates.append(s.instrument_id)
    return candidates


def compute_volatility_adjusted_quantity(
    instrument: Instrument,
    entry_price: float,
    atr: float,
    risk_budget_usd: float = 20.0,
    stop_atr_multiple: float = 1.5,
) -> float:
    """Calculate position quantity sizing where total risk at stop equals risk_budget_usd."""
    if entry_price <= 0 or atr <= 0 or risk_budget_usd <= 0:
        return 0.0

    stop_distance = atr * stop_atr_multiple
    if stop_distance <= 0:
        return 0.0

    raw_qty = risk_budget_usd / stop_distance
    # Quantize to lot size
    lot = instrument.lot_size
    quantized_qty = round(raw_qty / lot) * lot
    return max(lot, round(quantized_qty, 6))
