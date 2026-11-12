"""Unit tests for Section 25 L2 Order Book Tracker, sequence validation, and gap recovery."""

from datetime import UTC, datetime
from decimal import Decimal
import pytest

from trading_platform.data.orderbook import OrderBookDelta, OrderBookTracker


def test_orderbook_snapshot_and_sorting():
    tracker = OrderBookTracker(instrument_id="BTC-USDT", venue="binance")
    assert not tracker.is_valid

    # Apply REST snapshot
    bids = [
        (Decimal("60000.00"), Decimal("1.5")),
        (Decimal("59990.00"), Decimal("2.0")),
        (Decimal("60010.00"), Decimal("0.5")),
    ]
    asks = [
        (Decimal("60050.00"), Decimal("1.0")),
        (Decimal("60040.00"), Decimal("0.8")),
        (Decimal("60060.00"), Decimal("3.0")),
    ]

    tracker.apply_snapshot(last_update_id=100, bids=bids, asks=asks)

    assert tracker.is_valid
    assert tracker.last_update_id == 100

    state = tracker.get_state()
    assert state.best_bid == Decimal("60010.00")
    assert state.best_ask == Decimal("60040.00")
    assert state.spread_absolute == Decimal("30.00")
    assert state.mid_price == Decimal("60025.00")


def test_orderbook_delta_application_and_zero_qty_removal():
    tracker = OrderBookTracker(instrument_id="BTC-USDT", venue="binance")
    tracker.apply_snapshot(
        last_update_id=100,
        bids=[(Decimal("100.0"), Decimal("1.0")), (Decimal("99.0"), Decimal("2.0"))],
        asks=[(Decimal("101.0"), Decimal("1.0")), (Decimal("102.0"), Decimal("2.0"))],
    )

    # Valid contiguous delta: U=101, u=105
    delta = OrderBookDelta(
        first_update_id=101,
        final_update_id=105,
        bids=[(Decimal("100.0"), Decimal("0.0")), (Decimal("100.5"), Decimal("1.5"))],  # Remove 100, add 100.5
        asks=[(Decimal("101.0"), Decimal("3.0"))],  # Update qty at 101.0
        event_time=datetime.now(UTC),
    )

    success = tracker.apply_delta(delta)
    assert success is True
    assert tracker.last_update_id == 105
    assert tracker.is_valid

    state = tracker.get_state()
    assert state.best_bid == Decimal("100.5")
    assert state.best_ask == Decimal("101.0")


def test_orderbook_sequence_gap_detection_and_invalidation():
    tracker = OrderBookTracker(instrument_id="BTC-USDT", venue="binance")
    tracker.apply_snapshot(
        last_update_id=100,
        bids=[(Decimal("100.0"), Decimal("1.0"))],
        asks=[(Decimal("101.0"), Decimal("1.0"))],
    )

    # Sequence GAP: expected U <= 101, but received U=110!
    gap_delta = OrderBookDelta(
        first_update_id=110,
        final_update_id=115,
        bids=[(Decimal("99.5"), Decimal("1.0"))],
        asks=[(Decimal("101.5"), Decimal("1.0"))],
        event_time=datetime.now(UTC),
    )

    success = tracker.apply_delta(gap_delta)
    assert success is False
    assert tracker.is_valid is False
    assert tracker._sequence_gap_detected is True

    # Check that state reports sequence gap detected
    state = tracker.get_state()
    assert state.sequence_gap_detected is True

    # Re-apply fresh snapshot to recover
    tracker.apply_snapshot(
        last_update_id=200,
        bids=[(Decimal("100.0"), Decimal("2.0"))],
        asks=[(Decimal("101.0"), Decimal("2.0"))],
    )
    assert tracker.is_valid is True
    assert tracker._sequence_gap_detected is False
    assert tracker.last_update_id == 200
