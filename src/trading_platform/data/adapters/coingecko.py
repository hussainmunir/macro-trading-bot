"""CoinGecko and Alternative.me market aggregators and sentiment adapters.

Strict adherence to Section 25.3 / 25.7:
- Isolated from venue execution feeds.
- Provides broad market capitalization, volume, rankings, and Fear & Greed sentiment index.
"""

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from trading_platform.common.http_client import make_async_client

from trading_platform.common.models import utc_now
from trading_platform.data.contracts import ProviderStatus
from trading_platform.data.health import ProviderHealthMonitor

logger = logging.getLogger(__name__)


class AggregatorAdapter:
    """Fetches market-wide metrics from CoinGecko and Fear & Greed Index from Alternative.me."""

    def __init__(
        self,
        health_monitor: ProviderHealthMonitor | None = None,
        coingecko_base: str = "https://api.coingecko.com/api/v3",
        alternative_me_base: str = "https://api.alternative.me",
    ) -> None:
        self.health_monitor = health_monitor or ProviderHealthMonitor()
        self.coingecko_base = coingecko_base
        self.alternative_me_base = alternative_me_base
        self.cg_provider_id = "coingecko_aggregator"
        self.fng_provider_id = "alternative_me_sentiment"
        self.health_monitor.register_provider(self.cg_provider_id)
        self.health_monitor.register_provider(self.fng_provider_id)

        self.latest_fear_and_greed: dict[str, Any] = {}
        self.latest_market_rankings: list[dict[str, Any]] = []

    async def fetch_fear_and_greed(self) -> dict[str, Any] | None:
        """Fetch Crypto Fear & Greed Index from Alternative.me."""
        url = f"{self.alternative_me_base}/fng/?limit=1"
        try:
            async with make_async_client(timeout=4.0) as client:
                resp = await client.get(url)
                if resp.status_code == 200:
                    data = resp.json()
                    item = data.get("data", [{}])[0]
                    res = {
                        "value": int(item.get("value", 50)),
                        "classification": item.get("value_classification", "Neutral"),
                        "timestamp": item.get("timestamp"),
                        "retrieved_at": utc_now().isoformat(),
                    }
                    self.latest_fear_and_greed = res
                    self.health_monitor.record_message(self.fng_provider_id)
                    self.health_monitor.set_status(self.fng_provider_id, ProviderStatus.HEALTHY)
                    return res
        except Exception as e:
            logger.warning(f"[alternative_me] Failed fetching Fear & Greed: {e}")
            self.health_monitor.record_error(self.fng_provider_id, str(e))
        return None

    async def fetch_top_rankings(self, vs_currency: str = "usd", limit: int = 10) -> list[dict[str, Any]]:
        """Fetch top market rankings from CoinGecko."""
        url = f"{self.coingecko_base}/coins/markets?vs_currency={vs_currency}&order=market_cap_desc&per_page={limit}&page=1"
        try:
            async with make_async_client(timeout=5.0) as client:
                resp = await client.get(url)
                if resp.status_code == 200:
                    coins = resp.json()
                    rankings = []
                    for c in coins:
                        rankings.append({
                            "id": c.get("id"),
                            "symbol": str(c.get("symbol") or "").upper(),
                            "name": c.get("name"),
                            "current_price": float(c.get("current_price") or 0.0),
                            "market_cap": float(c.get("market_cap") or 0.0),
                            "market_cap_rank": c.get("market_cap_rank"),
                            "total_volume_24h": float(c.get("total_volume") or 0.0),
                            "price_change_percentage_24h": float(c.get("price_change_percentage_24h") or 0.0),
                        })
                    self.latest_market_rankings = rankings
                    self.health_monitor.record_message(self.cg_provider_id)
                    self.health_monitor.set_status(self.cg_provider_id, ProviderStatus.HEALTHY)
                    return rankings
        except Exception as e:
            logger.warning(f"[coingecko] Failed fetching rankings: {e}")
            self.health_monitor.record_error(self.cg_provider_id, str(e))
        return []
