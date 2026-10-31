"""Unit tests for synthetic replay generator and reader."""

from datetime import UTC, datetime
from pathlib import Path

from trading_platform.data.replay import (
    export_fixture_jsonl,
    generate_synthetic_candles,
    read_fixture_jsonl,
)


def test_synthetic_candles_repeatability(tmp_path: Path) -> None:
    """Test synthetic candle generation produces deterministic identical fixtures."""
    start = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
    set1 = generate_synthetic_candles(num_candles=10, start_time=start)
    set2 = generate_synthetic_candles(num_candles=10, start_time=start)

    assert len(set1) == 10
    assert len(set2) == 10
    for e1, e2 in zip(set1, set2, strict=False):
        assert e1.event_id == e2.event_id
        assert e1.event_time == e2.event_time
        assert e1.payload == e2.payload

    # Test export and read back
    fixture_path = tmp_path / "test_fixture.jsonl"
    export_fixture_jsonl(set1, fixture_path)

    loaded = list(read_fixture_jsonl(fixture_path))
    assert len(loaded) == 10
    for orig, read in zip(set1, loaded, strict=False):
        assert orig.event_id == read.event_id
        assert orig.payload == read.payload
