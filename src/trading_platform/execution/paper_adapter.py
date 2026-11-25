"""Venue adapter abstraction and Paper Venue implementation."""

from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

from trading_platform.common.models import (
    Instrument,
    Order,
    OrderIntent,
    OrderState,
    utc_now,
)
from trading_platform.simulation.fill_model import FillSimulator


class BaseVenueAdapter(ABC):
    """Abstract interface implemented by all paper and live venue adapters."""

    @abstractmethod
    async def submit_order(self, intent: OrderIntent, instrument: Instrument) -> Order:
        """Submit an order intent to the venue."""
        ...

    @abstractmethod
    async def query_order(self, client_order_id: str) -> Order | None:
        """Query status of an in-flight order by client idempotency key."""
        ...

    @abstractmethod
    async def cancel_order(self, client_order_id: str) -> bool:
        """Request order cancellation."""
        ...

    @abstractmethod
    async def get_balance(self, asset: str) -> float:
        """Get available balance for asset."""
        ...

    @abstractmethod
    async def get_position(self, instrument_id: str) -> float:
        """Get net position quantity for instrument."""
        ...


class PaperVenueAdapter(BaseVenueAdapter):
    """Paper execution venue maintaining in-memory positions, balances, and orders."""

    def __init__(
        self,
        venue_name: str = "paper",
        initial_cash: float = 1000.0,
        fill_simulator: FillSimulator | None = None,
    ) -> None:
        self.venue_name = venue_name
        self.cash = initial_cash
        self.positions: dict[str, float] = {}
        self.orders: dict[str, Order] = {}
        self.fill_simulator = fill_simulator or FillSimulator()
        self.current_market_prices: dict[str, float] = {}
        # Optional: returns {"bids": [[px, qty], ...], "asks": [...]} from the live book so paper fills pay the
        # real spread instead of the default (research: paper P&L is an upper bound unless costs are real).
        self.depth_provider: Callable[[str], dict[str, Any] | None] | None = None
        self.last_fill_spread_bps: dict[str, float] = {}

    def set_market_price(self, instrument_id: str, price: float) -> None:
        """Update current observable market price for fill simulation."""
        self.current_market_prices[instrument_id] = price

    async def submit_order(self, intent: OrderIntent, instrument: Instrument, orderbook_depth: dict | None = None) -> Order:
        import asyncio
        import random

        # Simulate realistic 30ms - 80ms execution/network matching engine latency
        latency_sec = random.uniform(0.035, 0.075)
        await asyncio.sleep(latency_sec)

        order = Order(
            client_order_id=intent.client_order_id,
            venue=self.venue_name,
            instrument_id=intent.instrument_id,
            side=intent.side,
            order_type=intent.order_type,
            price=intent.price,
            quantity=intent.quantity,
            remaining_quantity=intent.quantity,
            state=OrderState.SUBMITTING,
            proposal_id=intent.proposal_id,
            risk_decision_id=intent.risk_decision_id,
            created_at=utc_now(),
            updated_at=utc_now(),
        )
        self.orders[intent.client_order_id] = order

        # Simulation of acknowledgement and fill with L2 depth walking and dynamic slippage
        market_price = self.current_market_prices.get(instrument.instrument_id, intent.price or 1.0)
        if orderbook_depth is None and self.depth_provider is not None:
            try:
                orderbook_depth = self.depth_provider(instrument.instrument_id)
            except Exception:  # noqa: BLE001 - a feed hiccup must never block a paper fill
                orderbook_depth = None
        if orderbook_depth and orderbook_depth.get("bids") and orderbook_depth.get("asks"):
            bb, ba = float(orderbook_depth["bids"][0][0]), float(orderbook_depth["asks"][0][0])
            if ba > bb > 0:
                self.last_fill_spread_bps[instrument.instrument_id] = round((ba - bb) / (ba + bb) * 2e4, 3)
        fill = self.fill_simulator.simulate_fill(
            intent,
            instrument,
            market_price=market_price,
            is_aggressive=True,
            orderbook_depth=orderbook_depth,
        )

        if fill is not None:
            order.filled_quantity = fill.quantity
            order.remaining_quantity = 0.0
            order.average_fill_price = fill.price
            order.state = OrderState.FILLED
            order.updated_at = utc_now()

            # Update balances and positions
            # For USD-base FX instruments (e.g. USD-JPY, USD-CAD, USD-CHF), notional USD cost is quantity, not quantity * price
            if instrument.base_asset == "USD" and fill.price > 10.0:
                cost = fill.quantity
            else:
                cost = fill.price * fill.quantity

            if intent.side == "buy":
                self.cash -= cost + fill.fee_amount
                self.positions[instrument.instrument_id] = (
                    self.positions.get(instrument.instrument_id, 0.0) + fill.quantity
                )
            else:
                self.cash += cost - fill.fee_amount
                self.positions[instrument.instrument_id] = (
                    self.positions.get(instrument.instrument_id, 0.0) - fill.quantity
                )
        else:
            order.state = OrderState.REJECTED
            order.error_message = "Simulation fill rejected (friction or limit condition)"

        return order

    async def query_order(self, client_order_id: str) -> Order | None:
        return self.orders.get(client_order_id)

    async def cancel_order(self, client_order_id: str) -> bool:
        if client_order_id in self.orders:
            order = self.orders[client_order_id]
            if order.state in (OrderState.CREATED, OrderState.SUBMITTING, OrderState.ACKNOWLEDGED):
                order.state = OrderState.CANCELLED
                order.updated_at = utc_now()
                return True
        return False

    async def get_balance(self, asset: str) -> float:
        if asset in ("USDT", "USD"):
            return self.cash
        return self.positions.get(asset, 0.0)

    async def get_position(self, instrument_id: str) -> float:
        return self.positions.get(instrument_id, 0.0)
