"""Unit tests for Provider Health Monitor and Feed Staleness Tracking."""

import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
import pytest

from trading_platform.data.contracts import ProviderStatus
from trading_platform.data.feed_manager import MarketFeedManager
from trading_platform.data.health import ProviderHealthMonitor


def test_provider_health_monitor_lifecycle():
    monitor = ProviderHealthMonitor()
    monitor.register_provider("binance_test")

    health = monitor.get_health("binance_test")
    assert health is not None
    assert health.status == ProviderStatus.DISCONNECTED
    assert not health.is_connected

    # Record successful connection
    monitor.record_connection("binance_test", connected=True)
    assert monitor.get_health("binance_test").is_connected is True
    assert monitor.get_health("binance_test").status == ProviderStatus.HEALTHY

    # Record message latency samples
    monitor.record_message("binance_test", latency_ms=12.0)
    monitor.record_message("binance_test", latency_ms=18.0)
    monitor.record_message("binance_test", latency_ms=25.0)

    h = monitor.get_health("binance_test")
    assert h.message_count == 3
    assert h.latency.p50_ms == 18.0
    assert h.latency.max_ms == 25.0

    # Record error transitions to degraded
    monitor.record_error("binance_test", "Network timeout")
    assert monitor.get_health("binance_test").status == ProviderStatus.DEGRADED
    assert monitor.get_health("binance_test").error_count == 1


def test_cross_venue_dispersion_detection():
    feed_mgr = MarketFeedManager(instruments=["BTC-USDT"], dispersion_threshold_bps=20.0)

    # Simulate quote from Binance
    from trading_platform.data.contracts import NormalizedQuote
    q_binance = NormalizedQuote(
        provider="binance",
        venue="binance_spot",
        instrument_id="BTC-USDT",
        bid_price=Decimal("60000.00"),
        bid_quantity=Decimal("1.0"),
        ask_price=Decimal("60010.00"),
        ask_quantity=Decimal("1.0"),
        source_event_time=datetime.now(UTC),
    )
    feed_mgr.binance_ws.latest_quotes["BTC-USDT"] = q_binance

    # Simulate quote from Coinbase within threshold (< 20 bps)
    q_coinbase_ok = NormalizedQuote(
        provider="coinbase",
        venue="coinbase_exchange",
        instrument_id="BTC-USDT",
        bid_price=Decimal("60020.00"),
        bid_quantity=Decimal("1.0"),
        ask_price=Decimal("60030.00"),
        ask_quantity=Decimal("1.0"),
        source_event_time=datetime.now(UTC),
    )
    feed_mgr.coinbase_ws.latest_quotes["BTC-USDT"] = q_coinbase_ok
    feed_mgr._evaluate_cross_check("BTC-USDT")

    check_ok = feed_mgr.get_cross_check("BTC-USDT")
    assert check_ok is not None
    assert check_ok["is_divergent"] is False

    # Simulate Coinbase quote exceeding dispersion threshold (> 20 bps)
    # Mid-diff: ~ $300 on $60,000 is 50 bps
    q_coinbase_divergent = NormalizedQuote(
        provider="coinbase",
        venue="coinbase_exchange",
        instrument_id="BTC-USDT",
        bid_price=Decimal("60300.00"),
        bid_quantity=Decimal("1.0"),
        ask_price=Decimal("60310.00"),
        ask_quantity=Decimal("1.0"),
        source_event_time=datetime.now(UTC),
    )
    feed_mgr.coinbase_ws.latest_quotes["BTC-USDT"] = q_coinbase_divergent
    feed_mgr._evaluate_cross_check("BTC-USDT")

    check_div = feed_mgr.get_cross_check("BTC-USDT")
    assert check_div is not None
    assert check_div["is_divergent"] is True
    assert check_div["dispersion_bps"] > 20.0
