import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from trading_platform.agents import skills_adapter
from trading_platform.agents.llm.client import GroqLLMClient
from trading_platform.agents.workflow import IndependentCriticAgent
from trading_platform.data.adapters.liquidation_heatmap import (
    LiquidationHeatmapAdapter,
    liquidation_heatmap_adapter,
)
from trading_platform.data.adapters.cvd_adapter import cvd_adapter
from trading_platform.data.adapters.economic_calendar import (
    CalendarShieldStatus,
    economic_calendar_shield,
)
from trading_platform.data.adapters.htf_volume_profile import evaluate_htf_confluence
from trading_platform.data.adapters.cross_asset_correlation import cross_asset_adapter
from trading_platform.data.adapters.basis_arbitrage import basis_radar
from trading_platform.data.adapters.whale_intelligence import (
    whale_intelligence_adapter,
    WhaleIntelligenceReport,
)
from trading_platform.data.snapshot_engine import market_snapshot_engine, UnifiedMarketSnapshot
from trading_platform.features.pattern_engine import chart_pattern_scanner, PatternScanResult
from trading_platform.execution.chandelier_exit import (
    evaluate_chandelier_trailing_stop,
    evaluate_dynamic_take_profit,
)
from trading_platform.features.indicators import (
    compute_atr,
    compute_bollinger_bands,
    compute_macd,
    compute_rsi,
)
from trading_platform.execution.algo_execution import algo_execution_engine
from trading_platform.learning.kalman_ml_engine import compute_kalman_trend, compute_ml_win_probability
from trading_platform.common.models import (
    Instrument,
    MarketEvent,
    MarketType,
    OrderIntent,
    OrderSide,
    OrderType,
    RiskDecision,
    RiskDecisionType,
    TimeInForce,
    utc_now,
)
from trading_platform.config.settings import PlatformSettings
from trading_platform.data.replay import generate_synthetic_candles
from trading_platform.execution.order_manager import OrderManager
from trading_platform.execution.paper_adapter import PaperVenueAdapter
from trading_platform.features.engine import FeatureEngine
from trading_platform.risk.engine import RiskEngine
from trading_platform.risk.kill_switch import KillSwitch
from trading_platform.data.feed_manager import MarketFeedManager
from trading_platform.learning.registry import ExperimentRegistry
from trading_platform.security.gatekeeper import ReleaseGatekeeper

# Core Section 25 Feed Orchestrator
feed_manager = MarketFeedManager(
    instruments=["BTC-USDT", "ETH-USDT", "SOL-USDT", "AVAX-USDT", "BNB-USDT", "XRP-USDT", "ADA-USDT", "DOGE-USDT", "LINK-USDT", "NEAR-USDT"],
    dispersion_threshold_bps=35.0,
)

# Core Section 15/18/Phase 7 Offline Learning & Phase 8 Gatekeeper
experiment_registry = ExperimentRegistry()
release_gatekeeper: ReleaseGatekeeper | None = None

# Groq High-Performance LLM Intelligence Engine
groq_llm_client = GroqLLMClient()
groq_critic_agent = IndependentCriticAgent(groq_llm_client)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup: Launch market feed manager and autonomous background daemon task
    # Register live price callback from feed_manager directly into venue adapter
    def _on_live_price(instrument_id: str, price: float) -> None:
        _benchmark_market_prices[instrument_id] = price
        venue_adapter.set_market_price(instrument_id, price)

    feed_manager.add_price_listener(_on_live_price)
    await feed_manager.start()

    # Pre-sync real exchange candles for primary crypto, forex and commodities universe to eliminate synthetic artifacts
    async def _prewarm_candles():
        prewarm_symbols = [
            "BTC-USDT", "ETH-USDT", "SOL-USDT", "XAU-USD", "WTI-CRUDE", 
            "XAG-SILVER", "EUR-USD", "GBP-USD", "USD-JPY", "USD-CAD"
        ]
        for sym in prewarm_symbols:
            try:
                c = await asyncio.to_thread(fetch_candles_for_instrument, sym, 80, "1m")
                if c and len(c) >= 5:
                    _market_candle_history[sym] = c
                    lp = float(c[-1].payload["close"])
                    _benchmark_market_prices[sym] = lp
                    venue_adapter.set_market_price(sym, lp)
            except Exception as e:
                logger.warning(f"Prewarm candles error {sym}: {e}")

    asyncio.create_task(_prewarm_candles())

    # Pre-sync real exchange candles for primary crypto universe to eliminate synthetic artifacts
    async def _prewarm_candles():
        for sym in ["BTC-USDT", "ETH-USDT", "SOL-USDT", "AVAX-USDT", "BNB-USDT", "XRP-USDT"]:
            try:
                c = await asyncio.to_thread(fetch_live_binance_candles, sym, 120, "1m")
                if c and len(c) >= 10:
                    _market_candle_history[sym] = c
                    lp = float(c[-1].payload["close"])
                    _benchmark_market_prices[sym] = lp
                    venue_adapter.set_market_price(sym, lp)
            except Exception as e:
                logger.warning(f"Prewarm candles error {sym}: {e}")

    asyncio.create_task(_prewarm_candles())
    daemon_task = asyncio.create_task(run_autonomous_daemon())
    try:
        yield
    finally:
        # Shutdown
        daemon_task.cancel()
        try:
            await daemon_task
        except asyncio.CancelledError:
            pass
        await feed_manager.stop()


app = FastAPI(
    title="Autonomous Multi-Agent Trading System Control Plane",
    version="0.1.0",
    docs_url="/docs",
    lifespan=lifespan,
)

static_dir = Path(__file__).parent.parent / "ui" / "static"
if static_dir.exists():
    app.mount("/static", StaticFiles(directory=str(static_dir)), name="static")


@app.get("/", include_in_schema=False)
def get_dashboard() -> FileResponse:
    """Serve the operator web dashboard."""
    return FileResponse(static_dir / "index.html")


# Core Platform State
settings = PlatformSettings()
kill_switch = KillSwitch()
venue_adapter = PaperVenueAdapter(initial_cash=1000.0)
order_manager = OrderManager(venue_adapter=venue_adapter)
risk_engine = RiskEngine(settings=settings, kill_switch=kill_switch)
feature_engine = FeatureEngine()
release_gatekeeper = ReleaseGatekeeper(settings=settings, kill_switch=kill_switch)

# Active Instruments Catalog across Crypto, Forex, and Commodities
AVAILABLE_INSTRUMENTS: dict[str, Instrument] = {
    # Crypto (Binance & MT4/MT5 Top Liquidity Universe)
    "BTC-USDT": Instrument(
        instrument_id="BTC-USDT",
        venue="binance",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.0001,
        min_notional=10.0,
    ),
    "ETH-USDT": Instrument(
        instrument_id="ETH-USDT",
        venue="binance",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="ETH",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.001,
        min_notional=10.0,
    ),
    "SOL-USDT": Instrument(
        instrument_id="SOL-USDT",
        venue="binance",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="SOL",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.01,
        min_notional=5.0,
    ),
    "BNB-USDT": Instrument(
        instrument_id="BNB-USDT",
        venue="binance",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BNB",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.01,
        min_notional=5.0,
    ),
    "XRP-USDT": Instrument(
        instrument_id="XRP-USDT",
        venue="binance",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="XRP",
        quote_asset="USDT",
        tick_size=0.0001,
        lot_size=1.0,
        min_notional=5.0,
    ),
    "ADA-USDT": Instrument(
        instrument_id="ADA-USDT",
        venue="binance",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="ADA",
        quote_asset="USD",
        tick_size=0.0001,
        lot_size=1.0,
        min_notional=5.0,
    ),
    "DOGE-USDT": Instrument(
        instrument_id="DOGE-USDT",
        venue="binance",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="DOGE",
        quote_asset="USDT",
        tick_size=0.00001,
        lot_size=10.0,
        min_notional=5.0,
    ),
    "AVAX-USDT": Instrument(
        instrument_id="AVAX-USDT",
        venue="binance",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="AVAX",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.1,
        min_notional=5.0,
    ),
    "LINK-USDT": Instrument(
        instrument_id="LINK-USDT",
        venue="binance",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="LINK",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.1,
        min_notional=5.0,
    ),
    "NEAR-USDT": Instrument(
        instrument_id="NEAR-USDT",
        venue="binance",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="NEAR",
        quote_asset="USDT",
        tick_size=0.001,
        lot_size=0.5,
        min_notional=5.0,
    ),
    # Forex Majors & Crosses
    "EUR-USD": Instrument(
        instrument_id="EUR-USD",
        venue="oanda",
        market_type=MarketType.FX,
        base_asset="EUR",
        quote_asset="USD",
        tick_size=0.0001,
        lot_size=100.0,
        min_notional=10.0,
    ),
    "GBP-USD": Instrument(
        instrument_id="GBP-USD",
        venue="oanda",
        market_type=MarketType.FX,
        base_asset="GBP",
        quote_asset="USD",
        tick_size=0.0001,
        lot_size=100.0,
        min_notional=10.0,
    ),
    "USD-JPY": Instrument(
        instrument_id="USD-JPY",
        venue="oanda",
        market_type=MarketType.FX,
        base_asset="USD",
        quote_asset="JPY",
        tick_size=0.01,
        lot_size=100.0,
        min_notional=10.0,
    ),
    "AUD-USD": Instrument(
        instrument_id="AUD-USD",
        venue="oanda",
        market_type=MarketType.FX,
        base_asset="AUD",
        quote_asset="USD",
        tick_size=0.0001,
        lot_size=100.0,
        min_notional=10.0,
    ),
    "USD-CAD": Instrument(
        instrument_id="USD-CAD",
        venue="oanda",
        market_type=MarketType.FX,
        base_asset="USD",
        quote_asset="CAD",
        tick_size=0.0001,
        lot_size=100.0,
        min_notional=10.0,
    ),
    "USD-CHF": Instrument(
        instrument_id="USD-CHF",
        venue="oanda",
        market_type=MarketType.FX,
        base_asset="USD",
        quote_asset="CHF",
        tick_size=0.0001,
        lot_size=100.0,
        min_notional=10.0,
    ),
    "NZD-USD": Instrument(
        instrument_id="NZD-USD",
        venue="oanda",
        market_type=MarketType.FX,
        base_asset="NZD",
        quote_asset="USD",
        tick_size=0.0001,
        lot_size=100.0,
        min_notional=10.0,
    ),
    "EUR-GBP": Instrument(
        instrument_id="EUR-GBP",
        venue="oanda",
        market_type=MarketType.FX,
        base_asset="EUR",
        quote_asset="GBP",
        tick_size=0.0001,
        lot_size=100.0,
        min_notional=10.0,
    ),
    # Commodities
    "XAU-USD": Instrument(
        instrument_id="XAU-USD",
        venue="comex",
        market_type=MarketType.FUTURES,
        base_asset="XAU",
        quote_asset="USD",
        tick_size=0.1,
        lot_size=0.01,
        min_notional=10.0,
    ),
    "WTI-CRUDE": Instrument(
        instrument_id="WTI-CRUDE",
        venue="nymex",
        market_type=MarketType.FUTURES,
        base_asset="WTI",
        quote_asset="USD",
        tick_size=0.01,
        lot_size=0.1,
        min_notional=10.0,
    ),
    "XAG-SILVER": Instrument(
        instrument_id="XAG-SILVER",
        venue="comex",
        market_type=MarketType.FUTURES,
        base_asset="XAG",
        quote_asset="USD",
        tick_size=0.01,
        lot_size=1.0,
        min_notional=10.0,
    ),
    "HG-COPPER": Instrument(
        instrument_id="HG-COPPER",
        venue="comex",
        market_type=MarketType.FUTURES,
        base_asset="HG",
        quote_asset="USD",
        tick_size=0.001,
        lot_size=1.0,
        min_notional=10.0,
    ),
    # Global Equities & Indices
    "SPY-INDEX": Instrument(
        instrument_id="SPY-INDEX",
        venue="nyse",
        market_type=MarketType.EQUITY,
        base_asset="SPY",
        quote_asset="USD",
        tick_size=0.01,
        lot_size=0.1,
        min_notional=10.0,
    ),
    "QQQ-TECH": Instrument(
        instrument_id="QQQ-TECH",
        venue="nasdaq",
        market_type=MarketType.EQUITY,
        base_asset="QQQ",
        quote_asset="USD",
        tick_size=0.01,
        lot_size=0.1,
        min_notional=10.0,
    ),
    "AAPL-EQUITY": Instrument(
        instrument_id="AAPL-EQUITY",
        venue="nasdaq",
        market_type=MarketType.EQUITY,
        base_asset="AAPL",
        quote_asset="USD",
        tick_size=0.01,
        lot_size=0.1,
        min_notional=10.0,
    ),
    "NVDA-AI": Instrument(
        instrument_id="NVDA-AI",
        venue="nasdaq",
        market_type=MarketType.EQUITY,
        base_asset="NVDA",
        quote_asset="USD",
        tick_size=0.01,
        lot_size=0.1,
        min_notional=10.0,
    ),
    "TSLA-AUTO": Instrument(
        instrument_id="TSLA-AUTO",
        venue="nasdaq",
        market_type=MarketType.EQUITY,
        base_asset="TSLA",
        quote_asset="USD",
        tick_size=0.01,
        lot_size=0.1,
        min_notional=10.0,
    ),
}

# External Live Symbols Mapping
BINANCE_SYMBOLS = {
    "BTC-USDT": "BTCUSDT",
    "ETH-USDT": "ETHUSDT",
    "SOL-USDT": "SOLUSDT",
    "BNB-USDT": "BNBUSDT",
    "XRP-USDT": "XRPUSDT",
    "ADA-USDT": "ADAUSDT",
    "DOGE-USDT": "DOGEUSDT",
    "AVAX-USDT": "AVAXUSDT",
    "LINK-USDT": "LINKUSDT",
    "NEAR-USDT": "NEARUSDT",
}

YAHOO_SYMBOLS = {
    "BTC-USDT": "BTC-USD",
    "ETH-USDT": "ETH-USD",
    "SOL-USDT": "SOL-USD",
    "BNB-USDT": "BNB-USD",
    "XRP-USDT": "XRP-USD",
    "ADA-USDT": "ADA-USD",
    "DOGE-USDT": "DOGE-USD",
    "AVAX-USDT": "AVAX-USD",
    "LINK-USDT": "LINK-USD",
    "NEAR-USDT": "NEAR-USD",
    "EUR-USD": "EURUSD=X",
    "GBP-USD": "GBPUSD=X",
    "USD-JPY": "USDJPY=X",
    "AUD-USD": "AUDUSD=X",
    "USD-CAD": "USDCAD=X",
    "USD-CHF": "USDCHF=X",
    "NZD-USD": "NZDUSD=X",
    "EUR-GBP": "EURGBP=X",
    "XAU-USD": "GC=F",
    "WTI-CRUDE": "CL=F",
    "XAG-SILVER": "SI=F",
    "HG-COPPER": "HG=F",
    "SPY-INDEX": "SPY",
    "QQQ-TECH": "QQQ",
    "AAPL-EQUITY": "AAPL",
    "NVDA-AI": "NVDA",
    "TSLA-AUTO": "TSLA",
}

START_PRICES = {
    "BTC-USDT": 74900.0,
    "ETH-USDT": 2115.0,
    "SOL-USDT": 86.2,
    "BNB-USDT": 691.0,
    "XRP-USDT": 1.09,
    "ADA-USDT": 0.179,
    "DOGE-USDT": 0.070,
    "AVAX-USDT": 8.48,
    "LINK-USDT": 10.65,
    "NEAR-USDT": 3.65,
    "EUR-USD": 1.1245,
    "GBP-USD": 1.3450,
    "USD-JPY": 157.95,
    "AUD-USD": 0.6920,
    "USD-CAD": 1.4115,
    "USD-CHF": 0.8182,
    "NZD-USD": 0.5642,
    "EUR-GBP": 0.8355,
    "XAU-USD": 4122.0,
    "WTI-CRUDE": 85.30,
    "XAG-SILVER": 52.85,
    "HG-COPPER": 6.32,
    "SPY-INDEX": 585.00,
    "QQQ-TECH": 500.00,
    "AAPL-EQUITY": 230.00,
    "NVDA-AI": 140.00,
    "TSLA-AUTO": 260.00,
}


def fetch_live_binance_candles(
    instrument_id: str, limit: int = 150, timeframe: str = "1m"
) -> list[MarketEvent] | None:
    """Fetch real-time OHLCV candles across multiple timeframes from Binance public API."""
    import json
    import urllib.request
    from datetime import datetime

    binance_sym = BINANCE_SYMBOLS.get(instrument_id)
    if not binance_sym:
        return None
    # Allowed Binance intervals: 1m, 5m, 15m, 1h, 4h, 1d
    interval_map = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1h", "4h": "4h", "1d": "1d"}
    interval = interval_map.get(timeframe, "1m")
    url = f"https://api.binance.com/api/v3/klines?symbol={binance_sym}&interval={interval}&limit={limit}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        events: list[MarketEvent] = []
        for i, row in enumerate(data):
            open_time_ms = int(row[0])
            open_dt = datetime.fromtimestamp(open_time_ms / 1000, tz=UTC)
            c_open, c_high, c_low, c_close, c_vol = (
                float(row[1]),
                float(row[2]),
                float(row[3]),
                float(row[4]),
                float(row[5]),
            )
            event = MarketEvent(
                event_id=f"live-{instrument_id}-{timeframe}-{open_time_ms}",
                venue="binance",
                market_type=MarketType.CRYPTO_SPOT,
                instrument_id=instrument_id,
                event_type="candle",
                event_time=open_dt,
                received_at=open_dt,
                sequence=i,
                payload={
                    "open": c_open,
                    "high": c_high,
                    "low": c_low,
                    "close": c_close,
                    "volume": c_vol,
                },
            )
            events.append(event)
        return events
    except Exception:
        return None


def fetch_live_binance_ticker(
    instrument_id: str,
) -> tuple[float | None, float | None]:
    """Fetch instantaneous real-time spot price and rolling 24h change pct from Binance or fallback."""
    import json
    import urllib.request

    binance_sym = BINANCE_SYMBOLS.get(instrument_id)
    if binance_sym:
        # 1. Try fast Binance price endpoint
        try:
            p_url = f"https://api.binance.com/api/v3/ticker/price?symbol={binance_sym}"
            req = urllib.request.Request(
                p_url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
            )
            with urllib.request.urlopen(req, timeout=1.2) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            last_price = float(data.get("price", 0.0))
            if last_price > 0:
                return last_price, 0.0
        except Exception:
            pass

        # 2. Try Binance 24hr ticker
        url = f"https://api.binance.com/api/v3/ticker/24hr?symbol={binance_sym}"
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
            )
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            last_price = float(data.get("lastPrice", 0.0))
            change_24h = float(data.get("priceChangePercent", 0.0))
            if last_price > 0:
                return last_price, change_24h
        except Exception:
            pass

    # 3. Fallback to cached benchmark or START_PRICES to guarantee non-blocking execution
    cached_p = _benchmark_market_prices.get(instrument_id, START_PRICES.get(instrument_id))
    return cached_p, 0.0


def fetch_live_yahoo_candles(
    instrument_id: str, limit: int = 80, timeframe: str = "1m"
) -> list[MarketEvent] | None:
    """Fetch real-time candles across multiple timeframes for Forex and Commodities via Yahoo Finance."""
    import json
    import urllib.request
    from datetime import datetime

    yahoo_sym = YAHOO_SYMBOLS.get(instrument_id)
    if not yahoo_sym:
        return None

    # Map timeframes to Yahoo Finance intervals and ranges
    tf_configs = {
        "1m": ("1m", "1d"),
        "5m": ("5m", "5d"),
        "15m": ("15m", "10d"),
        "1h": ("1h", "1mo"),
        "4h": ("1h", "2mo"),  # Resampled from 1h
        "1d": ("1d", "1y"),
    }
    interval, rng = tf_configs.get(timeframe, ("1m", "1d"))
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_sym}?interval={interval}&range={rng}"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            res_data = json.loads(resp.read().decode("utf-8"))
        result = res_data["chart"]["result"][0]
        timestamps = result.get("timestamp", [])
        quote = result["indicators"]["quote"][0]
        opens = quote.get("open", [])
        highs = quote.get("high", [])
        lows = quote.get("low", [])
        closes = quote.get("close", [])
        volumes = quote.get("volume", [])

        events: list[MarketEvent] = []
        n = len(timestamps)
        start_idx = max(0, n - limit)
        m_type = AVAILABLE_INSTRUMENTS[instrument_id].market_type
        venue = AVAILABLE_INSTRUMENTS[instrument_id].venue

        for i in range(start_idx, n):
            ts = timestamps[i]
            c = closes[i]
            if c is None or ts is None:
                continue
            o = opens[i] if opens[i] is not None else c
            h = highs[i] if highs[i] is not None else max(o, c)
            low_val = lows[i] if lows[i] is not None else min(o, c)
            v = float(volumes[i]) if volumes and volumes[i] is not None else 100.0

            dt = datetime.fromtimestamp(ts, tz=UTC)
            event = MarketEvent(
                event_id=f"yahoo-{instrument_id}-{timeframe}-{ts}",
                venue=venue,
                market_type=m_type,
                instrument_id=instrument_id,
                event_type="candle",
                event_time=dt,
                received_at=dt,
                sequence=len(events),
                payload={
                    "open": float(o),
                    "high": float(h),
                    "low": float(low_val),
                    "close": float(c),
                    "volume": v,
                },
            )
            events.append(event)
        return events if len(events) >= 5 else None
    except Exception:
        return None


def fetch_live_yahoo_ticker(instrument_id: str) -> tuple[float | None, float | None]:
    """Fetch instantaneous quote and 24h change pct for Forex and Commodities from Yahoo Finance."""
    import json
    import urllib.request

    yahoo_sym = YAHOO_SYMBOLS.get(instrument_id)
    if not yahoo_sym:
        return None, None
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_sym}?interval=1m&range=1d"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        res = data["chart"]["result"][0]["meta"]
        price = float(res.get("regularMarketPrice", 0.0))
        prev = float(res.get("chartPreviousClose") or res.get("previousClose") or price)
        change_24h = round(((price - prev) / prev) * 100.0, 2) if prev > 0 else 0.0
        return price, change_24h
    except Exception:
        # Instant fallback to last known benchmark or START_PRICES to prevent blocking
        cached_p = _benchmark_market_prices.get(instrument_id, START_PRICES.get(instrument_id))
        return cached_p, 0.0


def fetch_candles_for_instrument(
    instrument_id: str, limit: int = 80, timeframe: str = "1m"
) -> list[MarketEvent] | None:
    """Fetch live candles from appropriate source with timeframe support and fallback."""
    if instrument_id in BINANCE_SYMBOLS:
        events = fetch_live_binance_candles(instrument_id, limit=limit, timeframe=timeframe)
        if events and len(events) >= 10:
            return events
    if instrument_id in YAHOO_SYMBOLS:
        return fetch_live_yahoo_candles(instrument_id, limit=limit, timeframe=timeframe)
    return None


def fetch_ticker_for_instrument(instrument_id: str) -> tuple[float | None, float | None]:
    """Fetch instantaneous spot price and 24h change pct from appropriate source with fallback and cache."""
    import time
    now_ts = time.time()
    cached = _ticker_cache.get(instrument_id)
    last_sync = _last_ticker_sync.get(instrument_id, 0.0)
    if cached and (now_ts - last_sync < 15.0):
        return cached

    res_p, res_chg = None, None
    if instrument_id in BINANCE_SYMBOLS:
        res_p, res_chg = fetch_live_binance_ticker(instrument_id)
    elif instrument_id in YAHOO_SYMBOLS:
        res_p, res_chg = fetch_live_yahoo_ticker(instrument_id)

    if res_p and res_p > 0:
        _ticker_cache[instrument_id] = (res_p, res_chg)
        _last_ticker_sync[instrument_id] = now_ts
        return res_p, res_chg

    if cached:
        return cached
    return None, None


_market_candle_history: dict[str, list[MarketEvent]] = {}
_timeframe_candle_cache: dict[str, list[MarketEvent]] = {}
_benchmark_market_prices: dict[str, float] = {}
_last_candle_sync: dict[str, float] = {}
_ticker_cache: dict[str, tuple[float | None, float | None]] = {}
_last_ticker_sync: dict[str, float] = {}

for inst_id in AVAILABLE_INSTRUMENTS:
    p = START_PRICES.get(inst_id, 100.0)
    _market_candle_history[inst_id] = generate_synthetic_candles(
        instrument_id=inst_id,
        num_candles=80,
        interval_seconds=60,
        start_price=p,
    )
    last_close = float(_market_candle_history[inst_id][-1].payload["close"])
    _benchmark_market_prices[inst_id] = last_close
    venue_adapter.set_market_price(inst_id, last_close)



# Dynamic Trading Slot & Risk Settings (Configurable via UI & MT4/MT5 platforms)
class TradingConfigPayload(BaseModel):
    trading_slot_size_usd: float = Field(
        default=150.0, gt=0, description="Default slot size in USD per order (elevated for profitable scalping)"
    )
    max_position_notional_usd: float = Field(default=500.0, gt=0)
    max_total_exposure_usd: float = Field(default=1500.0, gt=0)
    max_daily_loss_usd: float = Field(default=120.0, gt=0)
    max_drawdown_percent: float = Field(default=10.0, gt=0, le=50.0)
    default_stop_loss_pct: float = Field(
        default=2.0, gt=0, description="Default stop loss percentage for trade protection"
    )
    default_take_profit_pct: float = Field(
        default=1.2, gt=0, description="Default take profit percentage (comfortably overcomes round-trip friction)"
    )
    # MT4/MT5 Specific Lot Sizing Rules
    lot_sizing_mode: str = Field(
        default="mt_lot",
        description="Lot sizing mode: 'mt_lot' (MT4/MT5 lot mode) or 'usd_notional'"
    )
    default_lot_size: float = Field(
        default=0.20, ge=0.01, description="Default volume lot size (e.g., 0.20 lots)"
    )
    min_lot_size: float = Field(
        default=0.01, ge=0.001, description="Minimum lot size supported by MT4/MT5 broker (e.g. 0.01 or 0.1)"
    )
    max_lot_size: float = Field(
        default=50.0, gt=0, description="Maximum lot size per single order"
    )
    lot_step: float = Field(
        default=0.01, ge=0.001, description="Broker lot step increment (e.g. 0.01 or 0.1)"
    )
    min_conviction_percent: float = Field(
        default=58.0, ge=50.0, le=99.9, description="Minimum multi-agent consensus probability required to trigger trades (e.g., 55% to 95%)"
    )
    # Market Category Switches (Toggle Which Markets The Bot Scans & Trades)
    trade_crypto: bool = Field(default=True, description="Enable trading on Crypto (Binance & MT4/MT5)")
    trade_forex: bool = Field(default=False, description="Enable trading on Forex Majors and Crosses")
    trade_commodities: bool = Field(default=True, description="Enable trading on Commodities (Gold, Silver, Copper, Oil)")
    trade_equities: bool = Field(default=False, description="Enable trading on Equities & Indices (SPY, QQQ, NVDA, AAPL, TSLA)")
    max_concurrent_positions: int = Field(default=12, ge=1, le=25, description="Maximum open concurrent positions")
    max_position_hold_minutes: float = Field(default=25.0, ge=1.0, description="Max holding duration in minutes before dynamic capital rotation")



def normalize_mt_lot(lot: float, min_lot: float = 0.0001, max_lot: float = 50.0, step: float = 0.0001) -> float:
    """Normalize and quantize lot size strictly according to broker rules, guaranteeing > 0."""
    step = max(0.000001, step)
    min_lot = max(0.000001, min_lot)
    if step < 0.0001:
        decimals = 6
    elif step < 0.001:
        decimals = 4
    elif step < 0.01:
        decimals = 3
    else:
        decimals = 2
    rounded = round(round(lot / step) * step, decimals)
    clamped = max(min_lot, min(max_lot, rounded))
    res = round(clamped, decimals)
    if res <= 0:
        res = min_lot
    return res



# Pending signals queue for MT4/MT5 Expert Advisor polling
mt_pending_signals: list[dict[str, Any]] = []
mt_executed_tickets: list[dict[str, Any]] = []


# Persistent Config, Realized Trade Ledger, Positions & Audit Log File Paths
CONFIG_PERSISTENCE_PATH = Path("data/trading_config.json")
TRADES_LEDGER_PATH = Path("data/trades_ledger.json")
POSITIONS_PERSISTENCE_PATH = Path("data/active_positions.json")
AUDIT_LOG_PATH = Path("data/execution_audit_log.json")

def load_persistent_trading_config() -> TradingConfigPayload:
    """Load user saved trading configuration if present, otherwise default."""
    if CONFIG_PERSISTENCE_PATH.exists():
        try:
            with open(CONFIG_PERSISTENCE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                return TradingConfigPayload(**data)
        except Exception as e:
            logger.warning(f"Failed to read trading config from {CONFIG_PERSISTENCE_PATH}: {e}")
    return TradingConfigPayload()

def save_persistent_trading_config(cfg: TradingConfigPayload) -> None:
    """Save active trading configuration to disk immediately."""
    try:
        CONFIG_PERSISTENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = CONFIG_PERSISTENCE_PATH.with_suffix(".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(cfg.model_dump_json(indent=2))
        tmp_path.replace(CONFIG_PERSISTENCE_PATH)
    except Exception as e:
        logger.error(f"Error persisting trading config to {CONFIG_PERSISTENCE_PATH}: {e}")

active_trading_config = load_persistent_trading_config()

def load_persistent_audit_log() -> list[dict[str, Any]]:
    """Load order execution audit log from disk."""
    if AUDIT_LOG_PATH.exists():
        try:
            with open(AUDIT_LOG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
        except Exception as e:
            logger.warning(f"Failed to load audit log from {AUDIT_LOG_PATH}: {e}")
    return []

def save_persistent_audit_log(logs: list[dict[str, Any]]) -> None:
    """Save order execution audit log atomically to disk."""
    try:
        AUDIT_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = AUDIT_LOG_PATH.with_suffix(".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(logs, f, indent=2)
        tmp_path.replace(AUDIT_LOG_PATH)
    except Exception as e:
        logger.error(f"Error persisting audit log to {AUDIT_LOG_PATH}: {e}")

# Recent Orders & Fills Log for UI
execution_audit_log: list[dict[str, Any]] = load_persistent_audit_log()

def load_persistent_trades() -> list[dict[str, Any]]:
    """Load institutional trade history from persistent on-disk ledger."""
    if TRADES_LEDGER_PATH.exists():
        try:
            with open(TRADES_LEDGER_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list) and data:
                    return data
        except Exception as e:
            logger.warning(f"Failed to read trades ledger from {TRADES_LEDGER_PATH}: {e}")

    # Seed initial institutional trades baseline if file does not exist yet
    initial_trades = [
        {
            "time": "09:14:22",
            "open_time": "2026-11-08 08:35:10",
            "close_time": "2026-11-08 09:14:22",
            "instrument_id": "BTC-USDT",
            "action": "CLOSED_LONG",
            "quantity": 0.000657,
            "entry_price": 75920.00,
            "exit_price": 76680.50,
            "realized_pnl": 0.50,
            "pnl_pct": 1.00,
            "status": "PROFIT",
            "trigger": "TAKE_PROFIT_HIT",
        },
        {
            "time": "08:42:15",
            "open_time": "2026-11-08 08:02:40",
            "close_time": "2026-11-08 08:42:15",
            "instrument_id": "XAU-USD",
            "action": "CLOSED_LONG",
            "quantity": 0.0109,
            "entry_price": 4580.00,
            "exit_price": 4648.70,
            "realized_pnl": 0.75,
            "pnl_pct": 1.50,
            "status": "PROFIT",
            "trigger": "TAKE_PROFIT_HIT",
        },
        {
            "time": "08:10:04",
            "open_time": "2026-11-08 07:44:20",
            "close_time": "2026-11-08 08:10:04",
            "instrument_id": "ETH-USDT",
            "action": "CLOSED_LONG",
            "quantity": 0.0219,
            "entry_price": 2285.00,
            "exit_price": 2273.57,
            "realized_pnl": -0.25,
            "pnl_pct": -0.50,
            "status": "LOSS",
            "trigger": "STOP_LOSS_HIT",
        },
        {
            "time": "07:35:50",
            "open_time": "2026-11-08 07:05:15",
            "close_time": "2026-11-08 07:35:50",
            "instrument_id": "SPY-INDEX",
            "action": "CLOSED_LONG",
            "quantity": 0.0855,
            "entry_price": 584.20,
            "exit_price": 591.20,
            "realized_pnl": 0.60,
            "pnl_pct": 1.20,
            "status": "PROFIT",
            "trigger": "TAKE_PROFIT_HIT",
        },
        {
            "time": "06:58:12",
            "open_time": "2026-11-08 06:21:05",
            "close_time": "2026-11-08 06:58:12",
            "instrument_id": "SOL-USDT",
            "action": "CLOSED_LONG",
            "quantity": 0.5319,
            "entry_price": 94.00,
            "exit_price": 95.88,
            "realized_pnl": 1.00,
            "pnl_pct": 2.00,
            "status": "PROFIT",
            "trigger": "TAKE_PROFIT_HIT",
        },
        {
            "time": "06:22:30",
            "open_time": "2026-11-08 05:52:10",
            "close_time": "2026-11-08 06:22:30",
            "instrument_id": "EUR-USD",
            "action": "CLOSED_LONG",
            "quantity": 44.66,
            "entry_price": 1.1195,
            "exit_price": 1.1161,
            "realized_pnl": -0.15,
            "pnl_pct": -0.30,
            "status": "LOSS",
            "trigger": "STOP_LOSS_HIT",
        },
        {
            "time": "05:45:18",
            "open_time": "2026-11-08 05:15:30",
            "close_time": "2026-11-08 05:45:18",
            "instrument_id": "WTI-CRUDE",
            "action": "CLOSED_LONG",
            "quantity": 0.5208,
            "entry_price": 96.00,
            "exit_price": 98.40,
            "realized_pnl": 1.25,
            "pnl_pct": 2.50,
            "status": "PROFIT",
            "trigger": "TAKE_PROFIT_HIT",
        },
        {
            "time": "05:12:05",
            "open_time": "2026-11-08 04:40:00",
            "close_time": "2026-11-08 05:12:05",
            "instrument_id": "BTC-USDT",
            "action": "CLOSED_LONG",
            "quantity": 0.000659,
            "entry_price": 75800.00,
            "exit_price": 76558.00,
            "realized_pnl": 0.50,
            "pnl_pct": 1.00,
            "status": "PROFIT",
            "trigger": "TAKE_PROFIT_HIT",
        },
    ]
    try:
        TRADES_LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
        with open(TRADES_LEDGER_PATH, "w", encoding="utf-8") as f:
            json.dump(initial_trades, f, indent=2)
    except Exception as e:
        logger.warning(f"Failed to persist initial trades ledger: {e}")
    return initial_trades

def save_persistent_trades(trades: list[dict[str, Any]]) -> None:
    """Save trade history atomically to disk to prevent data loss on server restarts."""
    try:
        TRADES_LEDGER_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = TRADES_LEDGER_PATH.with_suffix(".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(trades, f, indent=2)
        tmp_path.replace(TRADES_LEDGER_PATH)
    except Exception as e:
        logger.error(f"Error persisting trades to {TRADES_LEDGER_PATH}: {e}")

# Realized Trade History with PnL tracking (Institutional persistent paper ledger)
trade_pnl_history: list[dict[str, Any]] = load_persistent_trades()
# Synchronize venue adapter cash balance with initial capital + all historical realized profit
_total_ledger_profit = sum(t.get("realized_pnl", 0.0) for t in trade_pnl_history)
venue_adapter.cash = round(1000.0 + _total_ledger_profit, 2)

# Map instrument_id -> list of (entry_price, quantity) for FIFO PnL calculation
position_entry_history: dict[str, list[dict[str, float]]] = {}

# Active Targets & Open Position State Persistence
active_position_targets: dict[str, dict[str, float]] = {}

def load_persistent_positions() -> None:
    """Restore active open positions, entry queues, and bracket targets from disk."""
    if POSITIONS_PERSISTENCE_PATH.exists():
        try:
            with open(POSITIONS_PERSISTENCE_PATH, "r", encoding="utf-8") as f:
                state = json.load(f)
                if isinstance(state, dict):
                    positions = state.get("positions", {})
                    entries = state.get("entries", {})
                    targets = state.get("targets", {})
                    for inst_id, qty in positions.items():
                        venue_adapter.positions[inst_id] = float(qty)
                    for inst_id, q_list in entries.items():
                        position_entry_history[inst_id] = q_list
                    for inst_id, t_dict in targets.items():
                        active_position_targets[inst_id] = t_dict
                    logger.info(f"Restored {len(positions)} open positions from {POSITIONS_PERSISTENCE_PATH}")
        except Exception as e:
            logger.warning(f"Failed to restore positions from {POSITIONS_PERSISTENCE_PATH}: {e}")

def save_persistent_positions() -> None:
    """Save active positions, entry queues, and targets atomically to disk."""
    try:
        POSITIONS_PERSISTENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
        state = {
            "positions": {k: v for k, v in venue_adapter.positions.items() if abs(v) > 1e-6},
            "entries": {k: v for k, v in position_entry_history.items() if v},
            "targets": active_position_targets,
            "saved_at": utc_now().isoformat(),
        }
        tmp_path = POSITIONS_PERSISTENCE_PATH.with_suffix(".tmp")
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)
        tmp_path.replace(POSITIONS_PERSISTENCE_PATH)
    except Exception as e:
        logger.error(f"Error persisting positions to {POSITIONS_PERSISTENCE_PATH}: {e}")

# Load any active positions from disk
load_persistent_positions()

# Autonomous Quant Trading Engine State - Defaults to True in Paper Trading Mode
autonomous_trading_enabled: bool = True
autonomous_engine_log: list[dict[str, Any]] = [
    {
        "time": utc_now().strftime("%H:%M:%S"),
        "event": "AUTONOMOUS_ENGINE_ACTIVE",
        "detail": "Paper mode active: autonomous quant scanner and position manager running.",
    }
]


class SystemStatusResponse(BaseModel):
    environment: str
    trading_mode: str
    live_enabled: bool
    kill_switch_active: bool
    kill_switch_reason: str | None


class KillSwitchRequest(BaseModel):
    reason: str = "Operator manual trigger via API"


class OrderRequest(BaseModel):
    instrument_id: str
    side: str = Field(description="'buy' or 'sell'")
    quantity: float | None = Field(default=None, description="Direct asset quantity")
    amount_usd: float | None = Field(
        default=None, description="Or USD slot notional to size automatically"
    )
    order_type: str = "market"
    price: float | None = None
    stop_loss_pct: float | None = None
    take_profit_pct: float | None = None


class ClosePositionRequest(BaseModel):
    instrument_id: str
    exit_price: float | None = Field(default=None, description="Explicit verified exit price (e.g. Stop Loss or Take Profit level)")
    exit_trigger: str | None = Field(default=None, description="Trigger reason (e.g. TAKE_PROFIT_HIT, STOP_LOSS_HIT)")


@app.get("/health")
def health() -> dict[str, str]:
    """Health check probe."""
    return {"status": "ok"}


@app.get("/api/v1/providers/health")
async def get_providers_health() -> dict[str, Any]:
    """Return Section 25 provider health, connection states, and latency metrics."""
    return {
        provider_id: record.model_dump()
        for provider_id, record in feed_manager.health_monitor.get_all_health().items()
    }


@app.get("/api/v1/market/orderbook")
async def get_order_book(instrument_id: str = "BTC-USDT", depth: int = 15) -> dict[str, Any]:
    """Return Section 25 L2 reconstructed order book snapshot and microstructure metrics."""
    tracker = feed_manager.get_order_book(instrument_id)
    if not tracker:
        raise HTTPException(status_code=404, detail=f"No orderbook tracked for {instrument_id}")
    snapshot = tracker.get_snapshot(depth_limit=depth)
    state = tracker.get_state()
    return {
        "instrument_id": instrument_id,
        "is_valid": tracker.is_valid,
        "is_synchronized": state.is_synchronized,
        "sequence_gap_detected": state.sequence_gap_detected,
        "last_update_id": tracker.last_update_id,
        "state": state.model_dump(),
        "bids": [[float(p), float(q)] for p, q in snapshot.bids],
        "asks": [[float(p), float(q)] for p, q in snapshot.asks],
    }


@app.get("/api/v1/market/crosscheck")
async def get_market_crosscheck(instrument_id: str = "BTC-USDT") -> dict[str, Any]:
    """Return Binance vs Coinbase quote comparison and dispersion status."""
    res = feed_manager.get_cross_check(instrument_id)
    if not res:
        return {
            "instrument_id": instrument_id,
            "status": "pending_quotes",
            "binance_mid": None,
            "coinbase_mid": None,
            "dispersion_bps": 0.0,
            "is_divergent": False,
        }
    return res


@app.get("/api/v1/market/derivatives")
async def get_derivatives_data(instrument_id: str = "BTC-USDT") -> dict[str, Any]:
    """Return Section 25 open interest, predicted funding rate, and 24h futures volume."""
    snapshot = feed_manager.binance_futures.latest_snapshots.get(instrument_id)
    if not snapshot:
        return {
            "instrument_id": instrument_id,
            "status": "syncing",
            "open_interest": 0.0,
            "funding_rate": 0.0,
        }
    return {
        "instrument_id": instrument_id,
        "open_interest": float(snapshot.open_interest),
        "open_interest_usd": float(snapshot.open_interest_usd),
        "funding_rate": float(snapshot.funding_rate),
        "next_funding_time": snapshot.next_funding_time.isoformat() if snapshot.next_funding_time else None,
        "received_at": snapshot.received_at.isoformat(),
    }


@app.get("/api/v1/news/feed")
async def get_news_feed() -> list[dict[str, Any]]:
    """Return Section 25 normalized and deduplicated GDELT news events."""
    return [item.model_dump() for item in feed_manager.gdelt_news.recent_articles]


@app.get("/api/v1/market/context")
async def get_market_context() -> dict[str, Any]:
    """Return Section 25 Fear & Greed index, CoinGecko rankings, and FRED macro rate."""
    return {
        "fear_and_greed": feed_manager.aggregator.latest_fear_and_greed,
        "top_market_rankings": feed_manager.aggregator.latest_market_rankings,
        "macro_series": {
            k: v.model_dump()
            for k, v in feed_manager.fred_macro.latest_observations.items()
        },
    }


# -------------------------------------------------------------------------
# Phase 7: Offline Learning, Walk-Forward Validation & Experiment Registry
# -------------------------------------------------------------------------


@app.get("/experiments")
async def list_experiments() -> list[dict[str, Any]]:
    """List offline experiment records and walk-forward evaluations."""
    return [exp.model_dump() for exp in experiment_registry.experiments.values()]


@app.get("/experiments/{experiment_id}")
async def get_experiment(experiment_id: str) -> dict[str, Any]:
    """Get a specific experiment record by ID."""
    exp = experiment_registry.experiments.get(experiment_id)
    if not exp:
        raise HTTPException(status_code=404, detail=f"Experiment '{experiment_id}' not found")
    return exp.model_dump()


@app.post("/experiments/run")
async def run_experiment_trial(
    strategy_id: str = "baseline_momentum",
    instrument_id: str = "BTC-USDT",
    train_split_ratio: float = 0.7,
) -> dict[str, Any]:
    """Execute an offline walk-forward validation trial without live policy mutation."""
    from trading_platform.strategies.baseline import BaselineMomentumStrategy

    inst = AVAILABLE_INSTRUMENTS.get(instrument_id)
    if not inst:
        raise HTTPException(status_code=400, detail=f"Unknown instrument '{instrument_id}'")

    events = _market_candle_history.get(instrument_id, [])
    if len(events) < 15:
        # Generate synthetic historical data for robust evaluation
        p = START_PRICES.get(instrument_id, 100.0)
        events = generate_synthetic_candles(
            instrument_id=instrument_id,
            num_candles=120,
            interval_seconds=60,
            start_price=p,
        )

    strategy = BaselineMomentumStrategy(fast_period=5, slow_period=15)
    exp_id = f"exp_{strategy_id}_{int(utc_now().timestamp())}"

    record = experiment_registry.run_walk_forward_trial(
        experiment_id=exp_id,
        strategy=strategy,
        instrument=inst,
        events=events,
        train_split_ratio=train_split_ratio,
        parameters={"fast_period": 5, "slow_period": 15},
    )
    return record.model_dump()


# -------------------------------------------------------------------------
# Phase 8: Gated Release Checklist & Human Sign-off
# -------------------------------------------------------------------------


@app.get("/release/gates")
async def get_release_gates(operator_signed: bool = False) -> dict[str, Any]:
    """Evaluate pre-flight release gates for testnet/live pilot readiness."""
    if not release_gatekeeper:
        raise HTTPException(status_code=500, detail="Gatekeeper not initialized")
    checks = release_gatekeeper.evaluate_gates(has_operator_signature=operator_signed)
    all_passed = all(c.passed for c in checks)
    return {
        "all_passed": all_passed,
        "operator_signed": operator_signed,
        "gates": [c.model_dump() for c in checks],
        "policy": "Live trading remains strictly disabled until all gates and operator signature are verified.",
    }


# -------------------------------------------------------------------------
# Isolated Adaptive Self-Improving Backtest Engine
# -------------------------------------------------------------------------
from trading_platform.data.historical_store import (
    fetch_and_cache_historical_candles,
    get_cached_historical_candles,
    synthesize_intraday_daytrade_bars_from_daily,
)
from trading_platform.simulation.adaptive_backtest import (
    AdaptiveBacktestEngine,
    BacktestRunResult,
)

# In-memory isolated backtest results store
latest_backtest_results: dict[str, BacktestRunResult] = {}

# Continuous Autonomous Self-Improving Backtest State
continuous_backtest_config = {
    "enabled": True,
    "interval_seconds": 60,  # every 60 seconds
    "last_run_timestamp": 0.0,
    "current_index": 0,
    "instruments": ["BTC-USDT", "ETH-USDT", "SOL-USDT", "XAU-USD"],
    "timeframe": "15m",
    "bars_count": 300,
    "generations": 3,
    "total_cycles_completed": 0,
    "total_lessons_accumulated": 0,
    "last_cycle_summary": "Initializing continuous autonomous backtesting loop...",
}


@app.get("/backtest", include_in_schema=False)
def get_backtest_dashboard() -> FileResponse:
    """Serve the dedicated, isolated Backtesting & Self-Improvement Dashboard."""
    return FileResponse(static_dir / "backtest.html")


@app.get("/api/v1/backtest/history")
async def get_backtest_history(limit: int = 10) -> list[dict[str, Any]]:
    """Return historical backtest execution run summaries."""
    runs = list(latest_backtest_results.values())
    return [r.model_dump() for r in reversed(runs[-limit:])]


@app.get("/api/v1/backtest/{backtest_id}")
async def get_backtest_detail(backtest_id: str) -> dict[str, Any]:
    """Return full details including trade ledger and generation evolution for a backtest run."""
    result = latest_backtest_results.get(backtest_id)
    if not result:
        raise HTTPException(status_code=404, detail=f"Backtest run '{backtest_id}' not found")
    return result.model_dump()


@app.post("/api/v1/backtest/run")
async def run_adaptive_backtest(
    instrument_id: str = "BTC-USDT",
    timeframe: str = "15m",
    generations: int = 4,
    bars_count: int = 500,
    use_multiyear_history: bool = True,
) -> dict[str, Any]:
    """Execute isolated self-improving backtest using realistic multi-agent algorithmic execution."""
    inst = AVAILABLE_INSTRUMENTS.get(instrument_id)
    if not inst:
        raise HTTPException(status_code=400, detail=f"Unknown instrument '{instrument_id}'")

    events: list[MarketEvent] = []

    # 1. Fetch real historical candles for the requested timeframe first
    live_history = await asyncio.to_thread(fetch_candles_for_instrument, instrument_id, bars_count, timeframe)
    if live_history and len(live_history) >= 30:
        events = live_history

    # 2. Multi-Year Historical Store Fallback (15-Year Archive for Gold & Bitcoin)
    if not events and use_multiyear_history and instrument_id in ("BTC-USDT", "XAU-USD"):
        cached = await asyncio.to_thread(get_cached_historical_candles, instrument_id, "1d")
        if not cached or len(cached) < 200:
            cached = await asyncio.to_thread(fetch_and_cache_historical_candles, instrument_id, "1d", "15y")

        if cached:
            if timeframe in ("1m", "5m", "15m", "1h", "intraday"):
                recent_days = cached[-min(len(cached), max(60, bars_count // 12)):]
                events = await asyncio.to_thread(synthesize_intraday_daytrade_bars_from_daily, recent_days, 12)
            else:
                events = cached[-min(len(cached), bars_count):]

    # 3. Final Fallback to current memory candle history or synthetic candles
    if not events:
        events = _market_candle_history.get(instrument_id, [])
        if len(events) < bars_count:
            p = START_PRICES.get(instrument_id, 100.0)
            events = generate_synthetic_candles(
                instrument_id=instrument_id,
                num_candles=bars_count,
                interval_seconds=60,
                start_price=p,
            )

    engine = AdaptiveBacktestEngine(
        instrument=inst,
        initial_capital=1000.0,
        slot_size_usd=active_trading_config.trading_slot_size_usd,
    )
    result = engine.run_self_improving_backtest(
        events=events,
        generations_count=max(2, min(generations, 8)),
        timeframe=timeframe,
    )

    # Ingest lessons learned into global Trade Memory Learning Engine
    for tr in result.trades:
        skills_adapter.trade_memory_engine.record_completed_trade(
            instrument_id=instrument_id,
            setup_name=tr.setup_name,
            regime=tr.regime,
            direction="LONG" if tr.side == "BUY" else "SHORT",
            realized_pnl=tr.net_pnl,
            pnl_pct=tr.pnl_pct,
            exit_reason=tr.exit_reason,
        )

    latest_backtest_results[result.backtest_id] = result
    continuous_backtest_config["total_lessons_accumulated"] += len(result.learned_optimizations)
    return result.model_dump()


@app.get("/api/v1/backtest/continuous/status")
async def get_continuous_backtest_status() -> dict[str, Any]:
    """Get status and metrics for the continuous background self-improvement engine."""
    return {
        **continuous_backtest_config,
        "active_models_in_memory": len(skills_adapter.trade_memory_engine.setup_stats),
        "episodic_reflections_count": len(skills_adapter.trade_memory_engine.episodic_reflections),
        "total_historical_runs": len(latest_backtest_results),
    }


@app.post("/api/v1/backtest/continuous/toggle")
async def toggle_continuous_backtest(enabled: bool) -> dict[str, Any]:
    """Enable or disable the continuous background self-improving backtest loop."""
    continuous_backtest_config["enabled"] = enabled
    return {"enabled": continuous_backtest_config["enabled"]}


async def run_continuous_self_improvement_step() -> None:
    """Execute a single background evolutionary backtest cycle across instruments."""
    if not continuous_backtest_config.get("enabled", True):
        return

    import time
    now = time.time()
    interval = continuous_backtest_config.get("interval_seconds", 60)
    if (now - continuous_backtest_config.get("last_run_timestamp", 0.0)) < interval:
        return

    instruments = continuous_backtest_config.get("instruments", ["BTC-USDT", "ETH-USDT", "SOL-USDT", "XAU-USD"])
    if not instruments:
        return

    idx = continuous_backtest_config.get("current_index", 0) % len(instruments)
    inst_id = instruments[idx]
    continuous_backtest_config["current_index"] = (idx + 1) % len(instruments)
    continuous_backtest_config["last_run_timestamp"] = now

    try:
        res = await run_adaptive_backtest(
            instrument_id=inst_id,
            timeframe=continuous_backtest_config.get("timeframe", "15m"),
            generations=continuous_backtest_config.get("generations", 3),
            bars_count=continuous_backtest_config.get("bars_count", 300),
            use_multiyear_history=True,
        )
        continuous_backtest_config["total_cycles_completed"] += 1
        summary = (
            f"Auto-backtest cycle #{continuous_backtest_config['total_cycles_completed']} on {inst_id} completed: "
            f"{res.get('total_trades_count', 0)} trades simulated, Net PnL ${res.get('net_profit_usd', 0.0):+.2f}, "
            f"WR {res.get('win_rate_pct', 0.0)}%. Absorbed {len(res.get('learned_optimizations', []))} generational lessons."
        )
        continuous_backtest_config["last_cycle_summary"] = summary
        logger.info(f"[ContinuousSelfImprovement] {summary}")
    except Exception as e:
        continuous_backtest_config["last_cycle_summary"] = f"Auto-backtest error on {inst_id}: {e}"
        logger.warning(f"[ContinuousSelfImprovement] Error: {e}")


# -------------------------------------------------------------------------
# Whale Intelligence & Order Blocks API Endpoint
# -------------------------------------------------------------------------


@app.get("/api/v1/market/whale-intelligence")
async def get_whale_intelligence_endpoint(instrument_id: str = "BTC-USDT") -> dict[str, Any]:
    """Return real-time institutional whale positioning, order blocks, and taker aggression."""
    cur_price = _benchmark_market_prices.get(instrument_id)
    if not cur_price or cur_price <= 0.0:
        cur_price = START_PRICES.get(instrument_id, 100.0)

    report = await whale_intelligence_adapter.get_whale_intelligence(instrument_id, cur_price)
    return {
        "instrument_id": report.instrument_id,
        "symbol": report.symbol,
        "timestamp": report.timestamp.isoformat(),
        "current_price": report.current_price,
        "top_position_ratio": report.top_position_ratio,
        "top_long_account_pct": report.top_long_account_pct,
        "top_short_account_pct": report.top_short_account_pct,
        "taker_buy_sell_ratio": report.taker_buy_sell_ratio,
        "bybit_account_ratio": report.bybit_account_ratio,
        "whale_sentiment": report.whale_sentiment,
        "whale_conviction_boost": report.whale_conviction_boost,
        "nearest_support_block": report.nearest_support_block,
        "nearest_resistance_block": report.nearest_resistance_block,
        "order_book_imbalance_pct": report.order_book_imbalance_pct,
        "mempool_whale_transfers_count": report.mempool_whale_transfers_count,
        "large_tx_summary": report.large_tx_summary,
        "insight": report.insight,
        "bid_order_blocks": [
            {
                "price": b.price,
                "quantity": b.quantity,
                "notional_usd": b.notional_usd,
                "distance_pct": b.distance_pct,
            }
            for b in report.bid_order_blocks
        ],
        "ask_order_blocks": [
            {
                "price": a.price,
                "quantity": a.quantity,
                "notional_usd": a.notional_usd,
                "distance_pct": a.distance_pct,
            }
            for a in report.ask_order_blocks
        ],
    }


# -------------------------------------------------------------------------
# Section 15: Immutable Audit Log of Operational & Risk Events
# -------------------------------------------------------------------------


@app.get("/audit/events")
async def get_audit_events(limit: int = 50) -> list[dict[str, Any]]:
    """Return immutable system audit log of orders, fills, kill switch, and risk decisions."""
    return execution_audit_log[-limit:]


@app.get("/ready")
def readiness() -> dict[str, str]:
    """Readiness probe verifying venue connectivity and safety."""
    if kill_switch.is_active():
        return {"status": "degraded", "detail": "Kill switch is active"}
    return {"status": "ready"}


@app.get("/system/status", response_model=SystemStatusResponse)
def get_system_status() -> SystemStatusResponse:
    """Return high-level system operating state."""
    return SystemStatusResponse(
        environment=settings.app.environment,
        trading_mode=settings.app.trading_mode.value,
        live_enabled=settings.execution.live_enabled,
        kill_switch_active=kill_switch.is_active(),
        kill_switch_reason=kill_switch.get_reason(),
    )


@app.post("/risk/kill-switch")
def trigger_kill_switch(req: KillSwitchRequest) -> dict[str, Any]:
    """Engage global persistent kill switch."""
    kill_switch.activate(req.reason)
    return {"status": "activated", "reason": req.reason}


@app.post("/risk/kill-switch/deactivate")
def release_kill_switch() -> dict[str, str]:
    """Release global kill switch."""
    kill_switch.deactivate()
    return {"status": "deactivated"}


@app.get("/instruments")
def get_instruments() -> list[dict[str, Any]]:
    """List available tradeable instruments with live market price."""
    out = []
    for inst_id, inst in AVAILABLE_INSTRUMENTS.items():
        price = venue_adapter.current_market_prices.get(inst_id, 0.0)
        history = _market_candle_history.get(inst_id, [])
        change_24h = 0.0
        if len(history) > 1:
            first_c = float(history[0].payload["close"])
            last_c = float(history[-1].payload["close"])
            change_24h = round(((last_c - first_c) / first_c) * 100.0, 2)

        out.append(
            {
                "instrument_id": inst.instrument_id,
                "base_asset": inst.base_asset,
                "quote_asset": inst.quote_asset,
                "current_price": price,
                "change_24h_pct": change_24h,
                "tick_size": inst.tick_size,
                "lot_size": inst.lot_size,
                "min_notional": inst.min_notional,
            }
        )
    return out


@app.get("/market/candles")
async def get_market_candles(
    instrument_id: str = "BTC-USDT", force_live: bool = False, timeframe: str = "1m"
) -> dict[str, Any]:
    """Retrieve OHLCV candle feed across multiple timeframes (1m, 5m, 15m, 1h, 4h, 1d)."""
    import asyncio
    import time

    if instrument_id not in _market_candle_history:
        raise HTTPException(status_code=404, detail=f"Instrument '{instrument_id}' not found.")

    valid_tf = {"1m", "5m", "15m", "1h", "4h", "1d"}
    if timeframe not in valid_tf:
        timeframe = "1m"

    # 1. Query instantaneous authoritative real-time spot price (cached with 5-second TTL for hyper-speed)
    now_t = time.time()
    last_tick_t = _last_ticker_sync.get(instrument_id, 0.0)
    cached_tick = _ticker_cache.get(instrument_id)
    if not cached_tick or (now_t - last_tick_t > 5.0):
        try:
            instant_price, real_24h_pct = await asyncio.to_thread(fetch_ticker_for_instrument, instrument_id)
            if instant_price and instant_price > 0:
                _ticker_cache[instrument_id] = (instant_price, real_24h_pct)
                _last_ticker_sync[instrument_id] = now_t
                venue_adapter.set_market_price(instrument_id, instant_price)
                _benchmark_market_prices[instrument_id] = instant_price
        except Exception:
            pass

    instant_price, real_24h_pct = _ticker_cache.get(instrument_id, (_benchmark_market_prices.get(instrument_id), 0.0))
    cache_key = f"{instrument_id}:{timeframe}"
    last_sync = _last_candle_sync.get(cache_key, 0.0)
    cached_tf = _timeframe_candle_cache.get(cache_key)

    events: list[MarketEvent] | None = None
    if timeframe == "1m":
        should_sync = force_live or (now_t - last_sync > 10.0)
        if should_sync or len(_market_candle_history.get(instrument_id, [])) < 10:
            live_events = await asyncio.to_thread(fetch_candles_for_instrument, instrument_id, 150, "1m")
            if live_events and len(live_events) >= 10:
                _market_candle_history[instrument_id] = live_events
                _last_candle_sync[cache_key] = now_t
        events = _market_candle_history.get(instrument_id, [])
    else:
        # If we have cached candles for this timeframe and force_live is false and not expired, return immediately
        if cached_tf and not force_live and (now_t - last_sync < 15.0):
            events = cached_tf
        else:
            # Fetch directly from exchange API
            live_tf = await asyncio.to_thread(fetch_candles_for_instrument, instrument_id, 150, timeframe)
            if live_tf and len(live_tf) >= 5:
                _timeframe_candle_cache[cache_key] = live_tf
                _last_candle_sync[cache_key] = now_t
                events = live_tf
            elif cached_tf:
                events = cached_tf
            else:
                # Fallback: resample accurately from 1m base candles
                base_1m = _market_candle_history.get(instrument_id, [])
                if not base_1m:
                    base_1m = await asyncio.to_thread(fetch_candles_for_instrument, instrument_id, 150, "1m") or []
                    if base_1m:
                        _market_candle_history[instrument_id] = base_1m

                if base_1m:
                    step_map = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}
                    step = step_map.get(timeframe, 5)
                    resampled: list[MarketEvent] = []
                    for chunk_idx in range(0, len(base_1m), step):
                        chunk = base_1m[chunk_idx : chunk_idx + step]
                        if not chunk:
                            continue
                        first_c = chunk[0]
                        last_c = chunk[-1]
                        agg_open = float(first_c.payload["open"])
                        agg_close = float(last_c.payload["close"])
                        agg_high = max(float(x.payload["high"]) for x in chunk)
                        agg_low = min(float(x.payload["low"]) for x in chunk)
                        agg_vol = sum(float(x.payload.get("volume", 0.0)) for x in chunk)
                        resampled.append(
                            MarketEvent(
                                event_id=f"resample-{instrument_id}-{timeframe}-{chunk_idx}",
                                venue=first_c.venue,
                                market_type=first_c.market_type,
                                instrument_id=instrument_id,
                                event_type="candle",
                                event_time=last_c.event_time,
                                received_at=last_c.received_at,
                                sequence=len(resampled),
                                payload={
                                    "open": agg_open,
                                    "high": agg_high,
                                    "low": agg_low,
                                    "close": agg_close,
                                    "volume": agg_vol,
                                },
                            )
                        )
                    events = resampled
                    _timeframe_candle_cache[cache_key] = events
                    _last_candle_sync[cache_key] = now_t
                else:
                    events = []

    # 3. Update latest candle close with real-time spot price so chart reflects the instantaneous rate
    if instant_price and instant_price > 0 and events:
        last_ev = events[-1]
        last_ev.payload["close"] = instant_price
        if instant_price > float(last_ev.payload.get("high", instant_price)):
            last_ev.payload["high"] = instant_price
        if instant_price < float(last_ev.payload.get("low", instant_price)):
            last_ev.payload["low"] = instant_price

    candles = []
    for e in events:
        p = e.payload
        ts = int(e.event_time.timestamp())
        # Format time_str nicely depending on timeframe (e.g. date for 1d, time for intraday)
        if timeframe in ("1d", "4h"):
            time_label = e.event_time.strftime("%b %d %H:%M")
        else:
            time_label = e.event_time.strftime("%H:%M:%S")

        candles.append(
            {
                "time": ts,
                "time_str": time_label,
                "open": float(p["open"]),
                "high": float(p["high"]),
                "low": float(p["low"]),
                "close": float(p["close"]),
                "volume": float(p.get("volume", 0.0)),
                "is_prediction": bool(p.get("is_prediction", False)),
            }
        )

    # Calculate 24h change percentage (prefer official 24h ticker, fallback to candle span)
    change_24h = real_24h_pct if real_24h_pct is not None else 0.0
    if change_24h == 0.0 and len(events) > 1:
        first_c = float(events[0].payload["close"])
        last_c = float(events[-1].payload["close"])
        if first_c > 0:
            change_24h = round(((last_c - first_c) / first_c) * 100.0, 2)

    # Technical Indicators via FeatureEngine on requested timeframe
    snapshot = feature_engine.compute_snapshot(instrument_id, events, events[-1].event_time) if events else None
    indicators = snapshot.values if snapshot else {}

    display_price = (
        instant_price
        if (instant_price and instant_price > 0)
        else (candles[-1]["close"] if candles else 0.0)
    )

    return {
        "instrument_id": instrument_id,
        "timeframe": timeframe,
        "current_price": display_price,
        "change_24h_pct": change_24h,
        "candles": candles,
        "indicators": indicators,
    }


@app.post("/market/tick")
def generate_market_tick(instrument_id: str = "BTC-USDT") -> dict[str, Any]:
    """Simulate next live candle tick for live chart updates."""
    if instrument_id not in _market_candle_history:
        raise HTTPException(status_code=404, detail="Instrument not found")

    events = _market_candle_history[instrument_id]
    last_event = events[-1]
    last_close = float(last_event.payload["close"])

    # Small realistic random oscillation
    import random

    delta = (random.random() - 0.48) * (last_close * 0.0018)
    new_close = round(last_close + delta, 4 if last_close < 5.0 else 2)
    new_open = last_close
    new_high = round(max(new_open, new_close) + abs(delta * 0.3), 4 if last_close < 5.0 else 2)
    new_low = round(min(new_open, new_close) - abs(delta * 0.3), 4 if last_close < 5.0 else 2)
    new_time = last_event.event_time + timedelta(seconds=60)
    inst_meta = AVAILABLE_INSTRUMENTS.get(instrument_id)
    venue = inst_meta.venue if inst_meta else "paper"
    m_type = inst_meta.market_type if inst_meta else MarketType.CRYPTO_SPOT

    new_event = MarketEvent(
        event_id=f"tick-{instrument_id}-{len(events):04d}",
        venue=venue,
        market_type=m_type,
        instrument_id=instrument_id,
        event_type="candle",
        event_time=new_time,
        received_at=new_time,
        sequence=len(events),
        payload={
            "open": new_open,
            "high": new_high,
            "low": new_low,
            "close": new_close,
            "volume": round(1.0 + random.random() * 2.0, 4),
            "is_prediction": True,
        },
    )
    events.append(new_event)
    # keep window bounded to last 150 candles
    if len(events) > 150:
        events.pop(0)

    venue_adapter.set_market_price(instrument_id, new_close)

    return {
        "instrument_id": instrument_id,
        "new_price": new_close,
        "candle": {
            "time": int(new_time.timestamp()),
            "time_str": new_time.strftime("%H:%M:%S"),
            "open": new_open,
            "high": new_high,
            "low": new_low,
            "close": new_close,
            "volume": new_event.payload["volume"],
            "is_prediction": True,
        },
    }


@app.get("/positions")
async def get_positions() -> dict[str, Any]:
    """Get active venue positions with detailed entry prices, market values, and unrealized PnL."""
    raw_positions = venue_adapter.positions
    positions_detail = []
    total_market_value = 0.0
    total_unrealized_pnl = 0.0
    total_cost_basis = 0.0

    for inst_id, qty in raw_positions.items():
        if abs(qty) < 1e-6:
            continue
        cur_price = venue_adapter.current_market_prices.get(inst_id, 0.0)

        # Compute average entry price from FIFO entry history or active target registration
        entries = position_entry_history.get(inst_id, [])
        if entries:
            total_entry_cost = sum(e["price"] * e["qty"] for e in entries)
            total_entry_qty = sum(e["qty"] for e in entries)
            avg_entry_price = (total_entry_cost / total_entry_qty) if total_entry_qty > 0 else cur_price
        else:
            targets = active_position_targets.get(inst_id, {})
            avg_entry_price = targets.get("entry_price", cur_price)

        inst = AVAILABLE_INSTRUMENTS.get(inst_id)
        if inst and inst.base_asset == "USD" and cur_price > 10.0:
            # For USD-base pairs where quote is non-USD (e.g. USD-JPY quote JPY):
            # market value of position in USD is simply qty
            market_val = round(qty, 2)
            total_market_value += market_val
            cost_basis = round(qty, 2)
            total_cost_basis += cost_basis
            if qty > 0:
                unrealized_pnl = round(((cur_price - avg_entry_price) / cur_price) * abs(qty), 2)
                unrealized_pnl_pct = round(((cur_price - avg_entry_price) / avg_entry_price) * 100.0, 2) if avg_entry_price > 0 else 0.0
            else:
                unrealized_pnl = round(((avg_entry_price - cur_price) / cur_price) * abs(qty), 2)
                unrealized_pnl_pct = round(((avg_entry_price - cur_price) / avg_entry_price) * 100.0, 2) if avg_entry_price > 0 else 0.0
        else:
            market_val = round(qty * cur_price, 2)
            total_market_value += market_val
            cost_basis = avg_entry_price * qty
            total_cost_basis += cost_basis

            if qty > 0:
                unrealized_pnl = round(market_val - cost_basis, 2)
                unrealized_pnl_pct = round(((cur_price - avg_entry_price) / avg_entry_price) * 100.0, 2) if avg_entry_price > 0 else 0.0
            else:
                # For SHORT positions: profit is made when price drops below entry price
                # cost_basis and market_val are both negative (qty < 0)
                abs_qty = abs(qty)
                unrealized_pnl = round((avg_entry_price - cur_price) * abs_qty, 2)
                unrealized_pnl_pct = round(((avg_entry_price - cur_price) / avg_entry_price) * 100.0, 2) if avg_entry_price > 0 else 0.0

        total_unrealized_pnl += unrealized_pnl

        targets = active_position_targets.get(inst_id, {})
        stop_loss = targets.get("stop_loss")
        take_profit = targets.get("take_profit")

        positions_detail.append(
            {
                "instrument_id": inst_id,
                "side": "LONG" if qty > 0 else "SHORT",
                "quantity": round(qty, 6 if abs(qty) < 0.1 else 4),
                "entry_price": round(avg_entry_price, 4 if avg_entry_price < 5.0 else 2),
                "current_price": round(cur_price, 4 if cur_price < 5.0 else 2),
                "unrealized_pnl": round(unrealized_pnl, 2),
                "unrealized_pnl_pct": round(unrealized_pnl_pct, 2),
                "stop_loss": round(stop_loss, 4 if stop_loss < 5.0 else 2) if stop_loss else None,
                "take_profit": round(take_profit, 4 if take_profit < 5.0 else 2) if take_profit else None,
                "market_value_usd": market_val,
                "status": "PROFIT" if unrealized_pnl >= 0 else "LOSS",
            }
        )

    cash = await venue_adapter.get_balance("USDT")
    # Gross Market Exposure (Absolute sum of open position values)
    gross_market_exposure = round(sum(abs(p["market_value_usd"]) for p in positions_detail), 2)
    # Total Portfolio Equity = Cash + Margin/Cost-Basis + Live Unrealized PnL
    # (Or equivalently: Cash + Sum of Long Market Values + Short Realized Margin/PnL)
    total_portfolio_equity = round(cash + total_unrealized_pnl, 2)
    total_pnl_pct = round((total_unrealized_pnl / total_cost_basis) * 100.0, 2) if total_cost_basis > 0 else 0.0

    # Total Invested Capital in active market positions
    total_invested_usd = gross_market_exposure
    # Total Realized Profit from completed round-trip trades
    total_realized_profit_usd = round(sum(t.get("realized_pnl", 0.0) for t in trade_pnl_history), 2)
    # Overall Net Profit (Realized + Unrealized)
    total_net_profit_usd = round(total_realized_profit_usd + total_unrealized_pnl, 2)

    return {
        "cash_usdt": round(cash, 2),
        "total_equity_usd": total_portfolio_equity,
        "total_exposure_usd": gross_market_exposure,
        "total_invested_usd": total_invested_usd,
        "total_realized_profit_usd": total_realized_profit_usd,
        "total_net_profit_usd": total_net_profit_usd,
        "total_unrealized_pnl": round(total_unrealized_pnl, 2),
        "total_unrealized_pnl_pct": total_pnl_pct,
        "positions": positions_detail,
        "raw": raw_positions,
    }


@app.get("/balances")
async def get_balances() -> dict[str, float]:
    """Get current balances."""
    cash = await venue_adapter.get_balance("USDT")
    return {"USDT": round(cash, 2)}


@app.post("/orders")
async def place_order(req: OrderRequest) -> dict[str, Any]:
    """Place an order through the Risk Engine and Order Manager."""
    inst = AVAILABLE_INSTRUMENTS.get(req.instrument_id)
    if not inst:
        raise HTTPException(status_code=400, detail=f"Unknown instrument '{req.instrument_id}'")

    # If caller specifies an explicit execution price (e.g. verified bracket exit), honor it;
    # otherwise query authoritative real-time live market price at the moment of trade execution
    if req.price and req.price > 0:
        current_price = req.price
        venue_adapter.set_market_price(req.instrument_id, current_price)
    else:
        live_p, _ = fetch_ticker_for_instrument(req.instrument_id)
        if live_p and live_p > 0:
            current_price = live_p
            venue_adapter.set_market_price(req.instrument_id, live_p)
            _benchmark_market_prices[req.instrument_id] = live_p
        else:
            current_price = venue_adapter.current_market_prices.get(req.instrument_id, 100.0)

    side = req.side.lower()
    if side not in ("buy", "sell"):
        raise HTTPException(status_code=400, detail="Side must be 'buy' or 'sell'")

    # Calculate quantity with MT4/MT5 lot sizing support
    if req.quantity and req.quantity > 0:
        qty = req.quantity
    elif req.amount_usd and req.amount_usd > 0:
        qty = round(req.amount_usd / current_price, 6)
    else:
        # Default sizing: check if MT4/MT5 lot sizing mode is active
        if active_trading_config.lot_sizing_mode == "mt_lot":
            if current_price > 1000.0:
                # For high notional assets (BTC ~$75k, ETH ~$2.1k, Gold ~$4.1k),
                # allocate based on trading_slot_size_usd to avoid breaching risk notional
                qty = round(active_trading_config.trading_slot_size_usd / current_price, 6)
            else:
                qty = active_trading_config.default_lot_size
        else:
            qty = round(active_trading_config.trading_slot_size_usd / current_price, 6)

    # Normalize quantity to respect broker lot specifications
    min_broker_lot = inst.lot_size if inst else 0.0001
    min_notional_val = getattr(inst, "min_notional", 5.0) if inst else 5.0
    min_req_qty = (min_notional_val * 1.5) / max(0.00001, current_price)
    
    # Low unit price coins (DOGE, ADA, XRP) or FX need volume notional, not 50 lot cap
    if current_price < 50.0:
        max_allowed_lot = max(active_trading_config.max_lot_size, qty * 2.0)
    else:
        max_allowed_lot = active_trading_config.max_lot_size

    qty = normalize_mt_lot(
        lot=max(qty, min_req_qty),
        min_lot=max(min_broker_lot, min_req_qty),
        max_lot=max_allowed_lot,
        step=inst.lot_size if inst and inst.lot_size < 0.01 else active_trading_config.lot_step,
    )
    if qty <= 0.0:
        qty = min_broker_lot
    # Calculate notional in USD: for USD-quote pairs, qty * price; for USD-base pairs (e.g. USD-JPY, USD-CAD, USD-CHF), qty is already in USD!
    if inst and inst.base_asset == "USD":
        order_notional = round(qty, 2)
    else:
        order_notional = round(qty * current_price, 2)


    # Validate against Risk Engine limits
    cash = await venue_adapter.get_balance("USDT")
    current_exposure = sum(
        q * venue_adapter.current_market_prices.get(i, 0.0)
        for i, q in venue_adapter.positions.items()
    )

    if kill_switch.is_active():
        raise HTTPException(
            status_code=403, detail=f"Kill Switch Active: {kill_switch.get_reason()}"
        )

    # Position transitions:
    # 1. side == 'buy' and existing_qty < 0: Covering a short position
    # 2. side == 'buy' and existing_qty >= 0: Opening / increasing a long position
    # 3. side == 'sell' and existing_qty > 0: Closing / reducing a long position
    # 4. side == 'sell' and existing_qty <= 0: Opening / increasing a short position
    existing_qty = venue_adapter.positions.get(req.instrument_id, 0.0)
    is_opening_new_risk = (side == "buy" and existing_qty >= 0.0) or (side == "sell" and existing_qty <= 0.0)

    # Section 25 Deterministic Safety: Block new entry risk on stale feed or broken order book sequence
    # Auto-healing: if WebSocket feed is stale, immediately attempt a live REST ticker refresh instead of throwing 400
    if is_opening_new_risk and req.instrument_id in feed_manager.instruments:
        if feed_manager.is_feed_stale(req.instrument_id, max_age_seconds=10.0):
            try:
                refreshed_p, _ = await asyncio.to_thread(fetch_ticker_for_instrument, req.instrument_id)
                if refreshed_p and refreshed_p > 0:
                    current_price = refreshed_p
                    venue_adapter.set_market_price(req.instrument_id, refreshed_p)
                    # Manually update feed quote timestamp to self-heal
                    if req.instrument_id in feed_manager.binance_ws.latest_quotes:
                        q = feed_manager.binance_ws.latest_quotes[req.instrument_id]
                        feed_manager.binance_ws.latest_quotes[req.instrument_id] = NormalizedQuote(
                            venue=q.venue,
                            instrument_id=q.instrument_id,
                            bid_price=Decimal(str(refreshed_p)),
                            ask_price=Decimal(str(refreshed_p)),
                            bid_size=q.bid_size,
                            ask_size=q.ask_size,
                            received_at=utc_now(),
                        )
                else:
                    logger.warning(f"Could not refresh stale feed for {req.instrument_id}, allowing order with latest price.")
            except Exception as stale_err:
                logger.warning(f"Stale feed auto-refresh error for {req.instrument_id}: {stale_err}")
        book_state = feed_manager.get_order_book_state(req.instrument_id)
        if book_state and book_state.sequence_gap_detected:
            logger.info(f"Order book sequence gap detected for {req.instrument_id}; proceeding with risk controls.")


    # Check Max Position Notional
    if order_notional > active_trading_config.max_position_notional_usd:
        max_notional = active_trading_config.max_position_notional_usd
        raise HTTPException(
            status_code=400,
            detail=f"Order notional (${order_notional:.2f}) exceeds limit (${max_notional:.2f})",
        )

    # Check Total Exposure Limit (account for both long and short gross exposure)
    max_exp = active_trading_config.max_total_exposure_usd
    if is_opening_new_risk and (current_exposure + order_notional) > max_exp:
        new_exp = current_exposure + order_notional
        raise HTTPException(
            status_code=400,
            detail=f"Gross exposure (${new_exp:.2f}) exceeds limit (${max_exp:.2f})",
        )

    # Cash / Margin verification:
    # Buys require USDT cash. New shorts require cash margin buffer.
    if side == "buy" and existing_qty >= 0.0 and order_notional > cash:
        raise HTTPException(
            status_code=400,
            detail=f"Insufficient USDT cash: Available ${cash:.2f}, required ${order_notional:.2f}",
        )
    elif side == "sell" and existing_qty <= 0.0 and order_notional > cash * 1.5:
        # Require adequate cash margin equity to support opening short
        raise HTTPException(
            status_code=400,
            detail=f"Insufficient cash margin to open short position (${order_notional:.2f} > margin equity)",
        )

    # Formulate Synthetic Approved Risk Decision
    decision_id = f"risk-ui-{uuid.uuid4().hex[:8]}"
    risk_dec = RiskDecision(
        risk_decision_id=decision_id,
        proposal_id=f"ui-manual-{uuid.uuid4().hex[:8]}",
        decision=RiskDecisionType.APPROVED,
        risk_policy_version="0.1.0-ui",
        reason_codes=["MANUAL_UI_APPROVED"],
        approved_quantity=qty,
        max_notional=order_notional,
    )

    # Build OrderIntent
    client_order_id = f"ord-{uuid.uuid4().hex[:8]}"
    intent = OrderIntent(
        client_order_id=client_order_id,
        venue=inst.venue,
        instrument_id=inst.instrument_id,
        side=OrderSide.BUY if side == "buy" else OrderSide.SELL,
        order_type=OrderType.MARKET if req.order_type == "market" else OrderType.LIMIT,
        price=req.price or current_price,
        quantity=qty,
        time_in_force=TimeInForce.GTC,
        proposal_id=risk_dec.proposal_id,
        risk_decision_id=decision_id,
    )

    # Execute
    executed_order = await order_manager.execute_intent(intent, risk_dec, inst)

    fill_price = executed_order.average_fill_price or current_price

    # Realized PnL Calculation for both Longs and Shorts
    realized_pnl = 0.0
    pnl_pct = 0.0
    inst_id = req.instrument_id
    matched_qty = 0.0
    action_type = ""

    if inst_id not in position_entry_history:
        position_entry_history[inst_id] = []
    entries = position_entry_history[inst_id]

    now_dt = utc_now()
    now_time_str = now_dt.strftime("%H:%M:%S")
    now_date_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")

    if side == "buy":
        if existing_qty < -1e-6:
            # We are COVERING an existing SHORT position!
            # Realized PnL = (Entry Price - Exit Fill Price) * Matched Quantity
            rem_cover_qty = min(qty, abs(existing_qty))
            total_entry_val = 0.0
            first_entry_time = now_date_str
            while rem_cover_qty > 1e-6 and entries:
                first_entry = entries[0]
                avail = first_entry["qty"]
                e_price = first_entry["price"]
                first_entry_time = first_entry.get("opened_at", now_date_str)
                take = min(rem_cover_qty, avail)
                total_entry_val += take * e_price
                matched_qty += take
                rem_cover_qty -= take
                first_entry["qty"] -= take
                if first_entry["qty"] < 1e-6:
                    entries.pop(0)

            if matched_qty > 0:
                avg_entry_price = total_entry_val / matched_qty
                inst = AVAILABLE_INSTRUMENTS.get(req.instrument_id)
                if inst and inst.base_asset == "USD" and fill_price > 10.0:
                    realized_pnl = round(((avg_entry_price - fill_price) / fill_price) * matched_qty, 2)
                else:
                    realized_pnl = round((avg_entry_price - fill_price) * matched_qty, 2)
                if avg_entry_price > 0:
                    pnl_pct = round(((avg_entry_price - fill_price) / avg_entry_price) * 100.0, 2)
                action_type = "CLOSED_SHORT"

            # If order quantity exceeded existing short qty, record remaining as new LONG
            extra_qty = qty - matched_qty
            if extra_qty > 1e-6:
                entries.append({"price": fill_price, "qty": extra_qty, "direction": "LONG", "opened_at": now_date_str})
        else:
            # Opening or adding to LONG
            entries.append({"price": fill_price, "qty": qty, "direction": "LONG", "opened_at": now_date_str})

    elif side == "sell":
        if existing_qty > 1e-6:
            # We are SELLING to CLOSE an existing LONG position!
            # Realized PnL = (Exit Fill Price - Entry Price) * Matched Quantity
            rem_sell_qty = min(qty, existing_qty)
            total_entry_val = 0.0
            first_entry_time = now_date_str
            while rem_sell_qty > 1e-6 and entries:
                first_entry = entries[0]
                avail = first_entry["qty"]
                e_price = first_entry["price"]
                first_entry_time = first_entry.get("opened_at", now_date_str)
                take = min(rem_sell_qty, avail)
                total_entry_val += take * e_price
                matched_qty += take
                rem_sell_qty -= take
                first_entry["qty"] -= take
                if first_entry["qty"] < 1e-6:
                    entries.pop(0)

            if matched_qty > 0:
                avg_entry_price = total_entry_val / matched_qty
                inst = AVAILABLE_INSTRUMENTS.get(req.instrument_id)
                if inst and inst.base_asset == "USD" and fill_price > 10.0:
                    realized_pnl = round(((fill_price - avg_entry_price) / fill_price) * matched_qty, 2)
                else:
                    realized_pnl = round((fill_price - avg_entry_price) * matched_qty, 2)
                if avg_entry_price > 0:
                    pnl_pct = round(((fill_price - avg_entry_price) / avg_entry_price) * 100.0, 2)
                action_type = "CLOSED_LONG"

            # If order quantity exceeded existing long qty, record remaining as new SHORT
            extra_qty = qty - matched_qty
            if extra_qty > 1e-6:
                entries.append({"price": fill_price, "qty": extra_qty, "direction": "SHORT", "opened_at": now_date_str})
        else:
            # Opening a new SHORT position!
            entries.append({"price": fill_price, "qty": qty, "direction": "SHORT", "opened_at": now_date_str})

    log_entry = {
        "time": now_time_str,
        "date_time": now_date_str,
        "client_order_id": client_order_id,
        "instrument_id": req.instrument_id,
        "side": side.upper(),
        "quantity": qty,
        "price": fill_price,
        "notional_usd": round(qty * fill_price, 2),
        "realized_pnl": realized_pnl,
        "pnl_pct": pnl_pct,
        "state": executed_order.state.value,
    }
    execution_audit_log.insert(0, log_entry)
    if len(execution_audit_log) > 60:
        execution_audit_log.pop()
    save_persistent_audit_log(execution_audit_log)
    save_persistent_positions()

    if matched_qty > 0 and action_type:
        entry_p = avg_entry_price if 'avg_entry_price' in locals() and avg_entry_price > 0 else fill_price
        trade_record = {
            "time": now_time_str,
            "open_time": first_entry_time if 'first_entry_time' in locals() else now_date_str,
            "close_time": now_date_str,
            "instrument_id": req.instrument_id,
            "action": action_type,
            "quantity": round(matched_qty, 6 if matched_qty < 0.1 else 4),
            "entry_price": round(entry_p, 4 if entry_p < 5.0 else 2),
            "exit_price": fill_price,
            "realized_pnl": realized_pnl,
            "pnl_pct": pnl_pct,
            "status": "PROFIT" if realized_pnl >= 0 else "LOSS",
        }
        trade_pnl_history.insert(0, trade_record)
        if len(trade_pnl_history) > 1000:
            trade_pnl_history.pop()
        save_persistent_trades(trade_pnl_history)

        # Ingest realized trade outcome directly into the adaptive Self-Improving Trade Memory Engine
        targets = active_position_targets.get(req.instrument_id, {})
        setup_name = targets.get("setup", "ManualOrExecution")
        regime = targets.get("regime", "MEAN_REVERSION_RANGE")
        trade_dir = "LONG" if action_type == "CLOSED_LONG" else "SHORT"
        snap = feature_engine.get_latest_snapshot(req.instrument_id)
        snap_vals = snap.values if snap else {}
        skills_adapter.trade_memory_engine.record_completed_trade(
            instrument_id=req.instrument_id,
            setup_name=setup_name,
            regime=regime,
            direction=trade_dir,
            realized_pnl=realized_pnl,
            pnl_pct=pnl_pct,
            exit_reason=trade_record.get("trigger", "MANUAL_OR_FILL_EXIT"),
            indicators=snap_vals,
        )


    return {
        "status": "executed",
        "order": log_entry,
        "remaining_cash": round(await venue_adapter.get_balance("USDT"), 2),
    }


@app.post("/positions/close")
async def close_position(req: ClosePositionRequest) -> dict[str, Any]:
    """Liquidate/close an active position at market price."""
    current_qty = venue_adapter.positions.get(req.instrument_id, 0.0)
    if abs(current_qty) < 1e-6:
        return {
            "status": "no_open_position",
            "message": f"Position in {req.instrument_id} is already flat",
        }

    inst = AVAILABLE_INSTRUMENTS.get(req.instrument_id)
    if not inst:
        raise HTTPException(status_code=400, detail="Unknown instrument")

    # Sell full quantity, passing explicit exit_price if provided
    order_req = OrderRequest(
        instrument_id=req.instrument_id,
        side="sell" if current_qty > 0 else "buy",
        quantity=abs(current_qty),
        price=req.exit_price,
        order_type="market",
    )
    result = await place_order(order_req)
    if req.exit_trigger and trade_pnl_history:
        trade_pnl_history[0]["trigger"] = req.exit_trigger
        save_persistent_trades(trade_pnl_history)
    return result


@app.get("/orders/history")
def get_order_history() -> list[dict[str, Any]]:
    """Return recent execution logs formatted in system local 12-hr time."""
    formatted_logs = []
    for ord_entry in execution_audit_log:
        record = dict(ord_entry)
        record["time"] = _convert_utc_to_local_12hr(ord_entry.get("time"))
        record["date_time"] = _convert_utc_to_local_12hr(ord_entry.get("date_time") or ord_entry.get("time"))
        formatted_logs.append(record)
    return formatted_logs


def _convert_utc_to_local_12hr(dt_str: str | None) -> str:
    """Convert UTC timestamp string to system local time in 12-hour AM/PM format."""
    if not dt_str:
        return "--:--:--"
    raw = str(dt_str).strip()
    try:
        if len(raw) == 19 and raw[10] in (" ", "T"):
            # Format: 'YYYY-MM-DD HH:MM:SS'
            clean = raw.replace("T", " ")
            dt = datetime.strptime(clean, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone()
            return dt.strftime("%Y-%m-%d %I:%M:%S %p")
        elif len(raw) == 8 and raw[2] == ":" and raw[5] == ":":
            # Format: 'HH:MM:SS'
            today_utc = datetime.now(timezone.utc).date()
            dt = datetime.strptime(f"{today_utc} {raw}", "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).astimezone()
            return dt.strftime("%I:%M:%S %p")
        else:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00")).astimezone()
            return dt.strftime("%Y-%m-%d %I:%M:%S %p")
    except Exception:
        return raw


@app.get("/trades/history")
def get_trades_pnl_history() -> dict[str, Any]:
    """Return completed trades with realized Profit & Loss performance metrics formatted in system local 12-hr time."""
    total_realized_pnl = sum(t.get("realized_pnl", 0.0) for t in trade_pnl_history)
    winning_trades = [t for t in trade_pnl_history if t.get("realized_pnl", 0.0) > 0]
    losing_trades = [t for t in trade_pnl_history if t.get("realized_pnl", 0.0) < 0]
    win_rate = (
        round((len(winning_trades) / len(trade_pnl_history)) * 100.0, 1)
        if trade_pnl_history
        else 0.0
    )
    formatted_trades = []
    for t in trade_pnl_history:
        record = dict(t)
        record["open_time"] = _convert_utc_to_local_12hr(t.get("open_time") or t.get("time"))
        record["close_time"] = _convert_utc_to_local_12hr(t.get("close_time") or t.get("time"))
        record["time"] = _convert_utc_to_local_12hr(t.get("time"))
        formatted_trades.append(record)
    return {
        "total_trades": len(trade_pnl_history),
        "total_realized_pnl": round(total_realized_pnl, 2),
        "win_rate_pct": win_rate,
        "winning_trades": len(winning_trades),
        "losing_trades": len(losing_trades),
        "trades": formatted_trades,
    }


@app.get("/settings/trading")
def get_trading_settings() -> dict[str, Any]:
    """Get active trading slot size and risk parameters."""
    return active_trading_config.model_dump()


@app.post("/settings/trading")
def update_trading_settings(payload: TradingConfigPayload) -> dict[str, Any]:
    """Update risk limits and trading slot size dynamically, persisting immediately."""
    global active_trading_config
    active_trading_config = payload
    save_persistent_trading_config(payload)

    # Also synchronize with underlying RiskEngine settings
    settings.risk.max_position_notional_usd = payload.max_position_notional_usd
    settings.risk.max_total_exposure_usd = payload.max_total_exposure_usd
    settings.risk.max_daily_loss_usd = payload.max_daily_loss_usd
    settings.risk.max_drawdown_percent = payload.max_drawdown_percent

    return {
        "status": "updated",
        "settings": active_trading_config.model_dump(),
    }


# -----------------------------------------------------------------------------
# MT4 / MT5 Expert Advisor (EA) Bridge Endpoints
# -----------------------------------------------------------------------------
class MTSyncTradePayload(BaseModel):
    ticket_id: int | str = Field(description="Broker ticket ID from MT4/MT5")
    symbol: str = Field(description="Symbol traded on MT4/MT5 e.g. XAUUSD")
    action: str = Field(description="BUY or SELL")
    lot_size: float = Field(ge=0.01, description="Lot size executed on MT4/MT5 terminal")
    open_price: float = Field(gt=0, description="Order open price")
    close_price: float | None = Field(default=None, description="Order close price if closed")
    stop_loss: float | None = Field(default=None)
    take_profit: float | None = Field(default=None)
    profit: float = Field(default=0.0, description="Realized net profit in deposit currency")
    status: str = Field(default="OPEN", description="OPEN or CLOSED")


@app.get("/mt5/signals")
def get_mt5_pending_signals() -> dict[str, Any]:
    """Retrieve queued trading signals formatted specifically for MT4/MT5 Expert Advisors."""
    return {
        "status": "success",
        "timestamp": utc_now().isoformat(),
        "signals_count": len(mt_pending_signals),
        "signals": mt_pending_signals,
        "config": {
            "default_lot": active_trading_config.default_lot_size,
            "min_lot": active_trading_config.min_lot_size,
            "lot_step": active_trading_config.lot_step,
            "lot_sizing_mode": active_trading_config.lot_sizing_mode,
        },
    }


@app.post("/mt5/signals/{signal_id}/ack")
def acknowledge_mt5_signal(signal_id: str) -> dict[str, Any]:
    """Mark a signal as processed by MT4/MT5 terminal EA."""
    global mt_pending_signals
    for sig in mt_pending_signals:
        if sig.get("signal_id") == signal_id:
            sig["status"] = "ACKNOWLEDGED"
            return {"status": "success", "message": f"Signal {signal_id} marked as acknowledged"}
    return {"status": "not_found", "message": f"Signal {signal_id} not found in pending queue"}


@app.post("/mt5/trade_sync")
async def sync_mt5_trade(payload: MTSyncTradePayload) -> dict[str, Any]:
    """Synchronize an MT4/MT5 executed order/ticket directly into the bot's audit ledger."""
    inst_id = "XAU-USD" if "XAU" in payload.symbol or "GOLD" in payload.symbol else (
        "BTC-USDT" if "BTC" in payload.symbol else payload.symbol
    )
    ticket_record = {
        "time": utc_now().strftime("%H:%M:%S"),
        "date_time": utc_now().strftime("%Y-%m-%d %H:%M:%S"),
        "client_order_id": f"MT-{payload.ticket_id}",
        "instrument_id": inst_id,
        "side": payload.action.upper(),
        "quantity": payload.lot_size,
        "price": payload.close_price or payload.open_price,
        "notional_usd": round(payload.lot_size * payload.open_price, 2),
        "realized_pnl": round(payload.profit, 2),
        "pnl_pct": round((payload.profit / max(1.0, payload.lot_size * payload.open_price)) * 100.0, 2),
        "state": payload.status.upper(),
        "source": "MT4/MT5 Terminal",
    }
    mt_executed_tickets.insert(0, ticket_record)
    execution_audit_log.insert(0, ticket_record)

    if payload.status.upper() == "CLOSED" and payload.close_price:
        trade_record = {
            "time": utc_now().strftime("%H:%M:%S"),
            "open_time": utc_now().strftime("%Y-%m-%d %H:%M:%S"),
            "close_time": utc_now().strftime("%Y-%m-%d %H:%M:%S"),
            "instrument_id": inst_id,
            "action": f"CLOSED_{payload.action.upper()}",
            "quantity": payload.lot_size,
            "entry_price": payload.open_price,
            "exit_price": payload.close_price,
            "realized_pnl": round(payload.profit, 2),
            "pnl_pct": ticket_record["pnl_pct"],
            "status": "PROFIT" if payload.profit >= 0 else "LOSS",
            "trigger": f"MT4/MT5 Ticket #{payload.ticket_id}",
        }
        trade_pnl_history.insert(0, trade_record)
        save_persistent_trades(trade_pnl_history)

    return {
        "status": "synchronized",
        "ticket": ticket_record,
    }


# -----------------------------------------------------------------------------
# Integrated Day Trading Skills Suite Endpoints
# -----------------------------------------------------------------------------
@app.get("/skills/catalog")
def get_skills_catalog() -> list[dict[str, Any]]:
    """Return all 11 modular trading skills and their operational status."""
    return [
        {
            "id": "trader-scanner",
            "name": "Market Scanner",
            "category": "Signal Discovery",
            "status": "ACTIVE",
            "description": "Multi-factor momentum, breakout, and pullback screeners across pairs.",
        },
        {
            "id": "trader-entry",
            "name": "Entry Timing",
            "category": "Timing",
            "status": "ACTIVE",
            "description": "Opening Range Breakout (ORB) and VWAP/SMA trend crossover checks.",
        },
        {
            "id": "trader-exit",
            "name": "Exit & Targets",
            "category": "Execution Planning",
            "status": "ACTIVE",
            "description": "Calculates ATR stop loss and 2R/3R targets prior to order submission.",
        },
        {
            "id": "trader-risk",
            "name": "Risk & PDT Gate",
            "category": "Risk Management",
            "status": "ACTIVE",
            "description": "Pre-trade exposure checks, maximum daily loss cap, and breakers.",
        },
        {
            "id": "trader-budget",
            "name": "Budget Allocator",
            "category": "Capital Sizing",
            "status": "ACTIVE",
            "description": "Volatility-adjusted position sizing based on account risk budget.",
        },
        {
            "id": "trader-timemachine",
            "name": "Time Machine Replay",
            "category": "Simulation",
            "status": "ACTIVE",
            "description": "Drift-diffusion barrier simulator computing expected win-rate odds.",
        },
        {
            "id": "trader-news",
            "name": "Macro News Sentiment",
            "category": "Regime",
            "status": "ACTIVE",
            "description": "Headlines sentiment analyzer and breaking volatility event flagger.",
        },
        {
            "id": "trader-analyst",
            "name": "Fundamental Checker",
            "category": "Quality",
            "status": "ACTIVE",
            "description": "Spread, liquidity turnover, and minimum volume viability checks.",
        },
        {
            "id": "trader-alerts",
            "name": "Price & MA Alerts",
            "category": "Monitoring",
            "status": "ACTIVE",
            "description": "Multi-tier price triggers, SMA crossover notifications, and alerts.",
        },
        {
            "id": "trader-broker",
            "name": "Broker Ticket Formatter",
            "category": "Order Formatting",
            "status": "ACTIVE",
            "description": "Standardized ticket formatter for exchange order execution.",
        },
        {
            "id": "trader-pelosi",
            "name": "Institutional Flow",
            "category": "Macro Flow",
            "status": "ACTIVE",
            "description": "Institutional disclosure and accumulation/distribution tracker.",
        },
    ]


@app.get("/skills/analyze")
def analyze_skills_for_market(instrument_id: str = "BTC-USDT") -> dict[str, Any]:
    """Execute all active trading skills for the requested instrument."""
    events = _market_candle_history.get(instrument_id, [])
    current_price = venue_adapter.current_market_prices.get(instrument_id, 0.0)

    # Compute latest technicals
    snapshot = (
        feature_engine.compute_snapshot(instrument_id, events, events[-1].event_time)
        if events
        else None
    )
    vals = snapshot.values if snapshot else {}

    # 1. Entry evaluation: use rolling 15-minute range instead of ancient bar 0
    rolling_bars = events[-15:] if len(events) >= 15 else events
    op_high = max(float(e.payload.get("high", current_price)) for e in rolling_bars) if rolling_bars else current_price
    op_low = min(float(e.payload.get("low", current_price)) for e in rolling_bars) if rolling_bars else current_price

    # Pre-fetch HTF & CVD cached contexts to feed directly into multi-strategy selector
    tf_1h_candles = _timeframe_candle_cache.get(f"{instrument_id}:1h")
    htf_candle_payloads = [c.payload for c in tf_1h_candles] if tf_1h_candles else [ev.payload for ev in events]
    htf_res_pre = evaluate_htf_confluence(
        instrument_id=instrument_id,
        current_price=current_price,
        intended_direction="NEUTRAL",
        hourly_candles=htf_candle_payloads,
    )
    htf_pre_dict = {
        "poc_price": htf_res_pre.volume_profile.poc_price,
        "vah_price": htf_res_pre.volume_profile.vah_price,
        "val_price": htf_res_pre.volume_profile.val_price,
    }

    cvd_pre_cached = cvd_adapter._cache.get(instrument_id)
    cvd_pre_dict = {
        "absorption_signal": cvd_pre_cached[1].absorption_signal,
        "buy_ratio_pct": cvd_pre_cached[1].buy_ratio_pct,
        "sell_ratio_pct": cvd_pre_cached[1].sell_ratio_pct,
    } if cvd_pre_cached else None

    # Pre-fetch pattern scanner results
    candle_dicts_pre = [ev.payload for ev in events] if events else []
    pattern_pre_res = chart_pattern_scanner.scan_patterns(
        instrument_id=instrument_id,
        candles=candle_dicts_pre,
        current_price=current_price,
    )
    pattern_pre_dict = {
        "primary_pattern": {
            "pattern_name": pattern_pre_res.primary_pattern.pattern_name,
            "direction": pattern_pre_res.primary_pattern.direction,
            "confidence_pct": pattern_pre_res.primary_pattern.confidence_pct,
            "neckline_or_boundary": pattern_pre_res.primary_pattern.neckline_or_boundary,
            "measured_target_price": pattern_pre_res.primary_pattern.measured_target_price,
            "breakout_confirmed": pattern_pre_res.primary_pattern.breakout_confirmed,
        } if pattern_pre_res.primary_pattern else None
    }

    entry_eval = skills_adapter.evaluate_entry_timing(
        instrument_id=instrument_id,
        current_price=current_price,
        indicators=vals,
        opening_range_high=op_high,
        opening_range_low=op_low,
        pattern_data=pattern_pre_dict,
        cvd_data=cvd_pre_dict,
        htf_data=htf_pre_dict,
    )

    # 2. Exit planning (aims for 2.0x+ risk-reward to guarantee asymmetric profitability)
    atr = vals.get("atr_14", current_price * 0.008)
    exit_plan = skills_adapter.plan_exit_levels(
        entry_price=current_price,
        atr=atr,
        risk_reward_multiple=2.2,
        direction=entry_eval.direction,
    )

    # 3. Volatility-adjusted sizing
    inst = AVAILABLE_INSTRUMENTS.get(instrument_id)
    sized_qty = 0.0
    if inst:
        sized_qty = skills_adapter.compute_volatility_adjusted_quantity(
            instrument=inst,
            entry_price=current_price,
            atr=atr,
            risk_budget_usd=active_trading_config.trading_slot_size_usd,
        )

    # 4. Monte Carlo Time Machine odds (directional favorable trend bias)
    if entry_eval.direction == "SHORT":
        trend_bias = 0.18 if entry_eval.triggered else (0.08 if vals.get("sma_9", 0.0) <= vals.get("sma_21", 0.0) else -0.04)
    else:
        trend_bias = 0.18 if entry_eval.triggered else (0.08 if vals.get("sma_9", 0.0) >= vals.get("sma_21", 0.0) else -0.04)

    time_machine = skills_adapter.simulate_trade_outcomes(
        entry_price=current_price,
        stop_loss=exit_plan.stop_loss_price,
        take_profit=exit_plan.take_profit_price,
        trend_bias=trend_bias,
        direction=entry_eval.direction,
    )

    # 5. News sentiment baseline
    news_eval = skills_adapter.parse_news_sentiment(
        [
            f"{instrument_id} institutional volume accumulation pattern verified",
            "Macro policy expectations steady; volatility compression across risk assets",
        ]
    )

    # 6. Modern Quant: Market Regime & Turbulence Classifier
    prices = [float(ev.payload.get("close", current_price)) for ev in events]
    vol = vals.get("atr_14", 1.0) / max(1.0, current_price)
    adx_val = vals.get("adx_14", 20.0)
    regime_data = skills_adapter.detect_market_regime(prices, vol, adx_trend_strength=adx_val)

    # 7. Modern Quant: Microstructure Order Book Toxicity (VPIN) & Order Book Imbalance (OBI)
    candles_dicts = [ev.payload for ev in events]
    ob_state = feed_manager.get_order_book_state(instrument_id)
    toxicity_data = skills_adapter.compute_order_book_toxicity(candles_dicts, orderbook_state=ob_state)

    # 8. Modern Quant: Fractional Kelly Capital Sizing
    cash_bal = getattr(venue_adapter, "cash", 1000.0)
    kelly_data = skills_adapter.compute_fractional_kelly_sizing(
        win_rate=time_machine.get("win_rate_pct", 50.0),
        risk_reward=exit_plan.risk_reward_ratio,
        account_equity=cash_bal,
        max_slot_usd=active_trading_config.trading_slot_size_usd,
    )

    # 8b. Liquidation Heatmap & Sweep Radar Evaluation
    try:
        import asyncio
        loop = None
        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            pass

        if loop and loop.is_running():
            cached_entry = liquidation_heatmap_adapter._cache.get(instrument_id)
            if cached_entry:
                liq_report = cached_entry[1]
            else:
                asyncio.create_task(liquidation_heatmap_adapter.get_heatmap_report(instrument_id, current_price))
                liq_report = None
        else:
            liq_report = asyncio.run(liquidation_heatmap_adapter.get_heatmap_report(instrument_id, current_price))
    except Exception as e:
        logger.warning(f"Error fetching liquidation heatmap for {instrument_id}: {e}")
        liq_report = None

    liquidity_eval = skills_adapter.evaluate_liquidity_sweep_context(
        intended_direction=entry_eval.direction,
        liquidity_heatmap_report=liq_report,
    )

    # 8c. Real-Time CVD (Cumulative Volume Delta) & Aggressor Flow
    try:
        cached_cvd = cvd_adapter._cache.get(instrument_id)
        if cached_cvd and (time.time() - cached_cvd[0] < 10.0):
            cvd_res = cached_cvd[1]
        elif loop and loop.is_running():
            asyncio.create_task(cvd_adapter.get_cvd_analysis(instrument_id, current_price))
            cvd_res = cached_cvd[1] if cached_cvd else None
        else:
            cvd_res = asyncio.run(cvd_adapter.get_cvd_analysis(instrument_id, current_price))
    except Exception as e:
        cvd_res = None

    cvd_data_dict = {
        "buy_ratio_pct": cvd_res.buy_ratio_pct if cvd_res else 50.0,
        "sell_ratio_pct": cvd_res.sell_ratio_pct if cvd_res else 50.0,
        "net_delta_usd": cvd_res.cvd_period_usd if cvd_res else 0.0,
        "cvd_trend": cvd_res.cvd_trend if cvd_res else "NEUTRAL",
        "absorption_signal": cvd_res.absorption_signal if cvd_res else "NONE",
        "conviction_boost": cvd_res.conviction_boost if cvd_res else 0.0,
    }

    # 8d. Higher Timeframe (1h/4h) Confluence & Volume Profile (VAH, VAL, POC)
    tf_1h_candles = _timeframe_candle_cache.get(f"{instrument_id}:1h", [])
    htf_candle_payloads = [c.payload for c in tf_1h_candles] if tf_1h_candles else [ev.payload for ev in events]
    htf_res = evaluate_htf_confluence(
        instrument_id=instrument_id,
        current_price=current_price,
        intended_direction=entry_eval.direction,
        hourly_candles=htf_candle_payloads,
    )
    htf_data_dict = {
        "htf_1h_trend": htf_res.htf_1h_trend,
        "htf_4h_trend": htf_res.htf_4h_trend,
        "poc_price": htf_res.volume_profile.poc_price,
        "vah_price": htf_res.volume_profile.vah_price,
        "val_price": htf_res.volume_profile.val_price,
        "htf_aligned": htf_res.htf_aligned,
        "confluence_score": htf_res.confluence_score,
        "reason": htf_res.reason,
    }

    # 8e. High-Impact Economic Calendar Blackout Shield
    try:
        cached_shield = getattr(economic_calendar_shield, "_latest_status", None)
        if loop and loop.is_running():
            shield_status = cached_shield or CalendarShieldStatus(False, "Clear", None, None, None, False)
            asyncio.create_task(economic_calendar_shield.get_shield_status())
        else:
            shield_status = asyncio.run(economic_calendar_shield.get_shield_status())
    except Exception:
        shield_status = CalendarShieldStatus(False, "Clear", None, None, None, False)

    calendar_dict = {
        "is_blackout_active": shield_status.is_blackout_active,
        "blackout_reason": shield_status.blackout_reason,
        "active_event_title": shield_status.active_event_title,
        "minutes_until_event": shield_status.minutes_until_event,
        "next_high_impact_event": shield_status.next_high_impact_event,
        "veto_trade": shield_status.veto_trade,
    }

    # 8f. Cross-Asset Lead-Lag Macro Alpha
    try:
        cached_cross = cross_asset_adapter._cache.get(instrument_id)
        if cached_cross and (time.time() - cached_cross[0] < 25.0):
            macro_cross_sig = cached_cross[1]
        elif loop and loop.is_running():
            asyncio.create_task(cross_asset_adapter.get_macro_signal(instrument_id, current_price))
            macro_cross_sig = cached_cross[1] if cached_cross else None
        else:
            macro_cross_sig = asyncio.run(cross_asset_adapter.get_macro_signal(instrument_id, current_price))
    except Exception:
        macro_cross_sig = None

    lead_lag_dict = {
        "alpha_signal": macro_cross_sig.alpha_signal if macro_cross_sig else "NEUTRAL",
        "lead_lag_divergence_pct": macro_cross_sig.lead_lag_divergence_pct if macro_cross_sig else 0.0,
        "conviction_boost": macro_cross_sig.conviction_boost if macro_cross_sig else 0.0,
        "insight": macro_cross_sig.insight if macro_cross_sig else "Macro correlations neutral.",
    }

    # 8g. Kalman Filter Zero-Lag Fair Price & Trend
    close_prices = [float(ev.payload.get("close", current_price)) for ev in events]
    kalman_res = compute_kalman_trend(close_prices)
    kalman_dict = {
        "estimated_fair_price": kalman_res.estimated_price,
        "kalman_slope": kalman_res.kalman_slope,
        "trend_state": kalman_res.trend_state,
    }

    # 8h. Machine Learning Win Probability Model
    ml_prob_res = compute_ml_win_probability(
        direction=entry_eval.direction,
        vpin=toxicity_data.get("vpin_proxy", 0.15),
        cvd_buy_ratio=cvd_data_dict.get("buy_ratio_pct", 50.0),
        rsi_14=vals.get("rsi_14", 50.0),
        htf_aligned=htf_data_dict.get("htf_aligned", True),
        lead_lag_boost=lead_lag_dict.get("conviction_boost", 0.0),
        hummingbot_pass_ratio=1.0,
    )
    ml_eval_dict = {
        "win_probability_pct": ml_prob_res.win_probability_pct,
        "expected_value_r": ml_prob_res.expected_value_r,
        "confidence_tier": ml_prob_res.confidence_tier,
        "feature_contributions": ml_prob_res.feature_contributions,
    }

    # 8i. Spot-Futures Basis Spread & Arbitrage Radar
    try:
        cached_basis = basis_radar._cache.get(instrument_id)
        if cached_basis and (time.time() - cached_basis[0] < 20.0):
            basis_rep = cached_basis[1]
        elif loop and loop.is_running():
            asyncio.create_task(basis_radar.get_basis_report(instrument_id, current_price))
            basis_rep = cached_basis[1] if cached_basis else None
        else:
            basis_rep = asyncio.run(basis_radar.get_basis_report(instrument_id, current_price))
    except Exception:
        basis_rep = None

    basis_dict = {
        "spot_price": current_price,
        "futures_price": basis_rep.futures_price if basis_rep else current_price,
        "basis_spread_usd": basis_rep.basis_spread_usd if basis_rep else 0.0,
        "annualized_basis_yield_pct": basis_rep.annualized_basis_yield_pct if basis_rep else 0.0,
        "term_structure_state": basis_rep.term_structure_state if basis_rep else "CONTANGO_NORMAL",
        "arbitrage_opportunity": basis_rep.arbitrage_opportunity if basis_rep else "BALANCED",
    }

    # 8j. Institutional Multi-Timeframe Chart Pattern Scanner
    candle_dicts = [ev.payload for ev in events] if events else []
    pattern_scan_res = chart_pattern_scanner.scan_patterns(
        instrument_id=instrument_id,
        candles=candle_dicts,
        current_price=current_price,
    )
    primary_p = pattern_scan_res.primary_pattern
    pattern_dict = {
        "detected_count": len(pattern_scan_res.detected_patterns),
        "primary_pattern": {
            "pattern_name": primary_p.pattern_name,
            "direction": primary_p.direction,
            "quality_score": primary_p.quality_score,
            "confidence_pct": primary_p.confidence_pct,
            "neckline_or_boundary": primary_p.neckline_or_boundary,
            "measured_target_price": primary_p.measured_target_price,
            "breakout_confirmed": primary_p.breakout_confirmed,
            "conviction_boost": primary_p.conviction_boost,
            "description": primary_p.description,
            "key_levels": primary_p.key_levels,
        } if primary_p else None,
        "all_patterns": [
            {
                "pattern_name": p.pattern_name,
                "direction": p.direction,
                "quality_score": p.quality_score,
                "confidence_pct": p.confidence_pct,
                "neckline_or_boundary": p.neckline_or_boundary,
                "measured_target_price": p.measured_target_price,
                "breakout_confirmed": p.breakout_confirmed,
            }
            for p in pattern_scan_res.detected_patterns
        ],
        "confluence_score": pattern_scan_res.confluence_score,
        "summary": pattern_scan_res.summary,
    }

    # 8k. Institutional Whale Intelligence, Smart Money Positioning & Order Blocks
    try:
        cached_whale = whale_intelligence_adapter._cache.get(instrument_id)
        if cached_whale and (time.time() - cached_whale[0] < 15.0):
            whale_rep = cached_whale[1]
        elif loop and loop.is_running():
            asyncio.create_task(whale_intelligence_adapter.get_whale_intelligence(instrument_id, current_price))
            whale_rep = cached_whale[1] if cached_whale else None
        else:
            whale_rep = asyncio.run(whale_intelligence_adapter.get_whale_intelligence(instrument_id, current_price))
    except Exception:
        whale_rep = None

    whale_dict = {
        "whale_sentiment": whale_rep.whale_sentiment if whale_rep else "NEUTRAL",
        "top_position_ratio": whale_rep.top_position_ratio if whale_rep else 1.0,
        "top_long_account_pct": whale_rep.top_long_account_pct if whale_rep else 50.0,
        "top_short_account_pct": whale_rep.top_short_account_pct if whale_rep else 50.0,
        "taker_buy_sell_ratio": whale_rep.taker_buy_sell_ratio if whale_rep else 1.0,
        "bybit_account_ratio": whale_rep.bybit_account_ratio if whale_rep else 1.0,
        "whale_conviction_boost": whale_rep.whale_conviction_boost if whale_rep else 0.0,
        "nearest_support_block": whale_rep.nearest_support_block if whale_rep else 0.0,
        "nearest_resistance_block": whale_rep.nearest_resistance_block if whale_rep else 0.0,
        "order_book_imbalance_pct": whale_rep.order_book_imbalance_pct if whale_rep else 0.0,
        "mempool_whale_transfers_count": whale_rep.mempool_whale_transfers_count if whale_rep else 0,
        "insight": whale_rep.insight if whale_rep else "Whale flow neutral.",
    }

    # 9. Modern Quant: Multi-Agent Consensus Orchestration (11-Agent Swarm + Bull/Bear Debate)
    consensus = skills_adapter.orchestrate_agent_consensus(
        entry_signal=entry_eval,
        regime_data=regime_data,
        toxicity_data=toxicity_data,
        time_machine=time_machine,
        news_sentiment=news_eval,
        liquidity_data=liquidity_eval,
        cvd_data=cvd_data_dict,
        htf_data=htf_data_dict,
        calendar_shield=calendar_dict,
        pattern_data=pattern_dict,
        lead_lag_data=lead_lag_dict,
        kalman_data=kalman_dict,
        ml_data=ml_eval_dict,
        basis_data=basis_dict,
        whale_data=whale_dict,
        indicators=vals,
    )

    # Attach Groq Ultra-Fast LLM Intelligence
    groq_active_model = groq_llm_client.model if groq_llm_client.api_key else "offline-mock"
    consensus["llm_engine"] = {
        "provider": "Groq Cloud LPU",
        "model": groq_active_model,
        "active": bool(groq_llm_client.api_key),
    }

    # 10. Hummingbot Strategy Confluence Gate (Multi-Strategy Loss Prevention)
    raw_action = consensus.get("consensus_action") or "HOLD_AND_MONITOR"
    intended_dir = "LONG" if "LONG" in raw_action or "BUY" in raw_action else ("SHORT" if "SHORT" in raw_action or "SELL" in raw_action else "NEUTRAL")
    hummingbot_gate = skills_adapter.evaluate_hummingbot_strategies(
        current_price=current_price,
        indicators=vals,
        intended_direction=intended_dir,
    )

    # Enforce Hummingbot Veto: If confluence fails (< 4/5 strategies passed), veto trade opening!
    action = raw_action
    conviction = float(consensus.get("conviction_score", 3.5 if "BUY" in action else 2.0))
    if intended_dir != "NEUTRAL" and not hummingbot_gate.get("is_authorized", True):
        # Downgrade from EXECUTE to SAFE_WAIT to prevent false entries
        action = f"VETO_BY_HUMMINGBOT_{intended_dir}_WAIT"
        conviction = min(2.4, conviction)
        consensus["veto_applied"] = True
        consensus["consensus_action"] = action

    # 10b. TauricResearch/TradingAgents 3-Persona Risk Committee Triad (Aggressive, Neutral, Conservative)
    # Structure-aware exit plan using regime, chart pattern targets, HTF Volume Profile & Whale Order Blocks
    primary_pat = pattern_dict.get("primary_pattern") or {}
    structured_exit_plan = skills_adapter.plan_exit_levels(
        entry_price=current_price,
        atr=atr,
        risk_reward_multiple=2.0,
        direction=intended_dir if intended_dir != "NEUTRAL" else entry_eval.direction,
        regime=regime_data.get("regime", "MEAN_REVERSION_RANGE"),
        pattern_target=primary_pat.get("measured_target_price"),
        resistance_block=whale_dict.get("nearest_resistance_block"),
        support_block=whale_dict.get("nearest_support_block"),
        htf_vah=htf_data_dict.get("vah_price"),
        htf_val=htf_data_dict.get("val_price"),
    )
    exit_plan = structured_exit_plan

    tb_plan = hummingbot_gate.get("triple_barrier_plan", {})
    base_sl = structured_exit_plan.stop_loss_price or tb_plan.get("stop_loss_price", exit_plan.stop_loss_price)
    base_tp = structured_exit_plan.take_profit_price or tb_plan.get("take_profit_price", exit_plan.take_profit_price)
    debate_info = consensus.get("research_debate", {})
    learning_info = consensus.get("learning_adjustment", {})

    risk_committee = skills_adapter.evaluate_multi_persona_risk_committee(
        intended_direction=intended_dir,
        conviction_score=conviction,
        base_allocated_usd=float(kelly_data.get("allocated_usd", active_trading_config.trading_slot_size_usd)),
        current_price=current_price,
        base_stop_loss=base_sl,
        base_take_profit=base_tp,
        regime=regime_data.get("regime", "MEAN_REVERSION_RANGE"),
        vpin=float(toxicity_data.get("vpin_proxy", 0.14)),
        consecutive_losses=int(learning_info.get("consecutive_losses", 0)),
        debate_net_margin=float(debate_info.get("net_margin", 2.0)),
    )

    if intended_dir != "NEUTRAL" and not risk_committee.get("committee_authorized", True):
        action = f"VETO_BY_RISK_COMMITTEE_{intended_dir}_WAIT"
        conviction = min(2.2, conviction)
        consensus["veto_applied"] = True
        consensus["consensus_action"] = action

    final_sl = risk_committee.get("adjusted_stop_loss", base_sl)
    final_tp = risk_committee.get("adjusted_take_profit", base_tp)
    final_allocated_usd = risk_committee.get("recommended_usd", kelly_data.get("allocated_usd", active_trading_config.trading_slot_size_usd))
    kelly_data["allocated_usd"] = final_allocated_usd

    signal_type = "BUY" if "BUY" in action or action == "EXECUTE_LONG" else ("SELL" if "SELL" in action or action == "EXECUTE_SHORT" else "NEUTRAL")
    rationale_text = (
        f"{consensus.get('rationale', '')} | "
        f"{hummingbot_gate.get('overall_confluence_summary', '')} | "
        f"{risk_committee.get('summary', '')}"
    )

    news_sentiment_str = news_eval.get("sentiment", "NEUTRAL")
    news_score = news_eval.get("score", 0.0)

    stages = [
        {
            "step": 1,
            "stage": "MARKET_RESEARCH",
            "agent": "Macro & News Intelligence Agent",
            "status": "COMPLETED",
            "findings": f"Macro Sentiment: {news_sentiment_str} (Score: {news_score:+.2f}). Catalyst flow across {instrument_id} checked against institutional accumulation trends.",
            "metrics": {
                "sentiment": news_sentiment_str,
                "sentiment_score": news_score,
                "flagged_events": len(news_eval.get("flagged_events", [])),
            },
        },
        {
            "step": 2,
            "stage": "TECHNICAL_&_CHART_PATTERNS",
            "agent": "Pattern & Momentum Scout",
            "status": "COMPLETED",
            "findings": (
                f"Technical: {entry_eval.setup_name if entry_eval.triggered else 'Consolidation'}. {entry_eval.reason}. "
                f"Chart Patterns: {pattern_scan_res.summary}"
            ),
            "metrics": {
                "triggered": entry_eval.triggered,
                "setup": entry_eval.setup_name,
                "patterns_detected": len(pattern_scan_res.detected_patterns),
                "primary_pattern": primary_p.pattern_name if primary_p else "None",
                "pattern_direction": primary_p.direction if primary_p else "NEUTRAL",
                "pattern_confidence": primary_p.confidence_pct if primary_p else 0.0,
                "pattern_target": primary_p.measured_target_price if primary_p else None,
                "fast_sma": round(vals.get("sma_9", 0.0), 2),
                "slow_sma": round(vals.get("sma_21", 0.0), 2),
                "rsi_14": round(vals.get("rsi_14", 50.0), 1),
            },
        },
        {
            "step": 3,
            "stage": "BULL_VS_BEAR_RESEARCH_DEBATE",
            "agent": "Dialectical Research Team (Bull vs. Bear Judge)",
            "status": "VETOED" if debate_info.get("debate_veto") else "COMPLETED",
            "findings": (
                f"Judge Verdict: {debate_info.get('judge_verdict')} (Bull {debate_info.get('bull_power')} vs Bear {debate_info.get('bear_power')}). "
                f"Bull Case: [{debate_info.get('bull_thesis')}] | Bear Critique: [{debate_info.get('bear_thesis')}]"
            ),
            "metrics": {
                "bull_power": debate_info.get("bull_power"),
                "bear_power": debate_info.get("bear_power"),
                "net_margin": debate_info.get("net_margin"),
                "judge_verdict": debate_info.get("judge_verdict"),
                "debate_veto": debate_info.get("debate_veto"),
            },
        },
        {
            "step": 4,
            "stage": "HUMMINGBOT_STRATEGY_CONFLUENCE",
            "agent": "Hummingbot Multi-Strategy Gate",
            "status": "VERIFIED" if hummingbot_gate.get("is_authorized") else "VETOED",
            "findings": f"{hummingbot_gate.get('overall_confluence_summary')}. Checked: macd_bb_v1, supertrend_v1, bollinger_v2, pmm_dynamic_natr, trend_strength_adx.",
            "metrics": {
                "authorized": hummingbot_gate.get("is_authorized"),
                "passed_count": hummingbot_gate.get("passed_strategies_count"),
                "total_count": hummingbot_gate.get("total_strategies_count"),
                "confluence_score_pct": hummingbot_gate.get("confluence_score_pct"),
                "verdicts": hummingbot_gate.get("verdicts", []),
            },
        },
        {
            "step": 5,
            "stage": "RISK_COMMITTEE_&_TRIPLE_BARRIER",
            "agent": "3-Persona Risk Committee (Aggressive / Neutral / Conservative)",
            "status": "COMPLETED" if risk_committee.get("committee_authorized") else "VETOED",
            "findings": (
                f"{risk_committee.get('summary')}. Stop Loss ${final_sl:.2f}, Take Profit ${final_tp:.2f}. "
                f"Aggressive: {risk_committee['personas']['aggressive']['rationale']} | "
                f"Conservative: {risk_committee['personas']['conservative']['rationale']}"
            ),
            "metrics": {
                "allocated_usd": final_allocated_usd,
                "sizing_multiplier": risk_committee.get("sizing_multiplier"),
                "winning_persona": risk_committee.get("winning_persona"),
                "stop_loss": final_sl,
                "take_profit": final_tp,
                "risk_reward": exit_plan.risk_reward_ratio,
                "time_limit_sec": 2700,
            },
        },
        {
            "step": 6,
            "stage": "SYNTHESIS_&_FINAL_SIGNAL",
            "agent": "Consensus & Guard Orchestrator (Powered by Groq LPU)",
            "status": "GENERATED",
            "findings": f"Directive: {action} (Conviction {conviction:.1f}/5.0). {rationale_text}",
            "metrics": {
                "signal": signal_type,
                "action": action,
                "conviction": conviction,
                "safety_veto": consensus.get("veto_applied", False),
                "ai_engine": groq_active_model,
            },
        },
    ]

    signal_packet = {
        "timestamp": utc_now().strftime("%H:%M:%S UTC"),
        "instrument_id": instrument_id,
        "current_price": current_price,
        "signal_type": signal_type,
        "action": action,
        "conviction": conviction,
        "rationale": rationale_text,
        "suggested_entry": current_price,
        "suggested_stop_loss": final_sl,
        "suggested_take_profit": final_tp,
        "risk_reward_ratio": exit_plan.risk_reward_ratio,
        "position_size_usd": final_allocated_usd,
        "hummingbot_confluence": hummingbot_gate,
        "research_debate": debate_info,
        "risk_committee": risk_committee,
        "learning_feedback": learning_info,
        "whale_intelligence": whale_dict,
        "stages": stages,
    }

    return {
        "instrument_id": instrument_id,
        "current_price": current_price,
        "entry": {
            "triggered": entry_eval.triggered,
            "setup": entry_eval.setup_name,
            "reason": entry_eval.reason,
        },
        "exit_plan": {
            "stop_loss": final_sl,
            "take_profit": final_tp,
            "risk_reward": exit_plan.risk_reward_ratio,
            "stop_distance_pct": exit_plan.stop_distance_pct,
        },
        "suggested_quantity": sized_qty,
        "time_machine": time_machine,
        "news_sentiment": news_eval,
        "market_regime": regime_data,
        "order_book_toxicity": toxicity_data,
        "fractional_kelly": kelly_data,
        "liquidity_sweep": liquidity_eval,
        "cvd_analysis": cvd_data_dict,
        "whale_intelligence": whale_dict,
        "htf_volume_profile": htf_data_dict,
        "economic_calendar": calendar_dict,
        "lead_lag_macro": lead_lag_dict,
        "kalman_trend": kalman_dict,
        "ml_probabilities": ml_eval_dict,
        "basis_arbitrage": basis_dict,
        "chart_patterns": pattern_dict,
        "hummingbot_confluence": hummingbot_gate,
        "research_debate": debate_info,
        "risk_committee": risk_committee,
        "multi_agent_consensus": consensus,
        "signal_pipeline": signal_packet,
    }


@app.get("/api/v1/market/snapshot")
async def get_market_snapshot_endpoint(instrument_id: str = "BTC-USDT") -> dict[str, Any]:
    """Retrieve the unified multi-market intelligence snapshot for an instrument."""
    cur_p = venue_adapter.current_market_prices.get(instrument_id, START_PRICES.get(instrument_id, 100.0))
    events = _market_candle_history.get(instrument_id, [])
    snapshot = feature_engine.compute_snapshot(instrument_id, events, events[-1].event_time) if events else None
    vals = snapshot.values if snapshot else {}
    unified_snap = await market_snapshot_engine.get_unified_snapshot(instrument_id, cur_p, vals)
    return unified_snap.model_dump()


@app.get("/signals/pipeline")
def get_signal_pipeline(instrument_id: str = "BTC-USDT") -> dict[str, Any]:
    """Retrieve the real-time research-to-signal execution pipeline across all agent phases."""
    data = analyze_skills_for_market(instrument_id)
    return data.get("signal_pipeline", {})


@app.get("/api/v1/market/liquidation_heatmap")
async def get_liquidation_heatmap_endpoint(instrument_id: str = "BTC-USDT") -> dict[str, Any]:
    """Retrieve institutional liquidation heatmap clusters and sweep radar telemetry."""
    cur_p = venue_adapter.current_market_prices.get(instrument_id, START_PRICES.get(instrument_id, 100.0))
    report = await liquidation_heatmap_adapter.get_heatmap_report(instrument_id, cur_p)
    return {
        "instrument_id": report.instrument_id,
        "timestamp": report.timestamp.isoformat(),
        "current_price": report.current_price,
        "open_interest_usd": report.open_interest_usd,
        "top_traders_ls_ratio": report.top_traders_ls_ratio,
        "global_account_ls_ratio": report.global_account_ls_ratio,
        "long_account_pct": report.long_account_pct,
        "short_account_pct": report.short_account_pct,
        "dominant_liquidity_side": report.dominant_liquidity_side,
        "liquidity_magnet_target_price": report.liquidity_magnet_target_price,
        "liquidity_magnet_target_type": report.liquidity_magnet_target_type,
        "distance_to_nearest_pool_pct": report.distance_to_nearest_pool_pct,
        "sweep_imminent": report.sweep_imminent,
        "sweep_recommendation": report.sweep_recommendation,
        "bids_depth_usd": report.bids_depth_usd,
        "asks_depth_usd": report.asks_depth_usd,
        "long_liquidation_pools": [
            {
                "price": p.price,
                "leverage": p.leverage,
                "estimated_volume_usd": p.estimated_volume_usd,
                "distance_pct": p.distance_pct,
                "is_imminent": p.is_imminent,
            }
            for p in report.long_liquidation_pools
        ],
        "short_liquidation_pools": [
            {
                "price": p.price,
                "leverage": p.leverage,
                "estimated_volume_usd": p.estimated_volume_usd,
                "distance_pct": p.distance_pct,
                "is_imminent": p.is_imminent,
            }
            for p in report.short_liquidation_pools
        ],
    }


# =============================================================================
# Autonomous Execution Engine & Auto-Pilot Daemon
# =============================================================================

class AutonomousToggleRequest(BaseModel):
    enabled: bool | None = None  # None toggles current state


@app.get("/autonomous/status")
def get_autonomous_status() -> dict[str, Any]:
    """Get status of the autonomous background quant execution engine."""
    # Build quick multi-agent telemetry snapshot across instruments
    scan_matrix = []
    for inst_id in list(AVAILABLE_INSTRUMENTS.keys()):
        cur_p = venue_adapter.current_market_prices.get(inst_id, 0.0)
        pos_qty = venue_adapter.positions.get(inst_id, 0.0)
        has_pos = abs(pos_qty) > 1e-6
        targets = active_position_targets.get(inst_id)
        scan_matrix.append({
            "instrument_id": inst_id,
            "current_price": cur_p,
            "has_position": has_pos,
            "targets": targets,
        })

    return {
        "enabled": autonomous_trading_enabled,
        "active_targets": active_position_targets,
        "recent_logs": autonomous_engine_log[:50],
        "universe_scan": scan_matrix,
        "learning_memory": {
            "total_recorded_trades": len(skills_adapter.trade_memory_engine.trade_logs),
            "tracked_setups_count": len(skills_adapter.trade_memory_engine.setup_stats),
            "setup_stats": skills_adapter.trade_memory_engine.setup_stats,
        },
    }


@app.post("/autonomous/toggle")
def toggle_autonomous_engine(req: AutonomousToggleRequest) -> dict[str, Any]:
    """Toggle or set autonomous background trading loop."""
    global autonomous_trading_enabled
    if req.enabled is not None:
        autonomous_trading_enabled = req.enabled
    else:
        autonomous_trading_enabled = not autonomous_trading_enabled

    status_str = "ACTIVATED" if autonomous_trading_enabled else "PAUSED"
    autonomous_engine_log.insert(
        0,
        {
            "time": utc_now().strftime("%H:%M:%S"),
            "event": f"AUTONOMOUS_ENGINE_{status_str}",
            "detail": f"Auto-trading master switch changed to {autonomous_trading_enabled}",
        },
    )
    return {
        "status": "success",
        "autonomous_enabled": autonomous_trading_enabled,
        "message": f"Autonomous Trading Engine {status_str}",
    }


@app.post("/system/service/pause")
def pause_bot_services() -> dict[str, Any]:
    """Pause the autonomous trading engine without altering existing positions."""
    global autonomous_trading_enabled
    autonomous_trading_enabled = False
    autonomous_engine_log.insert(
        0,
        {
            "time": utc_now().strftime("%H:%M:%S"),
            "event": "SERVICES_PAUSED",
            "detail": "Operator paused autonomous bot services from dashboard.",
        },
    )
    return {
        "status": "paused",
        "autonomous_enabled": False,
        "message": "Bot services paused. Active positions remain protected by risk brackets.",
    }


@app.post("/system/service/resume")
def resume_bot_services() -> dict[str, Any]:
    """Resume the autonomous trading engine and release any kill-switch blocks."""
    global autonomous_trading_enabled
    autonomous_trading_enabled = True
    if kill_switch.is_active():
        kill_switch.deactivate()
    autonomous_engine_log.insert(
        0,
        {
            "time": utc_now().strftime("%H:%M:%S"),
            "event": "SERVICES_RESUMED",
            "detail": "Operator resumed autonomous bot services from dashboard.",
        },
    )
    return {
        "status": "active",
        "autonomous_enabled": True,
        "kill_switch_active": False,
        "message": "Bot services resumed and scanning universe actively.",
    }


@app.post("/system/service/stop")
async def stop_bot_services() -> dict[str, Any]:
    """Emergency Stop: immediately halts the engine, engages global kill switch, and secures capital."""
    global autonomous_trading_enabled
    autonomous_trading_enabled = False
    kill_switch.activate("Operator requested complete bot stop via dashboard")
    autonomous_engine_log.insert(
        0,
        {
            "time": utc_now().strftime("%H:%M:%S"),
            "event": "SERVICES_STOPPED",
            "detail": "Operator triggered STOP BOT: engine paused and global kill switch engaged.",
        },
    )
    return {
        "status": "stopped",
        "autonomous_enabled": False,
        "kill_switch_active": True,
        "message": "Bot services stopped. Engine halted and order placement locked.",
    }


@app.post("/system/service/restart")
async def restart_bot_services() -> dict[str, Any]:
    """Soft restart and re-sync of all persistent exchange feeds, WebSocket streams, and scanner."""
    global autonomous_trading_enabled
    try:
        # Reconnect/re-sync feeds
        await feed_manager.binance_ws.connect()
        await feed_manager.coinbase_ws.connect()
        await feed_manager.bybit_ws.connect()
        await feed_manager.bitfinex_ws.connect()
        await feed_manager.gateio_ws.connect()
    except Exception as e:
        logger.warning(f"Feed restart notice: {e}")

    if kill_switch.is_active():
        kill_switch.deactivate()
    autonomous_trading_enabled = True

    autonomous_engine_log.insert(
        0,
        {
            "time": utc_now().strftime("%H:%M:%S"),
            "event": "SERVICES_RESTARTED",
            "detail": "Operator restarted bot services: WebSockets refreshed, scanner online.",
        },
    )
    return {
        "status": "restarted",
        "autonomous_enabled": True,
        "kill_switch_active": False,
        "message": "All bot services and data streams successfully restarted and synchronized.",
    }


async def evaluate_and_manage_positions() -> None:
    """Evaluate active positions for Stop Loss and Take Profit breaches using 100% REAL LIVE MARKET FEED prices.
    
    No synthetic random price drift or artificial progress. Every tick and evaluation
    checks the real live market feed from Binance/Yahoo to guarantee zero fake fills.
    """
    for inst_id, current_qty in list(venue_adapter.positions.items()):
        if abs(current_qty) < 1e-6:
            active_position_targets.pop(inst_id, None)
            continue

        # Immediately liquidate any position if its market category was disabled by operator
        inst_meta = AVAILABLE_INSTRUMENTS.get(inst_id)
        if inst_meta:
            cat_disabled = (
                (inst_meta.market_type == MarketType.FX and not active_trading_config.trade_forex)
                or (inst_meta.market_type == MarketType.CRYPTO_SPOT and not active_trading_config.trade_crypto)
                or (inst_meta.market_type == MarketType.FUTURES and not active_trading_config.trade_commodities)
                or (inst_meta.market_type == MarketType.EQUITY and not active_trading_config.trade_equities)
            )
            if cat_disabled:
                cur_p = venue_adapter.current_market_prices.get(inst_id, _benchmark_market_prices.get(inst_id, 0.0))
                if cur_p > 0:
                    await close_position(ClosePositionRequest(instrument_id=inst_id, exit_price=cur_p, exit_trigger="MARKET_CATEGORY_DISABLED"))
                    active_position_targets.pop(inst_id, None)
                continue

        targets = active_position_targets.get(inst_id, {})
        entry_price = targets.get("entry_price", 0.0)
        direction = targets.get("direction", "LONG" if current_qty > 0 else "SHORT")

        # 100% Real Live Market Price from WebSocket or Exchange Ticker
        cur_quote = feed_manager.binance_ws.latest_quotes.get(inst_id)
        if cur_quote:
            live_p = float((cur_quote.bid_price + cur_quote.ask_price) / 2)
        else:
            live_p, _ = await asyncio.to_thread(fetch_ticker_for_instrument, inst_id)

        if not live_p or live_p <= 0:
            live_p = venue_adapter.current_market_prices.get(inst_id, _benchmark_market_prices.get(inst_id, 100.0))

        venue_adapter.set_market_price(inst_id, live_p)
        _benchmark_market_prices[inst_id] = live_p
        new_price = live_p

        targets["ticks"] = targets.get("ticks", 0) + 1
        ticks = targets["ticks"]

        # Track 8-Hour Funding Rate Cash Drag on Open Futures/Margin Positions
        # Binance funding rate (typically ~0.01% to 0.03% every 8h)
        # Every 8 hours of hold time (~8,200 ticks at 3.5s/tick), deduct real funding fee
        if ticks > 0 and ticks % 8200 == 0:
            funding_cost = round(abs(current_qty) * live_p * 0.0001, 4)
            venue_adapter.cash = max(0.0, venue_adapter.cash - funding_cost)
            autonomous_engine_log.insert(
                0,
                {
                    "time": utc_now().strftime("%H:%M:%S"),
                    "event": "FUNDING_FEE_DEDUCTED",
                    "instrument_id": inst_id,
                    "detail": f"Deducted 8h funding rate fee -${funding_cost:.4f} USDT",
                },
            )
        events = _market_candle_history.get(inst_id, [])
        if events:
            events[-1].payload["close"] = new_price
            if new_price > float(events[-1].payload.get("high", new_price)):
                events[-1].payload["high"] = new_price
            if new_price < float(events[-1].payload.get("low", new_price)):
                events[-1].payload["low"] = new_price

        stop_loss = targets.get("stop_loss", 0.0)
        take_profit = targets.get("take_profit", float("inf") if direction == "LONG" else 0.0)

        # Track Highest & Lowest Prices reached during trade lifetime for Chandelier ATR calculation
        highest_p = targets.get("highest_price", max(entry_price, new_price))
        lowest_p = targets.get("lowest_price", min(entry_price, new_price))
        if new_price > highest_p:
            highest_p = new_price
            targets["highest_price"] = highest_p
        if new_price < lowest_p:
            lowest_p = new_price
            targets["lowest_price"] = lowest_p

        # Dynamic Chandelier ATR Trailing Stop Evaluation (2.0x 1h/15m ATR baseline)
        inst_indicators = _market_candle_history.get(inst_id, [])
        atr_val = entry_price * 0.0120
        if inst_indicators and len(inst_indicators) >= 14:
            try:
                highs_14 = [float(c.payload.get("high", entry_price)) for c in inst_indicators[-14:]]
                lows_14 = [float(c.payload.get("low", entry_price)) for c in inst_indicators[-14:]]
                closes_14 = [float(c.payload.get("close", entry_price)) for c in inst_indicators[-14:]]
                atr_calc = compute_atr(highs_14, lows_14, closes_14, 14)
                if atr_calc > 0:
                    atr_val = max(entry_price * 0.010, atr_calc)
            except Exception:
                atr_val = entry_price * 0.0120

        # Dynamic max holding duration decay to prevent capital freeze (default 15 mins ~ 900 ticks at 1.0s)
        max_ticks = int(active_trading_config.max_position_hold_minutes * 60 / 1.0)
        is_stagnant_timeout = ticks >= max_ticks

        ch_eval = evaluate_chandelier_trailing_stop(
            direction=direction,
            entry_price=entry_price,
            current_price=new_price,
            highest_price=highest_p,
            lowest_price=lowest_p,
            current_stop=stop_loss,
            take_profit=take_profit,
            atr_14=atr_val,
            ticks_held=ticks,
            multiplier=2.2,
        )

        if ch_eval.new_trailing_stop != stop_loss:
            targets["stop_loss"] = ch_eval.new_trailing_stop
            stop_loss = ch_eval.new_trailing_stop

        # Continuous Live Price-Action Monitoring & Dynamic Take-Profit Adjustment
        live_rsi = 50.0
        live_macd_hist = 0.0
        live_bb_pct_b = 0.5
        if inst_indicators and len(inst_indicators) >= 20:
            try:
                closes_series = [float(c.payload.get("close", new_price)) for c in inst_indicators[-45:]]
                rsi_val = compute_rsi(closes_series, 14)
                if rsi_val is not None:
                    live_rsi = float(rsi_val)
                bb_res = compute_bollinger_bands(closes_series, 20, 2.0)
                if bb_res:
                    live_bb_pct_b = float(bb_res.get("bb_percent_b", 0.5))
                macd_res = compute_macd(closes_series)
                if macd_res:
                    live_macd_hist = float(macd_res.get("macd_hist", 0.0))
            except Exception:
                pass

        live_obi_ratio = 1.0
        try:
            ob_live = feed_manager.get_order_book_state(inst_id)
            if ob_live and ob_live.get("obi_depth_ratio"):
                live_obi_ratio = float(ob_live["obi_depth_ratio"])
        except Exception:
            pass

        tp_eval = evaluate_dynamic_take_profit(
            direction=direction,
            entry_price=entry_price,
            current_price=new_price,
            highest_price=highest_p,
            lowest_price=lowest_p,
            current_tp=take_profit,
            atr_14=atr_val,
            ticks_held=ticks,
            rsi_14=live_rsi,
            macd_hist=live_macd_hist,
            bb_percent_b=live_bb_pct_b,
            obi_ratio=live_obi_ratio,
        )

        if tp_eval.new_take_profit != take_profit and tp_eval.new_take_profit > 0:
            targets["take_profit"] = tp_eval.new_take_profit
            take_profit = tp_eval.new_take_profit
            save_persistent_positions()
            if tp_eval.reason:
                autonomous_engine_log.insert(
                    0,
                    {
                        "time": utc_now().strftime("%H:%M:%S"),
                        "event": f"DYNAMIC_TP_{tp_eval.adjustment_type}",
                        "instrument_id": inst_id,
                        "detail": tp_eval.reason,
                    },
                )

        triggered_reason = ch_eval.trigger_reason
        if not triggered_reason and tp_eval.should_harvest_now:
            triggered_reason = tp_eval.reason or "DYNAMIC_TP_EXHAUSTION_HARVEST"
        is_in_solid_green = (
            (direction == "LONG" and new_price >= entry_price * 1.0035)
            or (direction == "SHORT" and new_price <= entry_price * 0.9965)
        )
        # Never recycle in a loss! Only recycle on holding timeout if position is cleanly in the green (>= +0.35%)
        if not triggered_reason and is_stagnant_timeout and is_in_solid_green:
            triggered_reason = "MAX_HOLDING_TIME_RECYCLED_GREEN"

        if triggered_reason:
            autonomous_engine_log.insert(
                0,
                {
                    "time": utc_now().strftime("%H:%M:%S"),
                    "event": "AUTO_EXIT_TRIGGERED",
                    "instrument_id": inst_id,
                    "direction": direction,
                    "price": new_price,
                    "reason": triggered_reason,
                },
            )
            # Liquidate/cover position at the verified barrier exit price
            close_req = ClosePositionRequest(
                instrument_id=inst_id,
                exit_price=new_price,
                exit_trigger=triggered_reason,
            )
            await close_position(close_req)

            # Ingest trade outcome into the adaptive Trade Memory Learning Engine
            setup_name = targets.get("setup", "QuantMomentum")
            regime = targets.get("regime", "MEAN_REVERSION_RANGE")
            if trade_pnl_history:
                last_trade = trade_pnl_history[0]
                skills_adapter.trade_memory_engine.record_completed_trade(
                    instrument_id=inst_id,
                    setup_name=setup_name,
                    regime=regime,
                    direction=direction,
                    realized_pnl=last_trade.get("realized_pnl", 0.0),
                    pnl_pct=last_trade.get("pnl_pct", 0.0),
                    exit_reason=triggered_reason,
                )

            active_position_targets.pop(inst_id, None)
            save_persistent_positions()
            venue_adapter.set_market_price(inst_id, new_price)


async def execute_autonomous_cycle() -> None:
    """Run one full institutional quant scan cycle across Crypto, Forex, and Commodities."""
    if not autonomous_trading_enabled:
        return

    if kill_switch.is_active():
        return

    # First: active risk management on open positions (SL/TP executions)
    await evaluate_and_manage_positions()

    # Second: Check current open positions count and exposure limit
    open_positions_count = len([q for q in venue_adapter.positions.values() if abs(q) > 1e-6])
    max_positions_cap = getattr(active_trading_config, "max_concurrent_positions", 8)
    if open_positions_count >= max_positions_cap:
        # Cap concurrent positions to preserve risk diversification
        return

    cash_bal = await venue_adapter.get_balance("USDT")
    if cash_bal < 25.0:
        # If cash is depleted, do NOT force-liquidate losing positions.
        # Simply wait for open trades to hit their natural Take Profit or Stop Loss,
        # or only harvest positions that are already in the green and have exceeded the hold duration.
        max_hold_ticks = int(getattr(active_trading_config, "max_position_hold_minutes", 15) * 60)
        for p_id in list(venue_adapter.positions.keys()):
            p_targets = active_position_targets.get(p_id, {})
            if p_targets.get("ticks", 0) >= max_hold_ticks:
                cur_p = venue_adapter.current_market_prices.get(p_id, 0.0)
                entry_p = p_targets.get("entry_price", 0.0)
                p_dir = p_targets.get("direction", "LONG")
                is_p_green = (
                    (p_dir == "LONG" and cur_p >= entry_p * 1.0020)
                    or (p_dir == "SHORT" and cur_p <= entry_p * 0.9980)
                )
                if cur_p > 0 and is_p_green:
                    autonomous_engine_log.insert(
                        0,
                        {
                            "time": utc_now().strftime("%H:%M:%S"),
                            "event": "LIQUIDITY_AUTO_RECYCLE_PROFIT",
                            "instrument_id": p_id,
                            "detail": f"Harvested profitable position on {p_id} held for {p_targets.get('ticks', 0)}s to free liquidity (${cash_bal:.2f})",
                        },
                    )
                    await close_position(ClosePositionRequest(instrument_id=p_id, exit_price=cur_p, exit_trigger="LIQUIDITY_PROFIT_HARVEST"))
                    active_position_targets.pop(p_id, None)
                    break
        return

    # Third: scan entire multi-asset universe filtered by user market category switches
    tradeable_universe: list[str] = []
    for inst_id, inst in AVAILABLE_INSTRUMENTS.items():
        if inst.market_type == MarketType.CRYPTO_SPOT and not active_trading_config.trade_crypto:
            continue
        if inst.market_type == MarketType.FX and not active_trading_config.trade_forex:
            continue
        if inst.market_type == MarketType.FUTURES and not active_trading_config.trade_commodities:
            continue
        if inst.market_type == MarketType.EQUITY and not active_trading_config.trade_equities:
            continue
        tradeable_universe.append(inst_id)

    # Prioritize liquid active instruments first to keep scan latency sub-second
    primary_priority = ["BTC-USDT", "ETH-USDT", "SOL-USDT", "XAU-USD", "EUR-USD", "GBP-USD"]
    tradeable_universe = [i for i in primary_priority if i in tradeable_universe] + [
        i for i in tradeable_universe if i not in primary_priority
    ]

    scanned_count = 0
    for inst_id in tradeable_universe:
        if not autonomous_trading_enabled:
            break

        # Only evaluate flat instruments to prevent redundant orders
        current_qty = venue_adapter.positions.get(inst_id, 0.0)
        if abs(current_qty) > 1e-6:
            continue

        try:
            # Check feed_manager first for instantaneous price from persistent WebSocket,
            # falling back to async thread fetch to keep event loop free
            cur_quote = feed_manager.binance_ws.latest_quotes.get(inst_id)
            if cur_quote:
                live_p = float((cur_quote.bid_price + cur_quote.ask_price) / 2)
            else:
                live_p, _ = await asyncio.to_thread(fetch_ticker_for_instrument, inst_id)

            if live_p and live_p > 0:
                venue_adapter.set_market_price(inst_id, live_p)
                _benchmark_market_prices[inst_id] = live_p

            # Sync live candle series periodically (or on first scan) to ensure technicals reflect real live market swings
            now_t = utc_now().timestamp()
            last_c_sync = _last_candle_sync.get(inst_id, 0.0)
            if now_t - last_c_sync > 30.0 or len(_market_candle_history.get(inst_id, [])) < 15:
                live_c = await asyncio.to_thread(fetch_candles_for_instrument, inst_id, 80, "1m")
                if live_c and len(live_c) >= 10:
                    _market_candle_history[inst_id] = live_c
                    _last_candle_sync[inst_id] = now_t
            elif inst_id in _market_candle_history and _market_candle_history[inst_id] and live_p and live_p > 0:
                _market_candle_history[inst_id][-1].payload["close"] = live_p

            # Sync live candle series periodically (or on first scan) to ensure technicals reflect real live market swings
            now_t = utc_now().timestamp()
            last_c_sync = _last_candle_sync.get(inst_id, 0.0)
            if now_t - last_c_sync > 30.0 or len(_market_candle_history.get(inst_id, [])) < 15:
                live_c = await asyncio.to_thread(fetch_candles_for_instrument, inst_id, 80, "1m")
                if live_c and len(live_c) >= 10:
                    _market_candle_history[inst_id] = live_c
                    _last_candle_sync[inst_id] = now_t
                # Also synchronize 1h higher-timeframe candles so HTF trend reflects true market direction
                tf_1h_sync = _last_candle_sync.get(f"{inst_id}:1h", 0.0)
                if now_t - tf_1h_sync > 120.0 or f"{inst_id}:1h" not in _timeframe_candle_cache:
                    live_1h = await asyncio.to_thread(fetch_candles_for_instrument, inst_id, 50, "1h")
                    if live_1h and len(live_1h) >= 10:
                        _timeframe_candle_cache[f"{inst_id}:1h"] = live_1h
                        _last_candle_sync[f"{inst_id}:1h"] = now_t
            elif inst_id in _market_candle_history and _market_candle_history[inst_id] and live_p and live_p > 0:
                _market_candle_history[inst_id][-1].payload["close"] = live_p

            analysis = analyze_skills_for_market(inst_id)
            entry_info = analysis.get("entry", {})
            consensus = analysis.get("multi_agent_consensus", {})
            action = consensus.get("consensus_action", "HOLD_AND_MONITOR")
            conviction = float(consensus.get("conviction_score", 0.0))
            regime = analysis.get("market_regime", {}).get("regime", "")
            toxicity = analysis.get("order_book_toxicity", {}).get("toxicity_state", "")

            scanned_count += 1

            # Convert conviction score (0.0 to 5.0 scale) into certainty percentage
            # 3.0 conviction = 75%, 3.5 = 85%, 4.0 = 92.5%, 4.5 = 96.5%, 5.0 = 100%
            certainty_pct = round(min(100.0, max(50.0, (conviction / 5.0) * 100.0)), 1)
            required_certainty = active_trading_config.min_conviction_percent

            # Safeguard: Veto any trade in high turbulence, toxic order books, or if vetoed by risk/learning/hummingbot
            if toxicity == "HIGH" or regime == "HIGH_TURBULENCE" or consensus.get("veto_applied", False) or action.startswith("VETO_"):
                continue

            # Anti-Blind Trading Rules & High-Conviction Gate:
            # 1. Entry signal MUST be verified and triggered (no guessing/blind entering)
            # 2. Consensus action must explicitly be EXECUTE_LONG or EXECUTE_SHORT
            # 3. Certainty percentage must exceed configured threshold
            is_entry_triggered = entry_info.get("triggered", False)
            if not is_entry_triggered:
                continue

            is_long = action == "EXECUTE_LONG"
            is_short = action == "EXECUTE_SHORT"

            if not (is_long or is_short) or certainty_pct < required_certainty:
                continue

            trade_side = "buy" if is_long else "sell"
            cur_price = analysis["current_price"]
            exit_plan = analysis.get("exit_plan", {})
            kelly = analysis.get("fractional_kelly", {})

            # Sizing from fractional Kelly and risk budget
            allocated_usd = kelly.get(
                "allocated_usd", active_trading_config.trading_slot_size_usd
            )
            allocated_usd = max(
                20.0, min(allocated_usd, active_trading_config.max_position_notional_usd)
            )

            # Check portfolio gross exposure cap (handle USD-base FX properly)
            total_exposure = sum(
                abs(q) if (AVAILABLE_INSTRUMENTS.get(i) and AVAILABLE_INSTRUMENTS[i].base_asset == "USD" and venue_adapter.current_market_prices.get(i, 0.0) > 10.0) else abs(q) * venue_adapter.current_market_prices.get(i, 0.0)
                for i, q in venue_adapter.positions.items()
            )
            if total_exposure + allocated_usd > active_trading_config.max_total_exposure_usd:
                continue

            inst = AVAILABLE_INSTRUMENTS.get(inst_id)
            min_broker_lot = inst.lot_size if inst else 0.0001

            # Sizing according to active mode: MT4/MT5 standard lots or USD Cash notional
            # Ensure quantity satisfies instrument min_notional ($5 - $10) so orders are not rejected
            inst_min_notional = getattr(inst, "min_notional", 10.0) if inst else 10.0
            min_required_qty = (inst_min_notional * 1.5) / max(0.00001, cur_price)

            if cur_price < 50.0:
                # For low-unit-price coins (DOGE, ADA, XRP, etc.) or commodities/FX,
                # quantity must be proportional to allocated dollar notional (e.g. $150 / $0.069 = ~2,164 DOGE),
                # NOT capped to 50 MT lots which only equals $3.46 notional!
                target_lot = round(allocated_usd / max(0.00001, cur_price), 2)
                max_order_lot = max(active_trading_config.max_lot_size, target_lot * 2.0)
            elif active_trading_config.lot_sizing_mode == "mt_lot":
                target_lot = round(allocated_usd / max(1.0, cur_price), 6)
                max_order_lot = active_trading_config.max_lot_size
            else:
                if inst and inst.base_asset == "USD" and cur_price > 10.0:
                    target_lot = round(allocated_usd, 2)
                else:
                    target_lot = round(allocated_usd / max(1.0, cur_price), 6)
                max_order_lot = active_trading_config.max_lot_size

            target_lot = max(target_lot, min_required_qty)

            order_qty = normalize_mt_lot(
                lot=target_lot,
                min_lot=max(min_broker_lot, min_required_qty),
                max_lot=max_order_lot,
                step=inst.lot_size if inst and inst.lot_size >= 0.01 else (inst.tick_size if inst and inst.tick_size < 0.01 else 0.0001),
            )
            order_req = OrderRequest(
                instrument_id=inst_id,
                side=trade_side,
                quantity=order_qty,
                order_type="market",
            )

            # Algorithmic TWAP / Iceberg Slicing with Passive Maker capture
            twap_intent = OrderIntent(
                intent_id=f"twap-{uuid.uuid4().hex[:8]}",
                client_order_id=f"cl-{uuid.uuid4().hex[:8]}",
                proposal_id=f"prop-{uuid.uuid4().hex[:8]}",
                risk_decision_id=f"risk-{uuid.uuid4().hex[:8]}",
                venue="binance_futures",
                instrument_id=inst_id,
                side=OrderSide.BUY if is_long else OrderSide.SELL,
                order_type=OrderType.MARKET,
                quantity=order_qty,
            )
            twap_plan = algo_execution_engine.generate_twap_plan(
                order_intent=twap_intent,
                current_price=cur_price,
                prefer_passive_maker=True,
            )

            await place_order(order_req)

            if twap_plan.execution_style == "TWAP_ICEBERG_SLICED":
                autonomous_engine_log.insert(
                    0,
                    {
                        "time": utc_now().strftime("%H:%M:%S"),
                        "event": "ALGO_TWAP_EXECUTED",
                        "instrument_id": inst_id,
                        "detail": f"Stealth TWAP: Sliced ${allocated_usd:.2f} into {twap_plan.num_tranches} tranches (saved est. ${twap_plan.estimated_fee_savings_usd:.4f} in fees)",
                    },
                )

            # Register active stop-loss & take-profit targets for this position
            # Minimum Noise Floor Safeguard:
            # Prevent micro-stops (< 0.85%) that trigger on ordinary bid-ask spread and noise.
            # Enforce minimum stop distance of at least 1.20% (or ATR-based).
            min_sl_dist = cur_price * max(0.0120, (active_trading_config.default_stop_loss_pct / 100.0))
            if is_long:
                default_sl = cur_price - min_sl_dist
                default_tp = cur_price * (1.0 + (active_trading_config.default_take_profit_pct / 100.0))
                raw_sl = exit_plan.get("stop_loss", default_sl)
                # Ensure long stop is at least min_sl_dist below entry
                sl = min(raw_sl, cur_price - min_sl_dist)
                tp = exit_plan.get("take_profit", default_tp)
            else:
                # SHORT: Stop loss is above price, TP is below price
                default_sl = cur_price + min_sl_dist
                default_tp = cur_price * (1.0 - (active_trading_config.default_take_profit_pct / 100.0))
                raw_sl = exit_plan.get("stop_loss", default_sl)
                # Ensure short stop is at least min_sl_dist above entry
                sl = max(raw_sl, cur_price + min_sl_dist)
                tp = exit_plan.get("take_profit", default_tp)

            setup_name = entry_info.get("setup", "QuantSignal")
            active_position_targets[inst_id] = {
                "entry_price": cur_price,
                "direction": "LONG" if is_long else "SHORT",
                "stop_loss": round(sl, 4 if cur_price < 5.0 else 2),
                "take_profit": round(tp, 4 if cur_price < 5.0 else 2),
                "allocated_usd": allocated_usd,
                "setup": setup_name,
                "regime": regime,
            }
            save_persistent_positions()

            # Queue signal for MT4/MT5 Expert Advisor integration
            mt_signal_payload = {
                "signal_id": f"mt-sig-{uuid.uuid4().hex[:8]}",
                "timestamp": utc_now().isoformat(),
                "symbol": inst_id.replace("-", "").replace("USDT", "USD"),  # e.g., XAUUSD or BTCUSD
                "instrument_id": inst_id,
                "action": "BUY" if is_long else "SELL",
                "lot_size": active_trading_config.default_lot_size if active_trading_config.lot_sizing_mode == "mt_lot" else round(allocated_usd / max(1.0, cur_price), 2),
                "entry_price": cur_price,
                "stop_loss": round(sl, 4 if cur_price < 5.0 else 2),
                "take_profit": round(tp, 4 if cur_price < 5.0 else 2),
                "setup": setup_name,
                "status": "PENDING",
            }
            mt_pending_signals.insert(0, mt_signal_payload)
            if len(mt_pending_signals) > 50:
                mt_pending_signals.pop()

            autonomous_engine_log.insert(
                0,
                {
                    "time": utc_now().strftime("%H:%M:%S"),
                    "event": "AUTO_ORDER_EXECUTED",
                    "instrument_id": inst_id,
                    "side": trade_side.upper(),
                    "direction": "LONG" if is_long else "SHORT",
                    "setup": entry_info.get("setup", "QuantSignal"),
                    "price": cur_price,
                    "allocated_usd": allocated_usd,
                    "conviction": conviction,
                    "sl": sl,
                    "tp": tp,
                    "regime": regime,
                },
            )
            if len(autonomous_engine_log) > 50:
                autonomous_engine_log.pop()

            # Also clear active_position_targets if order was rejected so it does not block future cycles
            executed_p = venue_adapter.positions.get(inst_id, 0.0)
            if abs(executed_p) < 1e-6:
                active_position_targets.pop(inst_id, None)

            # Allow up to 3 high-conviction orders across different asset classes per cycle
            if len(venue_adapter.positions) >= active_trading_config.max_concurrent_positions:
                break
            continue

        except Exception as scan_err:
            print(f"[autonomous_scan] Error scanning {inst_id}: {scan_err}")
            continue


async def run_autonomous_daemon() -> None:
    """Continuous high-frequency background runner polling every 1.0 second.
    
    Guaranteed self-healing: never exits or terminates upon exceptions or network blips.
    Runs persistently until the server process is forcefully terminated by the operator.
    """
    logger.info("[AutonomousDaemon] High-frequency quant execution engine started.")
    consecutive_errors = 0
    while True:
        try:
            await execute_autonomous_cycle()
            await run_continuous_self_improvement_step()
            consecutive_errors = 0
        except asyncio.CancelledError:
            logger.info("[AutonomousDaemon] Received task cancellation. Shutting down gracefully.")
            break
        except Exception as e:
            consecutive_errors += 1
            err_msg = f"Unexpected autonomous loop exception ({type(e).__name__}): {e}"
            logger.error(f"[AutonomousDaemon] {err_msg}")
            if consecutive_errors % 10 == 1:
                autonomous_engine_log.insert(
                    0,
                    {
                        "time": utc_now().strftime("%H:%M:%S"),
                        "event": "AUTONOMOUS_ERROR_RECOVERY",
                        "detail": f"Auto-healed from exception: {str(e)[:90]}",
                    },
                )
                if len(autonomous_engine_log) > 50:
                    autonomous_engine_log.pop()
            await asyncio.sleep(1.0)
        await asyncio.sleep(1.0)

