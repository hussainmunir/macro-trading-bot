"""Paper fills pay the live spread when a depth provider is wired, and fall back cleanly when it fails."""
from __future__ import annotations

import asyncio

from trading_platform.common.models import Instrument, MarketType, OrderIntent, OrderSide, OrderType
from trading_platform.execution.paper_adapter import PaperVenueAdapter


def _inst() -> Instrument:
    return Instrument(instrument_id="BTC-USDT", venue="paper", market_type=MarketType.CRYPTO_SPOT,
                      base_asset="BTC", quote_asset="USDT", tick_size=0.01, lot_size=0.000001, min_notional=5.0)


def _buy(cid: str) -> OrderIntent:
    return OrderIntent(client_order_id=cid, instrument_id="BTC-USDT", venue="paper", side=OrderSide.BUY, order_type=OrderType.MARKET,
                       quantity=0.001, proposal_id="p", risk_decision_id="r")


def test_live_spread_widens_fill_and_records_it() -> None:
    inst = _inst()
    a = PaperVenueAdapter(initial_cash=10_000.0)
    a.set_market_price("BTC-USDT", 50_000.0)
    default_fill = asyncio.run(a.submit_order(_buy("c1"), inst)).average_fill_price

    b = PaperVenueAdapter(initial_cash=10_000.0)
    b.set_market_price("BTC-USDT", 50_000.0)
    b.depth_provider = lambda _i: {"bids": [[49_900.0, 1.0]], "asks": [[50_100.0, 1.0]]}  # 40 bps wide
    wide_fill = asyncio.run(b.submit_order(_buy("c2"), inst)).average_fill_price
    assert wide_fill > default_fill
    assert b.last_fill_spread_bps["BTC-USDT"] == 40.0


def test_provider_failure_falls_back_to_default_spread() -> None:
    inst = _inst()
    a = PaperVenueAdapter(initial_cash=10_000.0)
    a.set_market_price("BTC-USDT", 50_000.0)

    def boom(_i: str) -> dict:
        raise RuntimeError("feed down")

    a.depth_provider = boom
    order = asyncio.run(a.submit_order(_buy("c3"), inst))
    assert order.average_fill_price and "BTC-USDT" not in a.last_fill_spread_bps
