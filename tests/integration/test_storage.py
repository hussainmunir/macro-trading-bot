"""Integration tests for persistence layer."""

import pytest
from sqlalchemy import select

from trading_platform.common.models import (
    utc_now,
)
from trading_platform.storage.db import create_engine_and_session, init_db
from trading_platform.storage.models import InstrumentModel, MarketEventModel


@pytest.mark.asyncio
async def test_database_init_and_storage(tmp_path: object) -> None:
    """Test initializing tables and inserting records with SQLite async engine."""
    db_file = "sqlite+aiosqlite:///:memory:"
    engine, session_factory = create_engine_and_session(db_file)

    # Initialize tables
    await init_db(engine)

    async with session_factory() as session:
        # Insert instrument
        inst = InstrumentModel(
            instrument_id="BTC-USDT",
            venue="paper",
            market_type="crypto_spot",
            base_asset="BTC",
            quote_asset="USDT",
            tick_size=0.01,
            lot_size=0.0001,
            min_notional=10.0,
        )
        session.add(inst)

        # Insert market event
        now = utc_now()
        event_model = MarketEventModel(
            event_id="test-ev-001",
            venue="paper",
            market_type="crypto_spot",
            instrument_id="BTC-USDT",
            event_type="candle",
            event_time=now,
            received_at=now,
            payload={"open": 65000.0, "close": 65100.0},
        )
        session.add(event_model)
        await session.commit()

    async with session_factory() as session:
        result = await session.execute(
            select(InstrumentModel).where(InstrumentModel.instrument_id == "BTC-USDT")
        )
        retrieved_inst = result.scalar_one_or_none()
        assert retrieved_inst is not None
        assert retrieved_inst.base_asset == "BTC"

        ev_result = await session.execute(
            select(MarketEventModel).where(MarketEventModel.event_id == "test-ev-001")
        )
        retrieved_ev = ev_result.scalar_one_or_none()
        assert retrieved_ev is not None
        assert retrieved_ev.payload["open"] == 65000.0

    await engine.dispose()
