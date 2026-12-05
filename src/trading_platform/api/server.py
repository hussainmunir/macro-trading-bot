import asyncio
import contextvars
import json
from dataclasses import asdict, is_dataclass
import logging
import os
import threading
import sys
import time
import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from trading_platform.agents import agent_reports, ai_model_policy, ai_status, position_advisor, skills_adapter, whale_scanner
from trading_platform.data.news_intel import build_news_intel
from trading_platform.execution import trade_rules as _trade_rules
from trading_platform.agents.llm.client import MultiProviderLLMClient
from trading_platform.agents.workflow import IndependentCriticAgent
from trading_platform.common.http_client import get_shared_ssl_context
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
from trading_platform.data.adapters.keyless_market_data import (
    fetch_binance_vision_price,
    fetch_equity_price,
    fetch_metal_price,
)
from trading_platform.data.adapters.basis_arbitrage import basis_radar
from trading_platform.data.adapters.whale_intelligence import (
    whale_intelligence_adapter,
    WhaleIntelligenceReport,
)
from trading_platform.data.snapshot_engine import market_snapshot_engine, UnifiedMarketSnapshot
from trading_platform.features.pattern_engine import chart_pattern_scanner, PatternScanResult
from trading_platform.learning.strategy_registry import strategy_registry
from trading_platform.execution.chandelier_exit import (
    evaluate_chandelier_trailing_stop,
    evaluate_dynamic_take_profit,
    evaluate_swing_profit_math,
    price_decimals,
)
from trading_platform.simulation.fill_model import (
    estimate_round_trip_cost_pct,
    realizable_net_pnl_usd,
    stop_price_for_target_net_pnl_usd,
)
from trading_platform.execution.retest_queue import (
    PendingRetestOrder,
    RetestEntryQueue,
    compute_retest_zone,
)
from trading_platform.execution.trade_guardian import evaluate_trade_guardian
from trading_platform.agents.ai_trade_gate import (
    evaluate_ai_trade_gate,
    evaluate_claude_research_debate,
    record_ai_trade_lesson,
)
from trading_platform.agents.domain_agents import (
    get_domain_agents_status,
    route_instrument_to_agent,
)
from trading_platform.agents.mtf_pattern_strategy import (
    coerce_ohlcv_bars,
    evaluate_mtf_pattern_signals,
    resample_1h_to_4h,
)
from trading_platform.learning.shadow_setups import shadow_logger
from trading_platform.strategies import book_context as _book_context
from trading_platform.features import chart_read as _chart_read
from trading_platform.features import fundamental_read as _fundamental_read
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
from trading_platform.learning.research_service import ResearchService
from trading_platform.learning.supervisor import LiveLearningSupervisor, TradeOutcome
from trading_platform.learning import trade_postmortem as _postmortem
from trading_platform.learning import win_model as _win_model
from trading_platform.common.models import OrderState
from trading_platform.risk import session_calendar
from trading_platform.security.gatekeeper import ReleaseGatekeeper

# Core Section 25 Feed Orchestrator
feed_manager = MarketFeedManager(
    instruments=["BTC-USDT", "ETH-USDT", "SOL-USDT", "AVAX-USDT", "BNB-USDT", "XRP-USDT", "ADA-USDT", "DOGE-USDT", "LINK-USDT", "NEAR-USDT"],
    dispersion_threshold_bps=35.0,
)

# Core Section 15/18/Phase 7 Offline Learning & Phase 8 Gatekeeper
experiment_registry = ExperimentRegistry()
release_gatekeeper: ReleaseGatekeeper | None = None

# Free-tier LLM fallback chain (Groq/Qwen -> Gemini -> OpenRouter -> ...), see LLM_PROVIDER_ORDER
groq_llm_client = MultiProviderLLMClient()
groq_critic_agent = IndependentCriticAgent(groq_llm_client)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await asyncio.to_thread(get_shared_ssl_context)
    # Startup: Launch market feed manager and autonomous background daemon task
    # Register live price callback from feed_manager directly into venue adapter
    def _on_live_price(instrument_id: str, price: float) -> None:
        _benchmark_market_prices[instrument_id] = price
        venue_adapter.set_market_price(instrument_id, price)

    feed_manager.add_price_listener(_on_live_price)
    await feed_manager.start()

    # Pre-sync real exchange candles across primary crypto, forex, and commodities once cleanly at startup
    async def _prewarm_candles() -> None:
        prewarm_symbols = [
            "BTC-USDT", "ETH-USDT", "SOL-USDT", "BNB-USDT", "AVAX-USDT", "XRP-USDT",
            "XAU-USD", "WTI-CRUDE", "XAG-SILVER", "EUR-USD", "GBP-USD", "USD-JPY", "USD-CAD",
        ]
        for sym in prewarm_symbols:
            try:
                c = await asyncio.to_thread(fetch_candles_for_instrument, sym, 120, "1m")
                if c and len(c) >= 5:
                    _market_candle_history[sym] = c
                    lp = float(c[-1].payload["close"])
                    _benchmark_market_prices[sym] = lp
                    venue_adapter.set_market_price(sym, lp)
            except Exception as e:
                logger.warning(f"Prewarm candles error {sym}: {e}")
        try:
            from trading_platform.learning.historical_pattern_engine import analog_matcher
            await asyncio.to_thread(analog_matcher.warm_index)
        except Exception as exc:
            logger.debug(f"Analog index warmup skipped: {exc}")

    asyncio.create_task(_prewarm_candles())
    try:
        run_v2_migration()
    except Exception as e:
        logger.error(f"v2 migration failed: {e}")
    # Every background agent is started through the health service: crashed or stalled loops are
    # restarted automatically (see api/health_service.py), so the bot cannot silently stop trading.
    health_service.spawn("autonomous_daemon", run_autonomous_daemon, stale_after=AUTONOMOUS_STALE_AFTER_S)
    health_service.spawn("trade_guardian", run_trade_guardian_daemon, stale_after=GUARDIAN_STALE_AFTER_S)
    health_service.spawn("safety_monitor", run_safety_monitor_daemon, stale_after=None)
    health_service.spawn("fast_stop", run_fast_stop_daemon, stale_after=None)
    health_service.spawn("ai_position_review", run_ai_position_review_daemon, stale_after=600.0, critical=False)
    from trading_platform.api.dashboard_api import run_vision_auto_daemon
    health_service.spawn("vision_auto", run_vision_auto_daemon, stale_after=900.0, critical=False)
    health_service.spawn("research_service", research_service.background_loop, stale_after=None, critical=False)
    health_service.spawn("analysis_refresh", run_analysis_refresh_daemon, stale_after=2400.0, critical=False)
    # Ebook setups in shadow: logs would-be trades and scores them on real candles; never places orders.
    health_service.spawn("shadow_setups", lambda: shadow_logger.background_loop(lambda: health_service.beat("shadow_setups")),
                         stale_after=2400.0, critical=False)
    # Loss investigator: root-causes every losing trade and derives evidence-backed fixes used by the entry path.
    from trading_platform.learning.loss_investigator import loss_investigator as _li
    health_service.spawn("loss_investigator", lambda: _li.background_loop(lambda: health_service.beat("loss_investigator")),
                         stale_after=3600.0, critical=False)
    from trading_platform.learning.jarvis_agent import jarvis_agent
    import sys as _sys
    health_service.spawn("jarvis_agent", lambda: jarvis_agent.background_loop(_sys.modules[__name__]), stale_after=600.0, critical=False)
    health_service.spawn("pattern_discovery_5y", run_5y_pattern_discovery_daemon, stale_after=None, critical=False)
    health_service.spawn("continuous_backtest", run_continuous_backtest_daemon, stale_after=1800.0, critical=False)  # a hung cycle is detected and the task restarted
    attach_feed_checks(health_service, feed_manager)
    health_service.start_monitor()
    try:
        yield
    finally:
        # Shutdown
        await health_service.shutdown()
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
    return FileResponse(
        static_dir / "index.html",
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


# Core Platform State
settings = PlatformSettings()
kill_switch = KillSwitch()
venue_adapter = PaperVenueAdapter(initial_cash=1000.0)
order_manager = OrderManager(venue_adapter=venue_adapter)


def _live_depth_for_paper_fill(inst_id: str) -> dict[str, Any] | None:
    """Top of the live Binance book so paper fills pay the real spread (stale/unsynced book -> default spread)."""
    ob = feed_manager.get_order_book_state(inst_id)
    if ob is None or not ob.is_synchronized or ob.best_bid is None or ob.best_ask is None:
        return None
    try:
        if ob.last_event_time is not None and (utc_now() - ob.last_event_time).total_seconds() > 10.0:
            return None
    except TypeError:  # naive timestamp: treat as fresh, the sync flag already guards the book
        pass
    return {"bids": [[float(ob.best_bid), float(ob.bid_depth_10bps)]], "asks": [[float(ob.best_ask), float(ob.ask_depth_10bps)]]}


venue_adapter.depth_provider = _live_depth_for_paper_fill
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

# Calibrate realistic institutional fee schedules per asset class (matches FillSimulator)
for _inst_k, _inst_cfg in list(AVAILABLE_INSTRUMENTS.items()):
    if _inst_cfg.market_type == MarketType.CRYPTO_SPOT:
        AVAILABLE_INSTRUMENTS[_inst_k] = _inst_cfg.model_copy(update={"maker_fee_rate": 0.0002, "taker_fee_rate": 0.0005})
    else:
        AVAILABLE_INSTRUMENTS[_inst_k] = _inst_cfg.model_copy(update={"maker_fee_rate": 0.0001, "taker_fee_rate": 0.0002})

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
    instrument_id: str, limit: int = 500, timeframe: str = "1m"
) -> list[MarketEvent] | None:
    """Fetch real-time OHLCV candles across multiple timeframes from Binance public API."""
    import json
    import urllib.request
    from datetime import datetime

    binance_sym = BINANCE_SYMBOLS.get(instrument_id)
    if not binance_sym:
        return None
    # Allowed Binance intervals: 1m, 5m, 15m, 30m, 1h, 4h, 1d
    interval_map = {"1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m", "1h": "1h", "4h": "4h", "1d": "1d"}
    interval = interval_map.get(timeframe, "1m")
    lim = max(10, min(int(limit), 1000))
    url = f"https://api.binance.com/api/v3/klines?symbol={binance_sym}&interval={interval}&limit={lim}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        with urllib.request.urlopen(req, timeout=4.5) as resp:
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
    instrument_id: str, limit: int = 500, timeframe: str = "1m"
) -> list[MarketEvent] | None:
    """Fetch real-time candles across multiple timeframes for Forex and Commodities via Yahoo Finance."""
    import json
    import urllib.request
    from datetime import datetime

    yahoo_sym = YAHOO_SYMBOLS.get(instrument_id)
    if not yahoo_sym:
        return None

    # Map timeframes to Yahoo Finance intervals and deep history ranges
    tf_configs = {
        "1m": ("1m", "7d"),
        "5m": ("5m", "60d"),
        "15m": ("15m", "60d"),
        "30m": ("30m", "60d"),
        "1h": ("1h", "730d"),
        "4h": ("1h", "730d"),  # Resampled from 1h
        "1d": ("1d", "5y"),
    }
    interval, rng = tf_configs.get(timeframe, ("1m", "7d"))
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_sym}?interval={interval}&range={rng}"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=5.0) as resp:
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
        m_type = AVAILABLE_INSTRUMENTS[instrument_id].market_type
        venue = AVAILABLE_INSTRUMENTS[instrument_id].venue

        for i in range(n):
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
                    "ts": int(ts),
                    "timestamp": dt.isoformat(),
                    "open": float(o),
                    "high": float(h),
                    "low": float(low_val),
                    "close": float(c),
                    "volume": v,
                },
            )
            events.append(event)
        if timeframe == "4h" and events:
            bars_4h = resample_1h_to_4h(events)
            events = [
                MarketEvent(
                    event_id=f"yahoo-{instrument_id}-4h-{d['ts']}",
                    venue=venue,
                    market_type=m_type,
                    instrument_id=instrument_id,
                    event_type="candle",
                    event_time=datetime.fromtimestamp(int(d["ts"]), tz=UTC),
                    received_at=datetime.fromtimestamp(int(d["ts"]), tz=UTC),
                    sequence=idx,
                    payload=d,
                )
                for idx, d in enumerate(bars_4h)
            ]
        if len(events) > limit:
            events = events[-limit:]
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
    # Synthetic seed candles are UI-only: never seed venue marks from them.


# -------------------------------------------------------------------------
# v2: strict live-price liveness, session gates and the live learning supervisor
# -------------------------------------------------------------------------
CODE_VERSION = "v2-supervisor"
ROUND_TRIP_COST_PCT = 0.0035  # fees + slippage, both legs, as a fraction of price
EXIT_FEE_BUFFER_PCT = 0.0  # operator request: no fee padding on exits/locks; breakeven stops sit at the true entry price
# Bracket exits (2026-11-22 ledger replay, 325 real trades on Binance 1m): the early breakeven / giveback /
# percentage-trail locks and guardian/time-stop exits cut winners at ~+0.34R while losers ran to -0.83R.
# Plain stop + ~2R target with no breakeven lock cut the replayed loss from -$64 to -$27 and evened avg
# win vs avg loss (+0.72 vs -0.72). BRACKET_EXITS=0 restores the old management.
BRACKET_EXITS = os.getenv("BRACKET_EXITS", "1") != "0"
BRACKET_MAX_HOLD_S = 12 * 3600.0
DATA_DIR = Path("data")
YAHOO_MAX_QUOTE_AGE_SECONDS = 120.0

supervisor = LiveLearningSupervisor(
    state_path=(DATA_DIR / "supervisor_state.json").resolve(),
    events_path=(DATA_DIR / "supervisor_events.jsonl").resolve(),
)

# Continuous strategy-research service: periodically re-validates every setup on real, rolling
# Binance history and keeps/disables setups in data/setup_policy.json on the evidence bar alone.
research_service = ResearchService(interval_hours=6.0, auto_apply_policy=False)

# instrument_id -> (price, fetched_at_epoch, source). Only ever holds real exchange prices.
_live_price_cache: dict[str, tuple[float, float, str]] = {}
# instrument_id -> wall-clock time before which new entries are blocked (re-entry cooldown)
_reentry_cooldown_until: dict[str, datetime] = {}
_day_start_equity: dict[str, Any] = {"date": None, "equity": None}
# instrument_id -> {code, reason, time}: why the last scan did / did not trade (dashboard 'why no trades')
scan_status: dict[str, dict[str, Any]] = {}
# Sub-1m (15s) micro-candle tick buffer (retained for helper compatibility; live cycle retired)
_tick_history: dict[str, list[tuple[float, float]]] = {}
# (instrument_id, timeframe, closed_bar_ts) already acted upon to prevent intra-bar re-entries
_consumed_mtf_bar_signals: set[tuple[str, str, int]] = set()


def _record_micro_tick(inst_id: str, price: float) -> None:
    now_t = utc_now().timestamp()
    buf = _tick_history.setdefault(inst_id, [])
    buf.append((now_t, float(price)))
    cutoff = now_t - 1200.0  # keep last 20 minutes of ticks
    if len(buf) > 800:
        _tick_history[inst_id] = [t for t in buf if t[0] >= cutoff]


def _evaluate_sub1m_scalp(inst_id: str, cur_price: float, fallback_candles: list[Any], regime: str = "") -> dict[str, Any] | None:
    """Fast sub-1m (15s micro-candle) momentum/breakout scalp for quick in-and-out trades.
    Only takes entries aligned with the dominant trend or range structure, with adequate ATR room.
    """
    buf = _tick_history.get(inst_id, [])
    bars: list[tuple[float, float, float, float]] = []
    if len(buf) >= 12:
        buckets: dict[int, list[float]] = {}
        for ts, px in buf:
            b = int(ts // 15)
            buckets.setdefault(b, []).append(px)
        for b in sorted(buckets.keys())[-40:]:
            pxs = buckets[b]
            bars.append((pxs[0], max(pxs), min(pxs), pxs[-1]))
    if len(bars) < 8 and fallback_candles and len(fallback_candles) >= 10:
        for c in fallback_candles[-20:]:
            p = c.payload if hasattr(c, "payload") else c
            bars.append((float(p["open"]), float(p["high"]), float(p["low"]), float(p["close"])))
    if len(bars) < 8:
        return None
    closes = [b[3] for b in bars]
    highs = [b[1] for b in bars]
    lows = [b[2] for b in bars]
    ema_fast = sum(closes[-4:]) / 4.0
    ema_slow = sum(closes[-8:]) / 8.0
    mom = (closes[-1] - closes[-4]) / max(closes[-4], 1e-9)
    tr_pct = sum((h - l) / max(c, 1e-9) for _, h, l, c in bars[-6:]) / 6.0

    strat_params = strategy_registry.get_params(inst_id)
    rr_ratio = max(1.60, min(2.20, float(strat_params.get("target_multiplier", 2.2)) / 1.375))
    # Require wider SL (at least 0.65% to 1.5%) so normal 0.2%-0.3% bid/ask noise does not trigger SL
    sl_pct = max(0.0065, min(0.0150, tr_pct * 2.5))
    # 1.6x+ R:R target ensures winners far outpace round-trip fees (0.20%)
    tp_pct = max(sl_pct * rr_ratio, 0.0110)
    
    reg_upper = (regime or "").upper()
    # Trend alignment filter: never scalp Long in strong Bearish trend, nor Short in Bullish trend
    if ema_fast > ema_slow and mom > 0.00025:
        if "BEARISH_TREND" in reg_upper:
            return None
        return {
            "direction": "LONG",
            "setup": "Sub1m_MicroMomentum",
            "sl": cur_price * (1.0 - sl_pct),
            "tp": cur_price * (1.0 + tp_pct),
            "conviction": 3.0,
        }
    if ema_fast < ema_slow and mom < -0.00025:
        if "BULLISH_TREND" in reg_upper:
            return None
        return {
            "direction": "SHORT",
            "setup": "Sub1m_MicroMomentum",
            "sl": cur_price * (1.0 + sl_pct),
            "tp": cur_price * (1.0 - tp_pct),
            "conviction": 3.0,
        }
    return None
from trading_platform.api import alerts as alerts_mod  # noqa: E402
from trading_platform.api import dashboard_api  # noqa: E402
from trading_platform.api import dashboard_logic  # noqa: E402

app.include_router(dashboard_api.router)
from trading_platform.api import jarvis_routes  # noqa: E402

app.include_router(jarvis_routes.router)

from trading_platform.api.health_service import HealthService, attach_feed_checks  # noqa: E402

# Watchdog thresholds (seconds).  A scan cycle normally takes a few seconds; these only trip on a real hang.
AUTONOMOUS_CYCLE_TIMEOUT_S = 150.0   # one scan+learn cycle is cancelled (and retried) after this long
AUTONOMOUS_STALE_AFTER_S = 240.0     # no heartbeat for this long -> the scanner task is restarted
GUARDIAN_TICK_TIMEOUT_S = 30.0       # one position-management pass
GUARDIAN_STALE_AFTER_S = 60.0
health_service = HealthService(alert_fn=alerts_mod.raise_alert)

from trading_platform.api import discord_notify  # noqa: E402
from trading_platform.risk.safety_monitor import OrderDeduper, SafetyMonitor  # noqa: E402

safety_monitor = SafetyMonitor(kill_switch, alert_fn=alerts_mod.raise_alert)
order_deduper = OrderDeduper(Path("data/order_idempotency.json"))
SAFETY_CHECK_INTERVAL_S = 15.0


async def run_safety_monitor_daemon() -> None:
    """KILL file + trailing 30-day loss checks every few seconds (slippage is checked on each fill)."""
    while True:
        try:
            await asyncio.to_thread(safety_monitor.run_checks, list(trade_pnl_history), compute_equity())
        except Exception as exc:
            logger.warning(f"Safety monitor check failed: {exc}")
        await asyncio.sleep(SAFETY_CHECK_INTERVAL_S)


async def refresh_market_data() -> None:
    """Heal action: re-pull candles/prices for the crypto universe when the scanner is data-starved."""
    for sym in ["BTC-USDT", "ETH-USDT", "SOL-USDT", "AVAX-USDT", "BNB-USDT", "XRP-USDT"]:
        try:
            c = await asyncio.to_thread(fetch_live_binance_candles, sym, 120, "1m")
            if c and len(c) >= 10:
                _market_candle_history[sym] = c
                lp = float(c[-1].payload["close"])
                _benchmark_market_prices[sym] = lp
                venue_adapter.set_market_price(sym, lp)
        except Exception as exc:  # noqa: BLE001
            logger.warning(f"refresh_market_data {sym}: {exc}")


def _data_starvation_problem() -> str | None:
    """Most of the universe failing for data reasons in the last few minutes = the feeds are the problem."""
    now = datetime.now(UTC)
    recent = []
    for row in list(scan_status.values()):
        try:
            if (now - datetime.fromisoformat(row["time"])).total_seconds() < 240:
                recent.append(row["code"])
        except (KeyError, ValueError, TypeError):
            continue
    if len(recent) < 5:
        return None
    bad = sum(1 for c in recent if c in {"NO_PRICE", "NO_CANDLES", "SCAN_ERROR"})
    return f"{bad}/{len(recent)} instruments failing on data ({'/'.join(sorted({c for c in recent if c in {'NO_PRICE', 'NO_CANDLES', 'SCAN_ERROR'}}))})" if bad / len(recent) >= 0.7 else None


def _operator_pause_problem() -> str | None:
    """Deliberate operator controls are never auto-overridden; we only make sure someone notices."""
    if kill_switch.is_active():
        return "Kill switch is ACTIVE - no new trades until you release it (operator control, not auto-healed)."
    if not autonomous_trading_enabled:
        return "Autopilot is PAUSED - the bot is not scanning for setups (operator control, not auto-healed)."
    return None


def _unguarded_position_problem() -> str | None:
    """Open positions are normally watched by the guardian even when autopilot is paused; the kill switch stops it."""
    open_pos = [k for k, q in venue_adapter.positions.items() if abs(q) > 1e-12]
    if open_pos and kill_switch.is_active():
        return f"{len(open_pos)} open position(s) while the kill switch is active - exits are NOT being managed."
    return None


health_service.add_check("market_data", _data_starvation_problem, refresh_market_data, critical=True, heal_cooldown=90.0)
health_service.add_check("operator_pause", _operator_pause_problem, None, grace=600.0, alert_every=3600.0)
health_service.add_check("unguarded_positions", _unguarded_position_problem, None, grace=60.0, alert_every=900.0, critical=True)


def _note(inst_id: str, code: str, reason: str) -> None:
    dashboard_api.note_scan(scan_status, inst_id, code, reason)


def asset_class_of(instrument_id: str) -> str:
    inst = AVAILABLE_INSTRUMENTS.get(instrument_id)
    return inst.market_type.value if inst else "unknown"


def is_instrument_market_open(instrument_id: str, now: datetime | None = None) -> bool:
    inst = AVAILABLE_INSTRUMENTS.get(instrument_id)
    if not inst:
        return False
    return session_calendar.is_market_open(inst.market_type, instrument_id, now)


def _strict_binance_price(instrument_id: str) -> float | None:
    """Binance last price with NO fallback (None on any failure)."""
    import urllib.request

    sym = BINANCE_SYMBOLS.get(instrument_id)
    if not sym:
        return None
    url = f"https://api.binance.com/api/v3/ticker/price?symbol={sym}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=1.5) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    price = float(data.get("price", 0.0))
    return price if price > 0 else None


def _strict_yahoo_price(instrument_id: str) -> float | None:
    """Yahoo regularMarketPrice only if regularMarketTime is fresh (<= 120s old)."""
    import time
    import urllib.request

    sym = YAHOO_SYMBOLS.get(instrument_id)
    if not sym:
        return None
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1m&range=1d"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=2.5) as resp:
        meta = json.loads(resp.read().decode("utf-8"))["chart"]["result"][0]["meta"]
    price = float(meta.get("regularMarketPrice") or 0.0)
    quote_ts = float(meta.get("regularMarketTime") or 0.0)
    if price <= 0 or (time.time() - quote_ts) > YAHOO_MAX_QUOTE_AGE_SECONDS:
        return None
    return price


def _fetch_live_price_raw(instrument_id: str) -> tuple[float | None, str]:
    """Network fetch of a real, fresh price with automatic provider failover."""
    try:
        if instrument_id in BINANCE_SYMBOLS:
            try:
                p = _strict_binance_price(instrument_id)
                if p:
                    return p, "binance_rest"
            except Exception:
                pass
            q = fetch_binance_vision_price(BINANCE_SYMBOLS[instrument_id])
            if q:
                return q.price, q.provider
        if instrument_id in ("XAU-USD", "XAG-SILVER", "HG-COPPER", "WTI-CRUDE"):
            p, src = fetch_metal_price(instrument_id)
            if p:
                return p, src
        if instrument_id in ("AAPL-EQUITY", "NVDA-AI", "TSLA-AUTO", "SPY-INDEX", "QQQ-TECH"):
            p, src = fetch_equity_price(instrument_id)
            if p:
                return p, src
        if instrument_id in YAHOO_SYMBOLS:
            p = _strict_yahoo_price(instrument_id)
            if p:
                return p, "yahoo"
    except Exception as e:  # network / parse errors -> no price
        logger.debug(f"live price fetch failed for {instrument_id}: {e}")
    return None, "no_live_price"


# One instrument, one price basis. Metals/equities fail over between providers that quote DIFFERENT
# things (gold-api spot copper 6.11 vs Yahoo HG=F futures 5.99). 2026-11-16: a short copper position saw
# the futures quote for one tick, "hit" its take-profit at 5.99, and was then filled at the spot 6.114
# for a loss. The first provider seen is the anchor; when another provider takes over, the gap between
# them is measured once at the switch and only that provider's MOVES are followed after it.
_price_anchor: dict[str, tuple[str, float, float]] = {}   # instrument -> (provider family, last price, unix time)
_price_basis: dict[tuple[str, str], float] = {}           # (instrument, other family) -> anchor / other
PRICE_ANCHOR_MAX_AGE_SECONDS = 6 * 3600.0
PRICE_BASIS_MAX_GAP = 0.05  # a provider more than 5% away from the anchor is a bad feed, not a basis


def _source_family(source: str) -> str:
    for suffix in ("_cached", "_delayed"):
        if source.endswith(suffix):
            source = source[: -len(suffix)]
    return source


def _rebase_to_anchor(instrument_id: str, price: float, source: str) -> float | None:
    """Return `price` on the instrument's anchor basis (None when the provider cannot be trusted)."""
    import time

    if instrument_id in BINANCE_SYMBOLS:
        return price  # crypto fails over between mirrors of the same Binance market
    family = _source_family(source)
    now = time.time()
    anchor = _price_anchor.get(instrument_id)
    stale = anchor is not None and (now - anchor[2]) > PRICE_ANCHOR_MAX_AGE_SECONDS
    flat = abs(venue_adapter.positions.get(instrument_id, 0.0)) < 1e-12
    if anchor is None or anchor[0] == family or (stale and flat):
        _price_anchor[instrument_id] = (family, price, now)
        for key in [k for k in _price_basis if k[0] == instrument_id]:
            del _price_basis[key]
        return price
    key = (instrument_id, family)
    if key not in _price_basis:
        ratio = anchor[1] / price
        if abs(ratio - 1.0) > PRICE_BASIS_MAX_GAP:
            logger.warning(f"[price] {instrument_id}: {family} quote {price:g} is {abs(ratio - 1.0):.1%} away from "
                           f"{anchor[0]} {anchor[1]:g} - ignored")
            return None
        _price_basis[key] = ratio
        logger.warning(f"[price] {instrument_id}: provider switched {anchor[0]} -> {family}; "
                       f"basis {ratio:.5f} applied so the switch is not read as a price move")
    return price * _price_basis[key]


def get_live_price(instrument_id: str) -> tuple[float | None, str]:
    """Return (price, source) from a fresh live source, or (None, reason).

    Order: Binance WebSocket quote (<= 10s old) -> short-TTL cache of real prices
    (10s crypto, 60s others) -> strict REST fetch. START_PRICES, synthetic candles and the
    benchmark cache are NEVER returned. Use for every execution / entry / exit decision.
    """
    import time

    try:
        cb_lookup = {"BTC-USDT": "BTC-USD", "ETH-USDT": "ETH-USD"}.get(instrument_id, instrument_id)
        for ws_name, ws_adapter in (
            ("binance_ws", feed_manager.binance_ws),
            ("bybit_ws", getattr(feed_manager, "bybit_ws", None)),
            ("gateio_ws", getattr(feed_manager, "gateio_ws", None)),
            ("bitfinex_ws", getattr(feed_manager, "bitfinex_ws", None)),
            ("coinbase_ws", getattr(feed_manager, "coinbase_ws", None)),
            ("okx_ws", getattr(feed_manager, "okx_ws", None)),
            ("kraken_ws", getattr(feed_manager, "kraken_ws", None)),
        ):
            if ws_adapter is None:
                continue
            lookup_key = cb_lookup if ws_name == "coinbase_ws" else instrument_id
            quote = ws_adapter.latest_quotes.get(lookup_key)
            if quote is not None and (utc_now() - quote.received_at).total_seconds() <= 10.0:
                p = float((quote.bid_price + quote.ask_price) / 2)
                if p > 0:
                    _live_price_cache[instrument_id] = (p, time.time(), ws_name)
                    return p, ws_name
    except Exception:
        pass

    # Metals have a real-time Binance futures feed (3s source cache). A 60s TTL here made stops/trails
    # on silver react to prices up to a minute old: the 2026-11-17 XAG short saw its peak late, its
    # trail lag, and the stop fire on "binance_fapi_cached". Only slow providers keep the long TTL.
    if asset_class_of(instrument_id) == MarketType.CRYPTO_SPOT.value:
        ttl = 10.0
    elif instrument_id in ("XAU-USD", "XAG-SILVER"):
        ttl = 3.0
    else:
        ttl = 60.0
    cached = _live_price_cache.get(instrument_id)
    if cached and (time.time() - cached[1]) <= ttl:
        return cached[0], f"{cached[2]}_cached"

    price, source = _fetch_live_price_raw(instrument_id)
    if price and price > 0:
        price = _rebase_to_anchor(instrument_id, price, source)
    if price and price > 0:
        _live_price_cache[instrument_id] = (price, time.time(), source)
        venue_adapter.set_market_price(instrument_id, price)
        _benchmark_market_prices[instrument_id] = price
        return price, source
    return None, source


YAHOO_EXIT_MAX_QUOTE_AGE_SECONDS = 1200.0


def get_exit_price(instrument_id: str) -> tuple[float | None, str]:
    """Price for REDUCING/closing risk only.

    Same as get_live_price, but if no fresh quote exists it accepts a real exchange quote that is
    delayed up to 20 minutes (free Yahoo futures feeds lag ~10 min). Never used to open risk, so
    delayed data cannot create fake entries, but open positions are never stuck unmanaged.
    """
    price, source = get_live_price(instrument_id)
    if price is not None:
        return price, source
    delayed = _fetch_delayed_exit_price(instrument_id)
    if delayed:
        delayed = _rebase_to_anchor(instrument_id, delayed, "yahoo_delayed")
    return (delayed, "yahoo_delayed") if delayed else (None, source)


def _fetch_delayed_exit_price(instrument_id: str) -> float | None:
    """Real Yahoo quote no older than YAHOO_EXIT_MAX_QUOTE_AGE_SECONDS (exits only)."""
    import time
    import urllib.request

    sym = YAHOO_SYMBOLS.get(instrument_id)
    if not sym:
        return None
    try:
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1m&range=1d"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            meta = json.loads(resp.read().decode("utf-8"))["chart"]["result"][0]["meta"]
        p = float(meta.get("regularMarketPrice") or 0.0)
        age = time.time() - float(meta.get("regularMarketTime") or 0.0)
        if p > 0 and age <= YAHOO_EXIT_MAX_QUOTE_AGE_SECONDS:
            return p
    except Exception as e:
        logger.debug(f"delayed exit price fetch failed for {instrument_id}: {e}")
    return None


def compute_equity() -> float:
    """Cash + signed mark-to-market of open positions (shorts carry negative qty)."""
    equity = float(venue_adapter.cash)
    for i, q in venue_adapter.positions.items():
        if abs(q) < 1e-12:
            continue
        px = float(venue_adapter.current_market_prices.get(i, 0.0) or 0.0)
        if px <= 0:
            px = float((active_position_targets.get(i) or {}).get('entry_price') or _benchmark_market_prices.get(i, 0.0) or 0.0)
        inst = AVAILABLE_INSTRUMENTS.get(i)
        if inst and inst.base_asset == "USD" and px > 10.0:
            equity += q
        else:
            equity += q * px
    return equity


def day_start_equity() -> float:
    """Equity at the first check of the current UTC day."""
    today = utc_now().date().isoformat()
    if _day_start_equity["date"] != today or _day_start_equity["equity"] is None:
        _day_start_equity["date"] = today
        _day_start_equity["equity"] = compute_equity()
    return float(_day_start_equity["equity"])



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
        default=1.0, gt=0, description="Default stop loss percentage for trade protection"
    )
    default_take_profit_pct: float = Field(
        default=2.0, gt=0, description="Default take profit percentage (>= 1.8R and > 3x round-trip cost)"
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
        default=62.0, ge=50.0, le=99.9, description="Minimum multi-agent consensus probability required to trigger trades (e.g., 55% to 95%)"
    )
    # Market Category Switches (Toggle Which Markets The Bot Scans & Trades)
    trade_crypto: bool = Field(default=True, description="Enable trading on Crypto (Binance & MT4/MT5)")
    trade_forex: bool = Field(default=False, description="Enable trading on Forex Majors and Crosses")
    trade_commodities: bool = Field(default=True, description="Enable trading on Commodities (Gold, Silver, Copper, Oil)")
    trade_gold_silver: bool = Field(default=True, description="Enable trading on Gold (XAU-USD) and Silver (XAG-SILVER)")
    trade_equities: bool = Field(default=False, description="Enable trading on Equities & Indices (SPY, QQQ, NVDA, AAPL, TSLA)")
    weekday_metals_focus: bool = Field(
        default=True,
        description="Priority scheduling: prioritize Gold and Silver scalps on weekdays (Mon-Fri) when institutional metals liquidity is at peak."
    )
    max_concurrent_positions: int = Field(default=6, ge=0, le=1000, description="Maximum open concurrent positions (0 = unlimited)")
    max_position_hold_minutes: float = Field(default=45.0, ge=1.0, description="Symmetric time stop: close if MFE < 0.3R by half this many minutes (tighten to -0.5R), or no progress by this many minutes, regardless of direction. Never force-closes a trade already past +0.5R MFE.")
    risk_per_trade_pct: float = Field(default=0.5, gt=0, le=5.0, description="Fixed-fractional equity risk per trade (percent)")
    high_conviction_boost: bool = Field(default=True, description="When every agent + AI model is very confident, size up to the largest safe lot")
    high_conviction_max_risk_pct: float = Field(default=2.0, ge=0.1, le=5.0, description="Max equity % lost at the stop on a high-conviction trade")
    position_size_multiplier: float = Field(default=1.0, ge=0.25, le=10.0, description="Operator lot-size multiplier applied on top of risk-based sizing (still capped by max notional / exposure / cash)")
    max_risk_per_trade_usd: float = Field(default=0.65, gt=0, le=50.0, description="Hard net-of-fees dollar cap on initial risk per trade across all lanes")
    max_net_loss_usd: float = Field(default=0.85, gt=0, le=50.0, description="Emergency realized-net-USD loss ceiling enforced per open trade in guardian loop")
    partial_take_profit_enabled: bool = Field(default=True, description="Book 60% profit at early target and trail remaining 40% runner")
    retest_entry_enabled: bool = Field(default=True, description="Queue pullback/retest entries instead of chasing extended impulse bars")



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
retest_entry_queue = RetestEntryQueue()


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
                if isinstance(data, list):
                    return data
        except Exception as e:
            logger.warning(f"Failed to read trades ledger from {TRADES_LEDGER_PATH}: {e}")

    # v2: never seed fabricated trades; an empty ledger is the honest starting point
    return []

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
mistake_memory = _postmortem.MistakeMemory()
try:
    _postmortem.backfill(trade_pnl_history, mistake_memory)
except Exception as _bf_exc:  # never block startup on the review log
    logger.warning(f"post-mortem backfill failed: {_bf_exc}")
# Synchronize venue adapter cash balance with initial capital + all historical realized profit
_total_ledger_profit = sum(t.get("realized_pnl", 0.0) for t in trade_pnl_history)
venue_adapter.cash = round(1000.0 + _total_ledger_profit, 2)

# Map instrument_id -> list of (entry_price, quantity) for FIFO PnL calculation
position_entry_history: dict[str, list[dict[str, float]]] = {}

# Active Targets & Open Position State Persistence
active_position_targets: dict[str, dict[str, Any]] = {}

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
                    # v2: venue cash is persisted directly (older files lack it -> keep ledger-derived cash)
                    if isinstance(state.get("cash"), (int, float)):
                        venue_adapter.cash = float(state["cash"])
                    for inst_id, qty in positions.items():
                        venue_adapter.positions[inst_id] = float(qty)
                    for inst_id, q_list in entries.items():
                        position_entry_history[inst_id] = q_list
                    for inst_id, t_dict in targets.items():
                        active_position_targets[inst_id] = t_dict
                    logger.info(f"Restored {len(positions)} open positions from {POSITIONS_PERSISTENCE_PATH}")
        except Exception as e:
            logger.warning(f"Failed to restore positions from {POSITIONS_PERSISTENCE_PATH}: {e}")

_POSITIONS_PERSIST_LOCK = threading.Lock()


def save_persistent_positions() -> None:
    """Save active positions, entry queues, and targets atomically to disk."""
    with _POSITIONS_PERSIST_LOCK:
        try:
            POSITIONS_PERSISTENCE_PATH.parent.mkdir(parents=True, exist_ok=True)
            state = {
                "positions": {k: v for k, v in venue_adapter.positions.items() if abs(v) > 1e-6},
                "entries": {k: v for k, v in position_entry_history.items() if v},
                "targets": active_position_targets,
                "cash": venue_adapter.cash,
                "swing_wait_for_cross": dict(globals().get("_daily_trend_state", {}).get("wait_for_cross", {})),
                "saved_at": utc_now().isoformat(),
            }
            tmp_path = POSITIONS_PERSISTENCE_PATH.with_name(
                f"{POSITIONS_PERSISTENCE_PATH.stem}.{os.getpid()}.{threading.get_ident()}.tmp"
            )
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(state, f, indent=2)
            # Windows refuses to replace a file another process has open (dashboard readers, editors,
            # AV scans) with WinError 5; it clears within milliseconds, so retry briefly instead of
            # dropping this save.
            for attempt in range(6):
                try:
                    tmp_path.replace(POSITIONS_PERSISTENCE_PATH)
                    break
                except PermissionError:
                    if attempt == 5:
                        raise
                    time.sleep(0.05 * (attempt + 1))
        except Exception as e:
            logger.error(f"Error persisting positions to {POSITIONS_PERSISTENCE_PATH}: {e}")
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:  # noqa: BLE001
                pass

# Load any active positions from disk
load_persistent_positions()


def _backup_files(dest: Path, files: list[Path]) -> list[str]:
    import shutil

    dest.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for f in files:
        if f.exists():
            shutil.copy2(f, dest / f.name)
            copied.append(str(dest / f.name))
    return copied


def _clear_live_trade_memory() -> None:
    mem = skills_adapter.trade_memory_engine
    mem.setup_stats = {}
    mem.episodic_reflections = {}
    mem.trade_logs = []
    mem.save_to_disk()


def run_v2_migration(data_dir: Path = DATA_DIR) -> dict[str, Any]:
    """One-time, idempotent v2 migration.

    Backs up trade memory + ledger to data/backups/pre_v2_<date>/, quarantines ledger trades
    without code_version into trades_ledger_legacy.json and resets learned live stats once.
    """
    backups = data_dir / "backups"
    marker = backups / "v2_migration.done"
    report: dict[str, Any] = {"backup": None, "quarantined": 0, "memory_reset": False}
    if not any(p.name.startswith("pre_v2_") for p in backups.glob("pre_v2_*")):
        dest = backups / f"pre_v2_{utc_now().strftime('%Y%m%d')}"
        _backup_files(dest, [skills_adapter.trade_memory_engine.persistence_path, TRADES_LEDGER_PATH])
        report["backup"] = str(dest)

    legacy = [t for t in trade_pnl_history if not t.get("code_version")]
    if legacy:
        save_persistent_positions()  # persist venue cash directly before the ledger shrinks
        legacy_path = data_dir / "trades_ledger_legacy.json"
        existing: list[dict[str, Any]] = []
        try:
            existing = json.loads(legacy_path.read_text(encoding="utf-8"))
            if not isinstance(existing, list):
                existing = []
        except (OSError, ValueError):
            existing = []
        legacy_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = legacy_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(existing + legacy, indent=2), encoding="utf-8")
        tmp.replace(legacy_path)
        trade_pnl_history[:] = [t for t in trade_pnl_history if t.get("code_version")]
        save_persistent_trades(trade_pnl_history)
        report["quarantined"] = len(legacy)

    if not marker.exists():
        _clear_live_trade_memory()
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(utc_now().isoformat(), encoding="utf-8")
        report["memory_reset"] = True
    if report["backup"] or report["quarantined"] or report["memory_reset"]:
        logger.info(f"[v2 migration] {report}")
    return report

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
    exit_trigger: str | None = Field(default=None, description="Exit reason recorded on the closed trade")
    expected_price: float | None = Field(default=None, description="Price the caller expects; slippage is measured against it")
    idempotency_key: str | None = Field(default=None, description="Same key twice within 24h -> second order refused")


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
    parameters: dict[str, Any] = {"fast_period": 5, "slow_period": 15}
    exp_id = f"exp_{strategy_id}_{int(utc_now().timestamp())}"

    record = experiment_registry.run_walk_forward_trial(
        experiment_id=exp_id,
        strategy=strategy,
        instrument=inst,
        events=events,
        train_split_ratio=train_split_ratio,
        parameters=parameters,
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

# Continuous Autonomous Self-Improving Backtest State (persisted across restarts)
CONTINUOUS_BACKTEST_STATE_PATH = Path("data/continuous_backtest_state.json")
continuous_backtest_config: dict[str, Any] = {
    "enabled": True,
    "interval_seconds": 21600,  # every 6h: 4000+ cycles at 5 min never found a promotable param set and the CPU
    # (GIL-bound even in a thread) stalled the event loop. Walk-forward reports only; never touches live memory
    "last_run_timestamp": 0.0,
    "current_index": 0,
    "instruments": ["BTC-USDT", "ETH-USDT", "SOL-USDT", "XAU-USD"],
    "timeframe": "15m",
    "bars_count": 1000,
    "generations": 3,
    "total_cycles_completed": 0,
    "total_lessons_accumulated": 0,
    "last_cycle_summary": "Initializing continuous autonomous backtesting loop...",
    "reports": {},
    "promotion_candidates": {},
}


def _load_continuous_backtest_state() -> None:
    if CONTINUOUS_BACKTEST_STATE_PATH.exists():
        try:
            saved = json.loads(CONTINUOUS_BACKTEST_STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                for key in (
                    "enabled", "last_run_timestamp", "current_index",  # interval comes from code, not stale state
                    "total_cycles_completed", "total_lessons_accumulated", "last_cycle_summary",
                    "reports", "promotion_candidates",
                ):
                    if key in saved:
                        continuous_backtest_config[key] = saved[key]
        except Exception as e:
            logger.warning(f"Failed loading continuous backtest state: {e}")


def _save_continuous_backtest_state() -> None:
    try:
        CONTINUOUS_BACKTEST_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp = CONTINUOUS_BACKTEST_STATE_PATH.with_name(
            f"{CONTINUOUS_BACKTEST_STATE_PATH.stem}.{os.getpid()}.{threading.get_ident()}.tmp"
        )
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(continuous_backtest_config, f, indent=2)
        tmp.replace(CONTINUOUS_BACKTEST_STATE_PATH)
    except Exception as e:
        logger.warning(f"Failed persisting continuous backtest state: {e}")


_load_continuous_backtest_state()


_desk_news_cache: dict[str, Any] = {"at": 0.0, "data": None}
EQUITY_HISTORY_PATH = DATA_DIR / "equity_history.json"
_equity_hist: dict[str, Any] = {"pts": None, "last": 0.0}


def _equity_points() -> list[list[float]]:
    if _equity_hist["pts"] is None:
        try:
            _equity_hist["pts"] = json.loads(EQUITY_HISTORY_PATH.read_text(encoding="utf8"))
        except (OSError, ValueError):
            _equity_hist["pts"] = []
    pts: list[list[float]] = _equity_hist["pts"]
    return pts


def _sample_equity() -> None:
    """Record (unix_ts, equity) at most every 30s so the desk curve survives reloads and restarts. Never raises."""
    try:
        now = time.time()
        if now - _equity_hist["last"] < 30:
            return
        _equity_hist["last"] = now
        pts = _equity_points()
        pts.append([round(now, 1), round(float(compute_equity()), 2)])
        del pts[:-2880]  # ~24h at 30s
        tmp = EQUITY_HISTORY_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(pts), encoding="utf8")
        tmp.replace(EQUITY_HISTORY_PATH)
    except Exception:
        pass


@app.get("/api/v1/desk/equity")
def get_desk_equity() -> dict[str, Any]:
    return {"points": _equity_points()}


def _instrument_news_sentiment(instrument_id: str) -> dict[str, Any]:
    """Per-instrument news verdict for the consensus engine: needs >= 2 tagged headlines and |mood| >= 25."""
    try:
        row = (_desk_news_intel().get("per_instrument") or {}).get(instrument_id) or {}
    except Exception:
        row = {}
    n = int(row.get("headlines", 0) or 0)
    mood = float(row.get("mood", 0) or 0)
    sentiment = "NEUTRAL"
    if n >= 2 and mood >= 25:
        sentiment = "BULLISH"
    elif n >= 2 and mood <= -25:
        sentiment = "BEARISH"
    return {"score": round(mood / 100.0, 2), "sentiment": sentiment, "flagged_events": [],
            "headlines": n, "source": "desk_news_intel" if row else "no_headlines"}


def _desk_news_intel() -> dict[str, Any]:
    """Headlines windowed to 6h, tagged to enabled instruments and scored with the finance lexicon (30s cache)."""
    if _desk_news_cache["data"] is not None and time.time() - _desk_news_cache["at"] < 30:
        return _desk_news_cache["data"]
    enabled = [i for i, inst in AVAILABLE_INSTRUMENTS.items() if not _category_disabled(inst)]
    arts = [a.model_dump() for a in feed_manager.gdelt_news.recent_articles]
    data = build_news_intel(arts, window_hours=6.0, market_ids=enabled)
    _desk_news_cache.update(at=time.time(), data=data)
    return data


_whale_refresh = {"at": 0.0}


def _desk_whale_reports() -> dict[str, Any]:
    """Cached whale reports for enabled crypto markets; refreshes stale ones at most every 30s (never raises)."""
    ids = [i for i, inst in AVAILABLE_INSTRUMENTS.items() if not _category_disabled(inst) and whale_intelligence_adapter._symbol_to_futures(i)]
    now = time.time()
    stale = [i for i in ids if (whale_intelligence_adapter._cache.get(i) or (0.0,))[0] < now - 60.0]
    if stale and now - _whale_refresh["at"] > 30.0:
        _whale_refresh["at"] = now

        async def _go() -> None:
            await asyncio.wait_for(asyncio.gather(*(
                whale_intelligence_adapter.get_whale_intelligence(i, _benchmark_market_prices.get(i) or START_PRICES.get(i, 100.0)) for i in stale[:12]
            ), return_exceptions=True), timeout=8.0)

        try:
            asyncio.run(_go())
        except Exception:
            pass
    return {i: whale_intelligence_adapter._cache[i][1] for i in ids if i in whale_intelligence_adapter._cache}


@app.get("/api/v1/desk/news")
def get_desk_news() -> dict[str, Any]:
    return _desk_news_intel()


@app.get("/api/v1/desk/agents")
def get_desk_agents() -> dict[str, Any]:
    """Per-agent reports: stage events from the engine log plus crawler/social/size/risk standing status."""
    news = _desk_news_intel()
    agent_reports.report(
        "crawler", "DONE" if news["feeds_total"] else "IDLE",
        f"{news['feeds_total']} feeds · {news['headlines_on_markets']} headlines on your markets ({int(news['window_hours'])} h)",
        float(news["headlines_on_markets"]),
    )
    mv = news.get("movers") or []
    moves = " · ".join(f"{m['instrument']} {m['mood']:+d}" for m in mv)
    tr = news.get("trend", 0)
    trend = f" · trend {'improving' if tr > 5 else 'worsening' if tr < -5 else 'steady'} ({tr:+d})"
    agent_reports.report(
        "social", "DONE" if news["headlines_on_markets"] else "IDLE",
        f"{news['headlines_on_markets']} headlines in {int(news['window_hours'])} h: {news['bullish']} bullish · {news['bearish']} bearish · {news['neutral']} neutral{trend}"
        + (f" · movers {moves}" if moves else "") + f" · confidence {news.get('confidence', 0)}%",
        float(news["mood"]),
    )
    try:
        w = whale_scanner.summarize(_desk_whale_reports())
        agent_reports.report("whale", w["status"], w["message"], w["score"])
    except Exception:
        agent_reports.report("whale", "IDLE", "Whale scanner unavailable")
    snap = agent_reports.snapshot()
    cfg = active_trading_config
    if snap["size"] is None:
        agent_reports.report("size", "READY", f"Slot ${cfg.trading_slot_size_usd:g} · risk {cfg.risk_per_trade_pct:g}% per trade · cap ${cfg.max_position_notional_usd:g}")
    if snap["risk"] is None:
        agent_reports.report("risk", "WATCHING", f"Daily loss limit ${cfg.max_daily_loss_usd:g} · kill switch {'ON' if kill_switch.is_active() else 'clear'}")
    if snap["chief"] is None:
        agent_reports.report("chief", "WATCH", "Waiting for the first scan")
    if snap["vet"] is None:
        agent_reports.report("vet", "READY", "AI pre-trade gate ready; it speaks when a setup reaches it")
    if snap["fills"] is None:
        agent_reports.report("fills", "READY", f"{len(venue_adapter.positions)} tracked; waiting for an approved setup")
    return {"agents": agent_reports.snapshot(), "news": {k: news[k] for k in ("mood", "trend", "confidence", "movers", "top_market", "headlines_on_markets", "bullish", "bearish", "neutral", "feeds_total")}}


@app.get("/desk", include_in_schema=False)
def get_ai_desk() -> FileResponse:
    """Serve the one-screen AI Desk operator view."""
    return FileResponse(static_dir / "desk.html")


@app.get("/backtest", include_in_schema=False)
def get_backtest_dashboard() -> FileResponse:
    """Serve the dedicated, isolated Backtesting & Self-Improvement Dashboard."""
    return FileResponse(static_dir / "backtest.html")


@app.get("/strategy-lab", include_in_schema=False)
def get_strategy_lab_dashboard() -> FileResponse:
    """Serve the Strategy Lab: offline setup-validation results and trade log."""
    return FileResponse(static_dir / "strategy_lab.html")


_RESEARCH_DIR = Path(__file__).parent.parent.parent.parent / "data" / "research"
_SETUP_POLICY_PATH = Path(__file__).parent.parent.parent.parent / "data" / "setup_policy.json"


@app.get("/api/v1/research/setup-validation")
def get_setup_validation_summary() -> dict[str, Any]:
    """Return the offline setup-validation summary (win rate, PF, expectancy, KEEP/DISABLE flag).

    Always re-reads from disk so this reflects the latest validator run without a server restart.
    """
    path = _RESEARCH_DIR / "setup_validation.json"
    if not path.exists():
        return {"available": False, "message": "No validation run yet. Run scripts/validate_setups.py."}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return {"available": False, "message": f"Could not read validation report: {exc}"}
    data["available"] = True
    data["generated_at"] = datetime.fromtimestamp(path.stat().st_mtime, UTC).isoformat()
    return data


@app.get("/api/v1/research/setup-validation/trades")
def get_setup_validation_trades(
    setup: str | None = None, symbol: str | None = None, limit: int = 300
) -> dict[str, Any]:
    """Return the individual historical trades the offline validator took, optionally filtered."""
    path = _RESEARCH_DIR / "setup_validation_trades.json"
    if not path.exists():
        return {"available": False, "trades": [], "message": "No trade log yet. Run scripts/validate_setups.py."}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        return {"available": False, "trades": [], "message": f"Could not read trade log: {exc}"}
    trades = data.get("trades", [])
    if setup:
        trades = [t for t in trades if t.get("setup") == setup]
    if symbol:
        trades = [t for t in trades if t.get("symbol") == symbol]
    return {
        "available": True,
        "generated_at": data.get("generated_at"),
        "total_trades": data.get("total_trades"),
        "returned_trades": min(limit, len(trades)),
        "trades": trades[:limit],
    }


@app.get("/api/v1/research/setup-policy")
def get_setup_policy() -> dict[str, Any]:
    """Return the current evidence-based setup allow/deny policy (data/setup_policy.json)."""
    if not _SETUP_POLICY_PATH.exists():
        return {"validator_version": None, "setups": {}}
    try:
        return json.loads(_SETUP_POLICY_PATH.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return {"validator_version": None, "setups": {}}


@app.get("/api/v1/research/service-status")
def get_research_service_status() -> dict[str, Any]:
    """Status of the continuous strategy-research service: idle/running, last run, history."""
    return research_service.status()


@app.get("/api/v1/research/loss-investigations")
def get_loss_investigations() -> dict[str, Any]:
    """Root cause of every losing trade and the fixes the entry path applies."""
    from trading_platform.learning.loss_investigator import loss_investigator
    return loss_investigator.report()


@app.get("/api/v1/research/shadow-setups")
def get_shadow_setups() -> dict[str, Any]:
    """Ebook setups running in shadow (no orders): virtual trades, scores and promotion status."""
    return shadow_logger.report()


@app.get("/api/v1/analysis/chart-read/{instrument_id}")
async def get_chart_read(instrument_id: str) -> dict[str, Any]:
    """Book-style chart read (structure 1h/4h/1d, liquidity, premium/discount, FVGs, EMA stack) from 1h candles."""
    events = await asyncio.to_thread(fetch_candles_for_instrument, instrument_id, 720, "1h")
    bars = _events_to_bars(events or [])[:-1]          # drop the forming bar
    res = await asyncio.to_thread(_chart_read.chart_read, bars)
    if res.get("available"):
        _chart_read_store[instrument_id] = (time.time(), res)
    model = _chart_read.load_model() or {}
    res["direction_model"] = {"active": bool(model.get("active")), "oos_auc": model.get("oos_auc"),
                              "baseline_auc": model.get("baseline_auc"),
                              "note": "descriptive read; no directional probability until the model passes validation"}
    res["instrument_id"], res["bars"] = instrument_id, len(bars)
    return res


@app.get("/api/v1/analysis/fundamentals/{instrument_id}")
async def get_fundamental_read(instrument_id: str) -> dict[str, Any]:
    """Fundamental read: gold macro (real yields, dollar, breakevens) or crypto positioning (funding, OI, L/S)."""
    res = dict(await asyncio.to_thread(_fundamental_read_sync, instrument_id))
    try:
        cal = await economic_calendar_shield.get_shield_status()
        res["economic_calendar"] = asdict(cal) if is_dataclass(cal) else cal
    except Exception as exc:  # noqa: BLE001
        res["economic_calendar"] = {"error": str(exc)}
    try:
        res["evidence"] = json.loads((Path(__file__).resolve().parents[3] / "data" / "research"
                                      / "fundamentals_study.json").read_text(encoding="utf-8")).get("generated_at")
    except (OSError, ValueError):
        res["evidence"] = None
    res["instrument_id"] = instrument_id
    return res


@app.get("/api/v1/research/book-filters")
def get_book_filters() -> dict[str, Any]:
    """Which ebook context filters research adopted for which live setups, with the evidence."""
    try:
        return json.loads(_book_context.ADOPTED_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"adopted": {}, "setups": {}}


@app.get("/api/v1/research/service-runs/{run_id}")
def get_research_service_run(run_id: str) -> dict[str, Any]:
    """Full detail (including the exact evidence for every change) for one past research run."""
    run = research_service.get_run(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Research run '{run_id}' not found")
    return run


@app.post("/api/v1/research/service-run-now")
async def trigger_research_service_run() -> dict[str, Any]:
    """Kick off an out-of-schedule research run in the background; poll service-status for progress."""
    if research_service.status()["status"] == "running":
        return {"status": "already_running"}
    asyncio.create_task(research_service.run_once(trigger="manual"))
    return {"status": "started"}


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
    # CPU-bound simulation: run it in a worker thread so the event loop (API, guardian, feeds, health
    # monitor) stays responsive. Called inline it froze the whole server for 5-11s per run.
    result = await asyncio.to_thread(
        engine.run_self_improving_backtest,
        events=events,
        generations_count=max(2, min(generations, 8)),
        timeframe=timeframe,
    )

    # Backtest trades are NEVER written to live trade memory or the live supervisor.
    latest_backtest_results[result.backtest_id] = result
    continuous_backtest_config["total_lessons_accumulated"] += len(result.learned_optimizations)
    _save_continuous_backtest_state()
    return result.model_dump()


@app.get("/api/v1/backtest/continuous/status")
async def get_continuous_backtest_status() -> dict[str, Any]:
    """Get status and metrics for the continuous background self-improvement engine."""
    return {
        **continuous_backtest_config,
        "active_models_in_memory": len(skills_adapter.trade_memory_engine.setup_stats),
        "episodic_reflections_count": len(skills_adapter.trade_memory_engine.episodic_reflections),
        "total_historical_runs": len(latest_backtest_results),
        "active_strategy_params": strategy_registry.all_params(),
        "research_service": research_service.status(),
    }


@app.post("/api/v1/strategy/parameters/apply")
async def apply_strategy_parameters(instrument_id: str, parameters: dict[str, Any]) -> dict[str, Any]:
    """Manually or programmatically update active strategy parameters for an instrument."""
    strategy_registry.update_params(instrument_id, parameters, source="manual_override")
    return {"status": "ok", "instrument_id": instrument_id, "active_parameters": strategy_registry.get_params(instrument_id)}


@app.get("/api/v1/strategy/parameters")
async def get_all_strategy_parameters() -> dict[str, Any]:
    """Return active parameters across all instruments."""
    return {"status": "ok", "parameters": strategy_registry.all_params()}


@app.post("/api/v1/backtest/continuous/toggle")
async def toggle_continuous_backtest(enabled: bool) -> dict[str, Any]:
    """Enable or disable the continuous background self-improving backtest loop."""
    continuous_backtest_config["enabled"] = enabled
    _save_continuous_backtest_state()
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
            bars_count=max(1000, int(continuous_backtest_config.get("bars_count", 1000))),  # Binance klines max per request
            use_multiyear_history=True,
        )
        continuous_backtest_config["total_cycles_completed"] += 1
        oos = res.get("oos_metrics", {}) or {}
        promotable = bool(res.get("promotable", False))
        summary = (
            f"Walk-forward cycle #{continuous_backtest_config['total_cycles_completed']} on {inst_id}: "
            f"OOS trades {oos.get('trades', 0)}, PF {oos.get('profit_factor', 0.0)}, "
            f"expectancy ${oos.get('expectancy_usd', 0.0)}, net ${oos.get('net_pnl_usd', 0.0)}. "
            f"Promotable: {promotable}."
        )
        continuous_backtest_config.setdefault("reports", {})[inst_id] = {
            "at": utc_now().isoformat(), "oos_metrics": oos, "promotable": promotable,
            "best_parameters": res.get("best_parameters"),
        }
        if promotable:
            # Autonomous Self-Improvement: Promotable (OOS-validated) parameters are immediately promoted to active registry!
            best_p = res.get("best_parameters") or {}
            strategy_registry.update_params(inst_id, best_p, oos_metrics=oos, source="continuous_walk_forward")
            continuous_backtest_config.setdefault("promotion_candidates", {})[inst_id] = {
                "at": utc_now().isoformat(), "best_parameters": best_p, "oos_metrics": oos, "auto_promoted": True,
            }
            logger.info(f"[ContinuousSelfImprovement] 🚀 Auto-promoted verified parameters for {inst_id}: {best_p}")
            _log_engine({
                "event": "STRATEGY_AUTO_PROMOTED",
                "instrument_id": inst_id,
                "detail": f"Walk-forward OOS validated (PF {oos.get('profit_factor', 0.0):.2f}, Exp ${oos.get('expectancy_usd', 0.0):.2f}). Active params updated: {best_p}",
            })
        continuous_backtest_config["last_cycle_summary"] = summary
        logger.info(f"[ContinuousSelfImprovement] {summary}")
    except Exception as e:
        continuous_backtest_config["last_cycle_summary"] = f"Auto-backtest error on {inst_id}: {e}"
        logger.warning(f"[ContinuousSelfImprovement] Error: {e}")
    finally:
        _save_continuous_backtest_state()


async def run_continuous_backtest_daemon() -> None:
    """Dedicated non-blocking daemon running continuous walk-forward self-improvement independently
    of the high-frequency live autonomous trading scanner.
    """
    logger.info("[ContinuousBacktestDaemon] Started independent self-improvement loop.")
    await asyncio.sleep(5.0)
    while True:
        health_service.beat("continuous_backtest")
        try:
            await run_continuous_self_improvement_step()
        except asyncio.CancelledError:
            logger.info("[ContinuousBacktestDaemon] Stopped.")
            break
        except Exception as e:
            logger.warning(f"[ContinuousBacktestDaemon] Non-fatal cycle error: {e}")
        health_service.beat("continuous_backtest")
        await asyncio.sleep(15.0)


async def run_5y_pattern_discovery_daemon() -> None:
    """Periodically mine the 5-to-8 year archive via subprocess to auto-promote walk-forward strategies."""
    script_path = Path(__file__).resolve().parents[3] / "scripts" / "discover_5y_strategies.py"
    await asyncio.sleep(600.0)
    while True:
        health_service.beat("pattern_discovery_5y")
        try:
            if script_path.exists():
                proc = await asyncio.create_subprocess_exec(
                    sys.executable,
                    str(script_path),
                    cwd=str(script_path.parents[1]),
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT,
                )
                await asyncio.wait_for(proc.communicate(), timeout=300.0)
                from trading_platform.learning.historical_pattern_engine import reset_promoted_strategies_cache
                reset_promoted_strategies_cache()
        except asyncio.CancelledError:
            break
        except Exception as exc:
            logger.warning(f"[5YPatternDiscoveryDaemon] Cycle error: {exc}")
        await asyncio.sleep(12.0 * 3600.0)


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
    alerts_mod.raise_alert("risk", "critical", "Kill switch ACTIVATED", str(req.reason))
    return {"status": "activated", "reason": req.reason}


@app.get("/api/v1/safety/status")
def safety_status() -> dict[str, Any]:
    """Automatic kill-switch triggers, their limits and last readings, plus Discord delivery stats."""
    out = safety_monitor.run_checks(list(trade_pnl_history), compute_equity())
    out["kill_switch_reason"] = kill_switch.get_reason()
    out["discord"] = {"enabled": discord_notify.enabled(), **{k: v for k, v in discord_notify.stats.items()}}
    return out


@app.post("/risk/kill-switch/deactivate")
def release_kill_switch() -> dict[str, str]:
    """Release global kill switch."""
    kill_switch.deactivate()
    safety_monitor.acknowledge()  # operator override: the 30-day loss trigger stays quiet for 24h
    alerts_mod.raise_alert("risk", "warning", "Kill switch released")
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


@app.get("/api/v1/analysis/chart")
async def get_chart_analysis(instrument_id: str = "BTC-USDT", timeframe: str = "1m") -> dict[str, Any]:
    """The bot's own technical drawing pass (S/R zones, trendlines, patterns, fib, bias) for a chart."""
    from trading_platform.agents.chart_analysis import analyze_chart

    data = await get_market_candles(instrument_id=instrument_id, force_live=False, timeframe=timeframe)
    out = analyze_chart(data.get("candles", []), data.get("current_price"), instrument_id)
    out["instrument_id"] = instrument_id
    out["timeframe"] = timeframe
    return out


@app.get("/market/candles/history")
async def get_market_candles_history(
    instrument_id: str = "BTC-USDT", timeframe: str = "1m", before: int = 0, limit: int = 1000
) -> dict[str, Any]:
    """Older candles ending strictly before `before` (unix seconds) so the chart can scroll back like TradingView."""
    import asyncio
    import json
    import time
    import urllib.request

    if before <= 0:
        before = int(time.time())
    limit = max(1, min(int(limit), 3000))

    sym = BINANCE_SYMBOLS.get(instrument_id)
    interval = {"1m": "1m", "5m": "5m", "15m": "15m", "30m": "30m", "1h": "1h", "4h": "4h", "1d": "1d"}.get(timeframe)
    if sym and interval:
        def _fetch_binance_paged() -> tuple[list[dict[str, Any]], bool]:
            collected: list[dict[str, Any]] = []
            end_ms = int(before) * 1000 - 1
            exhausted = False
            while len(collected) < limit:
                batch = min(1000, limit - len(collected))
                url = (
                    f"https://api.binance.com/api/v3/klines?symbol={sym}&interval={interval}"
                    f"&endTime={end_ms}&limit={batch}"
                )
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
                with urllib.request.urlopen(req, timeout=6.0) as resp:
                    rows = json.loads(resp.read().decode("utf-8"))
                if not rows:
                    exhausted = True
                    break
                parsed = [
                    {
                        "time": int(r[0]) // 1000,
                        "open": float(r[1]),
                        "high": float(r[2]),
                        "low": float(r[3]),
                        "close": float(r[4]),
                        "volume": float(r[5]),
                        "is_prediction": False,
                    }
                    for r in rows
                ]
                collected = parsed + collected
                if len(rows) < batch:
                    exhausted = True
                    break
                end_ms = int(rows[0][0]) - 1
            return collected, exhausted

        try:
            candles, exhausted = await asyncio.to_thread(_fetch_binance_paged)
            return {"candles": candles[-limit:], "exhausted": exhausted}
        except Exception:
            return {"candles": [], "exhausted": False}

    yahoo_sym = YAHOO_SYMBOLS.get(instrument_id)
    if yahoo_sym and interval:
        def _fetch_yahoo_history() -> tuple[list[dict[str, Any]], bool]:
            y_cfg = {
                "1m": ("1m", 7 * 86400),
                "5m": ("5m", 59 * 86400),
                "15m": ("15m", 59 * 86400),
                "30m": ("30m", 59 * 86400),
                "1h": ("1h", 720 * 86400),
                "4h": ("1h", 720 * 86400),
                "1d": ("1d", 5 * 365 * 86400),
            }
            y_int, span_s = y_cfg.get(timeframe, ("1h", 180 * 86400))
            p2 = int(before)
            p1 = max(0, p2 - span_s)
            url = (
                f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_sym}"
                f"?interval={y_int}&period1={p1}&period2={p2}"
            )
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
            with urllib.request.urlopen(req, timeout=6.0) as resp:
                res_data = json.loads(resp.read().decode("utf-8"))
            result = res_data["chart"]["result"][0]
            timestamps = result.get("timestamp", [])
            quote = result["indicators"]["quote"][0]
            opens = quote.get("open", [])
            highs = quote.get("high", [])
            lows = quote.get("low", [])
            closes = quote.get("close", [])
            volumes = quote.get("volume", [])
            out: list[dict[str, Any]] = []
            for i, ts in enumerate(timestamps):
                c = closes[i] if i < len(closes) else None
                if c is None or ts is None or int(ts) >= int(before):
                    continue
                o = opens[i] if i < len(opens) and opens[i] is not None else c
                h = highs[i] if i < len(highs) and highs[i] is not None else max(o, c)
                lo = lows[i] if i < len(lows) and lows[i] is not None else min(o, c)
                v = float(volumes[i]) if volumes and i < len(volumes) and volumes[i] is not None else 100.0
                out.append(
                    {
                        "time": int(ts),
                        "open": float(o),
                        "high": float(h),
                        "low": float(lo),
                        "close": float(c),
                        "volume": v,
                        "is_prediction": False,
                    }
                )
            if timeframe == "4h" and out:
                bars_4h = resample_1h_to_4h(out)
                out = [
                    {
                        "time": int(d["ts"]),
                        "open": float(d["open"]),
                        "high": float(d["high"]),
                        "low": float(d["low"]),
                        "close": float(d["close"]),
                        "volume": float(d.get("volume", 0.0)),
                        "is_prediction": False,
                    }
                    for d in bars_4h
                    if int(d["ts"]) < int(before)
                ]
            return out[-limit:], True

        try:
            candles, exhausted = await asyncio.to_thread(_fetch_yahoo_history)
            return {"candles": candles, "exhausted": exhausted}
        except Exception:
            return {"candles": [], "exhausted": True}

    return {"candles": [], "exhausted": True}


@app.get("/market/candles")
async def get_market_candles(
    instrument_id: str = "BTC-USDT", force_live: bool = False, timeframe: str = "1m", limit: int = 200
) -> dict[str, Any]:
    """Retrieve OHLCV candle feed across multiple timeframes (1m, 5m, 15m, 1h, 4h, 1d)."""
    import asyncio
    import time

    if instrument_id not in _market_candle_history:
        raise HTTPException(status_code=404, detail=f"Instrument '{instrument_id}' not found.")

    valid_tf = {"1m", "5m", "15m", "30m", "1h", "4h", "1d"}
    if timeframe not in valid_tf:
        timeframe = "1m"
    fetch_limit = max(50, min(int(limit), 1500))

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
                # Ticker may fall back to benchmark/START_PRICES: do not touch venue marks here.
                _benchmark_market_prices[instrument_id] = instant_price
        except Exception:
            pass

    instant_price, real_24h_pct = _ticker_cache.get(instrument_id, (_benchmark_market_prices.get(instrument_id), 0.0))
    cache_key = f"{instrument_id}:{timeframe}"
    last_sync = _last_candle_sync.get(cache_key, 0.0)
    cached_tf = _timeframe_candle_cache.get(cache_key)

    events: list[MarketEvent] | None = None
    if timeframe == "1m":
        cur_hist = _market_candle_history.get(instrument_id, [])
        should_sync = force_live or (now_t - last_sync > 10.0) or len(cur_hist) < min(300, fetch_limit)
        if should_sync or len(cur_hist) < 10:
            live_events = await asyncio.to_thread(fetch_candles_for_instrument, instrument_id, max(500, fetch_limit), "1m")
            if live_events and len(live_events) >= 10:
                _market_candle_history[instrument_id] = live_events
                _last_candle_sync[cache_key] = now_t
        events = _market_candle_history.get(instrument_id, [])
    else:
        # If we have cached candles for this timeframe and force_live is false and not expired, return immediately
        if cached_tf and not force_live and (now_t - last_sync < 15.0) and len(cached_tf) >= min(250, fetch_limit):
            events = cached_tf
        else:
            # Fetch directly from exchange API
            live_tf = await asyncio.to_thread(fetch_candles_for_instrument, instrument_id, max(500, fetch_limit), timeframe)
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
                    step_map = {"5m": 5, "15m": 15, "30m": 30, "1h": 60, "4h": 240, "1d": 1440}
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
    for e in events[-fetch_limit:]:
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
    # Projected candles are UI-only: never appended to the analysis history
    # (signals/ATR) and never used as a venue mark.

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
        targets = active_position_targets.get(inst_id, {})
        usd_base_pos = bool(inst and inst.base_asset == "USD" and cur_price > 10.0)
        if usd_base_pos:
            # For USD-base pairs where quote is non-USD (e.g. USD-JPY quote JPY):
            # market value of position in USD is simply qty
            market_val = round(qty, 2)
            total_market_value += market_val
            cost_basis = round(qty, 2)
            total_cost_basis += cost_basis
            if qty > 0:
                gross_unrealized = round(((cur_price - avg_entry_price) / cur_price) * abs(qty), 2)
            else:
                gross_unrealized = round(((avg_entry_price - cur_price) / cur_price) * abs(qty), 2)
        else:
            market_val = round(qty * cur_price, 2)
            total_market_value += market_val
            cost_basis = avg_entry_price * qty
            total_cost_basis += cost_basis

            if qty > 0:
                gross_unrealized = round(market_val - cost_basis, 2)
            else:
                # For SHORT positions: profit is made when price drops below entry price
                # cost_basis and market_val are both negative (qty < 0)
                abs_qty = abs(qty)
                gross_unrealized = round((avg_entry_price - cur_price) * abs_qty, 2)

        entry_fees_usd = _position_entry_fees_usd(inst_id, abs(qty), avg_entry_price, inst)
        funding_paid_usd = float(targets.get("funding_paid") or 0.0)
        pos_dir = "LONG" if qty > 0 else "SHORT"
        if abs(qty) > 0 and avg_entry_price > 0 and cur_price > 0:
            net_unreal = realizable_net_pnl_usd(
                direction=pos_dir,
                entry_price=avg_entry_price,
                trigger_price=cur_price,
                quantity=abs(qty),
                instrument=inst,
                entry_fees_usd=entry_fees_usd,
                funding_paid_usd=funding_paid_usd,
                include_exit_slippage=True,
            )
        else:
            net_unreal = gross_unrealized
        unrealized_pnl = round(net_unreal, 2)
        notional_basis = abs(qty) if usd_base_pos else (abs(qty) * avg_entry_price)
        unrealized_pnl_pct = round((net_unreal / notional_basis) * 100.0, 2) if notional_basis > 0 else 0.0
        total_unrealized_pnl += unrealized_pnl

        stop_loss = targets.get("stop_loss")
        take_profit = targets.get("take_profit")
        prec = price_decimals(avg_entry_price)
        locked_profit_usd: float | None = None
        if stop_loss and abs(qty) > 0 and avg_entry_price > 0:
            locked_net = realizable_net_pnl_usd(
                direction=pos_dir,
                entry_price=avg_entry_price,
                trigger_price=float(stop_loss),
                quantity=abs(qty),
                instrument=inst,
                entry_fees_usd=entry_fees_usd,
                funding_paid_usd=funding_paid_usd,
                include_exit_slippage=True,
            )
            if locked_net > 0:
                locked_profit_usd = round(locked_net, 2)
        init_risk = float(targets.get("initial_risk") or 0.0)
        unreal_r = (
            round((((avg_entry_price - cur_price) if qty < 0 else (cur_price - avg_entry_price)) / init_risk), 2)
            if init_risk > 0
            else 0.0
        )

        positions_detail.append(
            {
                "instrument_id": inst_id,
                "side": pos_dir,
                "quantity": round(qty, 6 if abs(qty) < 0.1 else 4),
                "entry_price": round(avg_entry_price, prec),
                "current_price": round(cur_price, prec),
                "unrealized_pnl": round(unrealized_pnl, 2),
                "gross_unrealized_pnl": round(gross_unrealized, 2),
                "unrealized_pnl_pct": round(unrealized_pnl_pct, 2),
                "unrealized_r": unreal_r,
                "stop_loss": round(float(stop_loss), prec) if stop_loss else None,
                "take_profit": round(float(take_profit), prec) if take_profit else None,
                "locked_profit_usd": locked_profit_usd,
                "entry_fees_usd": round(entry_fees_usd, 4),
                "setup": targets.get("setup"),
                "lane": targets.get("lane"),
                "market_value_usd": market_val,
                "opened_at": targets.get("opened_at"),
                "status": "PROFIT" if unrealized_pnl >= 0 else "LOSS",
            }
        )

    cash = await venue_adapter.get_balance("USDT")
    # Gross Market Exposure (Absolute sum of open position values)
    gross_market_exposure = round(sum(abs(p["market_value_usd"]) for p in positions_detail), 2)
    # Total Portfolio Equity = Cash + signed mark-to-market of open positions (longs + shorts)
    total_portfolio_equity = round(compute_equity(), 2)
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


def _fee_rate(inst: Instrument | None) -> float:
    mtype = getattr(inst, "market_type", MarketType.CRYPTO_SPOT) if inst is not None else MarketType.CRYPTO_SPOT
    raw_rate = float(getattr(inst, "taker_fee_rate", 0.0) or 0.0) if inst is not None else 0.0
    if inst is not None and mtype != MarketType.CRYPTO_SPOT:
        rate = raw_rate or 0.0002
        return 0.0002 if (rate <= 0 or rate >= 0.001) else rate
    return raw_rate if raw_rate > 0 else 0.0005


def _position_entry_fees_usd(
    inst_id: str,
    abs_qty: float,
    entry_price: float,
    inst: Instrument | None,
) -> float:
    """Return remaining FIFO entry fees in USD for the currently open quantity."""
    lots = position_entry_history.get(inst_id) or []
    fee_r = _fee_rate(inst)
    usd_base = bool(inst is not None and inst.base_asset == "USD" and entry_price > 10.0)
    if lots:
        total_lot_qty = sum(max(0.0, float(lot.get("qty") or 0.0)) for lot in lots)
        total_lot_fee = 0.0
        for lot in lots:
            lq = max(0.0, float(lot.get("qty") or 0.0))
            lp = float(lot.get("price") or entry_price)
            l_notional = lq if usd_base else (lq * lp)
            total_lot_fee += float(lot["fee"]) if "fee" in lot else (l_notional * fee_r)
        if total_lot_qty > 0 and abs(total_lot_qty - abs_qty) <= 1e-6:
            return max(0.0, total_lot_fee)
        if total_lot_qty > 0:
            return max(0.0, total_lot_fee * (abs_qty / total_lot_qty))
    notional = abs_qty if usd_base else (abs_qty * entry_price)
    return max(0.0, notional * fee_r)


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value))
    except ValueError:
        try:
            dt = datetime.strptime(str(value), "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


# Crypto majors move together: after an intraday crypto loss, the same direction on any crypto waits 30m
# (2026-11-30: BTC short opened 1 minute after the identical ETH short was cut).
CRYPTO_CORRELATED_COOLDOWN_S = 1800.0
_crypto_loss_cooldown: dict[str, tuple[datetime, str]] = {}


def _record_closed_trade(trade: dict[str, Any], targets: dict[str, Any]) -> None:
    """Feed one completed LIVE trade exactly once to trade memory and the supervisor."""
    if str(trade.get("setup")) in (_trade_rules.MANUAL_SETUP, "ManualOrExecution"):
        _reentry_cooldown_until[trade["instrument_id"]] = utc_now() + timedelta(seconds=900 if float(trade["realized_pnl"]) <= 0 else 300)
        return  # manual / API orders are not a strategy: keep them out of setup statistics and gates
    direction = "LONG" if trade["action"] == "CLOSED_LONG" else "SHORT"
    net = float(trade["realized_pnl"])
    if net < 0 and asset_class_of(trade["instrument_id"]).startswith("crypto") and targets.get("lane") != "swing":
        _crypto_loss_cooldown[direction] = (utc_now() + timedelta(seconds=CRYPTO_CORRELATED_COOLDOWN_S), trade["instrument_id"])
    risk_usd = float(targets.get("initial_risk_usd") or 0.0)
    if risk_usd > 0:
        r_multiple = net / risk_usd
    else:
        entry = float(trade.get("entry_price") or 0.0)
        init_risk = float(targets.get("initial_risk") or 0.0)
        stop_pct = (
            (init_risk / entry * 100.0)
            if (init_risk > 0 and entry > 0)
            else active_trading_config.default_stop_loss_pct
        )
        r_multiple = float(trade.get("pnl_pct", 0.0)) / max(1e-9, stop_pct)
    opened = _parse_ts(targets.get("opened_at")) or _parse_ts(trade.get("open_time"))
    hold_seconds = (utc_now() - opened).total_seconds() if opened else 0.0
    snap = feature_engine.get_latest_snapshot(trade["instrument_id"])
    snap_vals = dict(snap.values) if snap else {}
    try:
        skills_adapter.trade_memory_engine.record_completed_trade(
            instrument_id=trade["instrument_id"],
            setup_name=trade["setup"],
            regime=trade["regime"],
            direction=direction,
            realized_pnl=net,
            pnl_pct=float(trade.get("pnl_pct", 0.0)),
            exit_reason=trade["trigger"],
            indicators=snap_vals,
            trade_id=trade["trade_id"],
            source="live",
        )
    except Exception as e:
        logger.warning(f"trade memory ingest failed: {e}")
    try:
        supervisor.record_trade(
            TradeOutcome(
                trade_id=trade["trade_id"],
                instrument_id=trade["instrument_id"],
                asset_class=trade["asset_class"],
                setup=trade["setup"],
                regime=trade["regime"],
                direction=direction,
                net_pnl=net,
                r_multiple=round(r_multiple, 4),
                fees=float(trade.get("fees_usd", 0.0)),
                hold_seconds=max(0.0, hold_seconds),
                exit_reason=trade["trigger"],
                closed_at=utc_now(),
                entry_features={k: float(v) for k, v in snap_vals.items() if isinstance(v, (int, float))},
            )
        )
    except Exception as e:
        logger.warning(f"supervisor ingest failed: {e}")
    # Per-instrument re-entry cooldown: 15m after a loss, 5m after a win (reduces fee bleed & overtrading)
    _reentry_cooldown_until[trade["instrument_id"]] = utc_now() + timedelta(seconds=900 if net <= 0 else 300)
    # Post-mortem: tag the mistake, remember it for the entry gate, and give the AI lesson writer the facts.
    try:
        merged = {**trade, "initial_risk_usd": trade.get("initial_risk_usd") or risk_usd}
        d_dir = ((_daily_trend_state.get("signals") or {}).get(trade["instrument_id"]) or {}).get("direction")
        pm = mistake_memory.record(merged, trade_pnl_history[1:60], d_dir)
        if pm and net < 0:
            threading.Thread(target=record_ai_trade_lesson, daemon=True, kwargs=dict(
                instrument_id=trade["instrument_id"], direction=direction, setup_name=str(trade["setup"]),
                regime=str(trade.get("regime") or "UNKNOWN"), pnl_usd=net, exit_reason=str(trade["trigger"])[:80],
                context=_postmortem.lesson_context(pm))).start()
    except Exception as e:
        logger.warning(f"post-mortem failed: {e}")


@app.post("/orders")
async def place_order(req: OrderRequest) -> dict[str, Any]:
    """Place an order through the Risk Engine and Order Manager (paper venue only)."""
    inst = AVAILABLE_INSTRUMENTS.get(req.instrument_id)
    if not inst:
        raise HTTPException(status_code=400, detail=f"Unknown instrument '{req.instrument_id}'")

    side = req.side.lower()
    if side not in ("buy", "sell"):
        raise HTTPException(status_code=400, detail="Side must be 'buy' or 'sell'")

    if kill_switch.is_active():
        raise HTTPException(
            status_code=403, detail=f"Kill Switch Active: {kill_switch.get_reason()}"
        )

    # Position transitions: buy vs short = cover, sell vs long = close, otherwise new risk.
    existing_qty = venue_adapter.positions.get(req.instrument_id, 0.0)
    is_opening_new_risk = (side == "buy" and existing_qty >= 0.0) or (side == "sell" and existing_qty <= 0.0)

    # Real live price only. Opening risk is refused when the market is closed or no live price exists.
    live_p, price_source = await asyncio.to_thread(
        get_live_price if is_opening_new_risk else get_exit_price, req.instrument_id
    )
    if is_opening_new_risk and settings.risk.block_on_stale_data:
        if not is_instrument_market_open(req.instrument_id):
            raise HTTPException(status_code=409, detail=f"Market closed for {req.instrument_id}")
        if live_p is None:
            raise HTTPException(status_code=409, detail=f"No live price for {req.instrument_id} ({price_source})")

    if live_p is not None:
        current_price = live_p
        # An explicit price is only honoured for limit orders, within a tight band of the live quote.
        if req.order_type != "market" and req.price and req.price > 0:
            if abs(req.price - live_p) / live_p > 0.005:
                raise HTTPException(
                    status_code=400,
                    detail=f"Limit price {req.price} deviates >0.5% from live {live_p}",
                )
            current_price = req.price
            price_source = f"limit+{price_source}"
    elif req.price and req.price > 0 and not is_opening_new_risk and getattr(req, "force", False):
        # Operator-forced close at an explicit price when no live data exists.
        current_price = req.price
        price_source = "explicit_forced"
    else:
        # Never fill at a synthetic/stale mark: no real price, no fill.
        raise HTTPException(status_code=409, detail=f"No live price for {req.instrument_id} ({price_source})")
    venue_adapter.set_market_price(req.instrument_id, current_price)

    # Calculate quantity with MT4/MT5 lot sizing support
    if req.quantity and req.quantity > 0:
        qty = req.quantity
    elif req.amount_usd and req.amount_usd > 0:
        qty = round(req.amount_usd / current_price, 6)
    elif active_trading_config.lot_sizing_mode == "mt_lot" and current_price <= 1000.0:
        qty = active_trading_config.default_lot_size
    else:
        qty = round(active_trading_config.trading_slot_size_usd / current_price, 6)

    # Normalize quantity to broker lot rules (closing orders keep their exact size)
    min_broker_lot = inst.lot_size
    if is_opening_new_risk:
        min_req_qty = (getattr(inst, "min_notional", 5.0) * 1.5) / max(0.00001, current_price)
        if current_price < 50.0:
            max_allowed_lot = max(active_trading_config.max_lot_size, qty * 2.0)
        else:
            max_allowed_lot = active_trading_config.max_lot_size
        qty = normalize_mt_lot(
            lot=max(qty, min_req_qty),
            min_lot=max(min_broker_lot, min_req_qty),
            max_lot=max_allowed_lot,
            step=inst.lot_size if inst.lot_size < 0.01 else active_trading_config.lot_step,
        )
        if qty <= 0.0:
            qty = min_broker_lot
    usd_base = inst.base_asset == "USD" and current_price > 10.0
    order_notional = round(qty, 2) if usd_base else round(qty * current_price, 2)

    cash = await venue_adapter.get_balance("USDT")
    current_exposure = sum(
        abs(q) * venue_adapter.current_market_prices.get(i, 0.0)
        for i, q in venue_adapter.positions.items()
    )

    if is_opening_new_risk:
        if order_notional > active_trading_config.max_position_notional_usd:
            max_notional = active_trading_config.max_position_notional_usd
            raise HTTPException(
                status_code=400,
                detail=f"Order notional (${order_notional:.2f}) exceeds limit (${max_notional:.2f})",
            )
        max_exp = active_trading_config.max_total_exposure_usd
        if (current_exposure + order_notional) > max_exp:
            new_exp = current_exposure + order_notional
            raise HTTPException(
                status_code=400,
                detail=f"Gross exposure (${new_exp:.2f}) exceeds limit (${max_exp:.2f})",
            )
        short_liability = 0.0
        for s_inst_id, s_qty in venue_adapter.positions.items():
            if s_qty >= -1e-12:
                continue
            s_inst = AVAILABLE_INSTRUMENTS.get(s_inst_id)
            s_px = venue_adapter.current_market_prices.get(s_inst_id, 0.0)
            short_liability += abs(s_qty) if (s_inst and s_inst.base_asset == "USD" and s_px > 10.0) else abs(s_qty) * s_px
        spendable_cash = cash - short_liability
        if side == "buy" and order_notional > spendable_cash:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient spendable USDT cash: Available ${spendable_cash:.2f} (cash ${cash:.2f} - short liability ${short_liability:.2f}), required ${order_notional:.2f}",
            )
        if side == "sell" and order_notional > max(0.0, compute_equity()) * 1.5:
            raise HTTPException(
                status_code=400,
                detail=f"Insufficient cash margin to open short position (${order_notional:.2f} > margin equity)",
            )

    decision_id = f"risk-ui-{uuid.uuid4().hex[:8]}"
    risk_dec = RiskDecision(
        risk_decision_id=decision_id,
        proposal_id=f"ui-manual-{uuid.uuid4().hex[:8]}",
        decision=RiskDecisionType.APPROVED,
        risk_policy_version="0.2.0-v2",
        reason_codes=["MANUAL_UI_APPROVED"],
        approved_quantity=qty,
        max_notional=order_notional,
    )
    client_order_id = f"ord-{uuid.uuid4().hex[:8]}"
    intent = OrderIntent(
        client_order_id=client_order_id,
        venue=inst.venue,
        instrument_id=inst.instrument_id,
        side=OrderSide.BUY if side == "buy" else OrderSide.SELL,
        order_type=OrderType.MARKET if req.order_type == "market" else OrderType.LIMIT,
        price=current_price,
        quantity=qty,
        time_in_force=TimeInForce.GTC,
        proposal_id=risk_dec.proposal_id,
        risk_decision_id=decision_id,
    )

    # Never send the same order twice (re-run scripts, retried requests, double clicks).
    dup_reason = order_deduper.claim(req.instrument_id, side, is_opening_new_risk, req.idempotency_key)
    if dup_reason:
        raise HTTPException(status_code=409, detail=dup_reason)
    expected_price = float(req.expected_price or current_price)
    try:
        executed_order = await order_manager.execute_intent(intent, risk_dec, inst)
    except Exception:
        order_deduper.release(req.instrument_id, side, req.idempotency_key)
        raise

    # Only a real, non-empty fill may touch FIFO lots, the ledger or learning.
    filled_qty = float(executed_order.filled_quantity or 0.0)
    if executed_order.state != OrderState.FILLED or filled_qty <= 1e-12:
        order_deduper.release(req.instrument_id, side, req.idempotency_key)
        return {
            "status": "rejected",
            "reason": executed_order.error_message
            or f"order state {executed_order.state.value}, filled {filled_qty}",
            "client_order_id": client_order_id,
        }

    fill_price = float(executed_order.average_fill_price or current_price)
    slippage_pct = safety_monitor.check_fill(req.instrument_id, side, expected_price, fill_price)
    fee_rate = _fee_rate(inst)
    # USD-base pairs (e.g. USD-JPY) carry quantity already in USD.
    def _fee_notional(q: float, px: float) -> float:
        return q if usd_base else q * px

    order_fee = _fee_notional(filled_qty, fill_price) * fee_rate
    inst_id = req.instrument_id
    entries = position_entry_history.setdefault(inst_id, [])

    now_dt = utc_now()
    now_time_str = now_dt.strftime("%H:%M:%S")
    now_date_str = now_dt.strftime("%Y-%m-%d %H:%M:%S")

    closing_long = side == "sell" and existing_qty > 1e-12
    closing_short = side == "buy" and existing_qty < -1e-12
    new_direction = "LONG" if side == "buy" else "SHORT"
    matched_qty = 0.0
    entry_value = 0.0
    entry_fees = 0.0
    first_entry_time = now_date_str
    if closing_long or closing_short:
        closable = min(filled_qty, abs(existing_qty))
        remaining = closable
        while remaining > 1e-12 and entries:
            lot = entries[0]
            if matched_qty == 0.0:
                first_entry_time = lot.get("opened_at", now_date_str)
            lot_qty = float(lot["qty"])
            take = min(remaining, lot_qty)
            lot_fee = float(lot.get("fee", _fee_notional(lot_qty, float(lot["price"])) * fee_rate))
            fee_take = lot_fee * (take / lot_qty) if lot_qty > 0 else 0.0
            entry_value += take * float(lot["price"])
            entry_fees += fee_take
            matched_qty += take
            remaining -= take
            lot["qty"] = lot_qty - take
            lot["fee"] = lot_fee - fee_take
            if lot["qty"] < 1e-12:
                entries.pop(0)
        extra_qty = filled_qty - closable
        if extra_qty > 1e-12:
            entries.append({
                "price": fill_price, "qty": extra_qty, "fee": _fee_notional(extra_qty, fill_price) * fee_rate,
                "direction": new_direction, "opened_at": now_date_str,
            })
    else:
        entries.append({
            "price": fill_price, "qty": filled_qty, "fee": order_fee,
            "direction": new_direction, "opened_at": now_date_str,
        })

    gross_pnl = net_pnl = pnl_pct = fees_usd = 0.0
    action_type = ""
    avg_entry_price = fill_price
    if matched_qty > 0:
        avg_entry_price = entry_value / matched_qty
        signed_move = (fill_price - avg_entry_price) if closing_long else (avg_entry_price - fill_price)
        gross_pnl = (signed_move / fill_price) * matched_qty if usd_base else signed_move * matched_qty
        targets_now = active_position_targets.get(inst_id, {})
        full_close = abs(abs(existing_qty) - matched_qty) < 1e-9
        close_frac = 1.0 if full_close else (matched_qty / max(1e-12, abs(existing_qty)))
        raw_funding = float(targets_now.get("funding_paid", 0.0))
        funding_paid = raw_funding if full_close else round(raw_funding * close_frac, 6)
        if not full_close and inst_id in active_position_targets:
            active_position_targets[inst_id]["funding_paid"] = max(0.0, raw_funding - funding_paid)
        fees_usd = entry_fees + order_fee * (matched_qty / filled_qty) + funding_paid
        net_pnl = gross_pnl - fees_usd
        basis = matched_qty if usd_base else avg_entry_price * matched_qty
        pnl_pct = (net_pnl / basis * 100.0) if basis > 0 else 0.0
        action_type = "CLOSED_LONG" if closing_long else "CLOSED_SHORT"

    log_entry = {
        "time": now_time_str,
        "date_time": now_date_str,
        "client_order_id": client_order_id,
        "instrument_id": inst_id,
        "side": side.upper(),
        "quantity": filled_qty,
        "price": fill_price,
        "notional_usd": round(filled_qty if usd_base else filled_qty * fill_price, 2),
        "fee_usd": round(order_fee, 6),
        "realized_pnl": round(net_pnl, 6),
        "pnl_pct": round(pnl_pct, 4),
        "price_source": price_source,
        "state": executed_order.state.value,
        "expected_price": round(expected_price, 8),
        "fill_price": round(fill_price, 8),
        "slippage_pct": round(slippage_pct, 4),
        "price_diff": round(fill_price - expected_price, 8),
    }
    execution_audit_log.insert(0, log_entry)
    if len(execution_audit_log) > 60:
        execution_audit_log.pop()
    save_persistent_audit_log(execution_audit_log)

    if matched_qty > 0 and action_type:
        targets = dict(active_position_targets.get(inst_id, {}))
        trade_record = {
            "trade_id": uuid.uuid4().hex,
            "code_version": CODE_VERSION,
            "time": now_time_str,
            "open_time": targets.get("opened_at") or first_entry_time,
            "close_time": now_date_str,
            "instrument_id": inst_id,
            "asset_class": asset_class_of(inst_id),
            "setup": str(targets.get("setup", "ManualOrExecution")),
            "regime": str(targets.get("regime", "UNKNOWN")),
            "action": action_type,
            "quantity": round(matched_qty, 8),
            "entry_price": round(avg_entry_price, 6),
            "exit_price": round(fill_price, 6),
            "gross_pnl": round(gross_pnl, 6),
            "fees_usd": round(fees_usd, 6),
            "realized_pnl": round(net_pnl, 6),
            "pnl_pct": round(pnl_pct, 4),
            "initial_risk_usd": (
                round(float(targets["initial_risk_usd"]) * (1.0 if abs(venue_adapter.positions.get(inst_id, 0.0)) < 1e-12 else (matched_qty / max(1e-12, abs(existing_qty)))), 6)
                if targets.get("initial_risk_usd") is not None
                else None
            ),
            "status": "PROFIT" if net_pnl > 0 else "LOSS",
            "trigger": req.exit_trigger or "MANUAL_OR_FILL_EXIT",
            "price_source": price_source,
            "exit_expected_price": round(expected_price, 8),
            "exit_slippage_pct": round(slippage_pct, 4),
            "stop_loss": targets.get("stop_loss"),
            "take_profit": targets.get("take_profit"),
            "entry_analysis": targets.get("entry_analysis"),
            "prediction": targets.get("prediction"),
            # decision telemetry so each component can be judged on live results (scripts/component_attribution.py)
            "lane": targets.get("lane"),
            "timeframe": targets.get("timeframe"),
            "domain_agent": targets.get("domain_agent"),
            "size_multiplier": targets.get("size_multiplier"),
            "high_conviction": targets.get("high_conviction"),
            "decision_context": targets.get("decision_context"),
        }
        # Best price seen while open -> how much of the peak the exit kept (None when never in profit).
        try:
            best = targets.get("lowest_price") if action_type == "CLOSED_SHORT" else targets.get("highest_price")
            if best:
                peak_gross = (avg_entry_price - float(best)) * matched_qty if action_type == "CLOSED_SHORT"                     else (float(best) - avg_entry_price) * matched_qty
                trade_record["peak_price"] = round(float(best), 6)
                trade_record["peak_gross_pnl"] = round(max(0.0, peak_gross), 6)
                trade_record["peak_kept_pct"] = round(gross_pnl / peak_gross * 100.0, 1) if peak_gross > 0 else None
        except (TypeError, ValueError):
            pass
        # Stop fills beyond the stop are a hidden cost: record them and flag anything worse than 0.25R.
        try:
            if "STOP" in str(trade_record["trigger"]).upper() and targets.get("stop_loss") and targets.get("initial_risk"):
                ov = _trade_rules.stop_overshoot_r("SHORT" if action_type == "CLOSED_SHORT" else "LONG",
                                                   float(targets["stop_loss"]), fill_price, float(targets["initial_risk"]))
                trade_record["stop_overshoot_r"] = round(ov, 3)
                if ov > _trade_rules.STOP_OVERSHOOT_ALERT_R:
                    alerts_mod.raise_alert(
                        "safety", "warning", f"Stop overshoot {ov:.2f}R on {inst_id}",
                        f"stop {float(targets['stop_loss']):g}, filled {fill_price:g} ({trade_record['setup']})",
                        key=f"overshoot:{trade_record['trade_id']}")
        except (TypeError, ValueError):
            pass
        trade_pnl_history.insert(0, trade_record)
        alerts_mod.raise_alert(
            "trade", "success" if net_pnl > 0 else "warning",
            f"Closed {action_type.replace('CLOSED_', '')} {inst_id}: {net_pnl:+.2f} USD",
            f"{trade_record['setup']} - {str(trade_record['trigger'])[:120]}", key=f"closed:{trade_record['trade_id']}")
        if len(trade_pnl_history) > 1000:
            trade_pnl_history.pop()
        save_persistent_trades(trade_pnl_history)
        _record_closed_trade(trade_record, targets)
        if abs(venue_adapter.positions.get(inst_id, 0.0)) < 1e-12:
            active_position_targets.pop(inst_id, None)

    save_persistent_positions()
    try:
        log_entry["account_value"] = round(compute_equity(), 2)
    except Exception:
        pass
    save_persistent_audit_log(execution_audit_log)
    discord_notify.send(
        f"{'FILL' if not action_type else action_type.replace('_', ' ')} {side.upper()} {filled_qty:g} {inst_id} @ {fill_price:g}",
        f"expected {expected_price:g} | slippage {slippage_pct:+.3f}% | fee ${order_fee:.4f}"
        + (f" | P&L {net_pnl:+.2f} USD" if action_type else "")
        + f" | account ${log_entry.get('account_value', 0):,.2f}",
        "success" if (action_type and net_pnl > 0) else ("warning" if action_type else "info"),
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
    if abs(current_qty) < 1e-12:
        return {
            "status": "no_open_position",
            "message": f"Position in {req.instrument_id} is already flat",
        }

    inst = AVAILABLE_INSTRUMENTS.get(req.instrument_id)
    if not inst:
        raise HTTPException(status_code=400, detail="Unknown instrument")

    # The exit trigger travels with the order so it is persisted with the trade record.
    order_req = OrderRequest(
        instrument_id=req.instrument_id,
        side="sell" if current_qty > 0 else "buy",
        quantity=abs(current_qty),
        price=req.exit_price,
        order_type="market",
        exit_trigger=req.exit_trigger or "MANUAL_CLOSE",
    )
    res = await place_order(order_req)
    return res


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
    legacy_trades: list[dict[str, Any]] = []
    try:
        legacy_path = Path("data/trades_ledger_legacy.json")
        if legacy_path.exists():
            legacy_trades = [
                {**t, "legacy": True} for t in json.loads(legacy_path.read_text(encoding="utf8"))
            ]
    except (OSError, ValueError):
        legacy_trades = []
    # Full history for display: v2 trades first, then the pre-v2 ledger tagged "legacy".
    # Headline stats below use v2 trades only (the legacy ledger is not trustworthy P&L).
    for t in [*trade_pnl_history, *legacy_trades]:
        record = dict(t)
        record["has_entry_analysis"] = bool(record.pop("entry_analysis", None))
        record["open_time"] = _convert_utc_to_local_12hr(t.get("open_time") or t.get("time"))
        record["close_time"] = _convert_utc_to_local_12hr(t.get("close_time") or t.get("time"))
        record["time"] = _convert_utc_to_local_12hr(t.get("time"))
        formatted_trades.append(record)
    return {
        "total_trades": len(trade_pnl_history),
        "legacy_trades": len(legacy_trades),
        "total_realized_pnl": round(total_realized_pnl, 2),
        "win_rate_pct": win_rate,
        "winning_trades": len(winning_trades),
        "losing_trades": len(losing_trades),
        "win_rate_windows": dashboard_logic.win_rate_windows(trade_pnl_history),
        "trades": formatted_trades,
    }


@app.get("/settings/trading")
def get_trading_settings() -> dict[str, Any]:
    """Get active trading slot size and risk parameters."""
    return active_trading_config.model_dump()


@app.post("/settings/trading")
def update_trading_settings(payload: TradingConfigPayload, request: Request) -> dict[str, Any]:
    """Update risk limits and trading slot size dynamically, persisting immediately."""
    global active_trading_config
    changed = dashboard_logic.diff_config(active_trading_config.model_dump(), payload.model_dump())
    if changed:
        who = f"{request.client.host if request.client else '?'} / {(request.headers.get('user-agent') or '?')[:60]}"
        alerts_mod.raise_alert("settings", "warning", f"Trading settings changed ({len(changed)} field(s))",
                               "; ".join(f"{k}: {a} -> {b}" for k, (a, b) in list(changed.items())[:8]) + f" | from {who}")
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


_ALLOW_SYNC_INTEL_FETCH: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "_ALLOW_SYNC_INTEL_FETCH", default=True
)


def _eval_mtf_confluence_for_instrument(
    instrument_id: str,
    current_price: float,
    intended_direction: str = "NEUTRAL",
    fallback_events: list[MarketEvent] | None = None,
) -> tuple[Any, dict[str, Any]]:
    """Run weighted 15m/30m/1h/4h HTF trend & target analysis from cached timeframe feeds."""
    tf_15m = _timeframe_candle_cache.get(f"{instrument_id}:15m") or []
    tf_30m = _timeframe_candle_cache.get(f"{instrument_id}:30m") or []
    tf_1h = _timeframe_candle_cache.get(f"{instrument_id}:1h") or []
    tf_4h = _timeframe_candle_cache.get(f"{instrument_id}:4h_trend") or _timeframe_candle_cache.get(f"{instrument_id}:4h") or []
    hourly_payloads = [c.payload for c in tf_1h] if tf_1h else ([ev.payload for ev in fallback_events] if fallback_events else [])
    res = evaluate_htf_confluence(
        instrument_id=instrument_id,
        current_price=current_price,
        intended_direction=intended_direction,
        hourly_candles=hourly_payloads,
        candles_15m=[c.payload for c in tf_15m] if tf_15m else None,
        candles_30m=[c.payload for c in tf_30m] if tf_30m else None,
        candles_4h=[c.payload for c in tf_4h] if tf_4h else None,
    )
    info = {
        "htf_15m_trend": res.htf_15m_trend,
        "htf_30m_trend": res.htf_30m_trend,
        "htf_1h_trend": res.htf_1h_trend,
        "htf_4h_trend": res.htf_4h_trend,
        "mtf_bias_direction": res.mtf_bias_direction,
        "mtf_weighted_score": res.mtf_weighted_score,
        "mtf_target_price": res.mtf_target_price,
        "mtf_aligned_count": res.mtf_aligned_count,
        "is_counter_htf": res.is_counter_htf,
        "poc_price": res.volume_profile.poc_price,
        "vah_price": res.volume_profile.vah_price,
        "val_price": res.volume_profile.val_price,
        "htf_aligned": res.htf_aligned,
        "confluence_score": res.confluence_score,
        "reason": res.reason,
    }
    return res, info


def _get_primary_entry_events(instrument_id: str) -> tuple[list[MarketEvent], str]:
    """Prefer closed 15m -> 5m bars for structure/setup detection; fall back to 1m on cold boot."""
    tf_15m = _timeframe_candle_cache.get(f"{instrument_id}:15m") or []
    if len(tf_15m) >= 31:
        return tf_15m[:-1], "15m"
    tf_5m = _timeframe_candle_cache.get(f"{instrument_id}:5m") or []
    if len(tf_5m) >= 31:
        return tf_5m[:-1], "5m"
    return _market_candle_history.get(instrument_id, []), "1m"


@app.get("/api/v1/retest-queue")
def get_retest_queue() -> dict[str, Any]:
    """Return pending pullback/retest entries waiting for confirmation."""
    return {"count": len(retest_entry_queue), "pending": retest_entry_queue.snapshot()}


@app.get("/skills/analyze")
def analyze_skills_for_market(instrument_id: str = "BTC-USDT") -> dict[str, Any]:
    """Execute all active trading skills for the requested instrument."""
    allow_sync_fetch = _ALLOW_SYNC_INTEL_FETCH.get()
    inst_meta = AVAILABLE_INSTRUMENTS.get(instrument_id)
    domain_agent = route_instrument_to_agent(
        instrument_id,
        inst_meta.market_type.value if inst_meta and hasattr(inst_meta.market_type, "value") else None,
    )
    events = _market_candle_history.get(instrument_id, [])
    primary_events, primary_tf = _get_primary_entry_events(instrument_id)
    current_price = venue_adapter.current_market_prices.get(instrument_id, 0.0)

    # Compute latest technicals on closed primary timeframe (15m -> 5m -> 1m fallback)
    snapshot = (
        feature_engine.compute_snapshot(instrument_id, primary_events, primary_events[-1].event_time)
        if primary_events
        else None
    )
    vals = snapshot.values if snapshot else {}

    # 1. Entry evaluation: use rolling 15-bar range on primary entry timeframe
    rolling_bars = primary_events[-15:] if len(primary_events) >= 15 else primary_events
    op_high = max(float(e.payload.get("high", current_price)) for e in rolling_bars) if rolling_bars else current_price
    op_low = min(float(e.payload.get("low", current_price)) for e in rolling_bars) if rolling_bars else current_price

    # Pre-fetch HTF & CVD cached contexts to feed directly into multi-strategy selector
    tf_1h_candles = _timeframe_candle_cache.get(f"{instrument_id}:1h")
    _htf_res_pre, htf_pre_dict = _eval_mtf_confluence_for_instrument(
        instrument_id=instrument_id,
        current_price=current_price,
        intended_direction="NEUTRAL",
        fallback_events=events,
    )

    cvd_pre_cached = cvd_adapter._cache.get(instrument_id)
    cvd_pre_dict = {
        "absorption_signal": cvd_pre_cached[1].absorption_signal,
        "buy_ratio_pct": cvd_pre_cached[1].buy_ratio_pct,
        "sell_ratio_pct": cvd_pre_cached[1].sell_ratio_pct,
    } if cvd_pre_cached else None

    # Pre-fetch pattern scanner results on primary entry timeframe
    candle_dicts_pre = [ev.payload for ev in primary_events] if primary_events else []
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

    # Regime is detected BEFORE entry timing so setups are only taken in a fitting regime
    opens_series = [float(ev.payload.get("open", current_price)) for ev in primary_events]
    prices = [float(ev.payload.get("close", current_price)) for ev in primary_events]
    highs_series = [float(ev.payload.get("high", current_price)) for ev in primary_events]
    lows_series = [float(ev.payload.get("low", current_price)) for ev in primary_events]
    vol = vals.get("atr_14", 1.0) / max(1e-9, current_price)
    adx_val = vals.get("adx_14", 20.0)
    regime_data = skills_adapter.detect_market_regime(prices[-100:], vol, adx_trend_strength=adx_val)

    # Fetch dynamically learned strategy parameters for this instrument (from backtest & self-improvement)
    strat_params = strategy_registry.get_params(instrument_id)

    # Check empirically validated multi-timeframe (4h / 1h / 15m) exhaustion & trap patterns first.
    from trading_platform.agents import setup_policy as _setup_policy

    mtf_candles_map = {
        "1d": _timeframe_candle_cache.get(f"{instrument_id}:1d") or [],
        "4h": _timeframe_candle_cache.get(f"{instrument_id}:4h") or [],
        "4h_trend": _timeframe_candle_cache.get(f"{instrument_id}:4h_trend") or [],
        "1h": tf_1h_candles or [],
        "15m": _timeframe_candle_cache.get(f"{instrument_id}:15m") or [],
        "5m": _timeframe_candle_cache.get(f"{instrument_id}:5m") or [],
    }
    mtf_match = evaluate_mtf_pattern_signals(
        candles_by_tf=mtf_candles_map,
        current_price=current_price,
        instrument_id=instrument_id,
        consumed_keys=_consumed_mtf_bar_signals,
    )
    if mtf_match is not None:
        if (
            str(regime_data.get("regime", "NEUTRAL")) == "HIGH_TURBULENCE"
            or _setup_policy.is_disabled(mtf_match.setup_name)[0]
            or not domain_agent.allows_setup(mtf_match.setup_name)
            or _book_filter_rejects(mtf_match.setup_name, mtf_match.direction, mtf_candles_map.get("15m") or [])
            or _unvalidated_market(mtf_match.setup_name, instrument_id)
        ):
            mtf_match = None

    if mtf_match is not None:
        entry_eval = skills_adapter.EntrySignal(
            triggered=True,
            setup_name=mtf_match.setup_name,
            suggested_entry_price=current_price,
            reason=mtf_match.reason,
            direction=mtf_match.direction,
        )
    else:
        entry_eval = skills_adapter.evaluate_entry_timing(
            instrument_id=instrument_id,
            current_price=current_price,
            indicators=vals,
            opening_range_high=op_high,
            opening_range_low=op_low,
            fast_period=int(strat_params.get("fast_period", 9)),
            slow_period=int(strat_params.get("slow_period", 21)),
            rsi_threshold=float(strat_params.get("rsi_threshold", 50.0)),
            regime=str(regime_data.get("regime", "NEUTRAL")),
            pattern_data=pattern_pre_dict,
            cvd_data=cvd_pre_dict,
            htf_data=htf_pre_dict,
            closes=prices,
            highs=highs_series,
            lows=lows_series,
            opens=opens_series,
            regime_bias=regime_data.get("bias"),
            domain_agent=domain_agent,
        )

    # 2. Exit planning (uses validated MTF ATR stops/targets when an exhaustion pattern triggers)
    atr = mtf_match.tf_atr if mtf_match is not None else vals.get("atr_14", current_price * 0.008)
    if mtf_match is not None and current_price > 0:
        mtf_stop_dist = abs(mtf_match.stop_loss - current_price)
        mtf_tp_dist = abs(mtf_match.take_profit - current_price)
        exit_plan = skills_adapter.ExitPlan(
            stop_loss_price=mtf_match.stop_loss,
            take_profit_price=mtf_match.take_profit,
            risk_reward_ratio=round(mtf_tp_dist / max(1e-9, mtf_stop_dist), 2),
            stop_distance_pct=round((mtf_stop_dist / current_price) * 100.0, 3),
            rr_ok=True,
            reason=f"MTF [{mtf_match.timeframe}] ATR14={mtf_match.tf_atr:.4g} 2xSL/4xTP",
        )
    else:
        exit_plan = skills_adapter.plan_exit_levels(
            entry_price=current_price,
            atr=atr,
            risk_reward_multiple=float(strat_params.get("target_multiplier", 2.2)),
            atr_stop_multiple=float(strat_params.get("stop_multiplier", 1.5)) / 1.5,
            direction=entry_eval.direction,
            min_stop_pct=0.0035 if not instrument_id.endswith("-USDT") else skills_adapter.MIN_STOP_PCT,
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

    # 4. Real 5-to-15 Year Historical Analog Time Machine (Crypto + XAU-USD Gold; parametric fallback for other assets)
    time_machine: dict[str, Any] = {}
    try:
        from trading_platform.learning.historical_pattern_engine import query_historical_analogs

        if instrument_id == "XAU-USD" and mtf_match and mtf_match.timeframe in ("1d", "4h", "1h", "15m"):
            tf_m = mtf_match.timeframe
            if tf_m == "4h":
                src = _timeframe_candle_cache.get(f"{instrument_id}:4h_trend") or _timeframe_candle_cache.get(f"{instrument_id}:4h") or []
            else:
                src = _timeframe_candle_cache.get(f"{instrument_id}:{tf_m}") or []
            analog_candles = src if len(src) >= 35 else (tf_1h_candles or events)
            analog_tf = tf_m if len(src) >= 35 else "1h"
        elif mtf_match and mtf_match.timeframe in ("4h", "1d"):
            candles_4h_src = _timeframe_candle_cache.get(f"{instrument_id}:4h_trend") or _timeframe_candle_cache.get(f"{instrument_id}:4h") or []
            analog_candles = candles_4h_src if len(candles_4h_src) >= 35 else (tf_1h_candles or events)
            analog_tf = "4h" if len(candles_4h_src) >= 35 else "1h"
        else:
            analog_candles = tf_1h_candles if (tf_1h_candles and len(tf_1h_candles) >= 35) else events
            analog_tf = "1h"
        if analog_candles and len(analog_candles) >= 30 and (instrument_id == "XAU-USD" or instrument_id.endswith("-USDT")):
            sl_r = abs(current_price - exit_plan.stop_loss_price) / max(1e-9, atr)
            tp_r = abs(exit_plan.take_profit_price - current_price) / max(1e-9, atr)
            time_machine = query_historical_analogs(
                candles=analog_candles,
                direction=entry_eval.direction if entry_eval.direction in ("LONG", "SHORT") else "LONG",
                stop_dist_atr=max(1.0, min(4.0, sl_r)) if sl_r > 0 else 1.5,
                tp_dist_atr=max(1.5, min(6.0, tp_r)) if tp_r > 0 else 2.5,
                timeframe=analog_tf,
                top_k=50,
                horizon=int(mtf_match.hold_bars) if mtf_match else 16,
                instrument_id=instrument_id,
            )
    except Exception as tm_err:
        logger.debug(f"[analyze_skills_for_market] 5Y analog query error on {instrument_id}: {tm_err}")
        time_machine = {}

    if not time_machine or not time_machine.get("empirical"):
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
    # Real headlines (RSS/API feeds, 6h window, finance lexicon) tagged to this instrument. Until
    # 2026-11-29 this scored two hard-coded placeholder sentences, so news never influenced a trade.
    news_eval = _instrument_news_sentiment(instrument_id)

    # 6. Market regime already detected above (before entry timing)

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
        elif allow_sync_fetch:
            liq_report = asyncio.run(liquidation_heatmap_adapter.get_heatmap_report(instrument_id, current_price))
        else:
            cached_entry = liquidation_heatmap_adapter._cache.get(instrument_id)
            liq_report = cached_entry[1] if cached_entry else None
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
        elif allow_sync_fetch:
            cvd_res = asyncio.run(cvd_adapter.get_cvd_analysis(instrument_id, current_price))
        else:
            cvd_res = cached_cvd[1] if cached_cvd else None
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

    # 8d. Higher Timeframe (15m/30m/1h/4h) Confluence & Volume Profile (VAH, VAL, POC)
    htf_res, htf_data_dict = _eval_mtf_confluence_for_instrument(
        instrument_id=instrument_id,
        current_price=current_price,
        intended_direction=entry_eval.direction,
        fallback_events=events,
    )

    # 8e. High-Impact Economic Calendar Blackout Shield
    try:
        cached_shield = getattr(economic_calendar_shield, "_latest_status", None)
        if loop and loop.is_running():
            shield_status = cached_shield or CalendarShieldStatus(False, "Clear", None, None, None, False)
            asyncio.create_task(economic_calendar_shield.get_shield_status())
        elif allow_sync_fetch:
            shield_status = asyncio.run(economic_calendar_shield.get_shield_status())
        else:
            shield_status = cached_shield or CalendarShieldStatus(False, "Clear", None, None, None, False)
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

    # 8f. Cross-Asset Lead-Lag: REMOVED 2026-11-30. Its Yahoo quote source is blocked, so it fell back to
    # hard-coded DXY/QQQ numbers and its conviction boost was constant 0 across 240 audited trades.
    lead_lag_dict = {
        "alpha_signal": "NEUTRAL",
        "lead_lag_divergence_pct": 0.0,
        "conviction_boost": 0.0,
        "insight": "Lead-lag signal disabled (no reliable live macro feed).",
    }

    # 8g. Kalman Filter Zero-Lag Fair Price & Trend
    close_prices = [float(ev.payload.get("close", current_price)) for ev in events]
    kalman_res = compute_kalman_trend(close_prices)
    kalman_dict = {
        "estimated_fair_price": kalman_res.estimated_price,
        "kalman_slope": kalman_res.kalman_slope,
        "trend_state": kalman_res.trend_state,
    }

    # 8h. Win probability: neutral unless the live supervisor has >= 20 trades for this setup/regime
    emp_wr: float | None = None
    emp_n = 0
    sup_stats = supervisor.state.get("stats", {}).get(
        f"setup::{entry_eval.setup_name}::{regime_data.get('regime', 'NEUTRAL')}"
    )
    if sup_stats and int(sup_stats.get("n", 0)) > 0:
        emp_n = int(sup_stats["n"])
        emp_wr = float(sup_stats.get("wins", 0)) / emp_n
    ml_prob_res = compute_ml_win_probability(
        direction=entry_eval.direction,
        vpin=toxicity_data.get("vpin_proxy", 0.15),
        cvd_buy_ratio=cvd_data_dict.get("buy_ratio_pct", 50.0),
        rsi_14=vals.get("rsi_14", 50.0),
        htf_aligned=htf_data_dict.get("htf_aligned", True),
        lead_lag_boost=lead_lag_dict.get("conviction_boost", 0.0),
        hummingbot_pass_ratio=1.0,
        empirical_win_rate=emp_wr,
        sample_size=emp_n,
    )
    from trading_platform.learning import prediction_audit as _pred_audit

    _ml_usable, _ml_audit_note = _pred_audit.model_is_usable()
    ml_eval_dict = {
        # the ML critic only votes while its past forecasts beat the base rate (learning/prediction_audit.py)
        "empirical": emp_wr is not None and emp_n >= 20 and _ml_usable,
        "audit": _ml_audit_note,
        "sample_size": emp_n,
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
        elif allow_sync_fetch:
            basis_rep = asyncio.run(basis_radar.get_basis_report(instrument_id, current_price))
        else:
            basis_rep = cached_basis[1] if cached_basis else None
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

    # 8j. Institutional Multi-Timeframe Chart Pattern Scanner (reuse already-scanned result on same events)
    pattern_scan_res = pattern_pre_res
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
        elif allow_sync_fetch:
            whale_rep = asyncio.run(whale_intelligence_adapter.get_whale_intelligence(instrument_id, current_price))
        else:
            whale_rep = cached_whale[1] if cached_whale else None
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

    # 8k. Kronos Financial K-Line Foundation Model (AI Trajectory Projection)
    kronos_dict = {}
    try:
        from trading_platform.learning.kronos_service import evaluate_kronos_market_signal
        # Use 5m candles if available, else 1m events
        tf_5m_candles = _timeframe_candle_cache.get(f"{instrument_id}:5m", [])
        k_candles_source = [c.payload for c in tf_5m_candles] if len(tf_5m_candles) >= 30 else [ev.payload for ev in events]
        kronos_dict = evaluate_kronos_market_signal(
            instrument_id=instrument_id,
            candles=k_candles_source,
            current_price=current_price,
            pred_len=6,
        )
    except Exception as k_err:
        logger.debug(f"[analyze_skills_for_market] Kronos signal error on {instrument_id}: {k_err}")
        kronos_dict = {}

    # 9. Modern Quant: Multi-Agent Consensus Orchestration (12-Agent Swarm + Bull/Bear Debate)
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
        kronos_data=kronos_dict,
    )

    # Attach LLM Intelligence snapshot (adversarial research debate runs post-filter in execute_autonomous_cycle)
    consensus["llm_engine"] = groq_llm_client.status()

    # 10. Hummingbot Strategy Confluence Gate (Multi-Strategy Loss Prevention)
    is_mtf_exhaustion = bool(mtf_match is not None and entry_eval.setup_name == mtf_match.setup_name)
    raw_action = consensus.get("consensus_action") or "HOLD_AND_MONITOR"
    intended_dir = "LONG" if "LONG" in raw_action or "BUY" in raw_action else ("SHORT" if "SHORT" in raw_action or "SELL" in raw_action else "NEUTRAL")
    hummingbot_gate = skills_adapter.evaluate_hummingbot_strategies(
        current_price=current_price,
        indicators=vals,
        intended_direction=intended_dir,
    )

    # Enforce Hummingbot Veto on trend/mean-reversion setups; empirically validated MTF
    # exhaustion/trap setups intentionally fade short-term moves and are exempt from 1m EMA/RSI gates.
    action = raw_action
    conviction = float(consensus.get("conviction_score", 3.5 if "BUY" in action else 2.0))
    if intended_dir != "NEUTRAL" and not is_mtf_exhaustion and not hummingbot_gate.get("is_authorized", True):
        # Downgrade from EXECUTE to SAFE_WAIT to prevent false entries
        action = f"VETO_BY_HUMMINGBOT_{intended_dir}_WAIT"
        conviction = min(2.4, conviction)
        consensus["veto_applied"] = True
        consensus["consensus_action"] = action

    # 10b. TauricResearch/TradingAgents 3-Persona Risk Committee Triad (Aggressive, Neutral, Conservative)
    # Structure-aware exit plan using regime, chart pattern targets, HTF Volume Profile & Whale Order Blocks
    primary_pat = pattern_dict.get("primary_pattern") or {}
    is_breakout_family = skills_adapter.setup_family(entry_eval.setup_name) in ("TREND", "PATTERN")
    strat_rr_target = max(
        float(strat_params.get("target_multiplier", 2.0)),
        supervisor.tuned_parameters()["reward_risk_target"]
    )
    if is_mtf_exhaustion and mtf_match is not None:
        structured_exit_plan = exit_plan
    else:
        struct_bars = _timeframe_candle_cache.get(f"{instrument_id}:15m") or tf_1h_candles or events
        closed_struct = struct_bars[-21:-1] if len(struct_bars) > 21 else struct_bars[-20:]
        swing_high_20 = max((float(b.payload["high"]) for b in closed_struct if "high" in b.payload), default=None) if closed_struct else None
        swing_low_20 = min((float(b.payload["low"]) for b in closed_struct if "low" in b.payload), default=None) if closed_struct else None
        structured_exit_plan = skills_adapter.plan_exit_levels(
            entry_price=current_price,
            atr=atr,
            risk_reward_multiple=strat_rr_target,
            atr_stop_multiple=float(strat_params.get("stop_multiplier", 1.5)) / 1.5,
            reward_risk_target=strat_rr_target,
            round_trip_cost_pct=0.0026 if instrument_id.endswith("-USDT") else 0.0008,
            direction=intended_dir if intended_dir != "NEUTRAL" else entry_eval.direction,
            regime=regime_data.get("regime", "MEAN_REVERSION_RANGE"),
            pattern_target=primary_pat.get("measured_target_price"),
            resistance_block=None if is_breakout_family else whale_dict.get("nearest_resistance_block"),
            support_block=None if is_breakout_family else whale_dict.get("nearest_support_block"),
            htf_vah=None if is_breakout_family else htf_data_dict.get("vah_price"),
            htf_val=None if is_breakout_family else htf_data_dict.get("val_price"),
            min_stop_pct=0.0035 if not instrument_id.endswith("-USDT") else skills_adapter.MIN_STOP_PCT,
            swing_high_20=swing_high_20,
            swing_low_20=swing_low_20,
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
    if entry_eval.triggered and signal_type != "NEUTRAL" and not consensus.get("veto_applied", False):
        boost = domain_agent.conviction_boost(instrument_id, str(regime_data.get("regime", "NEUTRAL")))
        if boost > 0.0:
            conviction = round(min(5.0, conviction + boost), 2)
            consensus["conviction_score"] = conviction
    domain_agent.record_scan(
        instrument_id=instrument_id,
        triggered=bool(entry_eval.triggered and signal_type != "NEUTRAL"),
        setup_name=entry_eval.setup_name,
    )

    # Publish inter-agent messages to the collective Swarm Blackboard
    try:
        from trading_platform.agents.agent_bus import agent_blackboard
        # 1. Macro Analyst broadcasts news & macro sentiment
        agent_blackboard.publish_message(
            sender_agent="macro_analyst",
            recipient_agent="*",
            instrument_id=instrument_id,
            intent="OPINION",
            content=f"Macro Sentiment {news_sentiment_str} (score {news_score:+.2f}). Lead-lag signal: {lead_lag_dict.get('alpha_signal', 'NEUTRAL')}",
            confidence=0.80,
        )
        # 2. Technical Scout notifies Risk Critic of setup triggers
        if entry_eval.triggered:
            agent_blackboard.publish_message(
                sender_agent="technical_analyst",
                recipient_agent="risk_critic",
                instrument_id=instrument_id,
                intent="OPINION",
                content=f"Triggered {entry_eval.direction} via {entry_eval.setup_name} (conviction {conviction:.1f}/5.0)",
                confidence=min(1.0, conviction / 5.0),
            )
        # 3. Risk Critic broadcasts if toxicity or risk committee downsized/vetoed
        if toxicity_data.get("toxicity_state") == "HIGH" or not risk_committee.get("committee_authorized", True):
            agent_blackboard.publish_message(
                sender_agent="risk_critic",
                recipient_agent="ai_judge",
                instrument_id=instrument_id,
                intent="WARNING",
                content=f"Risk Alert: Toxicity {toxicity_data.get('toxicity_state', 'NORMAL')}, Committee: {risk_committee.get('winning_persona')}",
                confidence=0.95,
            )
    except Exception:
        pass

    domain_agent_info = {
        "agent_id": domain_agent.agent_id,
        "display_name": domain_agent.display_name,
        "domain": domain_agent.domain_name,
        "strategy_summary": domain_agent.strategy_summary,
    }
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
            "agent": "Consensus & Guard Orchestrator (Free-tier LLM chain)",
            "status": "GENERATED",
            "findings": f"Directive: {action} (Conviction {conviction:.1f}/5.0). {rationale_text}",
            "metrics": {
                "signal": signal_type,
                "action": action,
                "conviction": conviction,
                "safety_veto": consensus.get("veto_applied", False),
                "ai_engine": (
                    consensus["llm_engine"]["model"]
                    if consensus["llm_engine"]["active"]
                    else "offline-mock"
                ),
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
        "domain_agent": domain_agent_info,
        "stages": stages,
    }

    return {
        "instrument_id": instrument_id,
        "current_price": current_price,
        "domain_agent": domain_agent_info,
        "entry": {
            "triggered": entry_eval.triggered,
            "setup": entry_eval.setup_name,
            "reason": entry_eval.reason,
            "entry_tf": mtf_match.timeframe if is_mtf_exhaustion and mtf_match else primary_tf,
            "ema_9": float(vals.get("ema_9", vals.get("sma_9", current_price)) or current_price),
            "timeframe": mtf_match.timeframe if is_mtf_exhaustion and mtf_match else None,
            "bar_ts": mtf_match.bar_ts if is_mtf_exhaustion and mtf_match else None,
            "tf_atr": mtf_match.tf_atr if is_mtf_exhaustion and mtf_match else None,
            "hold_bars": getattr(mtf_match, "hold_bars", None) if is_mtf_exhaustion and mtf_match else None,
        },
        "exit_plan": {
            "stop_loss": final_sl,
            "take_profit": final_tp,
            "risk_reward": exit_plan.risk_reward_ratio,
            "stop_distance_pct": exit_plan.stop_distance_pct,
            "rr_ok": bool(getattr(exit_plan, "rr_ok", True)),
            "rr": exit_plan.risk_reward_ratio,
        },
        "suggested_quantity": sized_qty,
        "indicators": vals,
        "kronos_prediction": kronos_dict,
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
        "learning_supervisor": supervisor.snapshot(),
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


@app.get("/supervisor/status")
def get_supervisor_status() -> dict[str, Any]:
    """Live learning supervisor snapshot: per-key stats, gates, drift alarms, tuned params."""
    return supervisor.snapshot()


@app.get("/supervisor/events")
def get_supervisor_events(limit: int = 50) -> list[dict[str, Any]]:
    return supervisor.recent_events(max(1, min(limit, 500)))


@app.post("/supervisor/reset-learning")
def reset_supervisor_learning() -> dict[str, Any]:
    """Back up learned state to data/backups/<ts>/ then clear live learned stats."""
    dest = DATA_DIR / "backups" / utc_now().strftime("%Y%m%dT%H%M%S")
    copied = _backup_files(dest, [skills_adapter.trade_memory_engine.persistence_path, supervisor.state_path])
    _clear_live_trade_memory()
    with supervisor._lock:
        supervisor.state = supervisor._fresh()
        supervisor._recent = []
        supervisor._save()
    return {"status": "reset", "backup_dir": str(dest), "backed_up": copied}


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
        "data_health": {"order_flow": cvd_adapter.health},
        "learning_memory": {
            "total_recorded_trades": len(skills_adapter.trade_memory_engine.trade_logs),
            "tracked_setups_count": len(skills_adapter.trade_memory_engine.setup_stats),
            "setup_stats": skills_adapter.trade_memory_engine.setup_stats,
        },
    }


@app.get("/api/v1/health")
def get_health() -> dict[str, Any]:
    """Full self-healing status: components, checks, restart counts and recent healing events."""
    return health_service.snapshot()


@app.get("/api/v1/health/live")
def get_health_live() -> dict[str, Any]:
    """Cheap liveness probe used by the external watchdog (scripts/run_forever.py)."""
    return health_service.live()


@app.get("/api/v1/jarvis/status")
def get_jarvis_status() -> dict[str, Any]:
    """Return Jarvis continuous observer & self-improvement agent state."""
    from trading_platform.learning.jarvis_agent import jarvis_agent
    return jarvis_agent.status()


@app.post("/api/v1/jarvis/run-now")
async def trigger_jarvis_cycle() -> dict[str, Any]:
    """Trigger an immediate Jarvis observation and self-improvement cycle."""
    import sys as _sys
    from trading_platform.learning.jarvis_agent import jarvis_agent
    return await jarvis_agent.observe_and_improve(server_module=_sys.modules[__name__])


@app.post("/autonomous/toggle")
def toggle_autonomous_engine(req: AutonomousToggleRequest) -> dict[str, Any]:
    """Toggle or set autonomous background trading loop."""
    global autonomous_trading_enabled
    if req.enabled is not None:
        autonomous_trading_enabled = req.enabled
    else:
        autonomous_trading_enabled = not autonomous_trading_enabled

    status_str = "ACTIVATED" if autonomous_trading_enabled else "PAUSED"
    alerts_mod.raise_alert("autopilot", "info", f"Autopilot {status_str.lower()}")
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
        safety_monitor.acknowledge()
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
    # Reconnect/re-sync feeds. (The adapters have no connect(); the old call raised on every press and
    # the button silently did nothing for the feeds.)
    for feed_name in ("binance_ws", "coinbase_ws", "bybit_ws", "bitfinex_ws", "gateio_ws"):
        adapter = getattr(feed_manager, feed_name, None)
        if adapter is None:
            continue
        try:
            await adapter.stop()
            await adapter.start()
        except Exception as e:
            logger.warning(f"Feed restart notice ({feed_name}): {e}")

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


def _log_engine(event: dict[str, Any]) -> None:
    autonomous_engine_log.insert(0, {"time": utc_now().strftime("%H:%M:%S"), **event})
    if len(autonomous_engine_log) > 50:
        autonomous_engine_log.pop()
    agent_reports.ingest_engine_event(event)  # desk agent cards; never raises
    _sample_equity()


def _category_disabled(inst: Instrument) -> bool:
    # Dedicated Gold and Silver toggle
    if inst.instrument_id in ("XAU-USD", "XAG-SILVER"):
        if not getattr(active_trading_config, "trade_gold_silver", True) or not getattr(active_trading_config, "trade_commodities", True):
            return True
        return False

    return (
        (inst.market_type == MarketType.FX and not active_trading_config.trade_forex)
        or (inst.market_type == MarketType.CRYPTO_SPOT and not active_trading_config.trade_crypto)
        or (inst.market_type == MarketType.FUTURES and not active_trading_config.trade_commodities)
        or (inst.market_type == MarketType.EQUITY and not active_trading_config.trade_equities)
    )


def _live_atr(inst_id: str, fallback: float, timeframe: str | None = None) -> float:
    """ATR14 from >= 30 recent completed bars on target timeframe; fallback when unavailable."""
    if timeframe in ("5m", "15m", "1h", "4h", "1d"):
        tf_bars = _timeframe_candle_cache.get(f"{inst_id}:{timeframe}", [])
        completed = tf_bars[:-1] if len(tf_bars) > 30 else tf_bars
        bars = completed[-40:]
    else:
        bars = _market_candle_history.get(inst_id, [])[-40:]
    if len(bars) >= 30:
        try:
            highs = [float(c.payload["high"]) for c in bars]
            lows = [float(c.payload["low"]) for c in bars]
            closes = [float(c.payload["close"]) for c in bars]
            atr = compute_atr(highs, lows, closes, 14)
            if atr is not None and atr > 0:
                return float(atr)
        except (KeyError, TypeError, ValueError):
            pass
    return fallback


_position_management_lock = asyncio.Lock()


async def evaluate_and_manage_positions() -> None:
    """Manage open positions on REAL live prices only.

    No live price (or a closed non-crypto market) -> hold; exits are never evaluated on
    fallback prices. Stops/targets and time stops are expressed in R (initial risk).
    """
    async with _position_management_lock:
        await _evaluate_and_manage_positions_locked()


async def _evaluate_and_manage_positions_locked() -> None:
    for inst_id, current_qty in list(venue_adapter.positions.items()):
        if abs(current_qty) < 1e-12:
            active_position_targets.pop(inst_id, None)
            continue
        inst_meta = AVAILABLE_INSTRUMENTS.get(inst_id)
        if not inst_meta:
            continue

        live_p, _src = await asyncio.to_thread(get_exit_price, inst_id)
        if live_p is None:
            continue  # hold: never manage exits on synthetic / stale prices
        if inst_meta.market_type != MarketType.CRYPTO_SPOT and not is_instrument_market_open(inst_id):
            continue

        if _category_disabled(inst_meta):
            await close_position(ClosePositionRequest(instrument_id=inst_id, exit_price=live_p, exit_trigger="MARKET_CATEGORY_DISABLED"))
            continue

        targets = active_position_targets.setdefault(inst_id, {})
        direction = targets.get("direction", "LONG" if current_qty > 0 else "SHORT")
        is_long = direction == "LONG"
        entry_price = float(targets.get("entry_price") or 0.0)
        if entry_price <= 0:
            lots = position_entry_history.get(inst_id, [])
            tot = sum(float(lot["qty"]) for lot in lots)
            entry_price = (sum(float(lot["qty"]) * float(lot["price"]) for lot in lots) / tot) if tot > 0 else live_p
            targets["entry_price"] = entry_price
        default_risk = entry_price * active_trading_config.default_stop_loss_pct / 100.0
        if not targets.get("setup"):
            # Opened outside the entry pipeline (manual / API order): tag it so it never pollutes strategy
            # statistics, and give it a stop sized like a normal trade (>= 4x round-trip costs).
            default_risk = max(default_risk, entry_price * _trade_rules.MIN_STOP_COST_MULT
                               * estimate_round_trip_cost_pct(inst_meta, abs(current_qty) * entry_price))
            targets.update(setup=_trade_rules.MANUAL_SETUP, lane="manual", direction=direction,
                           opened_at=targets.get("opened_at") or utc_now().isoformat())
            targets.setdefault("initial_risk_usd", round(default_risk * abs(current_qty), 4))
            _log_engine({"event": "MANUAL_POSITION_ADOPTED", "instrument_id": inst_id,
                         "detail": f"{direction} {abs(current_qty):g} @ {entry_price:g}: tagged MANUAL, stop {default_risk / entry_price:.2%} away"})
        stop_loss = float(targets.get("stop_loss") or (entry_price - default_risk if is_long else entry_price + default_risk))
        take_profit = float(targets.get("take_profit") or (entry_price + 2 * default_risk if is_long else entry_price - 2 * default_risk))
        initial_risk = float(targets.get("initial_risk") or abs(entry_price - stop_loss) or default_risk)
        targets.update(stop_loss=stop_loss, take_profit=take_profit, initial_risk=initial_risk)

        new_price = live_p
        targets["ticks"] = int(targets.get("ticks", 0)) + 1
        ticks = targets["ticks"]
        opened = _parse_ts(targets.get("opened_at"))
        if opened is None:
            # Legacy (pre-v2) positions: recover wall-clock open time from the FIFO lot record
            lots = position_entry_history.get(inst_id) or []
            if lots:
                opened = _parse_ts(lots[0].get("opened_at"))
                if opened is not None:
                    targets["opened_at"] = opened.isoformat()
        held_seconds = (utc_now() - opened).total_seconds() if opened else float(ticks)  # legacy: ~1s/tick

        # Funding drag (crypto perps): 0.01% per elapsed 8h of wall-clock hold time
        if inst_meta.market_type == MarketType.CRYPTO_SPOT:
            periods = int(held_seconds // 28800)
            charged = int(targets.get("funding_periods_charged", 0))
            if periods > charged:
                funding_cost = abs(current_qty) * new_price * 0.0001 * (periods - charged)
                venue_adapter.cash -= funding_cost
                targets["funding_periods_charged"] = periods
                targets["funding_paid"] = float(targets.get("funding_paid", 0.0)) + funding_cost
                _log_engine({"event": "FUNDING_FEE_DEDUCTED", "instrument_id": inst_id,
                             "detail": f"Deducted funding -${funding_cost:.4f} for {periods - charged} x 8h"})

        funding_paid_usd = float(targets.get("funding_paid", 0.0))
        entry_fees_usd = _position_entry_fees_usd(inst_id, abs(current_qty), entry_price, inst_meta)

        if str(targets.get("lane") or "") == "swing":
            # Daily trend lane: mathematical ATR/4h structure TP + direct-USD & continuous profit ratchet +
            # time-decayed structural harvest (prevents multi-day winners from giving back gains to funding).
            highest_p = max(float(targets.get("highest_price", entry_price)), new_price)
            lowest_p = min(float(targets.get("lowest_price", entry_price)), new_price)
            targets["highest_price"], targets["lowest_price"] = highest_p, lowest_p

            c_1h = _timeframe_candle_cache.get(f"{inst_id}:1h")
            c_4h = _timeframe_candle_cache.get(f"{inst_id}:4h_trend") or _timeframe_candle_cache.get(f"{inst_id}:4h")
            c_1d = _timeframe_candle_cache.get(f"{inst_id}:1d")
            if not c_1h or not c_4h or not c_1d:
                f_1h, f_4h, f_1d = await asyncio.gather(
                    asyncio.to_thread(fetch_candles_for_instrument, inst_id, 60, "1h") if not c_1h else asyncio.sleep(0, result=c_1h),
                    asyncio.to_thread(fetch_candles_for_instrument, inst_id, 60, "4h") if not c_4h else asyncio.sleep(0, result=c_4h),
                    asyncio.to_thread(fetch_candles_for_instrument, inst_id, 60, "1d") if not c_1d else asyncio.sleep(0, result=c_1d),
                )
                if f_1h and not c_1h:
                    c_1h = _timeframe_candle_cache[f"{inst_id}:1h"] = f_1h
                if f_4h and not c_4h:
                    c_4h = _timeframe_candle_cache[f"{inst_id}:4h_trend"] = f_4h
                if f_1d and not c_1d:
                    c_1d = _timeframe_candle_cache[f"{inst_id}:1d"] = f_1d

            sw_eval = evaluate_swing_profit_math(
                direction=direction,
                entry_price=entry_price,
                current_price=new_price,
                highest_price=highest_p,
                lowest_price=lowest_p,
                current_stop=stop_loss,
                current_tp=take_profit,
                initial_risk=initial_risk,
                held_seconds=held_seconds,
                funding_paid_usd=funding_paid_usd,
                allocated_usd=float(targets.get("allocated_usd") or abs(current_qty) * entry_price),
                candles_1h=c_1h,
                candles_4h=c_4h,
                candles_1d=c_1d,
                quantity=abs(current_qty),
                instrument=inst_meta,
                entry_fees_usd=entry_fees_usd,
                runner_mode=bool(targets.get("partial_booked")),
            )
            sw_net_usd = realizable_net_pnl_usd(
                direction=direction,
                entry_price=entry_price,
                trigger_price=new_price,
                quantity=abs(current_qty),
                instrument=inst_meta,
                entry_fees_usd=entry_fees_usd,
                funding_paid_usd=funding_paid_usd,
                include_exit_slippage=True,
            )
            max_loss_cap = float(getattr(active_trading_config, "max_net_loss_usd", 0.85) or 0.85)
            sw_trigger = sw_eval.trigger_reason
            if not sw_trigger and sw_net_usd <= -max_loss_cap:
                sw_trigger = f"MAX_USD_LOSS_CAP_HIT (${sw_net_usd:+.2f} <= -${max_loss_cap:.2f})"
            if sw_eval.tp_updated:
                targets["take_profit"] = take_profit = sw_eval.new_take_profit
                targets["initial_risk"] = initial_risk = sw_eval.new_initial_risk
                targets["initial_risk_usd"] = round(initial_risk * abs(current_qty), 4)
                _log_engine({
                    "event": "SWING_TP_CALIBRATED",
                    "instrument_id": inst_id,
                    "detail": f"Mathematical TP -> {take_profit:g}, SL -> {sw_eval.new_stop_loss:g} ({sw_eval.summary})",
                })
            if sw_eval.stop_updated and sw_eval.new_stop_loss != stop_loss:
                targets["stop_loss"] = stop_loss = sw_eval.new_stop_loss
                _log_engine({
                    "event": "SWING_STOP_RATCHET",
                    "instrument_id": inst_id,
                    "detail": f"{sw_eval.trailing_type}: SL -> {stop_loss:g} ({sw_eval.summary})",
                })

            save_persistent_positions()
            if sw_trigger:
                _log_engine({"event": "AUTO_EXIT_TRIGGERED", "instrument_id": inst_id, "direction": direction,
                             "price": new_price, "reason": sw_trigger})
                await close_position(ClosePositionRequest(instrument_id=inst_id, exit_price=new_price, exit_trigger=sw_trigger))
                _daily_trend_state.setdefault("wait_for_cross", {})[inst_id] = direction
                save_persistent_positions()
            continue

        # Only extend the live bar's extremes; never overwrite history otherwise
        events = _market_candle_history.get(inst_id, [])
        if events:
            last = events[-1].payload
            last["close"] = new_price
            last["high"] = max(float(last.get("high", new_price)), new_price)
            last["low"] = min(float(last.get("low", new_price)), new_price)

        highest_p = max(float(targets.get("highest_price", max(entry_price, new_price))), new_price)
        lowest_p = min(float(targets.get("lowest_price", min(entry_price, new_price))), new_price)
        targets["highest_price"], targets["lowest_price"] = highest_p, lowest_p

        mtf_tf = str(targets.get("timeframe") or "")
        setup_s = str(targets.get("setup") or "")
        is_mtf_pattern = (setup_s.startswith("Pattern_") or setup_s.startswith("Hist5Y_")) and mtf_tf in ("5m", "15m", "1h", "4h", "1d")
        atr_val = _live_atr(
            inst_id,
            fallback=float(targets.get("entry_atr") or initial_risk / (2.0 if is_mtf_pattern else 1.5)),
            timeframe=mtf_tf if is_mtf_pattern else None,
        )
        strat_params = strategy_registry.get_params(inst_id)

        alloc_usd = float(targets.get("allocated_usd") or abs(current_qty) * entry_price)
        pos_rt_cost_pct = estimate_round_trip_cost_pct(inst_meta, alloc_usd)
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
            initial_risk=initial_risk,
            round_trip_cost_pct=pos_rt_cost_pct,
            # Protect profits via direct USD dollar lock ($0.40 -> $0.30, $0.50 -> $0.40) and R scaling.
            early_lock_at_r=_trade_rules.BREAKEVEN_SHIELD_R,  # net-breakeven stop at +0.8R; dollar locks still wait for +1R
            lock_at_r=1.30,
            profit_lock_at_r=1.60,
            # Loss review Dec 4 2026: on 1h/4h/1d trades (stops ~3-4% wide) the 0.6% percentage trail locked
            # +0.1..0.25R and cut 4h winners that went on to reach +1R / the target. Replay of 35 such trades:
            # actual +2.35R vs +11.7R with R-based management only (breakeven at +0.8R, 60% banked at +1R).
            pct_trail_activation=None if (is_mtf_pattern and mtf_tf in ("1h", "4h", "1d")) else 0.0060,
            pct_trail_gap=0.0010,
            pct_trail_min_lock=0.0050,
            giveback_activation_pct=None,
            giveback_keep_ratio=0.75,
            quantity=abs(current_qty),
            instrument=inst_meta,
            entry_fees_usd=entry_fees_usd,
            funding_paid_usd=funding_paid_usd,
            runner_mode=bool(targets.get("partial_booked")),
        )
        if ch_eval.new_trailing_stop != stop_loss:
            targets["stop_loss"] = stop_loss = ch_eval.new_trailing_stop
            _log_engine({"event": f"TRAILING_STOP_{ch_eval.trailing_type}", "instrument_id": inst_id,
                         "detail": f"SL -> {stop_loss} ({direction} entry={entry_price})"})
        triggered_reason = ch_eval.trigger_reason

        live_rsi, live_macd_hist, prev_macd_hist, live_bb_pct_b = 50.0, 0.0, 0.0, 0.5
        live_vwap: float | None = None
        closes_series: list[float] = []
        if len(events) >= 30:
            try:
                closes_series = [float(c.payload.get("close", new_price)) for c in events[-60:]]
                rsi_val = compute_rsi(closes_series, 14)
                if rsi_val is not None:
                    live_rsi = float(rsi_val)
                bb_res = compute_bollinger_bands(closes_series, 20, 2.0)
                if bb_res:
                    live_bb_pct_b = float(bb_res.get("bb_percent_b", 0.5))
                macd_res = compute_macd(closes_series)
                if macd_res:
                    live_macd_hist = float(macd_res.get("macd_hist", 0.0))
                if len(closes_series) >= 36:
                    prev_macd_res = compute_macd(closes_series[:-1])
                    if prev_macd_res:
                        prev_macd_hist = float(prev_macd_res.get("macd_hist", 0.0))
                pv_sum, vol_sum = 0.0, 0.0
                for c in events[-30:]:
                    p = c.payload
                    v = float(p.get("volume", 0.0) or 0.0)
                    if v > 0:
                        tp_c = (float(p.get("high", new_price)) + float(p.get("low", new_price)) + float(p.get("close", new_price))) / 3.0
                        pv_sum += tp_c * v
                        vol_sum += v
                if vol_sum > 0:
                    live_vwap = pv_sum / vol_sum
            except Exception:
                pass
        live_obi_ratio = 1.0
        try:
            # get_order_book_state returns an OrderBookState model, not a dict: the old `.get` raised
            # on every call and this input was silently stuck at neutral (1.0) for the guardian.
            ob_live = feed_manager.get_order_book_state(inst_id)
            if ob_live is not None and ob_live.is_synchronized and ob_live.ask_depth_10bps > 0:
                live_obi_ratio = round(float(ob_live.bid_depth_10bps / ob_live.ask_depth_10bps), 2)
        except Exception:
            pass
        live_cvd_aggression = "NEUTRAL"
        try:
            cvd_live = await asyncio.wait_for(cvd_adapter.get_cvd_analysis(inst_id, new_price), timeout=0.8)
            if isinstance(cvd_live, dict):
                live_cvd_aggression = str(cvd_live.get("aggression_bias") or cvd_live.get("cvd_trend") or "NEUTRAL")
            elif cvd_live is not None:
                live_cvd_aggression = str(getattr(cvd_live, "cvd_trend", "NEUTRAL") or "NEUTRAL")
        except Exception:
            pass
        live_htf_trend = str(targets.get("htf_1h_trend", "NEUTRAL") or "NEUTRAL")
        live_regime = str(targets.get("regime", "MEAN_REVERSION_RANGE") or "MEAN_REVERSION_RANGE")
        if len(closes_series) >= 30:
            try:
                vol_g = float(atr_val) / max(1e-9, new_price)
                reg_live = skills_adapter.detect_market_regime(closes_series, vol_g)
                if isinstance(reg_live, dict) and reg_live.get("regime"):
                    live_regime = str(reg_live["regime"])
            except Exception:
                pass
        tf_1h_events = _timeframe_candle_cache.get(f"{inst_id}:1h") or events[-180:]
        if len(tf_1h_events) >= 20:
            try:
                htf_live = evaluate_htf_confluence(
                    instrument_id=inst_id,
                    current_price=new_price,
                    intended_direction=direction,
                    hourly_candles=[c.payload for c in tf_1h_events],
                )
                if getattr(htf_live, "htf_1h_trend", None):
                    live_htf_trend = str(htf_live.htf_1h_trend)
            except Exception:
                pass

        sign_pos = 1.0 if is_long else -1.0
        unreal_r_now = sign_pos * (new_price - entry_price) / initial_risk
        mfe_r = ((highest_p - entry_price) if is_long else (entry_price - lowest_p)) / initial_risk
        cur_net_usd = realizable_net_pnl_usd(
            direction=direction,
            entry_price=entry_price,
            trigger_price=new_price,
            quantity=abs(current_qty),
            instrument=inst_meta,
            entry_fees_usd=entry_fees_usd,
            funding_paid_usd=funding_paid_usd,
            include_exit_slippage=True,
        )
        peak_net_usd = realizable_net_pnl_usd(
            direction=direction,
            entry_price=entry_price,
            trigger_price=highest_p if is_long else lowest_p,
            quantity=abs(current_qty),
            instrument=inst_meta,
            entry_fees_usd=entry_fees_usd,
            funding_paid_usd=funding_paid_usd,
            include_exit_slippage=True,
        )

        # Two-Tranche Exit: Book 60% profit early at +$0.45 net (or >= +0.85R & >= +$0.30 net)
        # and move runner stop to >= +$0.12 net so the trade is guaranteed green.
        if (
            active_trading_config.partial_take_profit_enabled
            and not targets.get("partial_booked")
            and not triggered_reason
            and unreal_r_now >= _trade_rules.PARTIAL_BANK_AT_R and cur_net_usd > 0.0
        ):
            abs_q = abs(current_qty)
            close_qty = _floor_to_step(abs_q * 0.60, inst_meta.lot_size)
            rem_qty = round(abs_q - close_qty, 8)
            usd_base_pos = bool(inst_meta.base_asset == "USD" and new_price > 10.0)
            close_notional = close_qty if usd_base_pos else (close_qty * new_price)
            rem_notional = rem_qty if usd_base_pos else (rem_qty * new_price)
            min_split_notional = max(12.0, float(getattr(inst_meta, "min_notional", 10.0)) * 1.25)
            if (
                close_qty >= inst_meta.lot_size
                and rem_qty >= inst_meta.lot_size
                and close_notional >= min_split_notional
                and rem_notional >= min_split_notional
            ):
                p_res = await place_order(
                    OrderRequest(
                        instrument_id=inst_id,
                        side="sell" if is_long else "buy",
                        quantity=close_qty,
                        price=new_price,
                        order_type="market",
                        exit_trigger=f"PARTIAL_PROFIT_BANK_60PCT (+${cur_net_usd:.2f} net)",
                    )
                )
                if p_res.get("status") == "executed":
                    current_qty = venue_adapter.positions.get(inst_id, 0.0)
                    rem_abs = abs(current_qty)
                    targets["partial_booked"] = True
                    targets["allocated_usd"] = rem_abs if usd_base_pos else (rem_abs * entry_price)
                    targets["initial_risk_usd"] = (
                        (initial_risk / entry_price) * rem_abs if usd_base_pos else initial_risk * rem_abs
                    )
                    funding_paid_usd = float(targets.get("funding_paid", 0.0))
                    entry_fees_usd = _position_entry_fees_usd(inst_id, rem_abs, entry_price, inst_meta)
                    runner_sl = stop_price_for_target_net_pnl_usd(
                        direction=direction,
                        entry_price=entry_price,
                        quantity=rem_abs,
                        target_net_pnl_usd=0.12,
                        instrument=inst_meta,
                        entry_fees_usd=entry_fees_usd,
                        funding_paid_usd=funding_paid_usd,
                        round_decimals=price_decimals(entry_price),
                    )
                    if (is_long and runner_sl > stop_loss and runner_sl < new_price) or (
                        not is_long and (stop_loss <= 0.0 or runner_sl < stop_loss) and runner_sl > new_price
                    ):
                        targets["stop_loss"] = stop_loss = runner_sl
                    _log_engine({
                        "event": "PARTIAL_PROFIT_BOOKED",
                        "instrument_id": inst_id,
                        "detail": f"Banked 60% ({close_qty:g}) at +${cur_net_usd:.2f} net; runner {rem_abs:g} SL -> {stop_loss}",
                    })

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
            initial_risk=initial_risk,
            round_trip_cost_pct=pos_rt_cost_pct,
            current_stop=stop_loss,
        )
        if tp_eval.new_take_profit != take_profit and tp_eval.new_take_profit > 0:
            targets["take_profit"] = take_profit = tp_eval.new_take_profit
            if tp_eval.reason:
                _log_engine({"event": f"DYNAMIC_TP_{tp_eval.adjustment_type}", "instrument_id": inst_id,
                             "detail": tp_eval.reason})

        if is_mtf_pattern:
            # Validated MTF setups run their R-ratchet/Chandelier stop, dynamic runner TP,
            # near-target rejection harvest, and timeframe bar horizon.
            mtf_bar_sec = {"5m": 300.0, "15m": 900.0, "1h": 3600.0, "4h": 14400.0, "1d": 86400.0}.get(mtf_tf, 900.0)
            horizon_bars = float(targets.get("hold_bars") or 24.0)
            mtf_horizon_sec = horizon_bars * mtf_bar_sec
            sign = 1.0 if is_long else -1.0
            unreal_r = sign * (new_price - entry_price) / initial_risk
            if not triggered_reason and tp_eval.should_harvest_now:
                triggered_reason = tp_eval.reason or "NEAR_TARGET_REJECTION_HARVEST"
            if not triggered_reason and held_seconds >= mtf_horizon_sec:
                triggered_reason = f"MTF_{int(horizon_bars)}BAR_HORIZON ({mtf_tf}, {unreal_r:+.2f}R after {held_seconds / 60:.0f}m)"
        else:
            # Kronos Active Position Intelligence (90s cached):
            # 1) Trend Extension: if Kronos strongly confirms our direction (>= 65% conf), skip early exhaustion harvest.
            # 2) Profit Defense: if position is >= +$0.25 net and Kronos flips >= 80% adverse, lock direct USD profit stop.
            kronos_live: dict[str, Any] = {}
            try:
                from trading_platform.learning.kronos_service import kronos_signal_nonblocking
                tf_5m_live = _timeframe_candle_cache.get(f"{inst_id}:5m", [])
                k_src = [c.payload for c in tf_5m_live] if len(tf_5m_live) >= 30 else [ev.payload for ev in events]
                if len(k_src) >= 25:
                    # never wait for Kronos while managing positions (holds the position lock; stops queue behind it)
                    kronos_live = kronos_signal_nonblocking(inst_id, k_src, new_price, 6)
            except Exception:
                kronos_live = {}

            k_live_sig = str(kronos_live.get("signal", "NEUTRAL")).upper()
            k_live_conf = float(kronos_live.get("confidence", 0.0) or 0.0)
            kronos_confirms = (is_long and k_live_sig == "BULLISH" and k_live_conf >= 0.65) or (
                not is_long and k_live_sig == "BEARISH" and k_live_conf >= 0.65
            )
            kronos_adverse = (is_long and k_live_sig == "BEARISH" and k_live_conf >= 0.80) or (
                not is_long and k_live_sig == "BULLISH" and k_live_conf >= 0.80
            )
            if kronos_adverse and cur_net_usd >= 0.25 and unreal_r_now >= _trade_rules.MIN_PROFIT_LOCK_R:
                k_target_usd = max(0.12, round(cur_net_usd - 0.10, 4))
                be_cost_stop = stop_price_for_target_net_pnl_usd(
                    direction=direction,
                    entry_price=entry_price,
                    quantity=abs(current_qty),
                    target_net_pnl_usd=k_target_usd,
                    instrument=inst_meta,
                    entry_fees_usd=entry_fees_usd,
                    funding_paid_usd=funding_paid_usd,
                    round_decimals=price_decimals(entry_price),
                )
                if (is_long and be_cost_stop > stop_loss and be_cost_stop < new_price) or (
                    not is_long and (stop_loss <= 0 or be_cost_stop < stop_loss) and be_cost_stop > new_price
                ):
                    targets["stop_loss"] = stop_loss = be_cost_stop
                    _log_engine({
                        "event": "KRONOS_PROFIT_DEFENSE",
                        "instrument_id": inst_id,
                        "detail": (
                            f"Kronos flipped {k_live_sig} ({k_live_conf*100:.0f}% conf) at +${cur_net_usd:.2f} net "
                            f"(+{unreal_r_now:.2f}R) -> locked +${k_target_usd:.2f} net SL {stop_loss}"
                        ),
                    })

            near_target_harvest = "NEAR_TARGET_REJECTION_HARVEST" in (tp_eval.reason or "")
            if not triggered_reason and tp_eval.should_harvest_now and (near_target_harvest or unreal_r_now >= 1.2) and not kronos_confirms:
                triggered_reason = tp_eval.reason or "DYNAMIC_TP_EXHAUSTION_HARVEST"

            # Active Trade Guardian Agent: continuous thesis-health & reversal management
            guardian_eval = evaluate_trade_guardian(
                direction=direction,
                entry_price=entry_price,
                current_price=new_price,
                initial_risk=initial_risk,
                current_stop=stop_loss,
                held_seconds=held_seconds,
                closes=closes_series,
                vwap=live_vwap,
                rsi_14=live_rsi,
                macd_hist=live_macd_hist,
                prev_macd_hist=prev_macd_hist,
                obi_ratio=live_obi_ratio,
                cvd_aggression=live_cvd_aggression,
                htf_1h_trend=live_htf_trend,
                regime=live_regime,
                round_trip_cost_pct=EXIT_FEE_BUFFER_PCT,
                mfe_r=mfe_r,
                peak_net_usd=peak_net_usd,
                kronos_adverse=kronos_adverse,
                cur_net_usd=cur_net_usd,
                target_r=(abs(take_profit - entry_price) / initial_risk) if take_profit > 0 and initial_risk > 0 else 0.0,
            )
            targets["guardian_status"] = guardian_eval.status
            targets["guardian_summary"] = guardian_eval.summary
            targets["guardian_adverse_count"] = guardian_eval.adverse_count
            # Bracket mode used to drop every guardian action except the loss-side dead-trade cut, so the
            # guardian could cut losers but never protect a winner. Its profit actions only fire at >= +0.85R
            # with 2-3 confirmed reversal signals, so they stay on in bracket mode too.
            guardian_allowed = (not BRACKET_EXITS) or guardian_eval.action in (
                "EXIT_DEAD_TRADE_CUT", "TIGHTEN_BREAKEVEN", "EXIT_PROFIT_RESCUE", "EXIT_SMALL_PROFIT_RESCUE",
            )
            if guardian_allowed and guardian_eval.new_stop_loss != stop_loss and guardian_eval.new_stop_loss > 0:
                if (is_long and guardian_eval.new_stop_loss > stop_loss) or (not is_long and guardian_eval.new_stop_loss < stop_loss):
                    targets["stop_loss"] = stop_loss = guardian_eval.new_stop_loss
                    _log_engine({"event": f"GUARDIAN_{guardian_eval.action}", "instrument_id": inst_id,
                                 "detail": guardian_eval.summary})
            if not triggered_reason and guardian_eval.should_exit and guardian_allowed:
                triggered_reason = guardian_eval.exit_reason

            # Symmetric time stop in R — never market-dump a trade that already reached +0.5R MFE
            # (the breakeven/profit-lock stop protects it) or a slightly green trade into fees.
            # Minimum 180m hold for 15m swing setups; never tighten SL inside -1.0R.
            sign = 1.0 if is_long else -1.0
            unreal_r = sign * (new_price - entry_price) / initial_risk
            max_hold = max(180.0, active_trading_config.max_position_hold_minutes) * 60.0
            # Ledger review (29 time stops, median -0.11R): near-flat trades were closed for nothing but fees
            # (~$0.18 each). Only real losers (<= -0.25R) time out on schedule; near-flat ones get 2x the time.
            if BRACKET_EXITS:
                if not triggered_reason and held_seconds >= BRACKET_MAX_HOLD_S:
                    triggered_reason = f"BRACKET_MAX_HOLD ({unreal_r:+.2f}R after {held_seconds / 60:.0f}m)"
            elif not triggered_reason and mfe_r < 0.5 and unreal_r <= -0.50 and held_seconds >= max_hold * 2.0:
                triggered_reason = f"TIME_STOP_NO_PROGRESS ({unreal_r:+.2f}R after {held_seconds / 60:.0f}m)"

        max_loss_cap = float(getattr(active_trading_config, "max_net_loss_usd", 0.85) or 0.85)
        if not triggered_reason and cur_net_usd <= -max_loss_cap:
            triggered_reason = f"MAX_USD_LOSS_CAP_HIT (${cur_net_usd:+.2f} <= -${max_loss_cap:.2f})"

        save_persistent_positions()
        if triggered_reason:
            _log_engine({"event": "AUTO_EXIT_TRIGGERED", "instrument_id": inst_id, "direction": direction,
                         "price": new_price, "reason": triggered_reason})
            # Trade is recorded to memory + supervisor exactly once inside place_order.
            await close_position(ClosePositionRequest(instrument_id=inst_id, exit_price=new_price, exit_trigger=triggered_reason))


def _scores_antipredictive() -> bool:
    """Prediction audit says conviction and composite scores correlate negatively with winning (n >= 50)."""
    try:
        from trading_platform.learning import prediction_audit as _pa

        return _pa.feature_is_antipredictive("conviction_score") and _pa.feature_is_antipredictive("composite_score")
    except Exception:  # noqa: BLE001 - fail open
        return False


def _open_positions_summary() -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i, q in venue_adapter.positions.items():
        if abs(q) < 1e-12:
            continue
        out.append({"instrument_id": i, "direction": "LONG" if q > 0 else "SHORT", "asset_class": asset_class_of(i)})
    return out


def _floor_to_step(qty: float, step: float) -> float:
    import math

    step = max(step, 1e-9)
    return round(math.floor(qty / step + 1e-9) * step, 10)


_SCAN_CONCURRENCY = 16  # bounded parallel swarm fan-out across domain agents


def fast_scout_instrument(instrument_id: str) -> dict[str, Any]:
    """Stage 1 Ultra-Fast Scout: evaluate technicals, MTF patterns, SMC, and domain rules
    on closed 15m/5m bars in ~2-10ms using local memory & caches ONLY.
    """
    inst_meta = AVAILABLE_INSTRUMENTS.get(instrument_id)
    domain_agent = route_instrument_to_agent(
        instrument_id,
        inst_meta.market_type.value if inst_meta and hasattr(inst_meta.market_type, "value") else None,
    )
    events = _market_candle_history.get(instrument_id, [])
    primary_events, _primary_tf = _get_primary_entry_events(instrument_id)
    current_price = venue_adapter.current_market_prices.get(instrument_id, 0.0)
    if not primary_events or current_price <= 0:
        domain_agent.record_scan(instrument_id, triggered=False, setup_name=None)
        return {"triggered": False, "setup": "None", "direction": "NONE", "domain_agent": domain_agent.agent_id}

    snapshot = feature_engine.compute_snapshot(instrument_id, primary_events, primary_events[-1].event_time)
    vals = snapshot.values if snapshot else {}
    rolling_bars = primary_events[-15:] if len(primary_events) >= 15 else primary_events
    op_high = max(float(e.payload.get("high", current_price)) for e in rolling_bars)
    op_low = min(float(e.payload.get("low", current_price)) for e in rolling_bars)

    tf_1h_candles = _timeframe_candle_cache.get(f"{instrument_id}:1h")
    _htf_res_pre, htf_pre_dict = _eval_mtf_confluence_for_instrument(
        instrument_id=instrument_id,
        current_price=current_price,
        intended_direction="NEUTRAL",
        fallback_events=events,
    )
    cvd_pre_cached = cvd_adapter._cache.get(instrument_id)
    cvd_pre_dict = {
        "absorption_signal": cvd_pre_cached[1].absorption_signal,
        "buy_ratio_pct": cvd_pre_cached[1].buy_ratio_pct,
        "sell_ratio_pct": cvd_pre_cached[1].sell_ratio_pct,
    } if cvd_pre_cached else None

    candle_dicts_pre = [ev.payload for ev in primary_events]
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

    opens_series = [float(ev.payload.get("open", current_price)) for ev in primary_events]
    prices = [float(ev.payload.get("close", current_price)) for ev in primary_events]
    highs_series = [float(ev.payload.get("high", current_price)) for ev in primary_events]
    lows_series = [float(ev.payload.get("low", current_price)) for ev in primary_events]
    vol = vals.get("atr_14", 1.0) / max(1e-9, current_price)
    adx_val = vals.get("adx_14", 20.0)
    regime_data = skills_adapter.detect_market_regime(prices[-100:], vol, adx_trend_strength=adx_val)
    strat_params = strategy_registry.get_params(instrument_id)

    from trading_platform.agents import setup_policy as _setup_policy
    mtf_candles_map = {
        "1d": _timeframe_candle_cache.get(f"{instrument_id}:1d") or [],
        "4h": _timeframe_candle_cache.get(f"{instrument_id}:4h") or [],
        "4h_trend": _timeframe_candle_cache.get(f"{instrument_id}:4h_trend") or [],
        "1h": tf_1h_candles or [],
        "15m": _timeframe_candle_cache.get(f"{instrument_id}:15m") or [],
        "5m": _timeframe_candle_cache.get(f"{instrument_id}:5m") or [],
    }
    mtf_match = evaluate_mtf_pattern_signals(
        candles_by_tf=mtf_candles_map,
        current_price=current_price,
        instrument_id=instrument_id,
        consumed_keys=_consumed_mtf_bar_signals,
    )
    if mtf_match is not None:
        if (
            str(regime_data.get("regime", "NEUTRAL")) == "HIGH_TURBULENCE"
            or _setup_policy.is_disabled(mtf_match.setup_name)[0]
            or not domain_agent.allows_setup(mtf_match.setup_name)
            or _book_filter_rejects(mtf_match.setup_name, mtf_match.direction, mtf_candles_map.get("15m") or [])
            or _unvalidated_market(mtf_match.setup_name, instrument_id)
        ):
            mtf_match = None

    if mtf_match is not None:
        return {
            "triggered": True,
            "setup": mtf_match.setup_name,
            "direction": mtf_match.direction,
            "domain_agent": domain_agent.agent_id,
        }

    entry_eval = skills_adapter.evaluate_entry_timing(
        instrument_id=instrument_id,
        current_price=current_price,
        indicators=vals,
        opening_range_high=op_high,
        opening_range_low=op_low,
        fast_period=int(strat_params.get("fast_period", 9)),
        slow_period=int(strat_params.get("slow_period", 21)),
        rsi_threshold=float(strat_params.get("rsi_threshold", 50.0)),
        regime=str(regime_data.get("regime", "NEUTRAL")),
        pattern_data=pattern_pre_dict,
        cvd_data=cvd_pre_dict,
        htf_data=htf_pre_dict,
        closes=prices,
        highs=highs_series,
        lows=lows_series,
        opens=opens_series,
        regime_bias=regime_data.get("bias"),
        domain_agent=domain_agent,
    )
    if not entry_eval.triggered:
        domain_agent.record_scan(instrument_id, triggered=False, setup_name=None)
    return {
        "triggered": bool(entry_eval.triggered),
        "setup": entry_eval.setup_name,
        "direction": entry_eval.direction,
        "domain_agent": domain_agent.agent_id,
    }


async def _warm_market_intelligence_caches(instrument_id: str, current_price: float) -> None:
    """Populate external intelligence caches on the running event loop before worker-thread analysis
    so ``analyze_skills_for_market`` does zero nested ``asyncio.run()`` calls in threads.
    """
    now_t = time.time()
    tasks: list[Any] = []
    if not liquidation_heatmap_adapter._cache.get(instrument_id):
        tasks.append(liquidation_heatmap_adapter.get_heatmap_report(instrument_id, current_price))
    cached_cvd = cvd_adapter._cache.get(instrument_id)
    if not cached_cvd or (now_t - cached_cvd[0] >= 10.0):
        tasks.append(cvd_adapter.get_cvd_analysis(instrument_id, current_price))
    if not getattr(economic_calendar_shield, "_latest_status", None):
        tasks.append(economic_calendar_shield.get_shield_status())
    cached_basis = basis_radar._cache.get(instrument_id)
    if not cached_basis or (now_t - cached_basis[0] >= 20.0):
        tasks.append(basis_radar.get_basis_report(instrument_id, current_price))
    cached_whale = whale_intelligence_adapter._cache.get(instrument_id)
    if not cached_whale or (now_t - cached_whale[0] >= 15.0):
        tasks.append(whale_intelligence_adapter.get_whale_intelligence(instrument_id, current_price))
    if not tasks:
        return
    try:
        await asyncio.wait_for(asyncio.gather(*tasks, return_exceptions=True), timeout=1.5)
    except Exception:
        pass


async def _scan_one_instrument(inst_id: str, scan_semaphore: asyncio.Semaphore) -> dict[str, Any] | None:
    """Fetch price+candles and run the full signal swarm for one instrument. I/O-bound work only
    (price/candle fetch, the CPU-bound analysis call) -- no capital/position state is touched here,
    so this is safe to run concurrently across the whole universe every tick.

    `scan_semaphore` is created fresh per cycle (see execute_autonomous_cycle), never held at
    module scope: an asyncio.Semaphore binds to whichever event loop first acquires it, so a
    module-level instance breaks the moment a different loop runs (e.g. across daemon restarts,
    or any two asyncio.run() calls in the same process such as in tests).
    """
    async with scan_semaphore:
        try:
            live_p, price_src = await asyncio.to_thread(get_live_price, inst_id)
            if live_p is None:
                _note(inst_id, "NO_PRICE", "No fresh real price (stale or unavailable) - skipped rather than guess.")
                return None

            now_t = utc_now().timestamp()

            async def _sync_tf(tf: str, ttl: float, limit: int, cache_key: str | None = None) -> None:
                key = cache_key or f"{inst_id}:{tf}"
                is_1m = tf == "1m"
                last_t = _last_candle_sync.get(inst_id if is_1m else key, 0.0)
                has_data = (len(_market_candle_history.get(inst_id, [])) >= 15) if is_1m else (key in _timeframe_candle_cache)
                if now_t - last_t <= ttl and has_data:
                    return
                fetched = await asyncio.to_thread(fetch_candles_for_instrument, inst_id, limit, tf)
                min_len = 10 if (is_1m or tf == "1h") else 30
                if fetched and len(fetched) >= min_len:
                    if is_1m:
                        _market_candle_history[inst_id] = fetched
                        _last_candle_sync[inst_id] = now_t
                    else:
                        _timeframe_candle_cache[key] = fetched
                        _last_candle_sync[key] = now_t
                        if tf == "1h":
                            bars_4h = resample_1h_to_4h(fetched)
                            if bars_4h:
                                ref_ev = fetched[-1]
                                inst_obj = AVAILABLE_INSTRUMENTS.get(inst_id)
                                ev_venue = getattr(ref_ev, "venue", None) or (inst_obj.venue if inst_obj else "binance")
                                ev_mtype = getattr(ref_ev, "market_type", None) or (
                                    inst_obj.market_type if inst_obj else MarketType.CRYPTO_SPOT
                                )
                                _timeframe_candle_cache[f"{inst_id}:4h"] = [
                                    MarketEvent(
                                        event_time=datetime.fromtimestamp(int(d["ts"]), tz=UTC),
                                        instrument_id=inst_id,
                                        venue=ev_venue,
                                        market_type=ev_mtype,
                                        event_type="candle",
                                        payload=d,
                                    )
                                    for d in bars_4h
                                ]

            # Fetch all due timeframes concurrently instead of sequentially
            await asyncio.gather(
                _sync_tf("1m", 5.0, 120),
                _sync_tf("5m", 15.0, 120),
                _sync_tf("15m", 45.0, 240),
                _sync_tf("30m", 90.0, 120),
                _sync_tf("1h", 120.0, 250),
                _sync_tf("4h", 900.0, 260, cache_key=f"{inst_id}:4h_trend"),
                _sync_tf("1d", 1800.0, 260),
            )
            if inst_id not in _last_candle_sync:
                _note(inst_id, "NO_CANDLES", "No real candle history yet.")
                return None  # only synthetic bootstrap candles -> no signal
            hist = _market_candle_history.get(inst_id, [])
            if hist:
                hist[-1].payload["close"] = live_p

            # Stage 1: Ultra-Fast Scout (~2-10ms, zero PyTorch/Kronos/HTTP blocking)
            scout_res = await asyncio.to_thread(fast_scout_instrument, inst_id)
            if not scout_res.get("triggered"):
                # High-confidence lane: no named setup, but still run the full analysis (throttled per coin) so the
                # win model can score it. Without this the lane was unreachable.
                now_m = time.monotonic()
                if now_m - _hc_deep_scan_at.get(inst_id, 0.0) < HIGH_CONF_DEEP_SCAN_SEC:
                    _note(inst_id, "NO_SETUP", "Fast-scouted; no entry setup triggered.")
                    return None
                _hc_deep_scan_at[inst_id] = now_m

            # Stage 2: Deep AI & Kronos Confirmation Swarm (ONLY for triggered setups!)
            await _warm_market_intelligence_caches(inst_id, live_p)
            token = _ALLOW_SYNC_INTEL_FETCH.set(False)
            try:
                analysis = await asyncio.to_thread(analyze_skills_for_market, inst_id)
            finally:
                _ALLOW_SYNC_INTEL_FETCH.reset(token)
        except Exception as scan_err:
            logger.warning(f"[autonomous_scan] Error scanning {inst_id}: {scan_err}")
            _note(inst_id, "SCAN_ERROR", f"Scan failed: {str(scan_err)[:100]}")
            return None
        consensus = analysis.get("multi_agent_consensus", {})
        return {
            "inst_id": inst_id,
            "live_p": live_p,
            "price_src": price_src,
            "analysis": analysis,
            "candles": hist,
            "conviction": float(consensus.get("conviction_score", 0.0)),
            "composite_score": float(consensus.get("composite_score", 0.0)),
        }


# -------------------------------------------------------------------------
# Daily trend lane ("swing"): symmetric SMA10/SMA50 cross on completed DAILY closes, long and short.
# Evidence (scripts/research_daily_trend.py, 10 coins, 0.26% round-trip cost, walk-forward):
#   discover 2018-22 PF 3.95 n=319 | validate 2023-24 PF 1.77 n=197 | final 2025-26 PF 1.54 n=169,
#   9/10 coins profitable in the unseen bear year; long-only and intraday variants did NOT hold.
# One decision per UTC day, a few trades per coin per year, exits on the opposite cross. Capital is
# capped (MAX_SWING_POSITIONS x one slot) and the supervisor's portfolio guard still applies.
# Off switch: a DISABLE entry for DAILY_TREND_SETUP in data/setup_policy.json (live audit or operator).
# -------------------------------------------------------------------------
DAILY_TREND_SETUP = "DailyTrend_MA10x50"
DAILY_TREND_FAST, DAILY_TREND_SLOW = 10, 50
SWING_ENTRY_RETRY_S = 3600.0  # retry refused swing entries hourly while slots are free
MAX_SWING_POSITIONS = 3
SWING_DISASTER_STOP_PCT = 0.20  # safety net only; the research ran without a stop and flips on the cross
_daily_trend_state: dict[str, Any] = {"last_run_date": None, "next_try_after": 0.0, "signals": {}, "ran_at": None}
try:  # coins stopped out on the current cross stay blocked across restarts
    _daily_trend_state["wait_for_cross"] = dict(
        json.loads(POSITIONS_PERSISTENCE_PATH.read_text(encoding="utf-8")).get("swing_wait_for_cross") or {})
except (OSError, ValueError):
    _daily_trend_state["wait_for_cross"] = {}


SWING_VOL_TARGET = 0.50   # annualised; research_daily_trend_v2: same PF, max drawdown -64/-41/-30% -> -35/-33/-25%
SWING_VOL_LOOKBACK = 20


def swing_vol_scale(closes: list[float]) -> float:
    """Volatility-targeted size multiplier: target vol / realised 20-day vol, clamped to 0.25..2.0."""
    if len(closes) < SWING_VOL_LOOKBACK + 1:
        return 1.0
    rets = [closes[i] / closes[i - 1] - 1.0 for i in range(len(closes) - SWING_VOL_LOOKBACK, len(closes)) if closes[i - 1] > 0]
    if len(rets) < SWING_VOL_LOOKBACK // 2:
        return 1.0
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / max(1, len(rets) - 1)
    realised = (var ** 0.5) * (365.0 ** 0.5)
    if realised <= 1e-9:
        return 2.0
    return round(min(2.0, max(0.25, SWING_VOL_TARGET / realised)), 4)


def daily_trend_signal(closes: list[float]) -> tuple[str | None, float]:
    """SMA10 vs SMA50 on completed daily closes -> ('LONG' | 'SHORT' | None, trend strength)."""
    if len(closes) < DAILY_TREND_SLOW:
        return None, 0.0
    fast = sum(closes[-DAILY_TREND_FAST:]) / DAILY_TREND_FAST
    slow = sum(closes[-DAILY_TREND_SLOW:]) / DAILY_TREND_SLOW
    if slow <= 0 or fast == slow:
        return None, 0.0
    return ("LONG" if fast > slow else "SHORT"), abs(fast / slow - 1.0)


def _swing_note(inst_id: str, code: str, reason: str) -> None:
    """Scan note that also survives the intraday scan overwriting it: the swing panel shows why a signal was not taken."""
    _note(inst_id, code, reason)
    _daily_trend_state.setdefault("last_result", {})[inst_id] = {"code": code, "reason": reason, "at": utc_now().isoformat()}


async def _open_swing_position(inst_id: str, sig: dict[str, Any]) -> bool:
    inst = AVAILABLE_INSTRUMENTS[inst_id]
    direction = str(sig["direction"])
    is_long = direction == "LONG"
    live_p, _src = await asyncio.to_thread(get_live_price, inst_id)
    if live_p is None:
        _swing_note(inst_id, "NO_PRICE", "Daily trend: no fresh real price - entry skipped.")
        return False
    ok_gate, gate_reason, gate_mult, _gate_meta = validate_unified_entry_confluence(
        inst_id=inst_id,
        direction=direction,
        setup_name=DAILY_TREND_SETUP,
        cur_price=live_p,
        conviction_pct=75.0,
        regime="DAILY_TREND",
        lane="swing",
    )
    if not ok_gate:
        _swing_note(inst_id, str(_gate_meta.get("code") or "PORTFOLIO_BLOCK"), gate_reason)
        return False
    exposure = sum(abs(q) * venue_adapter.current_market_prices.get(i, 0.0) for i, q in venue_adapter.positions.items())
    cash_now = await venue_adapter.get_balance("USDT")
    vol_scale = float(sig.get("vol_scale", 1.0) or 1.0)
    max_swing_notional = float(active_trading_config.max_risk_per_trade_usd) / 0.05
    notional = min(
        active_trading_config.trading_slot_size_usd * vol_scale,  # volatility targeting (entry-time approximation)
        max_swing_notional,
        active_trading_config.max_position_notional_usd,
        active_trading_config.max_total_exposure_usd - exposure,
        cash_now * 0.95 if is_long else cash_now * 1.4,
    ) * gate_mult
    c_1h = _timeframe_candle_cache.get(f"{inst_id}:1h") or await asyncio.to_thread(fetch_candles_for_instrument, inst_id, 60, "1h")
    c_4h = _timeframe_candle_cache.get(f"{inst_id}:4h_trend") or _timeframe_candle_cache.get(f"{inst_id}:4h") or await asyncio.to_thread(fetch_candles_for_instrument, inst_id, 60, "4h")
    c_1d = _timeframe_candle_cache.get(f"{inst_id}:1d") or await asyncio.to_thread(fetch_candles_for_instrument, inst_id, 60, "1d")
    # Size so the swing stop never risks more than the per-trade USD loss cap (AVAX 2026-12-01: stop risked
    # $3.96 but the $2.50 cap closed it at -0.63R). 15% of the cap is left for fees + exit slippage.
    try:
        sw_pre = evaluate_swing_profit_math(
            direction=direction, entry_price=live_p, current_price=live_p, highest_price=live_p, lowest_price=live_p,
            current_stop=0.0, current_tp=0.0, initial_risk=live_p * SWING_DISASTER_STOP_PCT, held_seconds=0.0,
            allocated_usd=notional, candles_1h=c_1h, candles_4h=c_4h, candles_1d=c_1d,
        )
        stop_frac = max(1e-4, float(sw_pre.new_initial_risk) / live_p)
    except Exception:
        stop_frac = SWING_DISASTER_STOP_PCT
    swing_stop_mult = float((_gate_meta.get("loss_fix") or {}).get("stop_mult") or 1.0)
    stop_frac *= swing_stop_mult  # loss-investigator: proven too-tight stop -> wider stop, smaller size
    loss_cap = float(getattr(active_trading_config, "max_net_loss_usd", 0.85) or 0.85)
    notional = min(notional, loss_cap * 0.85 / stop_frac)
    qty = _floor_to_step(notional / live_p, inst.lot_size)
    if qty <= 0 or qty * live_p < getattr(inst, "min_notional", 10.0) * 1.5:
        _swing_note(inst_id, "SIZE_TOO_SMALL", "Daily trend: slot below the venue minimum (never inflated).")
        return False
    try:
        result = await place_order(OrderRequest(instrument_id=inst_id, side="buy" if is_long else "sell", quantity=qty, order_type="market"))
    except HTTPException as he:
        _log_engine({"event": "AUTO_ORDER_REFUSED", "instrument_id": inst_id, "detail": f"{DAILY_TREND_SETUP}: {he.detail}"})
        _swing_note(inst_id, "ORDER_REFUSED", f"Order refused: {str(he.detail)[:100]}")
        return False
    if result.get("status") != "executed":
        return False
    fill = float(result["order"]["price"])
    fqty = float(result["order"]["quantity"])
    sw_init = evaluate_swing_profit_math(
        direction=direction,
        entry_price=fill,
        current_price=fill,
        highest_price=fill,
        lowest_price=fill,
        current_stop=0.0,
        current_tp=0.0,
        initial_risk=fill * SWING_DISASTER_STOP_PCT,
        held_seconds=0.0,
        allocated_usd=fill * fqty,
        candles_1h=c_1h,
        candles_4h=c_4h,
        candles_1d=c_1d,
    )
    risk = sw_init.new_initial_risk
    sl = sw_init.new_stop_loss
    if swing_stop_mult > 1.0 and sl:
        sl = fill - (fill - sl) * swing_stop_mult
        risk = risk * swing_stop_mult
    tp = sw_init.new_take_profit
    active_position_targets[inst_id] = {
        "entry_price": fill, "direction": direction, "stop_loss": sl,
        "take_profit": tp,
        "initial_risk": risk, "initial_risk_usd": risk * fqty, "opened_at": utc_now().isoformat(),
        "allocated_usd": fill * fqty, "asset_class": asset_class_of(inst_id), "setup": DAILY_TREND_SETUP,
        "regime": "DAILY_TREND", "price_source": "binance_1d", "size_multiplier": gate_mult,
        "highest_price": fill, "lowest_price": fill, "lane": "swing",
        "signal_strength": round(float(sig.get("strength", 0.0)), 5), "vol_scale": vol_scale,
    }
    save_persistent_positions()
    _swing_note(inst_id, "SIGNAL_TAKEN", f"Opened {direction} on {DAILY_TREND_SETUP} (daily SMA10/50 cross).")
    _log_engine({"event": "SWING_ENTRY", "instrument_id": inst_id,
                 "detail": f"{direction} {DAILY_TREND_SETUP} @ {fill:g} SL={sl:g} TP={tp:g} strength={sig.get('strength', 0.0):.4f}"})
    alerts_mod.raise_alert("trade", "info", f"Opened {direction} {inst_id}",
                           f"{DAILY_TREND_SETUP} @ {fill:g}; SL {sl:g} / TP {tp:g}")
    return True


async def run_daily_trend_lane(force: bool = False) -> dict[str, Any]:
    """Once per UTC day: flip swing positions whose daily cross turned, then fill free swing slots."""
    now = utc_now()
    today = now.date().isoformat()
    st = _daily_trend_state
    if not force and (st["last_run_date"] == today or time.time() < float(st["next_try_after"])):
        return {"status": "skipped"}
    if not autonomous_trading_enabled or kill_switch.is_active():
        return {"status": "paused"}
    from trading_platform.agents import setup_policy as _setup_policy

    disabled, why = _setup_policy.is_disabled(DAILY_TREND_SETUP)
    if disabled:
        st["last_run_date"] = today
        return {"status": "disabled", "reason": why}

    signals: dict[str, dict[str, Any]] = {}
    for inst_id, inst in AVAILABLE_INSTRUMENTS.items():
        if inst.market_type != MarketType.CRYPTO_SPOT or _category_disabled(inst) or inst_id not in BINANCE_SYMBOLS:
            continue
        try:
            ev = await asyncio.to_thread(fetch_candles_for_instrument, inst_id, DAILY_TREND_SLOW + 30, "1d")
        except Exception:  # noqa: BLE001
            ev = None
        if not ev or len(ev) < DAILY_TREND_SLOW + 1:
            continue
        closes = [float(c.payload["close"]) for c in ev][:-1]  # drop the running (incomplete) day
        d, strength = daily_trend_signal(closes)
        if d:
            signals[inst_id] = {"direction": d, "strength": strength, "close": closes[-1],
                                "vol_scale": swing_vol_scale(closes)}
    if not signals:
        st["next_try_after"] = time.time() + 600.0  # data hiccup: try again in 10 minutes, not every tick
        return {"status": "no_data"}
    st.update(last_run_date=today, signals=signals, ran_at=now.isoformat())

    closed: list[str] = []
    for inst_id, tg in list(active_position_targets.items()):
        if tg.get("lane") != "swing" or abs(venue_adapter.positions.get(inst_id, 0.0)) < 1e-12:
            continue
        sig = signals.get(inst_id)
        if sig and sig["direction"] != tg.get("direction"):
            px, _ = await asyncio.to_thread(get_exit_price, inst_id)
            if px is None:
                continue
            reason = f"DAILY_TREND_FLIP (SMA10/50 turned {sig['direction']})"
            _log_engine({"event": "AUTO_EXIT_TRIGGERED", "instrument_id": inst_id, "direction": tg.get("direction"), "price": px, "reason": reason})
            await close_position(ClosePositionRequest(instrument_id=inst_id, exit_price=px, exit_trigger=reason))
            closed.append(inst_id)

    opened: list[str] = []
    refused: list[str] = []
    n_swing = sum(1 for i, tg in active_position_targets.items()
                  if tg.get("lane") == "swing" and abs(venue_adapter.positions.get(i, 0.0)) > 1e-12)
    waiting: dict[str, str] = st.setdefault("wait_for_cross", {})
    for inst_id, sig in sorted(signals.items(), key=lambda kv: -kv[1]["strength"]):
        if waiting.get(inst_id) and waiting[inst_id] != sig["direction"]:
            waiting.pop(inst_id, None)  # the cross flipped since the stop exit: this coin is tradeable again
        if n_swing >= MAX_SWING_POSITIONS:
            break
        if abs(venue_adapter.positions.get(inst_id, 0.0)) > 1e-12:
            _daily_trend_state.setdefault("last_result", {})[inst_id] = {"code": "POSITION_OPEN", "reason": "Another position already holds this coin.", "at": now.isoformat()}
            continue  # an intraday position (or an already-aligned swing one) owns this coin
        if waiting.get(inst_id) == sig["direction"]:
            _daily_trend_state.setdefault("last_result", {})[inst_id] = {"code": "WAIT_FOR_CROSS", "reason": "Exited on this cross; waiting for a fresh one.", "at": now.isoformat()}
            continue  # stopped out on this same cross; wait for a fresh signal
        if await _open_swing_position(inst_id, sig):
            n_swing += 1
            opened.append(inst_id)
        else:
            refused.append(inst_id)
    if refused and n_swing < MAX_SWING_POSITIONS:
        # A gate refusal (drawdown guard, BTC leader, size...) is often transient: retry entries hourly, not tomorrow.
        st["last_run_date"] = None
        st["next_try_after"] = time.time() + SWING_ENTRY_RETRY_S
    out = {"status": "ok", "signals": len(signals), "opened": opened, "closed": closed, "refused": refused,
           "swing_positions": n_swing}
    logger.info(f"[daily_trend] {out}")
    return out


# The 4h trend setups were validated only on these Binance crypto markets (scripts/validate_setups.py SYMBOLS).
# Loss review Dec 4 2026: Pattern_InsideBarBreakdownShort4h on HG-COPPER lost twice (-1.11R, -1.04R) in a bullish
# copper trend - a market the setup was never tested on.
VALIDATED_4H_MARKETS = {"BTC-USDT", "ETH-USDT", "SOL-USDT", "BNB-USDT", "XRP-USDT", "ADA-USDT", "DOGE-USDT",
                        "LINK-USDT", "NEAR-USDT", "AVAX-USDT"}


def _unvalidated_market(setup_name: str, instrument_id: str) -> bool:
    from trading_platform.agents.mtf_pattern_strategy import TREND_4H_SETUPS
    if setup_name in TREND_4H_SETUPS and instrument_id not in VALIDATED_4H_MARKETS:
        _note(instrument_id, "UNVALIDATED_MARKET", f"{setup_name} was never validated on {instrument_id}; skipped.")
        return True
    return False


def _book_filter_rejects(setup_name: str, direction: str, raw_15m: list[Any]) -> bool:
    """Per-setup book filter adopted by scripts/research_book_filters.py (data/research/book_filters.json).

    Only rejects this one entry of this one setup; never pauses trading. Fails open on missing data.
    """
    try:
        if not _book_context.adopted_filters(setup_name):
            return False
        parsed = coerce_ohlcv_bars(raw_15m, tf_seconds=900)[:-1]       # closed bars only
        bars = [((b.ts * 1000 if b.ts < 1e12 else b.ts), b.open, b.high, b.low, b.close) for b in parsed][-220:]
        why = _book_context.book_filter_block(setup_name, direction, bars)
    except Exception as exc:
        logger.debug(f"book filter skipped for {setup_name}: {exc}")
        return False
    if why:
        logger.info(f"BOOK_FILTER: {why}")
        return True
    return False


def validate_unified_entry_confluence(
    inst_id: str,
    direction: str,
    setup_name: str,
    cur_price: float,
    conviction_pct: float = 65.0,
    regime: str = "NEUTRAL",
    lane: str = "intraday",
    htf_snap: dict[str, Any] | None = None,
    adx_val: float | None = None,
    max_positions_cap: int | None = None,
) -> tuple[bool, str, float, dict[str, Any]]:
    """Single unified confluence & portfolio-risk gate enforced across ALL trade lanes."""
    inst_meta = AVAILABLE_INSTRUMENTS.get(inst_id)
    if inst_meta is not None and _category_disabled(inst_meta):
        return False, f"Market category disabled for {inst_id}.", 0.0, {"code": "CATEGORY_DISABLED"}
    asset_class = asset_class_of(inst_id)
    equity = compute_equity()
    open_summary = _open_positions_summary()
    cap = active_trading_config.max_concurrent_positions if max_positions_cap is None else max_positions_cap

    guard = supervisor.portfolio_guard(
        equity=equity,
        day_start_equity=day_start_equity(),
        open_positions=open_summary,
        max_daily_loss_usd=active_trading_config.max_daily_loss_usd,
        direction=direction,
        asset_class=asset_class,
        max_drawdown_percent=active_trading_config.max_drawdown_percent,
        unlimited_slots=(cap == 0),
    )
    if not guard.allowed:
        return False, f"Supervisor portfolio guard: {guard.reason}", 0.0, {"code": "PORTFOLIO_BLOCK", "guard": guard}

    if lane != "swing" and _trade_rules.daily_trend_conflict(direction, (_daily_trend_state.get("signals") or {}).get(inst_id)):
        d_dir = _daily_trend_state["signals"][inst_id]["direction"]
        return (False, f"{setup_name} {direction} fights the daily SMA10/50 trend ({d_dir}).", 0.0,
                {"code": "DAILY_TREND_COUNTER", "daily_direction": d_dir})

    repeat = mistake_memory.entry_block(inst_id, direction)
    if repeat:
        return False, f"Repeat-mistake guard: {repeat}", 0.0, {"code": "REPEAT_LOSS_GUARD"}

    loss_cd_mult = 1.0
    if lane != "swing" and asset_class.startswith("crypto"):
        cd = _crypto_loss_cooldown.get(direction)
        if cd and utc_now() < cd[0]:
            mins = (cd[0] - utc_now()).total_seconds() / 60.0
            _note(inst_id, "ADVISORY", f"Correlated-crypto cooldown is advisory: {direction} on {cd[1]} just lost ({mins:.0f}m); half size.")
            loss_cd_mult = 0.5

    decision = supervisor.evaluate_entry(setup_name, regime, inst_id, direction, asset_class,
                                         check_instrument=(lane != "swing"))
    # Supervisor benches are ADVISORY (user: the bot must never pause trading): a benched setup trades at half size.
    sup_mult = float(decision.size_multiplier) if decision.allowed else 0.5

    # No same-direction crypto cap (user, Dec 3 2026): every setup that passes analysis may trade.

    eff_adx = adx_val
    if eff_adx is None:
        ev_adx, _ = _get_primary_entry_events(inst_id)
        if ev_adx:
            snap_adx = feature_engine.compute_snapshot(inst_id, ev_adx, ev_adx[-1].event_time)
            if snap_adx and "adx_14" in snap_adx.values:
                eff_adx = float(snap_adx.values["adx_14"])
    if eff_adx is not None and eff_adx < 14.0 and not setup_name.startswith(("Hist5Y_", "SniperScalp_SmallRange_")) and lane != "swing":
        return (
            False,
            f"Sideways chop (ADX {eff_adx:.1f} < 14.0); sitting in cash.",
            0.0,
            {"code": "CHOP_ADX_OFF_SWITCH", "adx": eff_adx},
        )

    if htf_snap is None:
        _htf_o, htf_snap = _eval_mtf_confluence_for_instrument(
            instrument_id=inst_id,
            current_price=cur_price,
            intended_direction=direction,
            fallback_events=_market_candle_history.get(inst_id, []),
        )
    mtf_bias = str((htf_snap or {}).get("mtf_bias_direction", "NEUTRAL") or "NEUTRAL").upper()
    mtf_target = (htf_snap or {}).get("mtf_target_price")
    is_counter_mtf = mtf_bias in ("LONG", "SHORT") and direction != mtf_bias
    if lane == "ai_vision":
        req_counter_pct = 70.0
    elif setup_name.startswith("Hist5Y_"):
        req_counter_pct = 70.0
    else:
        req_counter_pct = 78.0
    if is_counter_mtf and float(conviction_pct) < req_counter_pct:
        return (
            False,
            f"{setup_name} ({direction}) opposes 15m/30m/1h/4h target ({mtf_bias}); requires >={req_counter_pct:.0f}% conf.",
            0.0,
            {"code": "MTF_COUNTER_TREND", "mtf_bias": mtf_bias, "mtf_target": mtf_target},
        )

    if asset_class == "CRYPTO" and inst_id != "BTC-USDT":
        try:
            btc_price = float(venue_adapter.current_market_prices.get("BTC-USDT") or _benchmark_market_prices.get("BTC-USDT") or 0.0)
            btc_1h = _timeframe_candle_cache.get("BTC-USDT:1h") or []
            btc_15m = _timeframe_candle_cache.get("BTC-USDT:15m") or []
            btc_30m = _timeframe_candle_cache.get("BTC-USDT:30m") or []
            btc_4h = _timeframe_candle_cache.get("BTC-USDT:4h_trend") or _timeframe_candle_cache.get("BTC-USDT:4h") or []
            if btc_price > 0 and (btc_1h or btc_15m):
                btc_htf = evaluate_htf_confluence(
                    instrument_id="BTC-USDT",
                    current_price=btc_price,
                    intended_direction=direction,
                    hourly_candles=[c.payload for c in btc_1h],
                    candles_15m=[c.payload for c in btc_15m] if btc_15m else None,
                    candles_30m=[c.payload for c in btc_30m] if btc_30m else None,
                    candles_4h=[c.payload for c in btc_4h] if btc_4h else None,
                )
                btc_bias = str(getattr(btc_htf, "mtf_bias_direction", "NEUTRAL") or "NEUTRAL").upper()
                if btc_bias in ("LONG", "SHORT") and direction != btc_bias:
                    return (
                        False,
                        f"Altcoin {inst_id} {direction} opposes BTC-USDT 4-TF trend ({btc_bias}).",
                        0.0,
                        {"code": "BTC_LEADER_BLOCK"},
                    )
        except Exception:
            pass

    mtf_size_mult = 0.5 if is_counter_mtf else 1.0
    session_mult = 0.75 if (asset_class != "CRYPTO" and utc_now().hour in (21, 22, 23, 0)) else 1.0
    # Loss-investigator fixes for the AI-vision and swing lanes (the scanner lane applies them before its exit plan).
    lf = {"action": None, "size_mult": 1.0, "stop_mult": 1.0, "reasons": []}
    if lane in ("ai_vision", "swing"):
        lf = _loss_fix_for(inst_id, setup_name, direction, str(regime or ""))
        if lf["action"] == "SKIP":
            return (False, f"Loss investigator skip: {'; '.join(lf['reasons'])[:220]}", 0.0, {"code": "LOSS_FIX", "loss_fix": lf})
    size_mult = round(sup_mult * loss_cd_mult * guard.size_multiplier * mtf_size_mult * session_mult
                      * float(lf["size_mult"]), 4)
    return True, "OK", size_mult, {
        "code": "OK",
        "loss_fix": lf,
        "guard": guard,
        "decision": decision,
        "supervisor_advisory": None if decision.allowed else decision.reason,
        "mtf_bias": mtf_bias,
        "mtf_target": mtf_target,
        "mtf_size_mult": mtf_size_mult,
        "is_counter_mtf": is_counter_mtf,
        "adx": eff_adx,
    }


def _events_to_bars(events: list[Any]) -> list[tuple]:
    out = []
    for ev in events or []:
        p = getattr(ev, "payload", None) or {}
        t = getattr(ev, "event_time", None)
        try:
            ts = int(t.timestamp() * 1000) if hasattr(t, "timestamp") else int(p.get("open_time") or p.get("ts") or 0)
            out.append((ts, float(p["open"]), float(p["high"]), float(p["low"]), float(p["close"])))
        except (KeyError, TypeError, ValueError):
            continue
    return out


_chart_read_store: dict[str, tuple[float, dict[str, Any]]] = {}
_fundamental_store: dict[str, tuple[float, dict[str, Any]]] = {}
ANALYSIS_REFRESH_SYMBOLS = ("BTC-USDT", "ETH-USDT", "SOL-USDT", "BNB-USDT", "XRP-USDT", "AVAX-USDT", "XAU-USD")


def _is_gold(inst_id: str) -> bool:
    return inst_id.upper().startswith(("XAU", "PAXG", "GOLD"))


def _fundamental_read_sync(inst_id: str) -> dict[str, Any]:
    if _is_gold(inst_id):
        res = _fundamental_read.gold_read()
    elif inst_id.upper().endswith("-USDT"):
        res = _fundamental_read.crypto_positioning_read(inst_id.replace("-", "").upper())
    else:
        res = {"available": False, "reason": "no fundamental read for this market yet"}
    _fundamental_store[inst_id] = (time.time(), res)
    return res


def _refresh_analysis_sync(inst_id: str) -> None:
    src = "PAXG-USDT" if _is_gold(inst_id) and "PAXG-USDT" in BINANCE_SYMBOLS else inst_id
    events = fetch_candles_for_instrument(src, 720, "1h")
    bars = _events_to_bars(events or [])[:-1]
    if len(bars) >= 200:
        _chart_read_store[inst_id] = (time.time(), _chart_read.chart_read(bars))
    _fundamental_read_sync(inst_id)


async def run_analysis_refresh_daemon() -> None:
    """Every 15 min: book-style chart read + fundamental read for the main markets (feeds entry snapshots)."""
    while True:
        for inst in ANALYSIS_REFRESH_SYMBOLS:
            try:
                await asyncio.to_thread(_refresh_analysis_sync, inst)
            except Exception as exc:  # noqa: BLE001 - analysis refresh must never affect trading
                logger.debug(f"analysis refresh {inst}: {exc}")
        health_service.beat("analysis_refresh")
        await asyncio.sleep(900)


def _loss_fix_for(inst_id: str, setup: str, direction: str, regime: str) -> dict[str, Any]:
    from trading_platform.learning.loss_investigator import entry_conditions, loss_investigator
    try:
        cr = _chart_read_cached(inst_id)
        feats = (cr or {}).get("features") if (cr or {}).get("available") else None
        fhit = _fundamental_store.get(inst_id)
        ffeats = ((fhit[1] if fhit else {}) or {}).get("features") or {}
        conds = entry_conditions({"action": direction, "regime": regime}, feats, ffeats.get("crowding_tilt"),
                                 ffeats.get("flow_tilt"))
        return loss_investigator.fix_for_entry(setup, conds)
    except Exception:  # noqa: BLE001 - never let the investigator break entries
        return {"action": None, "size_mult": 1.0, "stop_mult": 1.0, "reasons": []}


def _chart_read_cached(inst_id: str, max_age: float = 900.0) -> dict[str, Any] | None:
    """Last chart read for an instrument (refreshed by the chart-read endpoint / research loop). Never fetches."""
    hit = _chart_read_store.get(inst_id)
    if hit and time.time() - hit[0] < max_age:
        return hit[1]
    bars = _events_to_bars(_timeframe_candle_cache.get(f"{inst_id}:1h") or [])[:-1]
    if len(bars) < 200:
        return None
    res = _chart_read.chart_read(bars)
    _chart_read_store[inst_id] = (time.time(), res)
    return res


HIGH_CONF_SETUP = "HighConf_WinModel"
HIGH_CONF_DEEP_SCAN_SEC = 60.0  # full analysis per coin at most once a minute when no setup fired
_hc_deep_scan_at: dict[str, float] = {}
HIGH_CONF_MIN_P = 0.60      # learned win probability needed when no named setup fired
HIGH_CONF_SIZE_MULT = 0.5   # unproven lane: half size until the live ledger grades it


def _high_confidence_entry(inst_id: str, analysis: dict[str, Any] | None, direction: str,
                           regime: str) -> dict[str, Any] | None:
    """Owner rule (Dec 5): never sit idle. When the agents agree on a direction but no named setup fired, enter if
    the learned win model (walk-forward AUC 0.72) rates it a high-probability winner. Graded like any setup by the
    live-ledger auto-disable via data/setup_policy.json."""
    from trading_platform.agents import setup_policy as _sp

    if _sp.is_disabled(HIGH_CONF_SETUP)[0]:
        return None
    doc = _win_model.load()
    if not doc or not doc.get("active"):
        return None
    snap = _prediction_snapshot(inst_id, analysis, direction, HIGH_CONF_SETUP, regime)
    _ok, p, _why = _win_model.evaluate(snap)
    if p is None or p < HIGH_CONF_MIN_P:
        return None
    return {"triggered": True, "setup": HIGH_CONF_SETUP, "reason": f"win probability {p * 100:.0f}% >= {HIGH_CONF_MIN_P * 100:.0f}%"}


def _prediction_snapshot(inst_id: str, analysis: dict[str, Any] | None, direction: str, setup_name: str,
                         regime: str) -> dict[str, Any] | None:
    """Entry-time feature snapshot (what the learned win model scores, and what it later learns from)."""
    if not analysis:
        return None
    try:
        from trading_platform.learning import prediction_audit

        snap_analysis = analysis
        if "chart_read" not in analysis:
            cr = _chart_read_cached(inst_id)
            if cr and cr.get("available"):
                snap_analysis = {**snap_analysis, "chart_read": cr}
        if "fundamental_read" not in analysis:
            fhit = _fundamental_store.get(inst_id)
            if fhit and time.time() - fhit[0] < 3600 and fhit[1].get("available"):
                snap_analysis = {**snap_analysis, "fundamental_read": fhit[1]}
        if "rsi_14" not in (analysis.get("indicators") or {}):
            _ev = _market_candle_history.get(inst_id) or []
            _fs = feature_engine.compute_snapshot(inst_id, _ev, _ev[-1].event_time) if _ev else None
            if _fs:
                snap_analysis = {**analysis, "indicators": dict(_fs.values)}
        return prediction_audit.snapshot_from_analysis(snap_analysis, direction, setup_name, regime)
    except Exception as exc:  # noqa: BLE001 - telemetry must never block an entry
        logger.warning(f"prediction snapshot failed for {inst_id}: {exc}")
        return None


async def _open_entry_with_targets(
    *,
    inst_id: str,
    direction: str,
    qty: float,
    stop_dist: float,
    tp_dist: float,
    setup_name: str,
    regime: str,
    lane: str,
    price_src: str = "",
    analysis: dict[str, Any] | None = None,
    entry_info: dict[str, Any] | None = None,
    conviction: float = 0.0,
    rr: float = 2.0,
    hc_note: str = "",
    size_mult: float = 1.0,
    timeframe: str | None = None,
) -> dict[str, Any] | None:
    """Place a validated market order, record targets/telemetry, and update persistent positions."""
    if abs(venue_adapter.positions.get(inst_id, 0.0)) > 1e-12:
        return None
    inst = AVAILABLE_INSTRUMENTS.get(inst_id)
    if inst is None:
        return None
    is_long = direction == "LONG"
    inst_meta = inst
    domain_agent = route_instrument_to_agent(
        inst_id,
        inst_meta.market_type.value if hasattr(inst_meta.market_type, "value") else None,
    )
    pred_snap = _prediction_snapshot(inst_id, analysis, direction, setup_name, str(regime))
    wm_ok, wm_p, wm_reason = _win_model.evaluate(pred_snap)
    if not wm_ok:
        _log_engine({"event": "WIN_MODEL_BLOCK", "instrument_id": inst_id, "detail": f"{setup_name} {direction}: {wm_reason}"})
        _note(inst_id, "WIN_MODEL_BLOCK", wm_reason)
        return None
    try:
        result = await place_order(OrderRequest(instrument_id=inst_id, side="buy" if is_long else "sell", quantity=qty, order_type="market"))
    except HTTPException as he:
        _log_engine({"event": "AUTO_ORDER_REFUSED", "instrument_id": inst_id, "detail": str(he.detail)})
        _note(inst_id, "ORDER_REFUSED", f"Order refused: {str(he.detail)[:100]}")
        return None
    if result.get("status") != "executed":
        return None

    filled = result["order"]
    fill_price = float(filled["price"])
    filled_qty = float(filled["quantity"])
    usd_base = inst.base_asset == "USD" and fill_price > 10.0
    sl_f = fill_price - stop_dist if is_long else fill_price + stop_dist
    tp_f = fill_price + tp_dist if is_long else fill_price - tp_dist
    initial_risk_usd = (stop_dist / fill_price) * filled_qty if usd_base else stop_dist * filled_qty
    alloc_usd = filled_qty if usd_base else filled_qty * fill_price

    einfo = entry_info or {}
    mtf_tf = einfo.get("timeframe") or timeframe
    mtf_bar_ts = einfo.get("bar_ts")
    mtf_atr = einfo.get("tf_atr")
    if mtf_tf and mtf_bar_ts is not None:
        _consumed_mtf_bar_signals.add((inst_id, str(mtf_tf), int(mtf_bar_ts)))
        if len(_consumed_mtf_bar_signals) > 2000:
            _consumed_mtf_bar_signals.clear()

    active_position_targets[inst_id] = {
        "entry_price": fill_price,
        "direction": direction,
        "stop_loss": sl_f,
        "take_profit": tp_f,
        "initial_risk": stop_dist,
        "initial_risk_usd": initial_risk_usd,
        "opened_at": utc_now().isoformat(),
        "allocated_usd": alloc_usd,
        "asset_class": asset_class_of(inst_id),
        "setup": setup_name,
        "regime": regime,
        "price_source": price_src or filled.get("price_source") or "live",
        "size_multiplier": size_mult,
        "high_conviction": bool(hc_note.startswith(" HIGH_CONVICTION")),
        "highest_price": fill_price,
        "lowest_price": fill_price,
        "timeframe": mtf_tf,
        "entry_atr": mtf_atr,
        "bar_ts": mtf_bar_ts,
        "hold_bars": einfo.get("hold_bars"),
        "lane": lane,
        "domain_agent": domain_agent.agent_id,
    }
    domain_agent.record_trade_opened(inst_id, setup_name)
    try:
        from trading_platform.learning import decision_context as _dc

        active_position_targets[inst_id]["decision_context"] = _dc.build(analysis, direction)
    except Exception as exc:  # noqa: BLE001 - telemetry must never block an entry
        logger.warning(f"decision context snapshot failed for {inst_id}: {exc}")
    if pred_snap:
        if wm_p is not None:
            pred_snap["learned_win_pct"] = round(wm_p * 100.0, 1)
        active_position_targets[inst_id]["prediction"] = pred_snap
    try:
        from trading_platform.agents.chart_analysis import analyze_chart, candles_from_events

        snap = analyze_chart(candles_from_events(_market_candle_history.get(inst_id, [])), fill_price, inst_id)
        snap.pop("swing_highs", None)
        snap.pop("swing_lows", None)
        snap["captured_at"] = utc_now().isoformat()
        active_position_targets[inst_id]["entry_analysis"] = snap
    except Exception as exc:
        logger.warning(f"entry chart analysis snapshot failed for {inst_id}: {exc}")

    save_persistent_positions()
    _note(inst_id, "SIGNAL_TAKEN", f"Opened {direction} on {setup_name}.")
    alerts_mod.raise_alert(
        "trade", "info", f"Opened {direction} {inst_id}",
        f"{setup_name} @ {fill_price:g}, SL {sl_f:g}, TP {tp_f:g}",
    )
    mt_pending_signals.insert(0, {
        "signal_id": f"mt-sig-{uuid.uuid4().hex[:8]}",
        "timestamp": utc_now().isoformat(),
        "symbol": inst_id.replace("-", "").replace("USDT", "USD"),
        "instrument_id": inst_id,
        "action": "BUY" if is_long else "SELL",
        "lot_size": filled_qty,
        "entry_price": fill_price,
        "stop_loss": sl_f,
        "take_profit": tp_f,
        "setup": setup_name,
        "status": "PENDING",
    })
    if len(mt_pending_signals) > 50:
        mt_pending_signals.pop()
    _log_engine({
        "event": "AUTO_ORDER_EXECUTED", "instrument_id": inst_id, "side": "BUY" if is_long else "SELL",
        "direction": direction, "setup": setup_name, "price": fill_price,
        "allocated_usd": round(alloc_usd, 2), "risk_usd": round(initial_risk_usd, 4),
        "conviction": conviction, "sl": sl_f, "tp": tp_f, "rr": round(rr, 2), "regime": regime,
    })
    return result


async def _process_pending_retest_queue() -> None:
    """Evaluate queued pullback/retest entries on fresh ticks and execute confirmed bounces."""
    cap = getattr(active_trading_config, "max_concurrent_positions", 6)
    for inst_id in retest_entry_queue.list_ids():
        if abs(venue_adapter.positions.get(inst_id, 0.0)) > 1e-12:
            retest_entry_queue.remove(inst_id)
            continue
        live_p, psrc = await asyncio.to_thread(get_live_price, inst_id)
        if live_p is None:
            continue
        action_q, item = retest_entry_queue.evaluate_tick(inst_id, live_p)
        if item is None or action_q == "WAIT":
            continue
        if action_q.startswith("CANCEL_"):
            _log_engine({
                "event": f"RETEST_{action_q}",
                "instrument_id": inst_id,
                "detail": f"{item.direction} {item.setup_name} zone={item.zone_price:g} live={live_p:g}",
            })
            _note(inst_id, "NO_SETUP", f"Retest {action_q.lower()} @ {live_p:g}")
            continue
        if action_q == "FILL":
            if cap > 0 and len(_open_positions_summary()) >= cap:
                _note(inst_id, "PORTFOLIO_BLOCK", "Retest expired on max concurrent positions.")
                continue
            meta = item.metadata or {}
            res = await _open_entry_with_targets(
                inst_id=inst_id,
                direction=item.direction,
                qty=item.quantity,
                stop_dist=item.stop_dist,
                tp_dist=item.tp_dist,
                setup_name=item.setup_name,
                regime=item.regime,
                lane=item.lane,
                price_src=psrc,
                analysis=meta.get("analysis"),
                entry_info=meta.get("entry_info"),
                conviction=float(meta.get("conviction") or meta.get("confidence_pct") or 0.0),
                rr=float(meta.get("rr") or 2.0),
                hc_note=str(meta.get("hc_note") or ""),
                size_mult=float(meta.get("gate_mult") or 1.0),
                timeframe=item.timeframe or None,
            )
            if res is not None:
                _log_engine({
                    "event": "RETEST_ENTRY_FILLED",
                    "instrument_id": inst_id,
                    "detail": f"{item.direction} {item.setup_name} retested @ {live_p:g} (sig={item.signal_price:g})",
                })


async def execute_autonomous_cycle() -> None:
    """One gated scan: manage exits, then concurrently swarm-scan every eligible instrument for a
    regime-appropriate, supervisor-approved entry, strongest signal first.
    """
    if not autonomous_trading_enabled or kill_switch.is_active():
        return

    await evaluate_and_manage_positions()
    try:
        await run_daily_trend_lane()
    except Exception as exc:  # noqa: BLE001 - the swing lane must never break the intraday scan
        logger.warning(f"[daily_trend] lane error: {exc}")

    max_positions_cap = getattr(active_trading_config, "max_concurrent_positions", 6)
    if max_positions_cap > 0 and len(_open_positions_summary()) >= max_positions_cap:
        return
    if await venue_adapter.get_balance("USDT") < 25.0:
        return  # never force-liquidate to free cash; exits are handled by stops/targets

    tradeable_universe = [
        i for i, inst in AVAILABLE_INSTRUMENTS.items() if not _category_disabled(inst)
    ]

    # Cheap, synchronous pre-gates first (flat, market open, no cooldown) -- only instruments that
    # pass these are worth spending a network round-trip + full analysis on.
    scan_candidates: list[str] = []
    for inst_id in tradeable_universe:
        if abs(venue_adapter.positions.get(inst_id, 0.0)) > 1e-12:
            continue
        if retest_entry_queue.has_pending(inst_id):
            continue
        if not is_instrument_market_open(inst_id):
            continue
        cooldown = _reentry_cooldown_until.get(inst_id)
        if cooldown and utc_now() < cooldown:
            continue
        scan_candidates.append(inst_id)

    if not scan_candidates:
        return

    # Swarm scan: every candidate's price fetch + candle sync + full agent-consensus analysis runs
    # concurrently (bounded by _SCAN_CONCURRENCY), instead of one instrument at a time. This is the
    # throughput fix -- wall-clock per tick drops from sum(per-symbol latency) to roughly
    # max(per-symbol latency), so a real setup is caught the tick it appears, not several seconds
    # (or, with a large universe, tens of seconds) later.
    scan_t0 = time.perf_counter()
    scan_semaphore = asyncio.Semaphore(_SCAN_CONCURRENCY)
    scan_results = await asyncio.gather(*(_scan_one_instrument(i, scan_semaphore) for i in scan_candidates))
    scan_elapsed_ms = (time.perf_counter() - scan_t0) * 1000.0

    # Priority Ranking with Weekday Gold & Silver Focus:
    # On weekdays (Mon-Fri, UTC), give Gold and Silver a decisive prioritization tier so the bot takes
    # most of its scalps in XAU and XAG when their setups are present and liquid.
    is_weekday = utc_now().weekday() < 5
    metals_focus = is_weekday and getattr(active_trading_config, "weekday_metals_focus", True)

    def _ranking_key(r: dict[str, Any]) -> tuple[int, int, float, float]:
        inst_id = r.get("inst_id", "")
        inst_obj = AVAILABLE_INSTRUMENTS.get(inst_id)
        mtype = inst_obj.market_type.value if inst_obj and hasattr(inst_obj.market_type, "value") else None
        agent = route_instrument_to_agent(inst_id, mtype)
        tier = agent.priority_tier(inst_id, weekday_metals_focus=metals_focus, is_weekday=is_weekday)
        an = r.get("analysis") or {}
        act = (an.get("multi_agent_consensus") or {}).get("consensus_action", "")
        mtf_bias = ((an.get("htf_volume_profile") or {}).get("mtf_bias_direction") or "NEUTRAL").upper()
        aligned_rank = 1 if (
            (act == "EXECUTE_LONG" and mtf_bias == "LONG")
            or (act == "EXECUTE_SHORT" and mtf_bias == "SHORT")
        ) else 0
        if _scores_antipredictive():
            return (tier, aligned_rank, 0.0, 0.0)  # audit: higher score has meant MORE losses lately, so do not rank by it
        return (tier, aligned_rank, float(r.get("conviction", 0.0)), float(r.get("composite_score", 0.0)))

    ranked = sorted(
        (r for r in scan_results if r is not None),
        key=_ranking_key,
        reverse=True,
    )
    if ranked:
        top_inst = ranked[0]['inst_id']
        top_conv = ranked[0]['conviction']
        metals_note = " [Weekday Metals Priority Active]" if (metals_focus and top_inst in ("XAU-USD", "XAG-SILVER")) else ""
        _log_engine({
            "event": "SWARM_SCAN_COMPLETE",
            "detail": f"Swarm scanned {len(scan_candidates)} instruments in {scan_elapsed_ms:.0f}ms; "
                      f"{len(ranked)} triggered Stage-2 AI+Kronos, strongest: {top_inst} "
                      f"(conviction {top_conv:.1f}/5.0){metals_note}",
        })

    for scanned in ranked:
        _note(scanned["inst_id"], "NO_SETUP", "Scanned; no entry setup triggered (or setup disabled by evidence policy).")
    for scanned in ranked:
        if not autonomous_trading_enabled:
            break
        if max_positions_cap > 0 and len(_open_positions_summary()) >= max_positions_cap:
            break
        inst_id = scanned["inst_id"]
        # Re-check: another candidate earlier in this same ranked pass may have just opened
        # a position in this instrument, or its cooldown may have just started.
        if abs(venue_adapter.positions.get(inst_id, 0.0)) > 1e-12:
            continue
        inst = AVAILABLE_INSTRUMENTS[inst_id]
        live_p = scanned["live_p"]
        price_src = scanned["price_src"]
        analysis = scanned["analysis"]
        try:
            entry_info = analysis.get("entry", {})
            consensus = analysis.get("multi_agent_consensus", {})
            action = consensus.get("consensus_action", "HOLD_AND_MONITOR")
            conviction = scanned["conviction"]
            regime = analysis.get("market_regime", {}).get("regime", "")
            toxicity = analysis.get("order_book_toxicity", {}).get("toxicity_state", "")

            if toxicity == "HIGH" or regime == "HIGH_TURBULENCE" or consensus.get("veto_applied", False) or action.startswith("VETO_"):
                _note(inst_id, "VETO", f"Risk veto: toxicity={toxicity or '-'}, regime={regime or '-'}, action={action}.")
                continue
            is_long = action == "EXECUTE_LONG"
            is_short = action == "EXECUTE_SHORT"
            hc_entry = None
            if not entry_info.get("triggered", False) and (is_long or is_short):
                hc_entry = _high_confidence_entry(inst_id, analysis, "LONG" if is_long else "SHORT", str(regime or ""))
                if hc_entry:
                    entry_info = {**entry_info, **hc_entry}
            if not entry_info.get("triggered", False) or not (is_long or is_short):
                _note(inst_id, "NO_SETUP", f"No validated setup triggered in regime {regime or '?'}.")
                continue

            tuned = supervisor.tuned_parameters()
            setup_name = str(entry_info.get("setup") or "QuantSignal")
            strat_params = strategy_registry.get_params(inst_id)
            hurdle_pct = float(strat_params.get("conviction_hurdle", 2.5)) / 5.0 * 100.0
            certainty_pct = round(min(100.0, max(50.0, (conviction / 5.0) * 100.0)), 1)
            domain_agent = route_instrument_to_agent(
                inst_id,
                inst.market_type.value if hasattr(inst.market_type, "value") else None,
            )
            base_req = max(38.0, active_trading_config.min_conviction_percent, min(55.0, hurdle_pct))
            hurdle_delta = domain_agent.conviction_hurdle_delta(
                inst_id, weekday_metals_focus=metals_focus, is_weekday=is_weekday
            )
            required_certainty = min(62.0, max(35.0, base_req + hurdle_delta))
            # Live audit: higher conviction has WON LESS often, so do not veto on it while that holds.
            if certainty_pct < required_certainty and not _scores_antipredictive():
                _note(
                    inst_id,
                    "LOW_CONVICTION",
                    f"[{domain_agent.display_name}] Conviction {certainty_pct:.0f}% below required {required_certainty:.0f}%.",
                )
                continue

            direction = "LONG" if is_long else "SHORT"
            asset_class = asset_class_of(inst_id)
            cur_price = live_p

            # Exit plan must be valid in R and cost-aware
            exit_plan = analysis.get("exit_plan", {})
            sl = float(exit_plan.get("stop_loss") or 0.0)
            tp = float(exit_plan.get("take_profit") or 0.0)
            stop_dist = (cur_price - sl) if is_long else (sl - cur_price)
            tp_dist = (tp - cur_price) if is_long else (cur_price - tp)
            if not exit_plan.get("rr_ok", True) or stop_dist <= 0 or tp_dist <= 0:
                _note(inst_id, "RR_TOO_LOW", f"{setup_name}: exit plan rejected (obstacle too close for a profitable target).")
                continue
            rr = tp_dist / stop_dist
            if rr < 1.50:
                _note(inst_id, "RR_TOO_LOW", f"{setup_name}: reward/risk {rr:.2f} below the 1.50 minimum.")
                continue
            stop_dist, stop_ok, stop_why = _trade_rules.cost_aware_stop(
                cur_price, stop_dist, tp_dist, estimate_round_trip_cost_pct(inst, active_trading_config.trading_slot_size_usd))
            if not stop_ok:
                _note(inst_id, "STOP_INSIDE_COSTS", f"{setup_name}: {stop_why}.")
                continue
            # Loss-investigator fixes: skip entries matching a proven losing condition, widen proven-too-tight stops.
            loss_fix = _loss_fix_for(inst_id, setup_name, direction, str(regime or ""))
            if loss_fix["action"] == "SKIP":
                _note(inst_id, "LOSS_FIX", f"{setup_name}: skipped by loss investigator - {'; '.join(loss_fix['reasons'])[:220]}")
                continue
            if loss_fix["stop_mult"] > 1.0:
                stop_dist = max(stop_dist, min(stop_dist * loss_fix["stop_mult"], tp_dist / 1.5))  # keep reward/risk >= 1.5
            sl = (cur_price - stop_dist) if is_long else (cur_price + stop_dist)
            rr = tp_dist / stop_dist
            if tp_dist < cur_price * 5.0 * ROUND_TRIP_COST_PCT:
                _note(inst_id, "TP_BELOW_COST", f"{setup_name}: target smaller than 5.0x round-trip costs.")
                continue

            # Unified Confluence, Regime, HTF & Risk Funnel
            htf_snap = analysis.get("htf_volume_profile", {})
            adx_val = float(
                (analysis.get("indicators") or {}).get("adx_14")
                or (consensus.get("research_debate") or {}).get("adx_trend_strength")
                or 20.0
            )
            mtf_tf = entry_info.get("timeframe")
            lane_name = "mtf_pattern" if mtf_tf else "intraday"
            ok_gate, gate_reason, gate_mult, gate_meta = validate_unified_entry_confluence(
                inst_id=inst_id,
                direction=direction,
                setup_name=setup_name,
                cur_price=cur_price,
                conviction_pct=float(conviction / 5.0 * 100.0),
                regime=str(regime or "NEUTRAL"),
                lane=lane_name,
                htf_snap=htf_snap,
                adx_val=adx_val,
                max_positions_cap=max_positions_cap,
            )
            if not ok_gate:
                code = str(gate_meta.get("code") or "VETO")
                if code in ("PORTFOLIO_BLOCK", "SETUP_BLOCK"):
                    _log_engine({"event": f"SUPERVISOR_{code}", "instrument_id": inst_id, "detail": gate_reason})
                _note(inst_id, code, gate_reason)
                continue

            gate_mult *= float(consensus.get("kronos_size_mult") or 1.0)
            gate_mult *= float(loss_fix.get("size_mult") or 1.0)
            if hc_entry:
                gate_mult *= HIGH_CONF_SIZE_MULT
                _note(inst_id, "ADVISORY", f"High-confidence lane: {hc_entry['reason']} (half size, no named setup).")
            if loss_fix["action"] == "HALF_SIZE":
                _note(inst_id, "ADVISORY", f"Loss investigator: half size - {'; '.join(loss_fix['reasons'])[:200]}")
            if gate_meta.get("supervisor_advisory"):
                _note(inst_id, "ADVISORY", f"Supervisor bench is advisory: half size ({gate_meta['supervisor_advisory']}).")
            tuned = supervisor.tuned_parameters()
            guard = gate_meta.get("guard")
            decision = gate_meta.get("decision")
            mtf_target = gate_meta.get("mtf_target")
            mtf_bias = str(gate_meta.get("mtf_bias") or "NEUTRAL")
            mtf_size_mult = float(gate_meta.get("mtf_size_mult") or 1.0)

            # Fixed-fractional net-of-fees sizing: hard-capped by max_risk_per_trade_usd & exposure
            equity = compute_equity()
            dd_scale = min(1.0, float(tuned["risk_per_trade_pct"]) / 1.0)
            risk_pct = active_trading_config.risk_per_trade_pct * dd_scale
            cap_risk = float(active_trading_config.max_risk_per_trade_usd)
            risk_usd = min(
                equity * risk_pct / 100.0 * gate_mult * active_trading_config.position_size_multiplier,
                cap_risk,
            )
            if equity >= 50.0 and cap_risk >= 1.0:
                risk_usd = max(1.0, risk_usd)
            usd_base = inst.base_asset == "USD" and cur_price > 10.0
            rt_cost_sz = estimate_round_trip_cost_pct(inst, active_trading_config.trading_slot_size_usd)
            eff_stop_unit = (stop_dist / cur_price + rt_cost_sz) if usd_base else (stop_dist + cur_price * rt_cost_sz)
            qty = risk_usd / max(1e-9, eff_stop_unit)

            def notional_of(q: float) -> float:
                return q if usd_base else q * cur_price

            exposure = sum(abs(q) * venue_adapter.current_market_prices.get(i, 0.0) for i, q in venue_adapter.positions.items())
            cash_now = await venue_adapter.get_balance("USDT")
            max_notional = min(
                active_trading_config.max_position_notional_usd,
                active_trading_config.max_total_exposure_usd - exposure,
                cash_now * 0.95 if is_long else cash_now * 1.4,
            )
            if notional_of(qty) > max_notional:
                qty = max_notional if usd_base else max_notional / cur_price
            qty = _floor_to_step(qty, inst.lot_size)
            if qty <= 0 or notional_of(qty) < getattr(inst, "min_notional", 10.0):
                _note(inst_id, "SIZE_TOO_SMALL", "Risk-based size is below the venue minimum (never inflated).")
                continue  # never inflate size (and risk) just to meet broker minimums

            # Complete Pipeline Confirmation: Hummingbot Multi-Strategy Confluence & Risk Committee
            hb_snap = analysis.get("hummingbot_confluence") or {}
            rc_snap = analysis.get("risk_committee") or {}
            debate_snap = dict(consensus.get("research_debate") or {})
            is_mtf_validated = setup_name.startswith(("Pattern_", "Hist5Y_"))
            if hb_snap and not is_mtf_validated and not hb_snap.get("is_authorized", True):
                _note(inst_id, "HUMMINGBOT_VETO", f"{setup_name}: {hb_snap.get('overall_confluence_summary', 'Hummingbot confluence denied')}")
                continue
            if rc_snap and not rc_snap.get("committee_authorized", True):
                _note(inst_id, "RISK_COMMITTEE_VETO", f"{setup_name}: {rc_snap.get('summary', 'Risk committee denied')}")
                continue

            # Run LLM Research Debate ONLY after all free deterministic/quant gates pass, using free models only
            ind_snap = analysis.get("indicators", {})
            kronos_snap = analysis.get("kronos_prediction") or consensus.get("kronos_prediction") or {}
            llm_deb = await asyncio.to_thread(
                evaluate_claude_research_debate,
                instrument_id=inst_id,
                direction=direction,
                setup_name=setup_name,
                bull_thesis=str(debate_snap.get("bull_thesis", "")),
                bear_thesis=str(debate_snap.get("bear_thesis", "")),
                kronos_signal=str(kronos_snap.get("signal", "NEUTRAL") or "NEUTRAL"),
                kronos_move_pct=float(kronos_snap.get("expected_move_pct", 0.0) or 0.0),
                htf_1h_trend=str(htf_snap.get("htf_1h_trend", "NEUTRAL") or "NEUTRAL"),
                rsi_14=float(ind_snap.get("rsi_14", 50.0) or 50.0),
                allow_claude=False,
            )
            if llm_deb.get("active"):
                analysis["_debate"] = {"verdict": "VETO" if llm_deb.get("veto") else "APPROVE",
                                       "confidence": llm_deb.get("confidence")}
                debate_snap["llm_judge_model"] = llm_deb.get("model_used")
                debate_snap["llm_judge_reason"] = llm_deb.get("reason")
                if llm_deb.get("veto"):
                    debate_snap["debate_veto"] = True
                    debate_snap["judge_verdict"] = f"DEBATE_VETO ({llm_deb.get('model_used')})"
                    _log_engine({"event": "AI_DEBATE_VETO", "instrument_id": inst_id,
                                 "detail": f"[{llm_deb.get('model_used')}] {llm_deb.get('reason', '')}"[:220]})
                    _note(inst_id, "DEBATE_VETO", f"{setup_name} vetoed by research judge: {str(llm_deb.get('reason', ''))[:85]}")
                    continue
                debate_snap["judge_verdict"] = f"DEBATE_APPROVED ({llm_deb.get('model_used')}): {str(llm_deb.get('reason', ''))[:80]}"

            mtf_tgt_str = f"${mtf_target:,.4g}" if isinstance(mtf_target, (int, float)) else "N/A"
            pipeline_summary = (
                f"15m={htf_snap.get('htf_15m_trend', 'N/A')} 30m={htf_snap.get('htf_30m_trend', 'N/A')} "
                f"1h={htf_snap.get('htf_1h_trend', 'N/A')} 4h={htf_snap.get('htf_4h_trend', 'N/A')} "
                f"(Target={mtf_bias}@{mtf_tgt_str}, SizeMult={mtf_size_mult:.1f}x) | "
                f"Swarm Votes={consensus.get('bullish_votes', 0)}B/{consensus.get('bearish_votes', 0)}S | "
                f"Debate={debate_snap.get('judge_verdict', 'OK')} | "
                f"Hummingbot={hb_snap.get('passed_strategies_count', 0)}/{hb_snap.get('total_strategies_count', 5)} | "
                f"RiskCommittee={rc_snap.get('winning_persona', 'Neutral')}"
            )

            # Final AI Pre-Trade Confirmation Gate (asks AI models whether setup has good confidence >= 60%)
            cvd_snap = analysis.get("cvd_analysis", {})
            ob_snap = analysis.get("order_book_toxicity", {})
            recent_c = [float(c.payload.get("close", cur_price)) for c in (_market_candle_history.get(inst_id) or [])[-6:]]
            ai_dec = await asyncio.to_thread(
                evaluate_ai_trade_gate,
                instrument_id=inst_id,
                direction=direction,
                setup_name=setup_name,
                regime=regime,
                entry_price=cur_price,
                stop_loss=sl,
                take_profit=tp,
                rr=rr,
                conviction=conviction,
                rsi_14=float(ind_snap.get("rsi_14", 50.0) or 50.0),
                macd_hist=float(ind_snap.get("macd_hist", 0.0) or 0.0),
                obi_ratio=float(ob_snap.get("obi_depth_ratio", 1.0) or 1.0),
                cvd_aggression=str(cvd_snap.get("aggression_bias", "NEUTRAL") or "NEUTRAL"),
                htf_1h_trend=str(htf_snap.get("htf_1h_trend", "NEUTRAL") or "NEUTRAL"),
                recent_closes=recent_c,
                kronos_signal=str(kronos_snap.get("signal", "NEUTRAL") or "NEUTRAL"),
                kronos_move_pct=float(kronos_snap.get("expected_move_pct", 0.0) or 0.0),
                kronos_confidence=float(kronos_snap.get("confidence", 0.0) or 0.0),
                domain_agent_name=domain_agent.display_name,
                pipeline_summary=pipeline_summary,
            )
            ai_conf_pct = float(getattr(ai_dec, "confidence_pct", 75.0) or 0.0)
            analysis["_ai_gate"] = {"model": ai_dec.model_used, "confidence_pct": ai_conf_pct,
                                    "size_multiplier": float(getattr(ai_dec, "size_multiplier", 1.0) or 1.0),
                                    "fallback": bool(ai_dec.fallback)}
            if not ai_dec.approved or ai_conf_pct < 60.0:
                _log_engine({"event": "AI_TRADE_VETO", "instrument_id": inst_id,
                             "detail": f"[{ai_dec.model_used} conf={ai_conf_pct:.0f}%] {ai_dec.reason}"})
                _note(inst_id, "AI_VETO", f"AI gate vetoed (conf {ai_conf_pct:.0f}%): {str(ai_dec.reason)[:90]}")
                continue
            ai_size_mult = float(getattr(ai_dec, "size_multiplier", 1.0) or 1.0)
            if ai_size_mult != 1.0 and 0.5 <= ai_size_mult <= 1.25:
                scaled_qty = qty * ai_size_mult
                if notional_of(scaled_qty) > max_notional:
                    scaled_qty = max_notional if usd_base else max_notional / cur_price
                scaled_qty = _floor_to_step(scaled_qty, inst.lot_size)
                if scaled_qty > 0 and notional_of(scaled_qty) >= getattr(inst, "min_notional", 10.0):
                    qty = scaled_qty
            # High-conviction max-size: every agent and AI model strongly agrees -> largest lot the risk rails allow.
            hc_note = ""
            if active_trading_config.high_conviction_boost:
                from trading_platform.agents import high_conviction as _hc

                hc = _hc.evaluate(analysis, direction, setup_name, certainty_pct, ai_dec.approved, bool(ai_dec.fallback))
                blockers = []
                if guard is not None and (guard.size_multiplier < 1.0 or (decision is not None and decision.size_multiplier < 1.0)):
                    blockers.append("supervisor is cutting size (drawdown)")
                if _scores_antipredictive():
                    blockers.append("prediction audit says conviction scores are anti-predictive")
                if hc.qualified and not blockers:
                    daily_left = active_trading_config.max_daily_loss_usd - max(0.0, day_start_equity() - equity)
                    hc_qty = _floor_to_step(_hc.max_safe_qty(
                        equity=equity, stop_dist=stop_dist, price=cur_price, usd_base=usd_base,
                        max_risk_pct=active_trading_config.high_conviction_max_risk_pct,
                        daily_loss_left_usd=daily_left, max_notional_usd=max_notional,
                    ), inst.lot_size)
                    if hc_qty > qty:
                        hc_note = f" HIGH_CONVICTION size {qty:g}->{hc_qty:g} ({'; '.join(hc.passed)})"
                        qty = hc_qty
                elif hc.qualified:
                    hc_note = f" high-conviction boost withheld: {'; '.join(blockers)}"
                if hc_note:
                    _log_engine({"event": "HIGH_CONVICTION_SIZE", "instrument_id": inst_id, "detail": hc_note.strip()[:240]})

            max_qty_risk = _floor_to_step(float(active_trading_config.max_risk_per_trade_usd) / max(1e-9, eff_stop_unit), inst.lot_size)
            if max_qty_risk > 0 and qty > max_qty_risk:
                qty = max_qty_risk

            _log_engine({"event": "AI_TRADE_APPROVED" if not ai_dec.fallback else "AI_GATE_FALLBACK",
                         "instrument_id": inst_id,
                         "detail": f"[{ai_dec.model_used} {ai_dec.latency_ms:.0f}ms x{ai_size_mult:.2f}] {ai_dec.reason}"})

            # Queue pullback retest if extended past EMA9 (skip chasing extended impulse bars; mean-reversion fills immediately)
            atr_entry = float(entry_info.get("tf_atr") or ind_snap.get("atr_14") or 0.0)
            ema9_entry = float(entry_info.get("ema_9") or ind_snap.get("sma_9") or cur_price)
            is_mean_rev = any(k in setup_name for k in ("Reversion", "Snapback", "ValueArea", "Absorption", "Sweep"))
            is_extended = atr_entry > 0 and (
                (is_long and (cur_price - ema9_entry) > 0.12 * atr_entry)
                or (not is_long and (ema9_entry - cur_price) > 0.12 * atr_entry)
            )
            if active_trading_config.retest_entry_enabled and not is_mean_rev and atr_entry > 0 and is_extended:
                zone_p, inv_p, run_p = compute_retest_zone(direction, cur_price, atr_entry, stop_dist, ema9_entry)
                entry_tf_str = str(entry_info.get("entry_tf") or mtf_tf or "15m")
                ttl_s = 900.0 if entry_tf_str in ("1h", "4h") else 600.0
                now_ts = utc_now().timestamp()
                retest_entry_queue.enqueue(
                    PendingRetestOrder(
                        instrument_id=inst_id,
                        direction=direction,
                        lane=lane_name,
                        setup_name=setup_name,
                        regime=str(regime or "NEUTRAL"),
                        timeframe=entry_tf_str,
                        signal_price=cur_price,
                        zone_price=zone_p,
                        invalidation_price=inv_p,
                        runaway_price=run_p,
                        stop_loss=sl,
                        take_profit=tp,
                        stop_dist=stop_dist,
                        tp_dist=tp_dist,
                        quantity=qty,
                        atr=atr_entry,
                        created_ts=now_ts,
                        expires_ts=now_ts + ttl_s,
                        metadata={
                            "price_src": price_src,
                            "analysis": analysis,
                            "entry_info": entry_info,
                            "conviction": conviction,
                            "rr": rr,
                            "hc_note": hc_note,
                            "gate_mult": (decision.size_multiplier if decision else 1.0) * (guard.size_multiplier if guard else 1.0),
                        },
                    )
                )
                _log_engine({
                    "event": "RETEST_ENTRY_QUEUED",
                    "instrument_id": inst_id,
                    "detail": f"{direction} {setup_name} {qty:g} @ zone={zone_p:g} (sig={cur_price:g}, inv={inv_p:g}, risk=${risk_usd:.2f})",
                })
                _note(inst_id, "SIGNAL_TAKEN", f"Queued {direction} pullback retest @ {zone_p:g} ({setup_name}).")
                continue

            await _open_entry_with_targets(
                inst_id=inst_id,
                direction=direction,
                qty=qty,
                stop_dist=stop_dist,
                tp_dist=tp_dist,
                setup_name=setup_name,
                regime=str(regime or "NEUTRAL"),
                lane=lane_name,
                price_src=price_src,
                analysis=analysis,
                entry_info=entry_info,
                conviction=conviction,
                rr=rr,
                hc_note=hc_note,
                size_mult=float(gate_mult),
                timeframe=mtf_tf,
            )
            if max_positions_cap > 0 and len(_open_positions_summary()) >= max_positions_cap:
                break
        except Exception as scan_err:
            logger.warning(f"[autonomous_scan] Error scanning {inst_id}: {scan_err}")
            continue


# -------------------------------------------------------------------------
# AI position review: Kronos + Claude periodically examine every open trade and may close it or tighten its stop
# -------------------------------------------------------------------------
AI_REVIEW_INTERVAL_S = float(os.getenv("AI_REVIEW_INTERVAL_S", "300"))
_ai_review: dict[str, Any] = {"enabled": os.getenv("AI_POSITION_REVIEW", "1") != "0", "last": {}, "log": [], "errors": 0, "totals": {"HOLD": 0, "SET_STOP": 0, "CLOSE": 0, "blocked": 0}, "last_probe": 0.0}


async def _ai_review_position(inst_id: str, qty: float) -> None:
    tg = active_position_targets.get(inst_id) or {}
    entry = float(tg.get("entry_price") or 0.0)
    stop = float(tg.get("stop_loss") or 0.0)
    if entry <= 0 or stop <= 0:
        return
    px, _src = await asyncio.to_thread(get_exit_price, inst_id)
    if px is None:
        return
    direction = tg.get("direction") or ("LONG" if qty > 0 else "SHORT")
    is_long = direction == "LONG"
    risk = float(tg.get("initial_risk") or abs(entry - stop) or entry * 0.01)
    sign = 1.0 if is_long else -1.0
    unreal_r = sign * (px - entry) / risk
    peak = float(tg.get("highest_price") or px) if is_long else float(tg.get("lowest_price") or px)
    mfe_r = max(0.0, sign * (peak - entry) / risk)
    try:
        opened = datetime.fromisoformat(str(tg.get("opened_at")).replace("Z", "+00:00"))
        held_s = (utc_now() - opened).total_seconds()
    except Exception:
        held_s = 1e9
    events = _market_candle_history.get(inst_id, [])
    tf5 = _timeframe_candle_cache.get(f"{inst_id}:5m", [])
    src = [c.payload for c in tf5] if len(tf5) >= 30 else [ev.payload for ev in events]
    kronos: dict[str, Any] = {}
    try:
        from trading_platform.learning.kronos_service import evaluate_kronos_market_signal
        if len(src) >= 25:
            kronos = await asyncio.to_thread(evaluate_kronos_market_signal, inst_id, src, px, 6)
    except Exception:
        kronos = {}
    bars = tf5[-12:] if tf5 else events[-12:]
    ctx = {
        "instrument_id": inst_id, "direction": direction, "setup": tg.get("setup"), "regime": tg.get("regime"),
        "entry_price": entry, "price": px, "stop_loss": stop, "take_profit": float(tg.get("take_profit") or 0.0),
        "unreal_r": unreal_r, "unreal_pct": sign * (px - entry) / entry * 100.0, "mfe_r": mfe_r,
        "held_min": held_s / 60.0 if held_s < 1e8 else 0.0, "initial_risk": risk, "kronos": kronos,
        "recent_closes": [float(b.payload.get("close", 0.0)) for b in bars],
    }
    dec = await asyncio.to_thread(lambda: position_advisor.ask_model(position_advisor.build_prompt(ctx)))
    inst_meta = AVAILABLE_INSTRUMENTS.get(inst_id)
    ai_entry_fees = _position_entry_fees_usd(inst_id, abs(qty), entry, inst_meta)
    ai_funding = float(tg.get("funding_paid") or 0.0)
    if entry > 0 and abs(qty) > 0:
        min_prof_stop = stop_price_for_target_net_pnl_usd(
            direction=direction,
            entry_price=entry,
            quantity=abs(qty),
            target_net_pnl_usd=0.10,
            instrument=inst_meta,
            entry_fees_usd=ai_entry_fees,
            funding_paid_usd=ai_funding,
            round_decimals=price_decimals(entry),
        )
        min_prof = abs(min_prof_stop - entry) / entry
    else:
        min_prof = estimate_round_trip_cost_pct(inst_meta, abs(qty) * entry) + 0.0004
    action, new_stop, note = position_advisor.validate_decision(
        dec, direction=direction, price=px, stop_loss=stop, entry_price=entry,
        allow_close=False, held_s=held_s, profit_only_stop=True, min_profit_pct=min_prof,
    )
    rec = {"time": utc_now().strftime("%H:%M:%S"), "instrument_id": inst_id, "model": dec.model, "asked": dec.action,
           "action": action, "new_stop": new_stop, "confidence": dec.confidence, "reason": dec.reason, "guard": note,
           "unreal_r": round(unreal_r, 2), "kronos": kronos.get("signal", "NA"), "latency_ms": dec.latency_ms}
    _ai_review["log"].insert(0, rec)
    _ai_review["totals"][action] += 1
    if dec.action != action:
        _ai_review["totals"]["blocked"] += 1
    del _ai_review["log"][40:]
    if abs(venue_adapter.positions.get(inst_id, 0.0)) < 1e-12:
        return  # closed by the guardian while the model was thinking
    if action == "SET_STOP" and new_stop is not None:
        cur = float(tg.get("stop_loss") or stop)
        if (is_long and new_stop > cur) or (not is_long and new_stop < cur):  # re-check: guardian may have tightened more
            tg["stop_loss"] = new_stop
            tg["ai_stop_at"] = utc_now().isoformat()
            save_persistent_positions()
            _log_engine({"event": "AI_STOP_UPDATE", "instrument_id": inst_id,
                         "detail": f"{dec.model} moved SL {cur:g} -> {new_stop:g} at {unreal_r:+.2f}R: {dec.reason}"[:220]})
    elif action == "CLOSE":
        reason = f"AI_REVIEW_CLOSE ({dec.model}, conf {dec.confidence:.2f}): {dec.reason}"[:200]
        _log_engine({"event": "AUTO_EXIT_TRIGGERED", "instrument_id": inst_id, "direction": direction, "price": px, "reason": reason})
        await close_position(ClosePositionRequest(instrument_id=inst_id, exit_price=px, exit_trigger=reason))
    else:
        _log_engine({"event": "AI_POSITION_REVIEW", "instrument_id": inst_id,
                     "detail": f"{dec.model} HOLD at {unreal_r:+.2f}R ({note if dec.action != 'HOLD' else dec.reason})"[:220]})


async def run_ai_position_review_daemon() -> None:
    """Every ~90s per open position: Kronos forecast + Claude review. Fail-safe: any error leaves the trade to the guardian."""
    logger.info("[AIReview] Kronos+Claude position review service started.")
    while True:
        health_service.beat("ai_position_review")
        try:
            if time.time() - _ai_review["last_probe"] > 900.0:  # keep model availability fresh even when no trade is open
                _ai_review["last_probe"] = time.time()
                await asyncio.to_thread(ai_status.probe_all, 12.0)
            if _ai_review["enabled"] and not kill_switch.is_active():
                for inst_id, qty in list(venue_adapter.positions.items()):
                    if abs(qty) < 1e-12 or time.time() - _ai_review["last"].get(inst_id, 0.0) < AI_REVIEW_INTERVAL_S:
                        continue
                    _ai_review["last"][inst_id] = time.time()
                    try:
                        await asyncio.wait_for(_ai_review_position(inst_id, qty), timeout=45.0)
                    except Exception as e:  # noqa: BLE001
                        _ai_review["errors"] += 1
                        logger.warning(f"[AIReview] {inst_id} review skipped: {type(e).__name__}: {e}")
        except asyncio.CancelledError:
            break
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[AIReview] loop error: {e}")
        await asyncio.sleep(15.0)


@app.get("/api/v1/ai/status")
def get_ai_models_status() -> dict[str, Any]:
    """Availability and performance of every AI model the bot depends on (Claude, Groq, others, Kronos)."""
    models = ai_status.snapshot()
    states = [m["state"] for m in models if m["provider"] != "kronos"]
    llm = "UNTESTED" if not states else "DOWN" if all(x == "DOWN" for x in states) else "DEGRADED" if any(x in ("DOWN", "DEGRADED") for x in states) else "AVAILABLE"
    try:
        chain = groq_llm_client.status()
    except Exception:
        chain = {}
    from trading_platform.agents import claude_budget
    return {
        "overall": llm, "models": models, "configured": ai_status.configured(), "debate_chain": chain,
        "claude_budget": claude_budget.summary(),
        "review": {"enabled": _ai_review["enabled"], "interval_s": AI_REVIEW_INTERVAL_S, "totals": _ai_review["totals"],
                   "errors": _ai_review["errors"], "last": _ai_review["log"][:5]},
    }


@app.post("/api/v1/ai/probe")
async def probe_ai_models() -> dict[str, Any]:
    """Ping every configured Claude/Groq model now (tiny prompts) and return fresh availability."""
    _ai_review["last_probe"] = time.time()
    await asyncio.to_thread(ai_status.probe_all, 12.0, True)
    return get_ai_models_status()


class AIModelToggleRequest(BaseModel):
    model_key: str
    enabled: bool


@app.post("/api/v1/ai/toggle")
def toggle_ai_model(req: AIModelToggleRequest) -> dict[str, Any]:
    """Enable or disable an AI model in real time (persisted to disk)."""
    ai_model_policy.set_model_enabled(req.model_key, req.enabled)
    return {"model_key": req.model_key, "enabled": req.enabled, "status": "ok"}


@app.get("/api/v1/ai-review/status")
def get_ai_review_status() -> dict[str, Any]:
    return {"enabled": _ai_review["enabled"], "interval_s": AI_REVIEW_INTERVAL_S, "errors": _ai_review["errors"],
            "open_positions": sum(1 for q in venue_adapter.positions.values() if abs(q) > 1e-12), "recent": _ai_review["log"][:20]}


@app.post("/api/v1/ai-review/toggle")
def toggle_ai_review(enabled: bool) -> dict[str, Any]:
    _ai_review["enabled"] = bool(enabled)
    return {"enabled": _ai_review["enabled"]}


FAST_STOP_INTERVAL_S = 0.5
_fast_stop_closing: set[str] = set()


async def fast_stop_check_once() -> list[str]:
    """Exit any position whose live price has touched its stop, without waiting for the 2.5s guardian pass
    (which also fetches candles and can lag several seconds).  Loss review 2026-11-30: stop exits filled a
    median 0.14R beyond the stop.  Returns the instruments closed."""
    closed: list[str] = []
    for inst_id, qty in list(venue_adapter.positions.items()):
        if abs(qty) < 1e-12 or inst_id in _fast_stop_closing:
            continue
        tg = active_position_targets.get(inst_id) or {}
        stop = float(tg.get("stop_loss") or 0.0)
        if stop <= 0:
            continue
        inst = AVAILABLE_INSTRUMENTS.get(inst_id)
        if inst is None or (inst.market_type != MarketType.CRYPTO_SPOT and not is_instrument_market_open(inst_id)):
            continue
        direction = str(tg.get("direction") or ("LONG" if qty > 0 else "SHORT"))
        px, _src = await asyncio.to_thread(get_live_price, inst_id)
        if px is None or not _trade_rules.stop_touched(direction, px, stop):
            continue
        is_swing = str(tg.get("lane") or "") == "swing"
        entry = float(tg.get("entry_price") or 0.0)
        in_profit = entry > 0 and ((px > entry) if direction == "LONG" else (px < entry))
        if is_swing:
            trig = f"{'SWING_PROFIT_DEFENSE' if in_profit else 'SWING_DISASTER_STOP'} (fast stop {px:g} vs SL {stop:g})"
        else:
            trig = f"{'STOP_LOSS_HIT' if direction == 'LONG' else 'SHORT_STOP_LOSS_HIT'} (fast stop ${px:g} vs SL ${stop:g})"
        _fast_stop_closing.add(inst_id)
        try:
            _log_engine({"event": "AUTO_EXIT_TRIGGERED", "instrument_id": inst_id, "direction": direction, "price": px, "reason": trig})
            await close_position(ClosePositionRequest(instrument_id=inst_id, exit_price=px, exit_trigger=trig))
            if is_swing:
                _daily_trend_state.setdefault("wait_for_cross", {})[inst_id] = direction
            closed.append(inst_id)
        finally:
            _fast_stop_closing.discard(inst_id)
    return closed


async def run_fast_stop_daemon() -> None:
    while True:
        health_service.beat("fast_stop")
        try:
            if any(abs(q) > 1e-12 for q in venue_adapter.positions.values()):
                await asyncio.wait_for(fast_stop_check_once(), timeout=10.0)
        except asyncio.CancelledError:
            break
        except Exception as e:  # noqa: BLE001 - never let the stop watchdog die
            logger.warning(f"[FastStop] non-fatal error: {e}")
        await asyncio.sleep(FAST_STOP_INTERVAL_S)


async def run_trade_guardian_daemon() -> None:
    """Dedicated 2.5s Trade Guardian + Retest Queue loop, independent of the 27-symbol scan."""
    logger.info("[TradeGuardian] Active per-position guardian & retest queue daemon started (2.5s cadence).")
    while True:
        health_service.beat("trade_guardian")
        try:
            if not kill_switch.is_active():
                if autonomous_trading_enabled and len(retest_entry_queue) > 0:
                    await asyncio.wait_for(_process_pending_retest_queue(), timeout=15.0)
                if any(abs(q) > 1e-12 for q in venue_adapter.positions.values()):
                    await asyncio.wait_for(evaluate_and_manage_positions(), timeout=GUARDIAN_TICK_TIMEOUT_S)
        except asyncio.CancelledError:
            logger.info("[TradeGuardian] Guardian daemon stopped.")
            break
        except Exception as e:
            logger.warning(f"[TradeGuardian] Non-fatal guardian tick error: {e}")
        await asyncio.sleep(2.5)


async def _one_autonomous_cycle() -> None:
    await execute_autonomous_cycle()


async def run_autonomous_daemon() -> None:
    """Continuous high-frequency background runner polling every 1.0 second.
    
    Guaranteed self-healing: never exits or terminates upon exceptions or network blips.
    Runs persistently until the server process is forcefully terminated by the operator.
    """
    logger.info("[AutonomousDaemon] High-frequency quant execution engine started.")
    consecutive_errors = 0
    while True:
        try:
            # A single hung network call must never freeze the scanner: bound every cycle.
            await asyncio.wait_for(_one_autonomous_cycle(), timeout=AUTONOMOUS_CYCLE_TIMEOUT_S)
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
        health_service.beat("autonomous_daemon")
        await asyncio.sleep(0.4)

