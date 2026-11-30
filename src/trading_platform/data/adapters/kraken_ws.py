"""Kraken Public WebSocket v2 market data adapter for fiat/crypto cross-validation.

Connects to Kraken WebSocket v2: wss://ws.kraken.com/v2
Subscribes to 'ticker' channel for independent European & global fiat cross-checks.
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


class KrakenWebSocketAdapter(BaseAsyncAdapter):
    """Independent market feed from Kraken for global liquidity cross-validation."""

    def __init__(
        self,
        instruments: list[str] | None = None,
        health_monitor: ProviderHealthMonitor | None = None,
        ws_url: str = "wss://ws.kraken.com/v2",
        on_quote: Callable[[NormalizedQuote], None] | None = None,
    ) -> None:
        super().__init__(provider_id="kraken_public_ws", health_monitor=health_monitor)
        self.instruments = instruments or ["BTC-USDT", "ETH-USDT", "SOL-USDT"]
        self.ws_url = ws_url
        self.on_quote = on_quote
        self.latest_quotes: dict[str, NormalizedQuote] = {}

    def _to_kraken_symbol(self, inst_id: str) -> str:
        # e.g., BTC-USDT -> BTC/USDT or BTC/USD
        return inst_id.replace("-", "/")

    def _from_kraken_symbol(self, symbol: str) -> str:
        # e.g., BTC/USD or BTC/USDT -> BTC-USDT
        parts = symbol.replace("/", "-").split("-")
        base = parts[0]
        quote = "USDT" if parts[1] in ("USD", "USDT") else parts[1]
        return f"{base}-{quote}"

    async def _connect_and_listen(self) -> None:
        """Connect to Kraken WebSocket v2 feed and stream tickers."""
        logger.info(f"[kraken_public_ws] Connecting to {self.ws_url}")
        async with websockets.connect(self.ws_url, ping_interval=20, ping_timeout=10, compression=None) as ws:
            self._set_status(ProviderStatus.HEALTHY)
            self.health_monitor.record_connection(self.provider_id, connected=True)

            sub_symbols = [self._to_kraken_symbol(i) for i in self.instruments]
            # Add USD pairs as fiat fallbacks
            sub_symbols.extend([f"{i.split('-')[0]}/USD" for i in self.instruments if "USDT" in i])

            sub_msg = {
                "method": "subscribe",
                "params": {
                    "channel": "ticker",
                    "symbol": list(set(sub_symbols)),
                },
            }
            await ws.send(json.dumps(sub_msg))

            async for msg_str in ws:
                recv_time = utc_now()
                try:
                    data = json.loads(msg_str)
                    
                    if data.get("method") == "subscribe":
                        logger.info(f"[kraken_public_ws] Subscribed: {data.get('success')}")
                        continue

                    channel = data.get("channel")
                    if channel == "ticker" and "data" in data and data["data"]:
                        for t_data in data["data"]:
                            sym = t_data.get("symbol", "")
                            inst_id = self._from_kraken_symbol(sym)
                            if not inst_id:
                                continue

                            bid_p = Decimal(str(t_data.get("bid", t_data.get("last", 0))))
                            bid_q = Decimal(str(t_data.get("bid_qty", 0)))
                            ask_p = Decimal(str(t_data.get("ask", t_data.get("last", 0))))
                            ask_q = Decimal(str(t_data.get("ask_qty", 0)))

                            quote = NormalizedQuote(
                                provider="kraken",
                                venue="kraken_spot",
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
                    logger.debug(f"[kraken_public_ws] Error parsing message: {e}")
                    self.health_monitor.record_error(self.provider_id, str(e))
