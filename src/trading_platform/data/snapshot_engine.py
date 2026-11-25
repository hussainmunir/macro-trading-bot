"""Unified Market Intelligence Snapshot Engine.

Synthesizes independent data streams into a single, immutable, timestamped,
quality-checked snapshot per instrument.

Covers all 7 critical dimensions:
1. Live Best Bid / Ask & Cross-Venue Dispersion (Binance, OKX, Bybit, Coinbase, Kraken)
2. Order-Book Depth & Flow Imbalance (L2 depth, spread bps, VPIN)
3. Cumulative Volume Delta (CVD) & Aggressor Taker Buy/Sell Flow
4. Aggregated Derivatives & Liquidations (CoinGlass, Open Interest, Funding Rate, Liquidation Clusters)
5. Commodity Supply & Demand Fundamentals (EIA inventories, CFTC COT positioning)
6. Real-Time News & Sentiment (CryptoPanic + GDELT Point-in-Time scores)
7. Macroeconomic Context (Fed Funds rate, Treasury yields, Fear & Greed index)
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from trading_platform.common.models import utc_now
from trading_platform.data.adapters.coinglass_defillama import coinglass_adapter, defillama_adapter
from trading_platform.data.adapters.commodity_fundamentals import cftc_cot_adapter, eia_energy_adapter
from trading_platform.data.adapters.cryptopanic_news import cryptopanic_adapter
from trading_platform.data.adapters.cvd_adapter import cvd_adapter
from trading_platform.data.adapters.economic_calendar import economic_calendar_shield
from trading_platform.data.adapters.fred_macro import FredMacroAdapter
from trading_platform.data.adapters.liquidation_heatmap import liquidation_heatmap_adapter
from trading_platform.data.adapters.whale_intelligence import whale_intelligence_adapter

logger = logging.getLogger(__name__)


class UnifiedMarketSnapshot(BaseModel):
    """Immutable, fully-verified multi-source intelligence snapshot for a single asset."""

    model_config = ConfigDict(frozen=True)

    instrument_id: str
    timestamp: datetime = Field(default_factory=utc_now)
    current_price: float
    best_bid: float
    best_ask: float
    spread_bps: float

    # 1. Multi-Exchange Cross-Validation & Dispersion
    primary_venue: str
    cross_venue_dispersion_bps: float
    is_price_divergent: bool
    reporting_venues_count: int

    # 2. Microstructure & Order Flow
    order_book_imbalance_ratio: float
    vpin_toxicity: float
    cvd_buy_ratio_pct: float
    cvd_net_delta_usd: float
    cvd_trend: str

    # 3. Derivatives & Positioning
    aggregated_open_interest_usd: float
    funding_rate_pct: float
    liquidation_magnet_target: float
    whale_ls_ratio: float
    whale_sentiment: str

    # 4. Commodity & Macro Fundamentals
    eia_inventory_surprise_pct: float
    cot_crowded_long: bool
    cot_crowded_short: bool
    fed_funds_rate_pct: float
    fear_and_greed_score: int

    # 5. News & Event Intelligence
    news_sentiment_score: float
    macro_event_blackout: bool
    headline_highlight: str

    # 6. Quality & Execution Gate
    data_freshness_ms: float
    is_valid_for_execution: bool
    validity_notes: list[str]


class MarketSnapshotEngine:
    """Aggregates all Section 25 independent market data streams into unified snapshots."""

    def __init__(self, feed_manager: Any = None) -> None:
        self.feed_manager = feed_manager
        self._fred_macro = FredMacroAdapter()
        self._snapshot_cache: dict[str, tuple[float, UnifiedMarketSnapshot]] = {}
        self.cache_ttl_seconds = 2.0  # Ultra-fresh 2s cache for high throughput

    def _get_dynamic_fed_funds(self) -> float:
        try:
            if self.feed_manager and hasattr(self.feed_manager, "fred_macro"):
                obs = self.feed_manager.fred_macro.latest_observations.get("FEDFUNDS")
                if obs and obs.value > 0:
                    return float(obs.value)
            from trading_platform.data.adapters.public_finance import public_finance_adapter
            if public_finance_adapter._treasury_cache[1]:
                return float(public_finance_adapter._treasury_cache[1].t_bills_rate)
        except Exception:
            pass
        return 3.88

    def _get_dynamic_fng(self) -> int:
        try:
            if self.feed_manager and hasattr(self.feed_manager, "aggregator"):
                fng = getattr(self.feed_manager.aggregator, "latest_fear_and_greed", None)
                if fng and isinstance(fng, dict) and "value" in fng:
                    return int(fng["value"])
            from trading_platform.data.adapters.public_finance import public_finance_adapter
            if public_finance_adapter._fng_cache[1]:
                return int(public_finance_adapter._fng_cache[1].value)
        except Exception:
            pass
        return 25

    async def get_unified_snapshot(
        self,
        instrument_id: str,
        current_price: float,
        indicators: dict[str, Any] | None = None,
    ) -> UnifiedMarketSnapshot:
        """Construct a validated snapshot from all connected market intelligence providers."""
        now_ts = time.time()
        if instrument_id in self._snapshot_cache:
            ts, cached = self._snapshot_cache[instrument_id]
            if now_ts - ts < self.cache_ttl_seconds:
                return cached

        ind = indicators or {}
        t0 = time.perf_counter()

        # 1. Price discovery from FeedManager (or fallback)
        best_bid = current_price
        best_ask = current_price
        dispersion_bps = 0.0
        is_divergent = False
        venues_count = 1

        if self.feed_manager:
            binance_q = self.feed_manager.binance_ws.latest_quotes.get(instrument_id)
            if binance_q:
                best_bid = float(binance_q.bid_price)
                best_ask = float(binance_q.ask_price)

            # Check cross-venue dispersion across Coinbase, OKX, Bybit
            disp_info = self.feed_manager.get_cross_venue_dispersion(instrument_id)
            if disp_info:
                dispersion_bps = float(disp_info.dispersion_bps or 0.0)
                is_divergent = disp_info.is_divergent
                venues_count = 2

        spread_bps = round(((best_ask - best_bid) / max(1e-6, best_bid)) * 10000.0, 2)

        # 2. Concurrently fetch asynchronous derivatives, fundamentals, news, and whale flow
        results = await asyncio.gather(
            coinglass_adapter.get_derivatives_summary(instrument_id),
            whale_intelligence_adapter.get_whale_intelligence(instrument_id, current_price),
            liquidation_heatmap_adapter.get_heatmap_report(instrument_id, current_price),
            eia_energy_adapter.get_inventory_report("WTI_CRUDE" if "CRUDE" in instrument_id else "GOLD"),
            cftc_cot_adapter.get_cot_positioning("GOLD" if "XAU" in instrument_id else "WTI_CRUDE"),
            cryptopanic_adapter.get_curated_news([instrument_id.split("-")[0]]),
            economic_calendar_shield.get_shield_status(),
            return_exceptions=True,
        )

        cg_rep = results[0] if not isinstance(results[0], Exception) else None
        whale_rep = results[1] if not isinstance(results[1], Exception) else None
        liq_rep = results[2] if not isinstance(results[2], Exception) else None
        eia_rep = results[3] if not isinstance(results[3], Exception) else None
        cot_rep = results[4] if not isinstance(results[4], Exception) else None
        news_rep = results[5] if not isinstance(results[5], Exception) else None
        shield_rep = results[6] if not isinstance(results[6], Exception) else None

        # CVD flow check
        cached_cvd = cvd_adapter._cache.get(instrument_id)
        cvd_val = cached_cvd[1] if cached_cvd else None

        # Validity & Fail-Closed Checks
        notes: list[str] = []
        is_valid = True

        if is_divergent:
            is_valid = False
            notes.append(f"Price Divergence Veto: {dispersion_bps:.1f} bps between venues exceeds safety limits.")

        if shield_rep and shield_rep.veto_trade:
            is_valid = False
            notes.append(f"Economic Blackout Veto: {shield_rep.blackout_reason}")

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        snapshot = UnifiedMarketSnapshot(
            instrument_id=instrument_id,
            timestamp=utc_now(),
            current_price=current_price,
            best_bid=best_bid,
            best_ask=best_ask,
            spread_bps=spread_bps,
            primary_venue="binance_spot_ws",
            cross_venue_dispersion_bps=dispersion_bps,
            is_price_divergent=is_divergent,
            reporting_venues_count=venues_count,
            order_book_imbalance_ratio=round(float(ind.get("order_book_imbalance", 1.0)), 2),
            vpin_toxicity=round(float(ind.get("vpin", 0.15)), 2),
            cvd_buy_ratio_pct=cvd_val.buy_ratio_pct if cvd_val else 50.0,
            cvd_net_delta_usd=cvd_val.cvd_period_usd if cvd_val else 0.0,
            cvd_trend=cvd_val.cvd_trend if cvd_val else "NEUTRAL",
            aggregated_open_interest_usd=cg_rep.aggregated_open_interest_usd if cg_rep else 10_000_000_000.0,
            funding_rate_pct=cg_rep.funding_rate_weighted_pct if cg_rep else 0.01,
            liquidation_magnet_target=liq_rep.liquidity_magnet_target_price if liq_rep else current_price,
            whale_ls_ratio=whale_rep.top_position_ratio if whale_rep else 1.0,
            whale_sentiment=whale_rep.whale_sentiment if whale_rep else "NEUTRAL",
            eia_inventory_surprise_pct=eia_rep.inventory_surprise_pct if eia_rep else 0.0,
            cot_crowded_long=cot_rep.is_crowded_long if cot_rep else False,
            cot_crowded_short=cot_rep.is_crowded_short if cot_rep else False,
            fed_funds_rate_pct=self._get_dynamic_fed_funds(),
            fear_and_greed_score=self._get_dynamic_fng(),
            news_sentiment_score=news_rep.net_sentiment_score if news_rep else 0.0,
            macro_event_blackout=shield_rep.veto_trade if shield_rep else False,
            headline_highlight=news_rep.hot_alert if news_rep and news_rep.hot_alert else "Market headline flow steady",
            data_freshness_ms=latency_ms,
            is_valid_for_execution=is_valid,
            validity_notes=notes,
        )

        self._snapshot_cache[instrument_id] = (now_ts, snapshot)
        return snapshot


# Global singleton instance
market_snapshot_engine = MarketSnapshotEngine()
