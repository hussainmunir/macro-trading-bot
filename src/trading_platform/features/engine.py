"""Feature snapshot calculator aggregating raw market event windows."""

from datetime import datetime

from trading_platform.common.models import FeatureSnapshot, MarketEvent, QualityStatus
from trading_platform.features.indicators import (
    compute_atr,
    compute_ema,
    compute_rsi,
    compute_sma,
    compute_vwap,
)


class FeatureEngine:
    """Calculates deterministic features over candle windows without look-ahead."""

    def __init__(self, version: str = "1.0.0") -> None:
        self.version = version

    def compute_snapshot(
        self,
        instrument_id: str,
        events: list[MarketEvent],
        as_of: datetime,
    ) -> FeatureSnapshot | None:
        """Calculate features using only events received on or before as_of."""
        valid_events = [
            e
            for e in events
            if e.instrument_id == instrument_id
            and e.event_type == "candle"
            and e.event_time <= as_of
        ]

        if not valid_events:
            return None

        closes = [float(e.payload["close"]) for e in valid_events]
        highs = [float(e.payload.get("high", e.payload["close"])) for e in valid_events]
        lows = [float(e.payload.get("low", e.payload["close"])) for e in valid_events]
        volumes = [float(e.payload.get("volume", 1.0)) for e in valid_events]
        typical_prices = [
            (h + low_val + c) / 3.0 for h, low_val, c in zip(highs, lows, closes, strict=True)
        ]

        values: dict[str, float] = {
            "close": closes[-1],
            "volume": volumes[-1],
        }

        # Indicator calculations with warm-up handling
        sma_fast = compute_sma(closes, period=9)
        if sma_fast is not None:
            values["sma_9"] = sma_fast

        sma_slow = compute_sma(closes, period=21)
        if sma_slow is not None:
            values["sma_21"] = sma_slow

        ema_12 = compute_ema(closes, period=12)
        if ema_12 is not None:
            values["ema_12"] = ema_12

        rsi_14 = compute_rsi(closes, period=14)
        if rsi_14 is not None:
            values["rsi_14"] = rsi_14

        atr_14 = compute_atr(highs, lows, closes, period=14)
        if atr_14 is not None:
            values["atr_14"] = atr_14

        vwap = compute_vwap(typical_prices, volumes)
        if vwap is not None:
            values["vwap"] = vwap

        return FeatureSnapshot(
            instrument_id=instrument_id,
            as_of=as_of,
            feature_set_version=self.version,
            values=values,
            input_event_ids=[e.event_id for e in valid_events[-20:]],
            quality_status=QualityStatus.VALID,
        )
