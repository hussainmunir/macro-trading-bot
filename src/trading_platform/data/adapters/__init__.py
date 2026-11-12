"""Data adapters package."""

from trading_platform.data.adapters.base import BaseAsyncAdapter
from trading_platform.data.adapters.binance_futures import BinanceFuturesAdapter
from trading_platform.data.adapters.binance_ws import BinanceWebSocketAdapter
from trading_platform.data.adapters.coinbase_ws import CoinbaseWebSocketAdapter
from trading_platform.data.adapters.coingecko import AggregatorAdapter
from trading_platform.data.adapters.fred_macro import FredMacroAdapter
from trading_platform.data.adapters.gdelt_news import GdeltNewsAdapter

__all__ = [
    "BaseAsyncAdapter",
    "BinanceWebSocketAdapter",
    "BinanceFuturesAdapter",
    "CoinbaseWebSocketAdapter",
    "AggregatorAdapter",
    "GdeltNewsAdapter",
    "FredMacroAdapter",
]
