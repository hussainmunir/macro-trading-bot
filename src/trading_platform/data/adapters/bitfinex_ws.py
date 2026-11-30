"""Bitfinex Public WebSocket v2 market data adapter for institutional fiat/crypto cross-checks.

Connects to Bitfinex public WebSocket: wss://api-pub.bitfinex.com/ws/2
Subscribes to 'ticker' channel for high-liquidity independent price discovery.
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


class BitfinexWebSocketAdapter(BaseAsyncAdapter):
    """Independent market feed from Bitfinex for institutional spot cross-validation."""

    def __init__(
        self,
        instruments: list[str] | None = None,
        health_monitor: ProviderHealthMonitor | None = None,
        ws_url: str = "wss://api-pub.bitfinex.com/ws/2",
        on_quote: Callable[[NormalizedQuote], None] | None = None,
    ) -> None:
        super().__init__(provider_id="bitfinex_public_ws", health_monitor=health_monitor)
        self.instruments = instruments or ["BTC-USDT", "ETH-USDT", "SOL-USDT"]
        self.ws_url = ws_url
        self.on_quote = on_quote
        self.latest_quotes: dict[str, NormalizedQuote] = {}
        self._chan_map: dict[int, str] = {}

    def _to_bitfinex_symbol(self, inst_id: str) -> str:
        # e.g., BTC-USDT -> tBTCUSD or tTESTBTC:TESTUSD
        parts = inst_id.split("-")
        base = parts[0]
        quote = "UST" if parts[1] == "USDT" else parts[1]
        return f"t{base}{quote}"

    async def _connect_and_listen(self) -> None:
        """Connect to Bitfinex v2 WebSocket feed and subscribe."""
        logger.info(f"[bitfinex_public_ws] Connecting to {self.ws_url}")
        async with websockets.connect(self.ws_url, ping_interval=20, ping_timeout=10, compression=None) as ws:
            self._set_status(ProviderStatus.HEALTHY)
            self.health_monitor.record_connection(self.provider_id, connected=True)
            self._chan_map.clear()

            # Subscribe to tickers (use USD/UST pairs)
            for inst in self.instruments:
                base = inst.split("-")[0]
                sym = f"t{base}USD"
                await ws.send(json.dumps({"event": "subscribe", "channel": "ticker", "symbol": sym}))

            async for msg_str in ws:
                recv_time = utc_now()
                try:
                    data = json.loads(msg_str)
                    
                    if isinstance(data, dict):
                        if data.get("event") == "subscribed":
                            chan_id = data.get("chanId")
                            sym = data.get("symbol", "")
                            # Map symbol back to instrument_id
                            base = sym[1:-3] if sym.startswith("t") else "BTC"
                            self._chan_map[chan_id] = f"{base}-USDT"
                            logger.info(f"[bitfinex_public_ws] Subscribed chan {chan_id} -> {base}-USDT")
                        continue

                    # Array format: [chanId, [BID, BID_SIZE, ASK, ASK_SIZE, DAILY_CHANGE, ...]]
                    if isinstance(data, list) and len(data) >= 2:
                        chan_id = data[0]
                        inst_id = self._chan_map.get(chan_id)
                        payload = data[1]

                        if inst_id and isinstance(payload, list) and len(payload) >= 4:
                            bid_p = Decimal(str(payload[0]))
                            bid_q = Decimal(str(payload[1]))
                            ask_p = Decimal(str(payload[2]))
                            ask_q = Decimal(str(payload[3]))

                            quote = NormalizedQuote(
                                provider="bitfinex",
                                venue="bitfinex_spot",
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
                    logger.debug(f"[bitfinex_public_ws] Error parsing message: {e}")
                    self.health_monitor.record_error(self.provider_id, str(e))
