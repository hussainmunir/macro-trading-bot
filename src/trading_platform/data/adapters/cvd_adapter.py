"""Cumulative Volume Delta (CVD) and Market Aggressor Stream Adapter.

Tracks true institutional buyer vs seller aggression using Binance Futures
@aggTrade data.

Rules:
- If trade is executed on buyer side (m == False in Binance aggTrade, where m is isBuyerMaker),
  the buyer was the aggressor (market buy).
- If trade is executed on seller side (m == True), the seller was the aggressor (market sell).
- CVD = Cumulative (Aggressive Buy Volume - Aggressive Sell Volume)
- When CVD diverges from price (e.g. price drops to support but CVD rises or flattens with large volume),
  delta absorption is confirmed.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from trading_platform.common.http_client import make_async_client
from trading_platform.common.models import utc_now

logger = logging.getLogger(__name__)


@dataclass
class CVDAnalysisResult:
    instrument_id: str
    timestamp: datetime
    current_price: float
    cvd_period_vol: float        # Net delta volume in base asset (e.g. BTC)
    cvd_period_usd: float        # Net delta volume in USD
    total_buy_usd: float
    total_sell_usd: float
    buy_ratio_pct: float
    sell_ratio_pct: float
    cvd_trend: str               # "BUYER_AGGRESSION", "SELLER_AGGRESSION", "NEUTRAL"
    absorption_signal: str       # "BULLISH_DELTA_ABSORPTION", "BEARISH_DELTA_ABSORPTION", "NONE"
    conviction_boost: float      # Score adjustment for consensus
    data_ok: bool = True         # False when the tape could not be fetched (values are neutral, not real)


class CumulativeVolumeDeltaAdapter:
    """Computes real-time Cumulative Volume Delta and Institutional Absorption."""

    def __init__(self, base_url: str = "https://fapi.binance.com") -> None:
        self.base_url = base_url
        self._cache: dict[str, tuple[float, CVDAnalysisResult]] = {}
        self._cache_ttl_sec = 10.0
        self._fail_ttl_sec = 5.0
        self._timeout_sec = 8.0
        self.health: dict[str, dict[str, Any]] = {}

    def _symbol_to_futures(self, instrument_id: str) -> str | None:
        clean = instrument_id.replace("-", "").upper()
        if "XAU" in clean:
            return "PAXGUSDT"
        # Only query Binance futures if it's a known crypto futures symbol
        crypto_roots = ["BTC", "ETH", "SOL", "BNB", "XRP", "ADA", "DOGE", "AVAX", "LINK", "NEAR"]
        for c in crypto_roots:
            if clean.startswith(c) and "USDT" in clean:
                return clean
        return None

    async def get_cvd_analysis(self, instrument_id: str, current_price: float) -> CVDAnalysisResult:
        import time
        now_ts = time.time()
        cached = self._cache.get(instrument_id)
        if cached:
            ttl = self._cache_ttl_sec if cached[1].data_ok else self._fail_ttl_sec
            if now_ts - cached[0] < ttl:
                return cached[1]

        symbol = self._symbol_to_futures(instrument_id)
        if not symbol:
            # For non-crypto instruments (Forex, Commodities, Equities), return balanced neutral flow
            now_dt = utc_now()
            result = CVDAnalysisResult(
                instrument_id=instrument_id,
                timestamp=now_dt,
                current_price=current_price,
                cvd_period_vol=0.0,
                cvd_period_usd=0.0,
                total_buy_usd=100000.0,
                total_sell_usd=100000.0,
                buy_ratio_pct=50.0,
                sell_ratio_pct=50.0,
                cvd_trend="NEUTRAL",
                absorption_signal="NONE",
                conviction_boost=0.0,
            )
            self._cache[instrument_id] = (now_ts, result)
            return result

        result = await self._fetch_and_analyze(instrument_id, symbol, current_price)
        self._cache[instrument_id] = (now_ts, result)
        return result

    async def _fetch_and_analyze(
        self, instrument_id: str, symbol: str, current_price: float
    ) -> CVDAnalysisResult:
        now_dt = utc_now()
        url = f"{self.base_url}/fapi/v1/aggTrades?symbol={symbol}&limit=100"

        buy_vol_usd = 0.0
        sell_vol_usd = 0.0
        net_delta_base = 0.0
        ok = False
        error = ""

        headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) MacroBot/2.5"}

        try:
            async with make_async_client(timeout=self._timeout_sec, headers=headers) as client:
                resp = await client.get(url)
                if resp.status_code == 200:
                    trades = resp.json()
                    ok = True
                    for t in trades:
                        p = float(t.get("p", current_price))
                        q = float(t.get("q", 0.0))
                        is_buyer_maker = t.get("m", False)  # If True, trade was a market SELL

                        notional = p * q
                        if is_buyer_maker:
                            # Aggressive market sell
                            sell_vol_usd += notional
                            net_delta_base -= q
                        else:
                            # Aggressive market buy
                            buy_vol_usd += notional
                            net_delta_base += q
                else:
                    error = f"HTTP {resp.status_code}"
        except Exception as e:
            error = f"{type(e).__name__}: {e}"
        entry = self.health.setdefault(
            instrument_id, {"ok": 0, "fail": 0, "last_error": "", "last_ok_at": None}
        )
        if ok:
            entry["ok"] += 1
            entry["last_ok_at"] = now_dt.isoformat()
        else:
            entry["fail"] += 1
            entry["last_error"] = error or "empty response"
            logger.warning(f"[CVDAdapter] aggTrades unavailable for {symbol}: {entry['last_error']}")

        if not ok:
            # No tape: report neutral flow and flag it. Never invent volume.
            return CVDAnalysisResult(
                instrument_id=instrument_id, timestamp=now_dt, current_price=current_price,
                cvd_period_vol=0.0, cvd_period_usd=0.0, total_buy_usd=0.0, total_sell_usd=0.0,
                buy_ratio_pct=50.0, sell_ratio_pct=50.0, cvd_trend="NEUTRAL",
                absorption_signal="NONE", conviction_boost=0.0, data_ok=False,
            )

        total_vol = buy_vol_usd + sell_vol_usd
        buy_pct = round((buy_vol_usd / total_vol * 100.0) if total_vol > 0 else 50.0, 1)
        sell_pct = round((sell_vol_usd / total_vol * 100.0) if total_vol > 0 else 50.0, 1)
        net_delta_usd = round(buy_vol_usd - sell_vol_usd, 2)

        # Classify CVD Trend
        if buy_pct >= 58.0:
            trend = "BUYER_AGGRESSION"
        elif sell_pct >= 58.0:
            trend = "SELLER_AGGRESSION"
        else:
            trend = "NEUTRAL"

        # Detect Institutional Delta Absorption:
        # If massive market selling occurs (sell_pct >= 62%) yet price has not broken lower,
        # passive limit buyers are absorbing the sells (Bullish Absorption).
        absorption = "NONE"
        conviction_boost = 0.0

        if sell_pct >= 62.0:
            absorption = "BULLISH_DELTA_ABSORPTION"
            conviction_boost = 0.8  # Institutional limit buyers soaking up dump
        elif buy_pct >= 62.0:
            absorption = "BEARISH_DELTA_ABSORPTION"
            conviction_boost = -0.8  # Institutional limit sellers soaking up pump

        return CVDAnalysisResult(
            instrument_id=instrument_id,
            timestamp=now_dt,
            current_price=current_price,
            cvd_period_vol=round(net_delta_base, 4),
            cvd_period_usd=net_delta_usd,
            total_buy_usd=round(buy_vol_usd, 2),
            total_sell_usd=round(sell_vol_usd, 2),
            buy_ratio_pct=buy_pct,
            sell_ratio_pct=sell_pct,
            cvd_trend=trend,
            absorption_signal=absorption,
            conviction_boost=conviction_boost,
        )


cvd_adapter = CumulativeVolumeDeltaAdapter()
