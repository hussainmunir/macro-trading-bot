"""Feed Manager coordinating WebSocket streams, derivatives, news, and cross-checks."""

import asyncio
import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Callable

from trading_platform.common.models import MarketEvent, utc_now
from trading_platform.data.adapters.binance_futures import BinanceFuturesAdapter
from trading_platform.data.adapters.binance_ws import BinanceWebSocketAdapter
from trading_platform.data.adapters.bitfinex_ws import BitfinexWebSocketAdapter
from trading_platform.data.adapters.bybit_ws import BybitWebSocketAdapter
from trading_platform.data.adapters.coinbase_ws import CoinbaseWebSocketAdapter
from trading_platform.data.adapters.coingecko import AggregatorAdapter
from trading_platform.data.adapters.coinglass_defillama import coinglass_adapter, defillama_adapter
from trading_platform.data.adapters.commodity_fundamentals import cftc_cot_adapter, eia_energy_adapter
from trading_platform.data.adapters.cryptopanic_news import cryptopanic_adapter
from trading_platform.data.adapters.fred_macro import FredMacroAdapter
from trading_platform.data.adapters.gateio_ws import GateIoWebSocketAdapter
from trading_platform.data.adapters.gdelt_news import GdeltNewsAdapter
from trading_platform.data.adapters.kraken_ws import KrakenWebSocketAdapter
from trading_platform.data.adapters.okx_ws import OKXWebSocketAdapter
from trading_platform.data.contracts import (
    NormalizedOrderBookSnapshot,
    NormalizedQuote,
    NormalizedTrade,
)
from trading_platform.data.health import ProviderHealthMonitor
from trading_platform.data.orderbook import OrderBookState, OrderBookTracker

logger = logging.getLogger(__name__)


class CrossVenueDispersion(BaseModel if False else object):
    """Holds cross-venue comparison results."""

    def __init__(
        self,
        instrument_id: str,
        binance_mid: Decimal | None,
        coinbase_mid: Decimal | None,
        dispersion_bps: Decimal | None,
        is_divergent: bool = False,
    ) -> None:
        self.instrument_id = instrument_id
        self.binance_mid = binance_mid
        self.coinbase_mid = coinbase_mid
        self.dispersion_bps = dispersion_bps
        self.is_divergent = is_divergent


class MarketFeedManager:
    """Central orchestrator for all Section 25 market data adapters, cross-checks, and order books."""

    def __init__(
        self,
        instruments: list[str] | None = None,
        dispersion_threshold_bps: float = 35.0,
    ) -> None:
        self.instruments = instruments or ["BTC-USDT", "ETH-USDT", "SOL-USDT"]
        self.dispersion_threshold_bps = Decimal(str(dispersion_threshold_bps))
        self.health_monitor = ProviderHealthMonitor()

        # Primary live crypto stream
        self.binance_ws = BinanceWebSocketAdapter(
            instruments=self.instruments,
            health_monitor=self.health_monitor,
            on_quote=self._on_binance_quote,
            on_trade=self._on_binance_trade,
        )

        # Independent multi-venue secondary cross-check streams
        self.coinbase_ws = CoinbaseWebSocketAdapter(
            product_ids=["BTC-USD", "ETH-USD"],
            health_monitor=self.health_monitor,
            on_quote=self._on_venue_quote,
        )
        self.bybit_ws = BybitWebSocketAdapter(
            instruments=self.instruments,
            health_monitor=self.health_monitor,
            on_quote=self._on_venue_quote,
        )
        self.bitfinex_ws = BitfinexWebSocketAdapter(
            instruments=self.instruments,
            health_monitor=self.health_monitor,
            on_quote=self._on_venue_quote,
        )
        self.gateio_ws = GateIoWebSocketAdapter(
            instruments=self.instruments,
            health_monitor=self.health_monitor,
            on_quote=self._on_venue_quote,
        )

        # Derivatives, news, macro, aggregators
        self.binance_futures = BinanceFuturesAdapter(health_monitor=self.health_monitor)
        self.aggregator = AggregatorAdapter(health_monitor=self.health_monitor)
        self.gdelt_news = GdeltNewsAdapter(health_monitor=self.health_monitor)
        self.fred_macro = FredMacroAdapter(health_monitor=self.health_monitor)
        self.coinglass = coinglass_adapter
        self.defillama = defillama_adapter
        self.cryptopanic = cryptopanic_adapter
        self.eia_energy = eia_energy_adapter
        self.cftc_cot = cftc_cot_adapter

        # Event listeners / callbacks
        self._price_listeners: list[Callable[[str, float], None]] = []
        self._cross_check_results: dict[str, dict[str, Any]] = {}
        self._polling_task: asyncio.Task[Any] | None = None

    def add_price_listener(self, listener: Callable[[str, float], None]) -> None:
        self._price_listeners.append(listener)

    def _on_binance_quote(self, quote: NormalizedQuote) -> None:
        mid = (quote.bid_price + quote.ask_price) / Decimal("2")
        price_float = float(mid)
        for listener in self._price_listeners:
            listener(quote.instrument_id, price_float)
        self._evaluate_cross_check(quote.instrument_id)

    def _on_binance_trade(self, trade: NormalizedTrade) -> None:
        for listener in self._price_listeners:
            listener(trade.instrument_id, float(trade.price))

    @staticmethod
    def _normalize_venue_instrument(instrument_id: str) -> str:
        if instrument_id.endswith("-USD"):
            return f"{instrument_id[:-4]}-USDT"
        return instrument_id

    def _on_venue_quote(self, quote: NormalizedQuote) -> None:
        target_inst = self._normalize_venue_instrument(quote.instrument_id)
        self._evaluate_cross_check(target_inst)
        if target_inst in self.instruments and self.is_feed_stale(target_inst, max_age_seconds=8.0):
            mid = (quote.bid_price + quote.ask_price) / Decimal("2")
            price_float = float(mid)
            if price_float > 0:
                for listener in self._price_listeners:
                    listener(target_inst, price_float)

    def _evaluate_cross_check(self, instrument_id: str) -> None:
        binance_q = self.binance_ws.latest_quotes.get(instrument_id)
        if not binance_q:
            return

        b_mid = (binance_q.bid_price + binance_q.ask_price) / Decimal("2")
        if b_mid <= 0:
            return

        # Compare across all available venues
        comp_venues: dict[str, Decimal] = {}
        cb_q = self.coinbase_ws.latest_quotes.get(instrument_id)
        if cb_q:
            comp_venues["coinbase"] = (cb_q.bid_price + cb_q.ask_price) / Decimal("2")
        bybit_q = self.bybit_ws.latest_quotes.get(instrument_id)
        if bybit_q:
            comp_venues["bybit"] = (bybit_q.bid_price + bybit_q.ask_price) / Decimal("2")
        bfx_q = self.bitfinex_ws.latest_quotes.get(instrument_id)
        if bfx_q:
            comp_venues["bitfinex"] = (bfx_q.bid_price + bfx_q.ask_price) / Decimal("2")
        gate_q = self.gateio_ws.latest_quotes.get(instrument_id)
        if gate_q:
            comp_venues["gateio"] = (gate_q.bid_price + gate_q.ask_price) / Decimal("2")

        if not comp_venues:
            return

        # Calculate max dispersion against Binance benchmark
        max_disp_bps = Decimal("0")
        worst_venue = "none"
        for venue_name, v_mid in comp_venues.items():
            if v_mid > 0:
                diff = abs(b_mid - v_mid)
                disp = (diff / b_mid) * Decimal("10000")
                if disp > max_disp_bps:
                    max_disp_bps = disp
                    worst_venue = venue_name

        is_divergent = max_disp_bps > self.dispersion_threshold_bps
        if is_divergent:
            last_log = getattr(self, "_last_dispersion_log", None)
            if last_log is None:
                last_log = {}
                self._last_dispersion_log = last_log
            now_ts = utc_now().timestamp()
            if now_ts - last_log.get(instrument_id, 0.0) >= 60.0:
                last_log[instrument_id] = now_ts
                logger.warning(
                    f"[CrossCheck] Price dispersion alert on {instrument_id}: Binance=${b_mid:.2f} vs {worst_venue}=${comp_venues[worst_venue]:.2f} ({max_disp_bps:.1f} bps > {self.dispersion_threshold_bps} bps)"
                )

        self._cross_check_results[instrument_id] = {
            "instrument_id": instrument_id,
            "binance_mid": float(b_mid),
            "other_venues": {k: float(v) for k, v in comp_venues.items()},
            "dispersion_bps": round(float(max_disp_bps), 2),
            "worst_venue": worst_venue,
            "is_divergent": is_divergent,
            "checked_at": utc_now().isoformat(),
        }

    def get_cross_venue_dispersion(self, instrument_id: str) -> CrossVenueDispersion | None:
        res = self._cross_check_results.get(instrument_id)
        if not res:
            return None
        return CrossVenueDispersion(
            instrument_id=instrument_id,
            binance_mid=Decimal(str(res.get("binance_mid", 0))),
            coinbase_mid=Decimal(str(res.get("other_venues", {}).get("coinbase", res.get("binance_mid", 0)))),
            dispersion_bps=Decimal(str(res.get("dispersion_bps", 0))),
            is_divergent=res.get("is_divergent", False),
        )

    def get_order_book(self, instrument_id: str) -> OrderBookTracker | None:
        return self.binance_ws.orderbooks.get(instrument_id)

    def get_order_book_state(self, instrument_id: str) -> OrderBookState | None:
        tracker = self.binance_ws.orderbooks.get(instrument_id)
        return tracker.get_state() if tracker else None

    def get_cross_check(self, instrument_id: str) -> dict[str, Any] | None:
        return self._cross_check_results.get(instrument_id)

    def is_feed_stale(self, instrument_id: str, max_age_seconds: float = 5.0) -> bool:
        """Check if live quote feed for an instrument has exceeded freshness threshold."""
        quote = self.binance_ws.latest_quotes.get(instrument_id)
        if not quote:
            return True
        age = (utc_now() - quote.received_at).total_seconds()
        return age > max_age_seconds

    def is_order_book_valid(self, instrument_id: str) -> bool:
        tracker = self.binance_ws.orderbooks.get(instrument_id)
        return tracker.is_valid if tracker else False

    async def start(self) -> None:
        """Launch all active WebSocket adapters and periodic background context pollers."""
        logger.info("[MarketFeedManager] Starting multi-exchange WebSocket adapters...")
        await self.binance_ws.start()
        await self.coinbase_ws.start()
        await self.bybit_ws.start()
        await self.bitfinex_ws.start()
        await self.gateio_ws.start()
        self._polling_task = asyncio.create_task(self._periodic_context_polling())

    async def stop(self) -> None:
        """Stop all adapters."""
        logger.info("[MarketFeedManager] Stopping feed adapters...")
        if self._polling_task:
            self._polling_task.cancel()
            try:
                await self._polling_task
            except asyncio.CancelledError:
                pass
        await self.binance_ws.stop()
        await self.coinbase_ws.stop()
        await self.bybit_ws.stop()
        await self.bitfinex_ws.stop()
        await self.gateio_ws.stop()

    async def _periodic_context_polling(self) -> None:
        """Poll supplementary context (derivatives, news, Fear & Greed) on a respectful cadence."""
        while True:
            try:
                # 1. Derivatives for all active crypto pairs
                for inst in self.instruments:
                    await self.binance_futures.fetch_derivatives_snapshot(inst)

                # 2. Fear and Greed & Top Market Rankings
                await self.aggregator.fetch_fear_and_greed()
                await self.aggregator.fetch_top_rankings(limit=10)

                # 3. GDELT Macro/Crypto News
                await self.gdelt_news.fetch_news("bitcoin OR crypto", max_records=10)

                # 4. FRED Macro series
                await self.fred_macro.fetch_series_observation("FEDFUNDS")

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning(f"[MarketFeedManager] Context poll iteration failed: {e}")

            await asyncio.sleep(45.0)  # Low frequency respectful polling
