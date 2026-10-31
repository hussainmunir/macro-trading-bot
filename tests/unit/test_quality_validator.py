"""Unit tests for market data quality validator."""

from datetime import UTC, datetime, timedelta

from trading_platform.common.models import MarketEvent, MarketType, QualityStatus
from trading_platform.data.quality import DataQualityValidator


def test_validator_clean_stream() -> None:
    """Test clean continuous stream passes with VALID status."""
    validator = DataQualityValidator(expected_interval_seconds=60.0)
    base_time = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
    events = [
        MarketEvent(
            event_id=f"ev-{i}",
            venue="paper",
            market_type=MarketType.CRYPTO_SPOT,
            instrument_id="BTC-USDT",
            event_type="candle",
            event_time=base_time + timedelta(seconds=i * 60),
            payload={"open": 100.0, "high": 105.0, "low": 98.0, "close": 102.0, "volume": 10.0},
        )
        for i in range(5)
    ]
    report = validator.validate_stream(events)
    assert report.status == QualityStatus.VALID
    assert report.total_events == 5
    assert report.valid_events == 5
    assert len(report.issues) == 0


def test_validator_detects_duplicates() -> None:
    """Test duplicate event IDs are flagged as INVALID."""
    validator = DataQualityValidator()
    base_time = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
    events = [
        MarketEvent(
            event_id="dup-1",
            venue="paper",
            market_type=MarketType.CRYPTO_SPOT,
            instrument_id="BTC-USDT",
            event_type="candle",
            event_time=base_time,
            payload={"close": 100.0},
        ),
        MarketEvent(
            event_id="dup-1",
            venue="paper",
            market_type=MarketType.CRYPTO_SPOT,
            instrument_id="BTC-USDT",
            event_type="candle",
            event_time=base_time + timedelta(seconds=60),
            payload={"close": 101.0},
        ),
    ]
    report = validator.validate_stream(events)
    assert report.status == QualityStatus.INVALID
    assert report.duplicate_count == 1


def test_validator_detects_out_of_order() -> None:
    """Test out of order timestamps are flagged."""
    validator = DataQualityValidator()
    base_time = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
    events = [
        MarketEvent(
            event_id="ev-1",
            venue="paper",
            market_type=MarketType.CRYPTO_SPOT,
            instrument_id="BTC-USDT",
            event_type="candle",
            event_time=base_time + timedelta(seconds=120),
            payload={"close": 100.0},
        ),
        MarketEvent(
            event_id="ev-2",
            venue="paper",
            market_type=MarketType.CRYPTO_SPOT,
            instrument_id="BTC-USDT",
            event_type="candle",
            event_time=base_time,
            payload={"close": 99.0},
        ),
    ]
    report = validator.validate_stream(events)
    assert report.status == QualityStatus.INVALID
    assert report.out_of_order_count == 1


def test_validator_detects_invalid_values() -> None:
    """Test non-positive prices or NaN/Inf values are flagged."""
    validator = DataQualityValidator()
    base_time = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
    events = [
        MarketEvent(
            event_id="ev-bad-price",
            venue="paper",
            market_type=MarketType.CRYPTO_SPOT,
            instrument_id="BTC-USDT",
            event_type="candle",
            event_time=base_time,
            payload={"close": -10.0, "volume": 5.0},
        ),
        MarketEvent(
            event_id="ev-nan-val",
            venue="paper",
            market_type=MarketType.CRYPTO_SPOT,
            instrument_id="BTC-USDT",
            event_type="candle",
            event_time=base_time + timedelta(seconds=60),
            payload={"close": float("nan"), "volume": 5.0},
        ),
    ]
    report = validator.validate_stream(events)
    assert report.status == QualityStatus.INVALID
    assert report.invalid_value_count >= 2


def test_validator_detects_stale_events() -> None:
    """Test stale events past max_age_ms trigger warning."""
    validator = DataQualityValidator(max_age_ms=1000)
    event_time = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
    check_time = datetime(2026, 1, 1, 0, 0, 10, tzinfo=UTC)  # 10s later

    event = MarketEvent(
        event_id="ev-stale",
        venue="paper",
        market_type=MarketType.CRYPTO_SPOT,
        instrument_id="BTC-USDT",
        event_type="candle",
        event_time=event_time,
        payload={"close": 100.0},
    )
    issues = validator.validate_event(event, current_time=check_time)
    assert any("Stale event" in s for s in issues)
