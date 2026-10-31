"""Data replay and synthetic fixture generation tools."""

import json
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from trading_platform.common.models import MarketEvent, MarketType


def generate_synthetic_candles(
    instrument_id: str = "BTC-USDT",
    venue: str = "paper",
    start_time: datetime | None = None,
    num_candles: int = 60,
    interval_seconds: int = 60,
    start_price: float = 65000.0,
) -> list[MarketEvent]:
    """Generate deterministic synthetic 1m candles for testing and replay."""
    if start_time is None:
        start_time = datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
    elif start_time.tzinfo is None:
        start_time = start_time.replace(tzinfo=UTC)

    events: list[MarketEvent] = []
    current_price = start_price

    for i in range(num_candles):
        candle_time = start_time + timedelta(seconds=i * interval_seconds)
        # Deterministic price oscillation
        change = (1 if (i % 3 != 0) else -1) * (15.0 + (i % 5) * 5.0)
        open_price = current_price
        close_price = current_price + change
        high_price = max(open_price, close_price) + 10.0
        low_price = min(open_price, close_price) - 10.0
        volume = 1.5 + (i % 4) * 0.5
        current_price = close_price

        event = MarketEvent(
            event_id=f"synth-{instrument_id}-{i:04d}",
            venue=venue,
            market_type=MarketType.CRYPTO_SPOT,
            instrument_id=instrument_id,
            event_type="candle",
            event_time=candle_time,
            received_at=candle_time,
            sequence=i,
            payload={
                "open": round(open_price, 2),
                "high": round(high_price, 2),
                "low": round(low_price, 2),
                "close": round(close_price, 2),
                "volume": round(volume, 4),
            },
        )
        events.append(event)

    return events


def export_fixture_jsonl(events: list[MarketEvent], filepath: Path | str) -> None:
    """Export market events to a JSONL file."""
    p = Path(filepath)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        for ev in events:
            f.write(ev.model_dump_json() + "\n")


def read_fixture_jsonl(filepath: Path | str) -> Generator[MarketEvent, None, None]:
    """Read market events lazily from a JSONL file."""
    p = Path(filepath)
    if not p.exists():
        raise FileNotFoundError(f"Fixture file not found: {p}")
    with open(p, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                data = json.loads(line)
                yield MarketEvent(**data)
