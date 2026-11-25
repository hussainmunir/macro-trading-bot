"""Feature snapshot calculator aggregating raw market event windows."""

from datetime import datetime

from trading_platform.common.models import FeatureSnapshot, MarketEvent, QualityStatus
from trading_platform.features.flux_indicators import compute_flux_suite
from trading_platform.features.indicators import (
    compute_adx,
    compute_atr,
    compute_bollinger_bands,
    compute_ema,
    compute_macd,
    compute_natr,
    compute_relative_volume,
    compute_rsi,
    compute_sma,
    compute_supertrend,
    compute_ttm_squeeze,
    compute_volume_delta,
    compute_vwap,
    compute_vwap_bands,
)

# Order-book microstructure keys accepted from live trackers (see data/orderbook.py).
MICROSTRUCTURE_KEYS = ("book_imbalance", "spread_bps", "micro_price", "ofi")


class FeatureEngine:
    """Calculates deterministic features over candle windows without look-ahead."""

    def __init__(self, version: str = "1.0.0") -> None:
        self.version = version
        self._latest_snapshots: dict[str, FeatureSnapshot] = {}

    def get_latest_snapshot(self, instrument_id: str) -> FeatureSnapshot | None:
        """Return the most recently computed feature snapshot for an instrument."""
        return self._latest_snapshots.get(instrument_id)

    def compute_snapshot(
        self,
        instrument_id: str,
        events: list[MarketEvent],
        as_of: datetime,
        microstructure: dict[str, float] | None = None,
        sma_periods: tuple[int, ...] | None = None,
    ) -> FeatureSnapshot | None:
        """Calculate features using only events received on or before as_of.

        `microstructure` optionally carries live L2 features (book_imbalance in [-1, 1],
        spread_bps, micro_price, ofi) observed at or before `as_of`.
        """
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
            "high": highs[-1],
            "low": lows[-1],
            "open": float(valid_events[-1].payload.get("open", closes[-1])),
            "volume": volumes[-1],
        }

        # Indicator calculations with warm-up handling (include candidate fast/slow SMA periods)
        for period in sorted({9, 13, 21, 34, *(sma_periods or ())}):
            if period > 0:
                sma_val = compute_sma(closes, period=period)
                if sma_val is not None:
                    values[f"sma_{period}"] = sma_val

        ema_12 = compute_ema(closes, period=12)
        if ema_12 is not None:
            values["ema_12"] = ema_12

        ema_9 = compute_ema(closes, period=9)
        if ema_9 is not None:
            values["ema_9"] = ema_9

        ema_21 = compute_ema(closes, period=21)
        if ema_21 is not None:
            values["ema_21"] = ema_21

        rsi_14 = compute_rsi(closes, period=14)
        if rsi_14 is not None:
            values["rsi_14"] = rsi_14

        atr_14 = compute_atr(highs, lows, closes, period=14)
        if atr_14 is not None:
            values["atr_14"] = atr_14

        vwap = compute_vwap(typical_prices, volumes)
        if vwap is not None:
            values["vwap"] = vwap

        bb = compute_bollinger_bands(closes, period=20, std_dev_mult=2.0)
        if bb is not None:
            values.update(bb)

        macd = compute_macd(closes, fast_period=12, slow_period=26, signal_period=9)
        if macd is not None:
            values.update(macd)

        supertrend = compute_supertrend(highs, lows, closes, period=14, multiplier=3.0)
        if supertrend is not None:
            values.update(supertrend)

        natr = compute_natr(highs, lows, closes, period=14)
        if natr is not None:
            values["natr_14"] = natr

        adx = compute_adx(highs, lows, closes, period=14)
        if adx is not None:
            values["adx_14"] = adx["adx"]
            values["plus_di"] = adx["plus_di"]
            values["minus_di"] = adx["minus_di"]
            values["is_trending"] = 1.0 if adx["is_trending"] else 0.0

        ttm = compute_ttm_squeeze(highs, lows, closes)
        if ttm is not None:
            values["ttm_squeeze_on"] = 1.0 if ttm["squeeze_on"] else 0.0
            values["ttm_squeeze_fired"] = 1.0 if ttm["squeeze_fired"] else 0.0
            values["ttm_squeeze_momentum"] = ttm["squeeze_momentum"]
            values["kc_upper"] = ttm["kc_upper"]
            values["kc_lower"] = ttm["kc_lower"]

        # Scalping / order-flow features
        vwap_bands = compute_vwap_bands(typical_prices, volumes, period=50)
        if vwap_bands is not None:
            values.update(vwap_bands)

        delta = compute_volume_delta(highs, lows, closes, volumes, period=20)
        if delta is not None:
            values.update(delta)

        rvol = compute_relative_volume(volumes, period=20)
        if rvol is not None:
            values["rvol_20"] = rvol

        opens = [float(e.payload.get("open", e.payload["close"])) for e in valid_events]
        values.update(compute_flux_suite(opens, highs, lows, closes, volumes))

        if microstructure:
            for key in MICROSTRUCTURE_KEYS:
                if key in microstructure and microstructure[key] is not None:
                    values[key] = float(microstructure[key])

        snap = FeatureSnapshot(
            instrument_id=instrument_id,
            as_of=as_of,
            feature_set_version=self.version,
            values=values,
            input_event_ids=[e.event_id for e in valid_events[-20:]],
            quality_status=QualityStatus.VALID,
        )
        self._latest_snapshots[instrument_id] = snap
        return snap
