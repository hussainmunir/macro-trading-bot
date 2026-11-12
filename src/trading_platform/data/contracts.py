"""Section 25 typed domain contracts and protocols for external market data providers.

Enforces provider isolation, source and receive timestamp semantics,
deterministic decimal pricing, and fail-closed data quality checks.
"""

from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from typing import Any, Protocol, runtime_checkable
from pydantic import BaseModel, ConfigDict, Field

from trading_platform.common.models import QualityStatus, utc_now


class ProviderStatus(StrEnum):
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    FAILED = "failed"


class FeedType(StrEnum):
    BOOK_TICKER = "book_ticker"
    TRADES = "trades"
    DEPTH_L2 = "depth_l2"
    CANDLES = "candles"
    DERIVATIVES = "derivatives"
    NEWS = "news"
    MACRO = "macro"
    AGGREGATOR = "aggregator"


class NormalizedTrade(BaseModel):
    """Normalized tick or aggregate trade record."""

    model_config = ConfigDict(frozen=True)

    provider: str
    venue: str
    instrument_id: str
    trade_id: str
    price: Decimal
    quantity: Decimal
    side: str  # buy or sell (aggressive taker side)
    source_event_time: datetime
    received_at: datetime = Field(default_factory=utc_now)
    processed_at: datetime = Field(default_factory=utc_now)
    sequence: int | None = None
    is_delayed: bool = False
    quality_status: QualityStatus = QualityStatus.VALID
    raw_payload_ref: str | None = None


class NormalizedQuote(BaseModel):
    """Normalized top-of-book (best bid/ask) quote."""

    model_config = ConfigDict(frozen=True)

    provider: str
    venue: str
    instrument_id: str
    bid_price: Decimal
    bid_quantity: Decimal
    ask_price: Decimal
    ask_quantity: Decimal
    source_event_time: datetime
    received_at: datetime = Field(default_factory=utc_now)
    processed_at: datetime = Field(default_factory=utc_now)
    sequence: int | None = None
    is_delayed: bool = False
    quality_status: QualityStatus = QualityStatus.VALID


class NormalizedOrderBookSnapshot(BaseModel):
    """Normalized full or depth-limited L2 order book snapshot."""

    model_config = ConfigDict(frozen=True)

    provider: str
    venue: str
    instrument_id: str
    last_update_id: int
    bids: list[tuple[Decimal, Decimal]]  # [(price, qty), sorted descending]
    asks: list[tuple[Decimal, Decimal]]  # [(price, qty), sorted ascending]
    source_event_time: datetime
    received_at: datetime = Field(default_factory=utc_now)
    is_valid: bool = True
    sequence_gap_detected: bool = False


class NormalizedDerivativesSnapshot(BaseModel):
    """Normalized derivatives indicators (open interest, funding, liquidations)."""

    model_config = ConfigDict(frozen=True)

    provider: str
    venue: str
    instrument_id: str
    open_interest: Decimal
    open_interest_usd: Decimal
    funding_rate: Decimal
    predicted_funding_rate: Decimal | None = None
    next_funding_time: datetime | None = None
    volume_24h_usd: Decimal = Decimal("0")
    source_event_time: datetime
    received_at: datetime = Field(default_factory=utc_now)


class NormalizedNewsItem(BaseModel):
    """Normalized financial/crypto news or sentiment record."""

    model_config = ConfigDict(frozen=True)

    provider: str
    news_id: str
    title: str
    summary: str | None = None
    url: str
    source_name: str
    published_at: datetime
    retrieved_at: datetime = Field(default_factory=utc_now)
    entities: list[str] = Field(default_factory=list)
    sentiment_score: float | None = None  # Advisory metric only (-1.0 to 1.0)
    category: str = "general"


class NormalizedMacroObservation(BaseModel):
    """Normalized macroeconomic release or series data point."""

    model_config = ConfigDict(frozen=True)

    provider: str
    series_id: str
    series_name: str
    observation_date: str
    value: Decimal
    unit: str
    source_event_time: datetime
    retrieved_at: datetime = Field(default_factory=utc_now)


# -------------------------------------------------------------------------
# Provider Interface Protocols
# -------------------------------------------------------------------------


@runtime_checkable
class MarketDataProvider(Protocol):
    """Common interface for live market data providers."""

    provider_id: str

    async def connect(self) -> None:
        """Establish persistent connection and initiate heartbeats."""
        ...

    async def subscribe_trades(self, instruments: list[str]) -> None:
        """Subscribe to live tick/trade stream."""
        ...

    async def subscribe_quotes(self, instruments: list[str]) -> None:
        """Subscribe to live top-of-book (best bid/ask) stream."""
        ...

    async def subscribe_order_book(self, instruments: list[str]) -> None:
        """Subscribe to live L2 depth updates."""
        ...

    async def disconnect(self) -> None:
        """Gracefully terminate connection and cleanup background tasks."""
        ...

    def get_status(self) -> ProviderStatus:
        """Return current provider health state."""
        ...


@runtime_checkable
class HistoricalDataProvider(Protocol):
    """Common interface for historical candle and tick fetching."""

    async def get_candles(
        self,
        instrument: str,
        interval: str,
        start: datetime,
        end: datetime,
    ) -> list[Any]:
        ...


@runtime_checkable
class DerivativesDataProvider(Protocol):
    """Common interface for derivatives metrics."""

    async def get_open_interest(self, instrument: str) -> NormalizedDerivativesSnapshot:
        ...

    async def get_funding_rate(self, instrument: str) -> Decimal:
        ...


@runtime_checkable
class NewsProvider(Protocol):
    """Common interface for market news fetching."""

    async def fetch_news(self, query: str, since: datetime) -> list[NormalizedNewsItem]:
        ...
