"""Pending Pullback / Retest Entry Queue.

Avoids chasing extended impulse candles with immediate market orders by queuing
validated signals into a short-lived pullback retest zone near EMA9 / structure,
requiring touch + micro-rejection bounce before entry and cancelling fakeouts or
runaways automatically.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class PendingRetestOrder:
    """Queued trade signal waiting for a disciplined pullback & rejection confirmation."""

    instrument_id: str
    direction: str  # "LONG" or "SHORT"
    lane: str
    setup_name: str
    regime: str
    timeframe: str
    signal_price: float
    zone_price: float
    invalidation_price: float
    runaway_price: float
    stop_loss: float
    take_profit: float
    stop_dist: float
    tp_dist: float
    quantity: float
    atr: float
    created_ts: float
    expires_ts: float
    touched: bool = False
    best_retest_price: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


def compute_retest_zone(
    direction: str,
    signal_price: float,
    atr: float,
    stop_dist: float,
    ema9: float | None = None,
) -> tuple[float, float, float]:
    """Return ``(zone_price, invalidation_price, runaway_price)`` for pullback confirmation."""
    is_long = str(direction).upper() == "LONG"
    eff_atr = max(float(atr or 0.0), float(signal_price) * 0.001)
    eff_stop = max(float(stop_dist or 0.0), eff_atr)

    if is_long:
        raw_zone = signal_price - 0.22 * eff_atr
        if ema9 is not None and 0.0 < ema9 < signal_price:
            raw_zone = min(raw_zone, float(ema9))
        lo_bound = signal_price - 0.45 * eff_atr
        hi_bound = signal_price - 0.10 * eff_atr
        zone_price = min(hi_bound, max(lo_bound, raw_zone))
        invalidation_price = signal_price - 0.60 * eff_stop
        runaway_price = signal_price + 0.65 * eff_atr
    else:
        raw_zone = signal_price + 0.22 * eff_atr
        if ema9 is not None and ema9 > signal_price:
            raw_zone = max(raw_zone, float(ema9))
        lo_bound = signal_price + 0.10 * eff_atr
        hi_bound = signal_price + 0.45 * eff_atr
        zone_price = max(lo_bound, min(hi_bound, raw_zone))
        invalidation_price = signal_price + 0.60 * eff_stop
        runaway_price = max(1e-9, signal_price - 0.65 * eff_atr)

    return float(zone_price), float(invalidation_price), float(runaway_price)


class RetestEntryQueue:
    """Thread-safe queue managing pending pullback retest entries across instruments."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: dict[str, PendingRetestOrder] = {}

    def __len__(self) -> int:
        with self._lock:
            return len(self._pending)

    def enqueue(self, order: PendingRetestOrder) -> PendingRetestOrder:
        with self._lock:
            self._pending[order.instrument_id] = order
            return order

    def remove(self, instrument_id: str) -> PendingRetestOrder | None:
        with self._lock:
            return self._pending.pop(instrument_id, None)

    def has_pending(self, instrument_id: str) -> bool:
        with self._lock:
            return instrument_id in self._pending

    def list_ids(self) -> list[str]:
        with self._lock:
            return list(self._pending.keys())

    def snapshot(self) -> list[dict[str, Any]]:
        now_ts = time.time()
        with self._lock:
            out: list[dict[str, Any]] = []
            for item in self._pending.values():
                out.append(
                    {
                        "instrument_id": item.instrument_id,
                        "direction": item.direction,
                        "lane": item.lane,
                        "setup_name": item.setup_name,
                        "timeframe": item.timeframe,
                        "signal_price": item.signal_price,
                        "zone_price": item.zone_price,
                        "invalidation_price": item.invalidation_price,
                        "runaway_price": item.runaway_price,
                        "quantity": item.quantity,
                        "touched": item.touched,
                        "best_retest_price": item.best_retest_price,
                        "ttl_remaining_s": round(max(0.0, item.expires_ts - now_ts), 1),
                    }
                )
            return out

    def evaluate_tick(
        self,
        instrument_id: str,
        live_price: float,
        now_ts: float | None = None,
    ) -> tuple[str, PendingRetestOrder | None]:
        """Evaluate live price tick against a queued retest entry."""
        ts = float(now_ts) if now_ts is not None else time.time()
        px = float(live_price)
        with self._lock:
            item = self._pending.get(instrument_id)
            if item is None:
                return "NONE", None
            if px <= 0.0:
                return "WAIT", item

            if ts >= item.expires_ts:
                self._pending.pop(instrument_id, None)
                return "CANCEL_EXPIRED", item

            is_long = str(item.direction).upper() == "LONG"
            if (is_long and px <= item.invalidation_price) or (not is_long and px >= item.invalidation_price):
                self._pending.pop(instrument_id, None)
                return "CANCEL_INVALIDATED", item

            if (is_long and px >= item.runaway_price) or (not is_long and px <= item.runaway_price):
                self._pending.pop(instrument_id, None)
                return "CANCEL_RUNAWAY", item

            bounce = max(0.05 * item.atr, px * 0.0004)
            if is_long:
                if px <= item.zone_price:
                    item.touched = True
                    item.best_retest_price = (
                        min(item.best_retest_price, px) if item.best_retest_price > 0.0 else px
                    )
                if item.touched:
                    near_expiry_fill = (item.expires_ts - ts <= 60.0) and (px <= item.zone_price)
                    bounced = (px >= item.best_retest_price + bounce) and (px < item.signal_price)
                    if bounced or near_expiry_fill:
                        self._pending.pop(instrument_id, None)
                        return "FILL", item
            else:
                if px >= item.zone_price:
                    item.touched = True
                    item.best_retest_price = (
                        max(item.best_retest_price, px) if item.best_retest_price > 0.0 else px
                    )
                if item.touched:
                    near_expiry_fill = (item.expires_ts - ts <= 60.0) and (px >= item.zone_price)
                    bounced = (px <= item.best_retest_price - bounce) and (px > item.signal_price)
                    if bounced or near_expiry_fill:
                        self._pending.pop(instrument_id, None)
                        return "FILL", item

            return "WAIT", item
