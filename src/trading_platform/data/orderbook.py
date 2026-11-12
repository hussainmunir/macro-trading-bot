"""Level-2 Order Book Tracker with deterministic snapshot-plus-delta reconstruction.

Enforces:
- Exact Decimal prices and quantities.
- Strict sequence checking: U <= lastUpdateId + 1 <= u.
- Instant gap detection, invalidation, and resynchronization state.
- Depth imbalance, spread, weighted mid-price (microprice), and VWAP features.
"""

from collections import deque
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from pydantic import BaseModel, Field

from trading_platform.common.models import utc_now
from trading_platform.data.contracts import NormalizedOrderBookSnapshot


class OrderBookDelta(BaseModel):
    """Raw L2 depth delta update."""

    first_update_id: int
    final_update_id: int
    previous_final_update_id: int | None = None
    bids: list[tuple[Decimal, Decimal]]  # [(price, qty)]
    asks: list[tuple[Decimal, Decimal]]  # [(price, qty)]
    event_time: datetime


class OrderBookState(BaseModel):
    """Current state of a tracked instrument's order book."""

    instrument_id: str
    venue: str
    last_update_id: int = 0
    is_synchronized: bool = False
    sequence_gap_detected: bool = False
    last_event_time: datetime | None = None
    best_bid: Decimal | None = None
    best_ask: Decimal | None = None
    spread_absolute: Decimal | None = None
    spread_bps: Decimal | None = None
    mid_price: Decimal | None = None
    micro_price: Decimal | None = None
    bid_depth_10bps: Decimal = Decimal("0")
    ask_depth_10bps: Decimal = Decimal("0")
    imbalance_top: Decimal = Decimal("0")  # (bid_qty - ask_qty) / (bid_qty + ask_qty)


class OrderBookTracker:
    """Maintains a live L2 order book for an instrument."""

    def __init__(self, instrument_id: str, venue: str = "binance") -> None:
        self.instrument_id = instrument_id
        self.venue = venue
        self._bids: dict[Decimal, Decimal] = {}  # price -> quantity
        self._asks: dict[Decimal, Decimal] = {}  # price -> quantity
        self._last_update_id: int = 0
        self._is_synchronized: bool = False
        self._sequence_gap_detected: bool = False
        self._buffered_deltas: deque[OrderBookDelta] = deque(maxlen=2000)
        self._last_event_time: datetime | None = None

    @property
    def is_valid(self) -> bool:
        """Book is valid only if synchronized and no sequence gap has occurred."""
        return self._is_synchronized and not self._sequence_gap_detected

    @property
    def last_update_id(self) -> int:
        return self._last_update_id

    def apply_snapshot(
        self,
        last_update_id: int,
        bids: list[tuple[Decimal, Decimal]],
        asks: list[tuple[Decimal, Decimal]],
        event_time: datetime | None = None,
    ) -> None:
        """Apply a fresh REST snapshot and replay buffered deltas."""
        self._bids = {price: qty for price, qty in bids if qty > 0}
        self._asks = {price: qty for price, qty in asks if qty > 0}
        self._last_update_id = last_update_id
        self._sequence_gap_detected = False
        self._is_synchronized = True
        self._last_event_time = event_time or utc_now()

        # Replay buffered deltas
        # Drop any event where u < lastUpdateId
        valid_buffer: list[OrderBookDelta] = []
        for delta in self._buffered_deltas:
            if delta.final_update_id < self._last_update_id:
                continue
            valid_buffer.append(delta)

        self._buffered_deltas.clear()
        for delta in valid_buffer:
            self.apply_delta(delta)

    def buffer_delta(self, delta: OrderBookDelta) -> None:
        """Buffer delta when waiting for initial REST snapshot."""
        self._buffered_deltas.append(delta)

    def apply_delta(self, delta: OrderBookDelta) -> bool:
        """Apply an incremental depth delta enforcing sequence rules.

        Binance Spot Rule:
        The first processed event should have U <= lastUpdateId + 1 AND u >= lastUpdateId + 1.
        Subsequent events should have previous final update ID == lastUpdateId or U == lastUpdateId + 1.
        """
        self._last_event_time = delta.event_time

        if not self._is_synchronized:
            self.buffer_delta(delta)
            return False

        # Drop already processed updates
        if delta.final_update_id <= self._last_update_id:
            return True

        # Check sequence continuity
        # For Binance Spot: U must be <= last_update_id + 1 and u >= last_update_id + 1
        if delta.first_update_id > self._last_update_id + 1:
            # Sequence GAP detected!
            self._sequence_gap_detected = True
            self._is_synchronized = False
            return False

        # Apply bid updates (qty == 0 means remove price level)
        for price, qty in delta.bids:
            if qty == 0:
                self._bids.pop(price, None)
            else:
                self._bids[price] = qty

        # Apply ask updates
        for price, qty in delta.asks:
            if qty == 0:
                self._asks.pop(price, None)
            else:
                self._asks[price] = qty

        self._last_update_id = delta.final_update_id
        return True

    def invalidate(self) -> None:
        """Forcefully invalidate the book (e.g. on disconnect or sequence failure)."""
        self._is_synchronized = False
        self._sequence_gap_detected = True
        self._bids.clear()
        self._asks.clear()
        self._buffered_deltas.clear()

    def get_snapshot(self, depth_limit: int = 20) -> NormalizedOrderBookSnapshot:
        """Return a sorted normalized snapshot of the book."""
        sorted_bids = sorted(self._bids.items(), key=lambda x: x[0], reverse=True)[:depth_limit]
        sorted_asks = sorted(self._asks.items(), key=lambda x: x[0])[:depth_limit]

        return NormalizedOrderBookSnapshot(
            provider="orderbook_tracker",
            venue=self.venue,
            instrument_id=self.instrument_id,
            last_update_id=self._last_update_id,
            bids=sorted_bids,
            asks=sorted_asks,
            source_event_time=self._last_event_time or utc_now(),
            is_valid=self.is_valid,
            sequence_gap_detected=self._sequence_gap_detected,
        )

    def get_state(self) -> OrderBookState:
        """Calculate and return key microstructure state metrics."""
        sorted_bids = sorted(self._bids.items(), key=lambda x: x[0], reverse=True)
        sorted_asks = sorted(self._asks.items(), key=lambda x: x[0])

        best_bid = sorted_bids[0][0] if sorted_bids else None
        best_bid_qty = sorted_bids[0][1] if sorted_bids else Decimal("0")
        best_ask = sorted_asks[0][0] if sorted_asks else None
        best_ask_qty = sorted_asks[0][1] if sorted_asks else Decimal("0")

        spread_abs: Decimal | None = None
        spread_bps: Decimal | None = None
        mid_price: Decimal | None = None
        micro_price: Decimal | None = None
        imbalance: Decimal = Decimal("0")

        if best_bid is not None and best_ask is not None:
            spread_abs = best_ask - best_bid
            mid_price = (best_bid + best_ask) / Decimal("2")
            if mid_price > 0:
                spread_bps = (spread_abs / mid_price) * Decimal("10000")

            total_top_qty = best_bid_qty + best_ask_qty
            if total_top_qty > 0:
                imbalance = (best_bid_qty - best_ask_qty) / total_top_qty
                # Microprice: (ask_qty * best_bid + bid_qty * best_ask) / (bid_qty + ask_qty)
                micro_price = (best_ask_qty * best_bid + best_bid_qty * best_ask) / total_top_qty

        # Calculate depth in 10 bps band
        bid_depth_10bps = Decimal("0")
        ask_depth_10bps = Decimal("0")
        if mid_price and mid_price > 0:
            bid_cutoff = mid_price * Decimal("0.999")  # -10 bps
            ask_cutoff = mid_price * Decimal("1.001")  # +10 bps
            for p, q in sorted_bids:
                if p >= bid_cutoff:
                    bid_depth_10bps += q
                else:
                    break
            for p, q in sorted_asks:
                if p <= ask_cutoff:
                    ask_depth_10bps += q
                else:
                    break

        return OrderBookState(
            instrument_id=self.instrument_id,
            venue=self.venue,
            last_update_id=self._last_update_id,
            is_synchronized=self._is_synchronized,
            sequence_gap_detected=self._sequence_gap_detected,
            last_event_time=self._last_event_time,
            best_bid=best_bid,
            best_ask=best_ask,
            spread_absolute=spread_abs,
            spread_bps=spread_bps,
            mid_price=mid_price,
            micro_price=micro_price,
            bid_depth_10bps=bid_depth_10bps,
            ask_depth_10bps=ask_depth_10bps,
            imbalance_top=imbalance,
        )
