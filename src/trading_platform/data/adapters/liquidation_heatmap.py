"""Liquidation Heatmap and Liquidity Sweep Radar Adapter.

Uses public Binance USD-M Futures data and modeled leverage liquidation tiers
to compute long and short liquidation clusters, detect magnet sweep targets,
and signal whether an imminent stop hunt/liquidity cascade is in progress.

Supported Public Endpoints:
- /futures/data/topLongShortPositionRatio (Top traders sentiment)
- /futures/data/globalLongShortAccountRatio (Global retail vs prop positioning)
- /futures/data/openInterestHist (Aggregated Open Interest history)
- /fapi/v1/depth (Order book depth to test liquidity walls)
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from trading_platform.common.http_client import make_async_client

from trading_platform.common.models import utc_now

logger = logging.getLogger(__name__)

# Standard Binance leverage tiers modeled for liquidation clusters
LEVERAGE_TIERS = [
    {"leverage": 100, "distance_pct": Decimal("0.008"), "weight": Decimal("0.15")},   # 100x liquidates ~0.8% - 1.0%
    {"leverage": 50,  "distance_pct": Decimal("0.018"), "weight": Decimal("0.30")},   # 50x liquidates ~1.8% - 2.0%
    {"leverage": 25,  "distance_pct": Decimal("0.038"), "weight": Decimal("0.35")},   # 25x liquidates ~3.8% - 4.0%
    {"leverage": 10,  "distance_pct": Decimal("0.095"), "weight": Decimal("0.20")},   # 10x liquidates ~9.5% - 10.0%
]


@dataclass
class LiquidationLevel:
    price: float
    leverage: int
    pool_type: str  # "LONG_LIQUIDATION" (below price) or "SHORT_LIQUIDATION" (above price)
    estimated_volume_usd: float
    distance_pct: float  # signed: negative for below, positive for above
    is_imminent: bool    # within 1.0% of current price


@dataclass
class LiquidationHeatmapReport:
    instrument_id: str
    timestamp: datetime
    current_price: float
    open_interest_usd: float
    top_traders_ls_ratio: float
    global_account_ls_ratio: float
    long_account_pct: float
    short_account_pct: float
    long_liquidation_pools: list[LiquidationLevel] = field(default_factory=list)
    short_liquidation_pools: list[LiquidationLevel] = field(default_factory=list)
    dominant_liquidity_side: str = "BALANCED"  # "LONG_POOLS_DOWNSIDE" or "SHORT_POOLS_UPSIDE"
    liquidity_magnet_target_price: float = 0.0
    liquidity_magnet_target_type: str = "NONE"
    distance_to_nearest_pool_pct: float = 0.0
    sweep_imminent: bool = False
    sweep_recommendation: str = "CLEAR"  # "STAND_ASIDE_WAIT_SWEEP", "HUNT_LONGS_IMMINENT", "SQUEEZE_SHORTS_IMMINENT", "CLEAR"
    bids_depth_usd: float = 0.0
    asks_depth_usd: float = 0.0


class LiquidationHeatmapAdapter:
    """Computes liquidation clusters and sweep probabilities from public Binance Futures endpoints."""

    def __init__(self, base_url: str = "https://fapi.binance.com") -> None:
        self.base_url = base_url
        self._cache: dict[str, tuple[float, LiquidationHeatmapReport]] = {}
        self._cache_ttl_sec = 15.0  # cache 15 seconds to stay snappy

    def _symbol_to_futures(self, instrument_id: str) -> str:
        # e.g., BTC-USDT -> BTCUSDT, XAU-USD -> PAXGUSDT as crypto gold proxy
        clean = instrument_id.replace("-", "").upper()
        if "XAU" in clean:
            return "PAXGUSDT"
        return clean

    async def get_heatmap_report(self, instrument_id: str, current_price: float) -> LiquidationHeatmapReport:
        """Fetch live ratios and build the Liquidation Heatmap & Sweep Radar."""
        import time
        now_ts = time.time()
        cached = self._cache.get(instrument_id)
        if cached and (now_ts - cached[0] < self._cache_ttl_sec):
            return cached[1]

        symbol = self._symbol_to_futures(instrument_id)
        report = await self._fetch_and_calculate(instrument_id, symbol, current_price)
        self._cache[instrument_id] = (now_ts, report)
        return report

    async def _fetch_and_calculate(
        self, instrument_id: str, symbol: str, current_price: float
    ) -> LiquidationHeatmapReport:
        rec_time = utc_now()
        cur_price_dec = Decimal(str(current_price if current_price > 0 else 1.0))

        top_ratio_url = f"{self.base_url}/futures/data/topLongShortPositionRatio?symbol={symbol}&period=5m&limit=1"
        global_ratio_url = f"{self.base_url}/futures/data/globalLongShortAccountRatio?symbol={symbol}&period=5m&limit=1"
        oi_url = f"{self.base_url}/futures/data/openInterestHist?symbol={symbol}&period=5m&limit=1"
        depth_url = f"{self.base_url}/fapi/v1/depth?symbol={symbol}&limit=20"

        top_ls_ratio = 1.0
        global_ls_ratio = 1.0
        long_pct = 0.50
        short_pct = 0.50
        oi_usd = 100_000_000.0
        bids_depth_usd = 0.0
        asks_depth_usd = 0.0

        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MacroBot/2.5"}

        # Non-crypto instruments have no Binance futures positioning data: return neutral (no fabricated bias)
        crypto_roots = ("BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "DOGE", "AVAX", "LINK", "NEAR", "PAXG")
        is_crypto = symbol.endswith("USDT") and symbol.startswith(crypto_roots)
        data_ok = False

        try:
            if not is_crypto:
                raise LookupError("non-crypto instrument")
            async with make_async_client(timeout=6.0, headers=headers) as client:
                responses = await asyncio.gather(
                    client.get(top_ratio_url), client.get(global_ratio_url),
                    client.get(oi_url), client.get(depth_url),
                )
                top_resp, glob_resp, oi_resp, depth_resp = responses
                data_ok = glob_resp.status_code == 200 and top_resp.status_code == 200

                if top_resp.status_code == 200:
                    d = top_resp.json()
                    if d and isinstance(d, list):
                        top_ls_ratio = float(d[-1].get("longShortRatio", "1.0"))

                if glob_resp.status_code == 200:
                    d = glob_resp.json()
                    if d and isinstance(d, list):
                        global_ls_ratio = float(d[-1].get("longShortRatio", "1.0"))
                        long_pct = float(d[-1].get("longAccount", "0.50"))
                        short_pct = float(d[-1].get("shortAccount", "0.50"))

                if oi_resp.status_code == 200:
                    d = oi_resp.json()
                    if d and isinstance(d, list):
                        oi_usd = float(d[-1].get("sumOpenInterestValue", "100000000.0"))

                if depth_resp.status_code == 200:
                    depth_data = depth_resp.json()
                    bids = depth_data.get("bids", [])
                    asks = depth_data.get("asks", [])
                    bids_depth_usd = sum(float(b[0]) * float(b[1]) for b in bids)
                    asks_depth_usd = sum(float(a[0]) * float(a[1]) for a in asks)

        except LookupError:
            pass
        except Exception as e:
            logger.warning(f"[LiquidationHeatmap] Data unavailable for {symbol} ({type(e).__name__}); using neutral")
            data_ok = False

        if not data_ok:
            # Neutral values: never fabricate directional positioning
            top_ls_ratio = 1.0
            global_ls_ratio = 1.0
            long_pct = 0.50
            short_pct = 0.50

        # Calculate liquidation pools
        long_oi_pool = oi_usd * long_pct
        short_oi_pool = oi_usd * short_pct

        long_pools: list[LiquidationLevel] = []
        short_pools: list[LiquidationLevel] = []

        for tier in LEVERAGE_TIERS:
            lev = tier["leverage"]
            dist_pct = float(tier["distance_pct"])
            weight = float(tier["weight"])

            # Long liquidations trigger when price falls BELOW entry
            long_liq_price = round(current_price * (1.0 - dist_pct), 2)
            long_vol = round(long_oi_pool * weight, 2)
            long_pools.append(
                LiquidationLevel(
                    price=long_liq_price,
                    leverage=lev,
                    pool_type="LONG_LIQUIDATION",
                    estimated_volume_usd=long_vol,
                    distance_pct=-round(dist_pct * 100, 2),
                    is_imminent=(dist_pct <= 0.012),
                )
            )

            # Short liquidations trigger when price rises ABOVE entry
            short_liq_price = round(current_price * (1.0 + dist_pct), 2)
            short_vol = round(short_oi_pool * weight, 2)
            short_pools.append(
                LiquidationLevel(
                    price=short_liq_price,
                    leverage=lev,
                    pool_type="SHORT_LIQUIDATION",
                    estimated_volume_usd=short_vol,
                    distance_pct=round(dist_pct * 100, 2),
                    is_imminent=(dist_pct <= 0.012),
                )
            )

        # Determine dominant side & liquidity magnet.
        # Binance retail accounts are structurally long-heavy (typically 65-78% long), so raw retail long%
        # is NOT a signal. Only flag a crowded side when retail is at an extreme AND top traders
        # (smart money, by position size) are positioned materially against retail.
        smart_vs_retail = (top_ls_ratio / global_ls_ratio) if global_ls_ratio > 0 else 1.0
        if long_pct >= 0.80 and smart_vs_retail <= 0.65:
            dominant_side = "LONG_POOLS_DOWNSIDE"
            # Target is the 50x / 100x long liquidation cluster below price
            target_pool = long_pools[0] if long_pools else None
            magnet_price = target_pool.price if target_pool else current_price * 0.99
            magnet_type = "LONG_LIQUIDATION_SWEEP"
        elif short_pct >= 0.52 and smart_vs_retail >= 1.5:
            dominant_side = "SHORT_POOLS_UPSIDE"
            # Target is the 50x / 100x short liquidation cluster above price
            target_pool = short_pools[0] if short_pools else None
            magnet_price = target_pool.price if target_pool else current_price * 1.01
            magnet_type = "SHORT_SQUEEZE_SWEEP"
        else:
            dominant_side = "BALANCED"
            magnet_price = current_price
            magnet_type = "NONE"

        # Check proximity to nearest major pool
        nearest_long = min(long_pools, key=lambda x: abs(x.price - current_price)) if long_pools else None
        nearest_short = min(short_pools, key=lambda x: abs(x.price - current_price)) if short_pools else None

        min_dist_pct = 99.0
        if nearest_long and nearest_short:
            dist_long = abs((current_price - nearest_long.price) / current_price) * 100.0
            dist_short = abs((short_pools[0].price - current_price) / current_price) * 100.0
            min_dist_pct = min(dist_long, dist_short)

        # Leverage tiers sit at fixed % distances from price, so proximity alone is always "true".
        # A sweep is only meaningful when a genuinely crowded side has been detected.
        sweep_imminent = dominant_side != "BALANCED" and min_dist_pct <= 0.95

        # Formulate actionable recommendation for the agentic trading workflow
        if sweep_imminent and dominant_side == "LONG_POOLS_DOWNSIDE":
            recommendation = "HUNT_LONGS_IMMINENT"
        elif sweep_imminent and dominant_side == "SHORT_POOLS_UPSIDE":
            recommendation = "SQUEEZE_SHORTS_IMMINENT"
        elif sweep_imminent:
            recommendation = "STAND_ASIDE_WAIT_SWEEP"
        else:
            recommendation = "CLEAR"

        return LiquidationHeatmapReport(
            instrument_id=instrument_id,
            timestamp=rec_time,
            current_price=current_price,
            open_interest_usd=oi_usd,
            top_traders_ls_ratio=top_ls_ratio,
            global_account_ls_ratio=global_ls_ratio,
            long_account_pct=round(long_pct * 100, 1),
            short_account_pct=round(short_pct * 100, 1),
            long_liquidation_pools=long_pools,
            short_liquidation_pools=short_pools,
            dominant_liquidity_side=dominant_side,
            liquidity_magnet_target_price=magnet_price,
            liquidity_magnet_target_type=magnet_type,
            distance_to_nearest_pool_pct=round(min_dist_pct, 2),
            sweep_imminent=sweep_imminent,
            sweep_recommendation=recommendation,
            bids_depth_usd=round(bids_depth_usd, 2),
            asks_depth_usd=round(asks_depth_usd, 2),
        )


# Global singleton instance
liquidation_heatmap_adapter = LiquidationHeatmapAdapter()
