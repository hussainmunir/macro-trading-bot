"""Binance Spot WebSocket and REST adapter for trades, bookTicker, depth, and candles.

Strict adherence to Section 25.2:
- Persistent WebSocket connection: wss://stream.binance.com:9443/ws or wss://data-stream.binance.vision:443/ws
- Combined streams for trades, bookTicker, and depth.
- Integrates with OrderBookTracker for snapshot-plus-delta L2 sequence recovery.
"""

import asyncio
import json
import logging
import time
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Callable

import httpx

from trading_platform.common.http_client import make_async_client
import websockets

from trading_platform.common.models import utc_now
from trading_platform.data.adapters.base import BaseAsyncAdapter
from trading_platform.data.contracts import (
    NormalizedOrderBookSnapshot,
    NormalizedQuote,
    NormalizedTrade,
    ProviderStatus,
)
from trading_platform.data.health import ProviderHealthMonitor
from trading_platform.data.orderbook import OrderBookDelta, OrderBookTracker

logger = logging.getLogger(__name__)


class BinanceWebSocketAdapter(BaseAsyncAdapter):
    """Production Binance Spot WebSocket adapter supporting combined multi-symbol streams."""

    def __init__(
        self,
        instruments: list[str] | None = None,
        health_monitor: ProviderHealthMonitor | None = None,
        ws_base_url: str = "wss://data-stream.binance.vision:443/stream",
        rest_base_url: str = "https://data-api.binance.vision",
        on_quote: Callable[[NormalizedQuote], None] | None = None,
        on_trade: Callable[[NormalizedTrade], None] | None = None,
    ) -> None:
        super().__init__(provider_id="binance_spot_ws", health_monitor=health_monitor)
        self.instruments = instruments or ["BTC-USDT", "ETH-USDT", "SOL-USDT"]
        self.ws_base_url = ws_base_url
        self.rest_base_url = rest_base_url
        self.on_quote = on_quote
        self.on_trade = on_trade

        # Per-symbol OrderBook trackers
        self.orderbooks: dict[str, OrderBookTracker] = {
            inst: OrderBookTracker(instrument_id=inst, venue="binance")
            for inst in self.instruments
        }

        # Latest cached top quotes & prices
        self.latest_quotes: dict[str, NormalizedQuote] = {}
        self.latest_trades: dict[str, NormalizedTrade] = {}

    def _symbol_to_binance(self, instrument_id: str) -> str:
        return instrument_id.replace("-", "").lower()

    def _binance_to_symbol(self, binance_symbol: str) -> str:
        upper = binance_symbol.upper()
        for inst in self.instruments:
            if inst.replace("-", "").upper() == upper:
                return inst
        return binance_symbol

    def _get_http_client(self) -> httpx.AsyncClient:
        client = getattr(self, "_http_client", None)
        if client is None or client.is_closed:
            client = make_async_client(timeout=8.0)
            self._http_client = client
        return client

    async def fetch_depth_snapshot(self, instrument_id: str, limit: int = 100) -> None:
        """Fetch REST depth snapshot and initialize the order book tracker."""
        if getattr(self, f"_is_fetching_snapshot_{instrument_id}", False):
            return
        setattr(self, f"_is_fetching_snapshot_{instrument_id}", True)

        binance_symbol = instrument_id.replace("-", "").upper()
        endpoints = [
            f"{self.rest_base_url}/api/v3/depth?symbol={binance_symbol}&limit={limit}",
            f"https://api.binance.com/api/v3/depth?symbol={binance_symbol}&limit={limit}",
        ]
        try:
            for url in endpoints:
                try:
                    # One shared client: building a new AsyncClient reloads the CA bundle (blocking, ~1s+
                    # on the event loop) and a gap storm did that dozens of times a minute.
                    client = self._get_http_client()
                    if True:
                        resp = await client.get(url)
                        if resp.status_code == 200:
                            data = resp.json()
                            last_update_id = int(data["lastUpdateId"])
                            bids = [(Decimal(str(p)), Decimal(str(q))) for p, q in data["bids"]]
                            asks = [(Decimal(str(p)), Decimal(str(q))) for p, q in data["asks"]]

                            tracker = self.orderbooks.get(instrument_id)
                            if tracker:
                                tracker.apply_snapshot(
                                    last_update_id=last_update_id,
                                    bids=bids,
                                    asks=asks,
                                    event_time=utc_now(),
                                )
                                logger.info(
                                    f"[binance_spot_ws] Successfully applied REST depth snapshot for {instrument_id} (lastUpdateId={last_update_id})"
                                )
                            break
                except Exception as endpoint_err:
                    logger.debug(f"[binance_spot_ws] Endpoint {url} failed: {endpoint_err}")
                    continue
        except Exception as e:
            logger.warning(f"[binance_spot_ws] Failed to fetch depth snapshot for {instrument_id}: {e}")
        finally:
            setattr(self, f"_is_fetching_snapshot_{instrument_id}", False)

    async def _connect_and_listen(self) -> None:
        """Connect to combined WebSocket stream and process messages."""
        streams: list[str] = []
        for inst in self.instruments:
            sym = self._symbol_to_binance(inst)
            streams.append(f"{sym}@bookTicker")
            streams.append(f"{sym}@trade")
            # 1s book updates: the bot decides every few seconds, and 100ms updates on a dozen symbols cost
            # enough CPU (decompress + Decimal parsing on the event loop) to freeze the server for seconds.
            streams.append(f"{sym}@depth@1000ms")

        stream_param = "/".join(streams)
        full_url = f"{self.ws_base_url}?streams={stream_param}"

        logger.info(f"[binance_spot_ws] Connecting to WebSocket: {full_url}")
        async with websockets.connect(
            full_url,
            ping_interval=20,
            ping_timeout=40,  # 8s was too tight: one slow pong forced a reconnect and a resync burst
            close_timeout=5,
            max_size=10_000_000,
        ) as ws:
            self._set_status(ProviderStatus.HEALTHY)
            self.health_monitor.record_connection(self.provider_id, connected=True)

            # Initiate initial REST depth snapshots in background
            for inst in self.instruments:
                asyncio.create_task(self.fetch_depth_snapshot(inst))

            async for msg_str in ws:
                recv_time = utc_now()
                try:
                    payload = json.loads(msg_str)
                    stream_name = payload.get("stream", "")
                    data = payload.get("data", {})

                    # Compute message latency if event time is supplied
                    event_time_ms = data.get("E")
                    latency_ms = None
                    if event_time_ms:
                        source_time = datetime.fromtimestamp(event_time_ms / 1000.0, tz=UTC)
                        latency_ms = (recv_time - source_time).total_seconds() * 1000.0

                    self.health_monitor.record_message(self.provider_id, latency_ms)

                    if "@bookTicker" in stream_name:
                        self._handle_book_ticker(data, recv_time)
                    elif "@trade" in stream_name:
                        self._handle_trade(data, recv_time)
                    elif "@depth" in stream_name:
                        await self._handle_depth(data, recv_time)

                except Exception as e:
                    self.health_monitor.record_error(self.provider_id, f"Parse error: {e}")

    def _handle_book_ticker(self, data: dict[str, Any], recv_time: datetime) -> None:
        inst = self._binance_to_symbol(data.get("s", ""))
        bid_p = Decimal(str(data["b"]))
        bid_q = Decimal(str(data["B"]))
        ask_p = Decimal(str(data["a"]))
        ask_q = Decimal(str(data["A"]))
        update_id = int(data.get("u", 0))

        quote = NormalizedQuote(
            provider="binance",
            venue="binance_spot",
            instrument_id=inst,
            bid_price=bid_p,
            bid_quantity=bid_q,
            ask_price=ask_p,
            ask_quantity=ask_q,
            source_event_time=recv_time,
            received_at=recv_time,
            sequence=update_id,
        )
        self.latest_quotes[inst] = quote
        if self.on_quote:
            self.on_quote(quote)

    def _handle_trade(self, data: dict[str, Any], recv_time: datetime) -> None:
        inst = self._binance_to_symbol(data.get("s", ""))
        price = Decimal(str(data["p"]))
        qty = Decimal(str(data["q"]))
        trade_id = str(data.get("t", ""))
        is_buyer_maker = bool(data.get("m", False))
        side = "sell" if is_buyer_maker else "buy"
        event_time = datetime.fromtimestamp(data["E"] / 1000.0, tz=UTC)

        trade = NormalizedTrade(
            provider="binance",
            venue="binance_spot",
            instrument_id=inst,
            trade_id=trade_id,
            price=price,
            quantity=qty,
            side=side,
            source_event_time=event_time,
            received_at=recv_time,
            sequence=int(data.get("t", 0)),
        )
        self.latest_trades[inst] = trade
        if self.on_trade:
            self.on_trade(trade)

    async def _handle_depth(self, data: dict[str, Any], recv_time: datetime) -> None:
        inst = self._binance_to_symbol(data.get("s", ""))
        tracker = self.orderbooks.get(inst)
        if not tracker:
            return

        first_update_id = int(data["U"])
        final_update_id = int(data["u"])
        event_time = datetime.fromtimestamp(data["E"] / 1000.0, tz=UTC)

        bids = [(Decimal(str(p)), Decimal(str(q))) for p, q in data.get("b", [])]
        asks = [(Decimal(str(p)), Decimal(str(q))) for p, q in data.get("a", [])]

        delta = OrderBookDelta(
            first_update_id=first_update_id,
            final_update_id=final_update_id,
            bids=bids,
            asks=asks,
            event_time=event_time,
        )

        success = tracker.apply_delta(delta)
        if not success and tracker._sequence_gap_detected:
            # Sequence break: re-sync from a REST snapshot, but at most once per 10s per instrument.
            # (Every delta used to log + spawn a fetch task, a storm that blocked the event loop.)
            now_m = time.monotonic()
            resync_at = self.__dict__.setdefault("_resync_at", {})
            if now_m - resync_at.get(inst, 0.0) < 10.0:
                return
            resync_at[inst] = now_m
            logger.warning(
                f"[binance_spot_ws] Sequence gap on {inst} (U={first_update_id}, current={tracker.last_update_id}). Re-syncing..."
            )
            self.health_monitor.record_stale(self.provider_id)
            asyncio.create_task(self.fetch_depth_snapshot(inst))
