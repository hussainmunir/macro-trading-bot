"""Isolated keyless market-data connectors with TTL caching and circuit-breaker failover.

Implements the verified no-API-key providers from free_no_api_key_market_data_apis_guide.md:
- Metals (XAU, XAG, HG): Gold-API (primary, 30s cache) -> XAUS (backup for XAU/XAG, 60s cache)
- US Stocks & ETFs: StockPrices.dev (primary, 60s cache)
- Crypto REST backup: Binance market-data-only host (data-api.binance.vision, 5s cache)
"""

from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


@dataclass
class NormalizedQuote:
    provider: str
    symbol: str
    price: float
    received_at_utc: str
    latency_ms: float
    is_delayed: bool = False


class _CircuitBreaker:
    """Trips after `threshold` consecutive failures for `cooldown_sec` to avoid timeout latency."""

    def __init__(self, threshold: int = 3, cooldown_sec: float = 60.0) -> None:
        self.threshold = threshold
        self.cooldown_sec = cooldown_sec
        self._failures: dict[str, int] = {}
        self._open_until: dict[str, float] = {}

    def is_open(self, provider: str) -> bool:
        until = self._open_until.get(provider, 0.0)
        if until > time.time():
            return True
        if until > 0.0:
            self._open_until.pop(provider, None)
            self._failures[provider] = 0
        return False

    def record_success(self, provider: str) -> None:
        self._failures[provider] = 0
        self._open_until.pop(provider, None)

    def record_failure(self, provider: str) -> None:
        fails = self._failures.get(provider, 0) + 1
        self._failures[provider] = fails
        if fails >= self.threshold:
            self._open_until[provider] = time.time() + self.cooldown_sec


_breaker = _CircuitBreaker(threshold=3, cooldown_sec=60.0)
_cache: dict[str, tuple[NormalizedQuote, float]] = {}

_GOLD_API_SYMBOLS = {
    "XAU-USD": "XAU",
    "XAG-SILVER": "XAG",
    "HG-COPPER": "HG",
}

_STOCKPRICES_ROUTES = {
    "AAPL-EQUITY": ("stocks", "AAPL"),
    "NVDA-AI": ("stocks", "NVDA"),
    "TSLA-AUTO": ("stocks", "TSLA"),
    "SPY-INDEX": ("etfs", "SPY"),
    "QQQ-TECH": ("etfs", "QQQ"),
}


def _http_get_json(url: str, timeout: float = 1.8) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": "MacroTradingBot/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _get_cached(key: str, ttl: float) -> NormalizedQuote | None:
    entry = _cache.get(key)
    if entry and (time.time() - entry[1]) <= ttl:
        return entry[0]
    return None


def _set_cached(key: str, quote: NormalizedQuote) -> None:
    _cache[key] = (quote, time.time())


def fetch_gold_api_price(instrument_id: str) -> NormalizedQuote | None:
    """Fetch spot reference price from Gold-API (30s cache)."""
    sym = _GOLD_API_SYMBOLS.get(instrument_id)
    if not sym or _breaker.is_open("gold_api"):
        return None
    cache_key = f"gold_api:{sym}"
    cached = _get_cached(cache_key, ttl=30.0)
    if cached:
        return cached
    t0 = time.perf_counter()
    try:
        data = _http_get_json(f"https://api.gold-api.com/price/{sym}", timeout=1.8)
        price = float(data.get("price") or 0.0)
        if price <= 0.0:
            _breaker.record_failure("gold_api")
            return None
        q = NormalizedQuote(
            provider="gold_api",
            symbol=sym,
            price=price,
            received_at_utc=datetime.now(timezone.utc).isoformat(),
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
        )
        _breaker.record_success("gold_api")
        _set_cached(cache_key, q)
        return q
    except Exception:
        _breaker.record_failure("gold_api")
        return None


def fetch_xaus_price(instrument_id: str) -> NormalizedQuote | None:
    """Fetch gold/silver spot reference from XAUS (60s edge cache)."""
    if instrument_id not in ("XAU-USD", "XAG-SILVER") or _breaker.is_open("xaus"):
        return None
    cache_key = f"xaus:{instrument_id}"
    cached = _get_cached(cache_key, ttl=60.0)
    if cached:
        return cached
    t0 = time.perf_counter()
    try:
        data = _http_get_json("https://xaus.com/api/v1/spot", timeout=2.0)
        if instrument_id == "XAU-USD":
            price = float(data.get("gold") or data.get("xau") or (data.get("rates") or {}).get("XAU") or 0.0)
        else:
            price = float(data.get("silver") or data.get("xag") or (data.get("rates") or {}).get("XAG") or 0.0)
        if price <= 0.0:
            _breaker.record_failure("xaus")
            return None
        q = NormalizedQuote(
            provider="xaus",
            symbol=instrument_id,
            price=price,
            received_at_utc=datetime.now(timezone.utc).isoformat(),
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
        )
        _breaker.record_success("xaus")
        _set_cached(cache_key, q)
        return q
    except Exception:
        _breaker.record_failure("xaus")
        return None


def fetch_stockprices_dev_price(instrument_id: str) -> NormalizedQuote | None:
    """Fetch US stock/ETF snapshot from StockPrices.dev (~60s cache)."""
    route = _STOCKPRICES_ROUTES.get(instrument_id)
    if not route or _breaker.is_open("stockprices_dev"):
        return None
    kind, ticker = route
    cache_key = f"stockprices_dev:{ticker}"
    cached = _get_cached(cache_key, ttl=60.0)
    if cached:
        return cached
    t0 = time.perf_counter()
    try:
        data = _http_get_json(f"https://stockprices.dev/api/{kind}/{ticker}", timeout=1.8)
        price = float(data.get("Price") or data.get("price") or 0.0)
        if price <= 0.0:
            _breaker.record_failure("stockprices_dev")
            return None
        q = NormalizedQuote(
            provider="stockprices_dev",
            symbol=ticker,
            price=price,
            received_at_utc=datetime.now(timezone.utc).isoformat(),
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
        )
        _breaker.record_success("stockprices_dev")
        _set_cached(cache_key, q)
        return q
    except Exception:
        _breaker.record_failure("stockprices_dev")
        return None


def fetch_binance_vision_price(binance_symbol: str) -> NormalizedQuote | None:
    """Fetch spot price from Binance market-data-only host (data-api.binance.vision)."""
    if not binance_symbol or _breaker.is_open("binance_vision"):
        return None
    cache_key = f"binance_vision:{binance_symbol}"
    cached = _get_cached(cache_key, ttl=5.0)
    if cached:
        return cached
    t0 = time.perf_counter()
    try:
        data = _http_get_json(
            f"https://data-api.binance.vision/api/v3/ticker/price?symbol={binance_symbol}",
            timeout=1.5,
        )
        price = float(data.get("price") or 0.0)
        if price <= 0.0:
            _breaker.record_failure("binance_vision")
            return None
        q = NormalizedQuote(
            provider="binance_vision",
            symbol=binance_symbol,
            price=price,
            received_at_utc=datetime.now(timezone.utc).isoformat(),
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
        )
        _breaker.record_success("binance_vision")
        _set_cached(cache_key, q)
        return q
    except Exception:
        _breaker.record_failure("binance_vision")
        return None


_BINANCE_METAL_SYMBOLS = {
    "XAU-USD": "XAUUSDT",
    "XAG-SILVER": "XAGUSDT",
    "HG-COPPER": "COPPERUSDT",  # 2026-12-01: gold-api copper drifted up to 0.8% from COMEX HG=F / Binance -> phantom P&L
    "WTI-CRUDE": "CLUSDT",  # WTI crude perp: Yahoo CL=F is ~10 min delayed, so the scanner saw it as stale
}


def fetch_binance_metal_price(instrument_id: str) -> NormalizedQuote | None:
    """Fetch real-time Gold/Silver price from Binance Futures (XAUUSDT/XAGUSDT, 3s cache)."""
    sym = _BINANCE_METAL_SYMBOLS.get(instrument_id)
    if not sym or _breaker.is_open("binance_fapi_metals"):
        return None
    cache_key = f"binance_fapi:{sym}"
    cached = _get_cached(cache_key, ttl=3.0)
    if cached:
        return cached
    t0 = time.perf_counter()
    try:
        data = _http_get_json(f"https://fapi.binance.com/fapi/v1/ticker/price?symbol={sym}", timeout=1.5)
        price = float(data.get("price") or 0.0)
        if price <= 0.0:
            _breaker.record_failure("binance_fapi_metals")
            return None
        q = NormalizedQuote(
            provider="binance_fapi",
            symbol=sym,
            price=price,
            received_at_utc=datetime.now(timezone.utc).isoformat(),
            latency_ms=round((time.perf_counter() - t0) * 1000.0, 1),
        )
        _breaker.record_success("binance_fapi_metals")
        _set_cached(cache_key, q)
        return q
    except Exception:
        _breaker.record_failure("binance_fapi_metals")
        return None


def fetch_metal_price(instrument_id: str) -> tuple[float | None, str]:
    """Failover chain for metals: Binance Futures (XAUUSDT/XAGUSDT) -> Gold-API -> XAUS."""
    q = fetch_binance_metal_price(instrument_id)
    if q:
        return q.price, q.provider
    q = fetch_gold_api_price(instrument_id)
    if q:
        return q.price, q.provider
    q = fetch_xaus_price(instrument_id)
    if q:
        return q.price, q.provider
    return None, "no_metal_price"


def fetch_equity_price(instrument_id: str) -> tuple[float | None, str]:
    """Failover chain for US stocks/ETFs: StockPrices.dev."""
    q = fetch_stockprices_dev_price(instrument_id)
    if q:
        return q.price, q.provider
    return None, "no_equity_price"
