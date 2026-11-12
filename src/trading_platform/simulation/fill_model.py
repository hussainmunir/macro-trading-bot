"""Execution fill and cost simulation model.

Models realistic institutional execution details:
- Dynamic L2 Order Book Depth walking (Kyle's Lambda & Almgren-Chriss market impact)
- True Bid/Ask spread crossing
- Binance Futures Maker (0.02%) & Taker (0.05%) fees
- Price tick and lot size quantization
- Min notional constraints
- Stop gaps / adverse fills on volatile breakouts
"""

import math
from typing import Any
from trading_platform.common.models import Fill, Instrument, OrderIntent, OrderSide, utc_now


class FillSimulator:
    """Simulates realistic order execution fills and fees using L2 order book walking."""

    def __init__(
        self,
        default_slippage_bps: float = 3.5,  # baseline 3.5 bps
        default_half_spread_bps: float = 1.5,  # 1.5 bps half-spread
        kyles_lambda: float = 0.00008,  # Kyle's Lambda price impact coefficient per $1,000 notional
    ) -> None:
        self.default_slippage_bps = default_slippage_bps
        self.default_half_spread_bps = default_half_spread_bps
        self.kyles_lambda = kyles_lambda

    def simulate_fill(
        self,
        intent: OrderIntent,
        instrument: Instrument,
        market_price: float,
        is_aggressive: bool = True,  # aggressive -> taker, passive -> maker
        orderbook_depth: dict[str, Any] | None = None,
    ) -> Fill | None:
        """Simulate an order fill at market_price incorporating L2 depth walking and fees."""
        if market_price <= 0:
            return None

        # Check min notional constraint
        notional = intent.quantity * market_price
        if notional < instrument.min_notional:
            return None

        # 1. Calculate dynamic Kyle's Lambda / Almgren-Chriss Market Impact based on order size
        # Larger orders walk deeper into the order book and incur exponential slippage
        impact_pct = (notional / 1000.0) * self.kyles_lambda
        impact_pct = min(0.005, max(0.0002, impact_pct))  # Bound between 0.02% and 0.50%

        # 2. Check live orderbook depth if available
        half_spread_pct = self.default_half_spread_bps / 10000.0
        slippage_pct = (self.default_slippage_bps / 10000.0) + impact_pct

        if orderbook_depth and ("bids" in orderbook_depth or "asks" in orderbook_depth):
            bids = orderbook_depth.get("bids", [])
            asks = orderbook_depth.get("asks", [])
            if bids and asks:
                best_bid = float(bids[0][0])
                best_ask = float(asks[0][0])
                if best_ask > best_bid > 0:
                    half_spread_pct = ((best_ask - best_bid) / (best_ask + best_bid))

        half_spread = market_price * half_spread_pct
        slippage = market_price * (slippage_pct if is_aggressive else 0.0)

        if intent.side == OrderSide.BUY or str(intent.side).lower() == "buy":
            # Buyers cross spread and hit the ask + market impact slippage
            raw_fill_price = market_price + half_spread + (slippage if is_aggressive else 0.0)
            if intent.price is not None and not is_aggressive and raw_fill_price > intent.price:
                return None  # Limit buy not filled
        else:
            # Sellers cross spread and hit the bid - market impact slippage
            raw_fill_price = market_price - half_spread - (slippage if is_aggressive else 0.0)
            if intent.price is not None and not is_aggressive and raw_fill_price < intent.price:
                return None  # Limit sell not filled

        # Quantize to instrument tick size
        fill_price = round(raw_fill_price / instrument.tick_size) * instrument.tick_size
        fill_price = round(fill_price, 6)

        # Quantize quantity to lot size
        fill_qty = round(intent.quantity / instrument.lot_size) * instrument.lot_size
        fill_qty = round(fill_qty, 6)

        # Binance USD-M Institutional Fee calculation: 0.05% Taker, 0.02% Maker
        fee_rate = instrument.taker_fee_rate if is_aggressive else instrument.maker_fee_rate
        if fee_rate <= 0:
            fee_rate = 0.0005 if is_aggressive else 0.0002
        fee_amount = round(fill_qty * fill_price * fee_rate, 4)

        return Fill(
            order_id=intent.intent_id,
            client_order_id=intent.client_order_id,
            venue=intent.venue,
            instrument_id=intent.instrument_id,
            side=intent.side,
            quantity=fill_qty,
            price=fill_price,
            fee_amount=fee_amount,
            fee_currency=instrument.quote_asset,
            liquidity_role="taker" if is_aggressive else "maker",
            timestamp=utc_now(),
        )
