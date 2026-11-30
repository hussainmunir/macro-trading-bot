"""Coinbase Exchange WebSocket adapter for secondary quote validation and cross-checks.

Strict adherence to Section 25.2 / 25.9:
- Connects to Coinbase Exchange public WebSocket feed: wss://ws-feed.exchange.coinbase.com
- Subscribes to 'ticker' and 'heartbeat' channels.
- Provides independent validation and detects price dispersion between venues.
"""

import asyncio
import json
import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Callable

import websockets

from trading_platform.common.models import utc_now
from trading_platform.data.adapters.base import BaseAsyncAdapter
from trading_platform.data.contracts import NormalizedQuote, ProviderStatus
from trading_platform.data.health import ProviderHealthMonitor

logger = logging.getLogger(__name__)


class CoinbaseWebSocketAdapter(BaseAsyncAdapter):
    """Independent secondary market feed for cross-venue dispersion checks."""

    def __init__(
        self,
        product_ids: list[str] | None = None,
        health_monitor: ProviderHealthMonitor | None = None,
        ws_url: str = "wss://ws-feed.exchange.coinbase.com",
        on_quote: Callable[[NormalizedQuote], None] | None = None,
    ) -> None:
        super().__init__(provider_id="coinbase_exchange_ws", health_monitor=health_monitor)
        self.product_ids = product_ids or ["BTC-USD", "ETH-USD"]
        self.ws_url = ws_url
        self.on_quote = on_quote
        self.latest_quotes: dict[str, NormalizedQuote] = {}

    def _normalize_instrument(self, product_id: str) -> str:
        # Standardize BTC-USD to BTC-USDT for cross-checking against USDT pairs
        parts = product_id.split("-")
        base = parts[0]
        quote = "USDT" if parts[1] == "USD" else parts[1]
        return f"{base}-{quote}"

    async def _connect_and_listen(self) -> None:
        """Connect to Coinbase WebSocket feed and subscribe."""
        logger.info(f"[coinbase_exchange_ws] Connecting to {self.ws_url}")
        async with websockets.connect(self.ws_url, ping_interval=25, ping_timeout=15, compression=None) as ws:
            self._set_status(ProviderStatus.HEALTHY)
            self.health_monitor.record_connection(self.provider_id, connected=True)

            sub_msg = {
                "type": "subscribe",
                "product_ids": self.product_ids,
                "channels": ["ticker", "heartbeat"],
            }
            await ws.send(json.dumps(sub_msg))

            async for msg_str in ws:
                recv_time = utc_now()
                try:
                    data = json.loads(msg_str)
                    msg_type = data.get("type")

                    if msg_type == "heartbeat":
                        self.health_monitor.record_message(self.provider_id, latency_ms=0.0)
                        continue

                    if msg_type == "ticker":
                        time_str = data.get("time")
                        latency_ms = None
                        if time_str:
                            try:
                                source_time = datetime.fromisoformat(time_str.replace("Z", "+00:00"))
                                latency_ms = (recv_time - source_time).total_seconds() * 1000.0
                            except Exception:
                                pass

                        self.health_monitor.record_message(self.provider_id, latency_ms)

                        product_id = data.get("product_id", "")
                        norm_inst = self._normalize_instrument(product_id)
                        best_bid = Decimal(str(data.get("best_bid", "0")))
                        best_ask = Decimal(str(data.get("best_ask", "0")))
                        sequence = int(data.get("sequence", 0))

                        if best_bid > 0 and best_ask > 0:
                            quote = NormalizedQuote(
                                provider="coinbase",
                                venue="coinbase_exchange",
                                instrument_id=norm_inst,
                                bid_price=best_bid,
                                bid_quantity=Decimal("1.0"),
                                ask_price=best_ask,
                                ask_quantity=Decimal("1.0"),
                                source_event_time=recv_time,
                                received_at=recv_time,
                                sequence=sequence,
                            )
                            self.latest_quotes[norm_inst] = quote
                            if self.on_quote:
                                self.on_quote(quote)

                except Exception as e:
                    self.health_monitor.record_error(self.provider_id, f"Parse error: {e}")
