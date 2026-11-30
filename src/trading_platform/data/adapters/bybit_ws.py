"""Bybit V5 Public WebSocket market data adapter for multi-venue price discovery and order flow.

Connects to Bybit V5 public WebSocket: wss://stream.bybit.com/v5/public/spot
Subscribes to 'tickers' channel for independent price discovery.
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


class BybitWebSocketAdapter(BaseAsyncAdapter):
    """Independent market feed from Bybit for multi-venue price discovery and cross-venue dispersion."""

    def __init__(
        self,
        instruments: list[str] | None = None,
        health_monitor: ProviderHealthMonitor | None = None,
        ws_url: str = "wss://stream.bybit.com/v5/public/spot",
        on_quote: Callable[[NormalizedQuote], None] | None = None,
    ) -> None:
        super().__init__(provider_id="bybit_public_ws", health_monitor=health_monitor)
        self.instruments = instruments or ["BTC-USDT", "ETH-USDT", "SOL-USDT"]
        self.ws_url = ws_url
        self.on_quote = on_quote
        self.latest_quotes: dict[str, NormalizedQuote] = {}

    def _to_bybit_symbol(self, inst_id: str) -> str:
        # e.g., BTC-USDT -> BTCUSDT
        return inst_id.replace("-", "")

    def _from_bybit_symbol(self, symbol: str) -> str:
        if symbol.endswith("USDT"):
            return f"{symbol[:-4]}-USDT"
        return symbol

    async def _connect_and_listen(self) -> None:
        """Connect to Bybit V5 public WebSocket feed and stream tickers."""
        logger.info(f"[bybit_public_ws] Connecting to {self.ws_url}")
        async with websockets.connect(self.ws_url, ping_interval=20, ping_timeout=10, compression=None) as ws:
            self._set_status(ProviderStatus.HEALTHY)
            self.health_monitor.record_connection(self.provider_id, connected=True)

            # Build Bybit subscription args
            args = [f"tickers.{self._to_bybit_symbol(i)}" for i in self.instruments]
            sub_msg = {"op": "subscribe", "args": args}
            await ws.send(json.dumps(sub_msg))

            async for msg_str in ws:
                recv_time = utc_now()
                try:
                    data = json.loads(msg_str)
                    
                    if data.get("op") == "subscribe":
                        logger.info(f"[bybit_public_ws] Subscription confirmed: {data.get('success')}")
                        continue

                    topic = data.get("topic", "")
                    if topic.startswith("tickers.") and "data" in data:
                        t_data = data["data"]
                        sym = t_data.get("symbol", "")
                        inst_id = self._from_bybit_symbol(sym)
                        if not inst_id:
                            continue

                        bid_p = Decimal(str(t_data.get("bid1Price", t_data.get("lastPrice", "0"))))
                        bid_q = Decimal(str(t_data.get("bid1Size", "0")))
                        ask_p = Decimal(str(t_data.get("ask1Price", t_data.get("lastPrice", "0"))))
                        ask_q = Decimal(str(t_data.get("ask1Size", "0")))

                        ts_ms = int(data.get("ts", "0"))
                        source_time = datetime.fromtimestamp(ts_ms / 1000.0, tz=UTC) if ts_ms > 0 else recv_time
                        latency_ms = max(0.0, (recv_time - source_time).total_seconds() * 1000.0)

                        quote = NormalizedQuote(
                            provider="bybit",
                            venue="bybit_spot",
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
                    logger.debug(f"[bybit_public_ws] Error parsing message: {e}")
                    self.health_monitor.record_error(self.provider_id, str(e))
