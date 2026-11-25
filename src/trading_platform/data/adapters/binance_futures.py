"""Binance USD-M Futures derivatives adapter.

Strict adherence to Section 25.2 / 25.7:
- Base URL: https://fapi.binance.com
- Endpoints:
    /fapi/v1/openInterest: Current open interest
    /fapi/v1/fundingRate: Historical and latest 8h funding rate
    /fapi/v1/premiumIndex: Mark price, index price, predicted funding rate
"""

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from trading_platform.common.http_client import make_async_client

from trading_platform.common.models import utc_now
from trading_platform.data.contracts import NormalizedDerivativesSnapshot, ProviderStatus
from trading_platform.data.health import ProviderHealthMonitor

logger = logging.getLogger(__name__)


class BinanceFuturesAdapter:
    """Fetches open interest, funding rates, and derivatives context from Binance Futures."""

    def __init__(
        self,
        base_url: str = "https://fapi.binance.com",
        health_monitor: ProviderHealthMonitor | None = None,
    ) -> None:
        self.base_url = base_url
        self.health_monitor = health_monitor or ProviderHealthMonitor()
        self.provider_id = "binance_futures_rest"
        self.health_monitor.register_provider(self.provider_id)
        self.latest_snapshots: dict[str, NormalizedDerivativesSnapshot] = {}

    def _symbol_to_futures(self, instrument_id: str) -> str | None:
        clean = instrument_id.replace("-", "").upper()
        if "XAU" in clean:
            return "PAXGUSDT"
        crypto_roots = ["BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "DOGE", "AVAX", "LINK", "NEAR"]
        for c in crypto_roots:
            if clean.startswith(c) and "USDT" in clean:
                return clean
        return None

    async def fetch_derivatives_snapshot(self, instrument_id: str) -> NormalizedDerivativesSnapshot | None:
        """Fetch open interest and current funding rate for an instrument."""
        sym = self._symbol_to_futures(instrument_id)
        if not sym:
            return None
        oi_url = f"{self.base_url}/fapi/v1/openInterest?symbol={sym}"
        funding_url = f"{self.base_url}/fapi/v1/premiumIndex?symbol={sym}"

        recv_time = utc_now()
        try:
            async with make_async_client(timeout=4.0) as client:
                oi_resp, funding_resp = await client.get(oi_url), await client.get(funding_url)

                if oi_resp.status_code == 200 and funding_resp.status_code == 200:
                    oi_data = oi_resp.json()
                    funding_data = funding_resp.json()

                    open_interest = Decimal(str(oi_data.get("openInterest", "0")))
                    funding_rate = Decimal(str(funding_data.get("lastFundingRate", "0")))
                    mark_price = Decimal(str(funding_data.get("markPrice", "1")))
                    next_funding_ms = funding_data.get("nextFundingTime")
                    next_funding_time = (
                        datetime.fromtimestamp(next_funding_ms / 1000.0, tz=UTC)
                        if next_funding_ms
                        else None
                    )

                    snapshot = NormalizedDerivativesSnapshot(
                        provider="binance_futures",
                        venue="binance_usdm",
                        instrument_id=instrument_id,
                        open_interest=open_interest,
                        open_interest_usd=open_interest * mark_price,
                        funding_rate=funding_rate,
                        predicted_funding_rate=None,
                        next_funding_time=next_funding_time,
                        source_event_time=recv_time,
                        received_at=recv_time,
                    )
                    self.latest_snapshots[instrument_id] = snapshot
                    self.health_monitor.record_message(self.provider_id, latency_ms=10.0)
                    self.health_monitor.set_status(self.provider_id, ProviderStatus.HEALTHY)
                    return snapshot

        except Exception as e:
            logger.warning(f"[binance_futures] Failed fetching derivatives for {instrument_id}: {type(e).__name__}: {e}")
            self.health_monitor.record_error(self.provider_id, str(e))

        return None
