"""OKX Public WebSocket market data adapter for multi-venue price discovery and order book depth.

Connects to OKX public WebSocket: wss://ws.okx.com:8443/ws/v5/public
Subscribes to 'tickers' and 'books5' channels for independent price discovery.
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


class OKXWebSocketAdapter(BaseAsyncAdapter):
    """Independent market feed from OKX for multi-venue price discovery and cross-venue dispersion."""

    def __init__(
        self,
        instruments: list[str] | None = None,
        health_monitor: ProviderHealthMonitor | None = None,
        ws_url: str = "wss://ws.okx.com:8443/ws/v5/public",
        on_quote: Callable[[NormalizedQuote], None] | None = None,
    ) -> None:
        super().__init__(provider_id="okx_public_ws", health_monitor=health_monitor)
        self.instruments = instruments or ["BTC-USDT", "ETH-USDT", "SOL-USDT"]
        self.ws_url = ws_url
        self.on_quote = on_quote
        self.latest_quotes: dict[str, NormalizedQuote] = {}

    def _to_okx_inst_id(self, inst_id: str) -> str:
        # e.g., BTC-USDT -> BTC-USDT (OKX spot standard)
        return inst_id

    def _from_okx_inst_id(self, okx_id: str) -> str:
        return okx_id

    async def _connect_and_listen(self) -> None:
        """Connect to OKX public WebSocket feed and stream tickers."""
        logger.info(f"[okx_public_ws] Connecting to {self.ws_url}")
        async with websockets.connect(self.ws_url, ping_interval=20, ping_timeout=10, compression=None) as ws:
            self._set_status(ProviderStatus.HEALTHY)
            self.health_monitor.record_connection(self.provider_id, connected=True)

            # Build OKX subscription args
            args = [{"channel": "tickers", "instId": self._to_okx_inst_id(i)} for i in self.instruments]
            sub_msg = {"op": "subscribe", "args": args}
            await ws.send(json.dumps(sub_msg))

            async for msg_str in ws:
                recv_time = utc_now()
                try:
                    data = json.loads(msg_str)
                    
                    # Handle OKX ping / pong or event replies
                    event = data.get("event")
                    if event == "subscribe":
                        logger.info(f"[okx_public_ws] Subscribed to {data.get('arg')}")
                        continue
                    if event == "error":
                        logger.warning(f"[okx_public_ws] Subscription error: {data.get('msg')}")
                        continue

                    # Ticker update payload
                    arg = data.get("arg", {})
                    channel = arg.get("channel")
                    if channel == "tickers" and "data" in data and data["data"]:
                        t_data = data["data"][0]
                        inst_id = self._from_okx_inst_id(t_data.get("instId", ""))
                        if not inst_id:
                            continue

                        bid_p = Decimal(str(t_data.get("bidPx", "0")))
                        bid_q = Decimal(str(t_data.get("bidSz", "0")))
                        ask_p = Decimal(str(t_data.get("askPx", "0")))
                        ask_q = Decimal(str(t_data.get("askSz", "0")))

                        ts_ms = int(t_data.get("ts", "0"))
                        source_time = datetime.fromtimestamp(ts_ms / 1000.0, tz=UTC) if ts_ms > 0 else recv_time
                        latency_ms = max(0.0, (recv_time - source_time).total_seconds() * 1000.0)

                        quote = NormalizedQuote(
                            provider="okx",
                            venue="okx_spot",
                            instrument_id=inst_id,
                            bid_price=bid_p,
                            bid_quantity=bid_q,
                            ask_price=ask_p,
                            ask_quantity=ask_q,
                            source_event_time=source_time,
                            received_at=recv_time,
                        )
                        self.latest_quotes[inst_id] = quote
                        self.health_monitor.record_message(self.provider_id, latency_ms=latency_ms)

                        if self.on_quote:
                            self.on_quote(quote)

                except Exception as e:
                    logger.debug(f"[okx_public_ws] Error parsing message: {e}")
                    self.health_monitor.record_error(self.provider_id, str(e))
