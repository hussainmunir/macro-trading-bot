"""Gate.io Public WebSocket v4 market data adapter for independent spot validation.

Connects to Gate.io public WebSocket v4: wss://api.gateio.ws/ws/v4/
Subscribes to 'spot.tickers' channel for global order flow cross-checks.
"""

import asyncio
import json
import logging
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Callable

import websockets

from trading_platform.common.models import utc_now
from trading_platform.data.adapters.base import BaseAsyncAdapter
from trading_platform.data.contracts import NormalizedQuote, ProviderStatus
from trading_platform.data.health import ProviderHealthMonitor

logger = logging.getLogger(__name__)


class GateIoWebSocketAdapter(BaseAsyncAdapter):
    """Independent market feed from Gate.io for cross-venue dispersion checks."""

    def __init__(
        self,
        instruments: list[str] | None = None,
        health_monitor: ProviderHealthMonitor | None = None,
        ws_url: str = "wss://api.gateio.ws/ws/v4/",
        on_quote: Callable[[NormalizedQuote], None] | None = None,
    ) -> None:
        super().__init__(provider_id="gateio_public_ws", health_monitor=health_monitor)
        self.instruments = instruments or ["BTC-USDT", "ETH-USDT", "SOL-USDT"]
        self.ws_url = ws_url
        self.on_quote = on_quote
        self.latest_quotes: dict[str, NormalizedQuote] = {}

    def _to_gate_pair(self, inst_id: str) -> str:
        # e.g., BTC-USDT -> BTC_USDT
        return inst_id.replace("-", "_")

    def _from_gate_pair(self, pair: str) -> str:
        return pair.replace("_", "-")

    async def _connect_and_listen(self) -> None:
        """Connect to Gate.io v4 WebSocket feed and subscribe."""
        logger.info(f"[gateio_public_ws] Connecting to {self.ws_url}")
        async with websockets.connect(self.ws_url, ping_interval=20, ping_timeout=10, compression=None) as ws:
            self._set_status(ProviderStatus.HEALTHY)
            self.health_monitor.record_connection(self.provider_id, connected=True)

            sub_pairs = [self._to_gate_pair(i) for i in self.instruments]
            sub_msg = {
                "time": int(time.time()),
                "channel": "spot.tickers",
                "event": "subscribe",
                "payload": sub_pairs,
            }
            await ws.send(json.dumps(sub_msg))

            async for msg_str in ws:
                recv_time = utc_now()
                try:
                    data = json.loads(msg_str)
                    
                    if data.get("event") == "subscribe":
                        logger.info(f"[gateio_public_ws] Subscribed: {data.get('channel')}")
                        continue

                    if data.get("channel") == "spot.tickers" and data.get("event") == "update":
                        payload = data.get("result", {})
                        currency_pair = payload.get("currency_pair", "")
                        inst_id = self._from_gate_pair(currency_pair)
                        if not inst_id:
                            continue

                        bid_p = Decimal(str(payload.get("highest_bid", payload.get("last", "0"))))
                        ask_p = Decimal(str(payload.get("lowest_ask", payload.get("last", "0"))))
                        bid_q = Decimal(str(payload.get("base_volume", "1.0")))
                        ask_q = Decimal(str(payload.get("quote_volume", "1.0")))

                        quote = NormalizedQuote(
                            provider="gateio",
                            venue="gateio_spot",
                            instrument_id=inst_id,
                            bid_price=bid_p,
                            bid_quantity=bid_q,
                            ask_price=ask_p,
                            ask_quantity=ask_q,
                            source_event_time=recv_time,
                            received_at=recv_time,
                        )
                        self.latest_quotes[inst_id] = quote
                        self.health_monitor.record_message(self.provider_id, latency_ms=0.0)

                        if self.on_quote:
                            self.on_quote(quote)

                except Exception as e:
                    logger.debug(f"[gateio_public_ws] Error parsing message: {e}")
                    self.health_monitor.record_error(self.provider_id, str(e))
