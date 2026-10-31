"""Execution fill and cost simulation model.

Models realistic execution details:
- Bid/ask spread
- Conservative slippage
- Maker/taker fees
- Price tick and lot size quantization
- Min notional constraint
- Stop gaps / adverse fills
"""

from trading_platform.common.models import Fill, Instrument, OrderIntent, OrderSide, utc_now


class FillSimulator:
    """Simulates realistic order execution fills and fees."""

    def __init__(
        self,
        default_slippage_bps: float = 2.0,  # 2 basis points slippage
        default_half_spread_bps: float = 1.0,  # 1 basis point half-spread
    ) -> None:
        self.default_slippage_bps = default_slippage_bps
        self.default_half_spread_bps = default_half_spread_bps

    def simulate_fill(
        self,
        intent: OrderIntent,
        instrument: Instrument,
        market_price: float,
        is_aggressive: bool = True,  # aggressive -> taker, passive -> maker
    ) -> Fill | None:
        """Simulate an order fill at market_price incorporating fees and friction."""
        if market_price <= 0:
            return None

        # Check min notional constraint
        notional = intent.quantity * market_price
        if notional < instrument.min_notional:
            return None

        # Calculate execution price with spread and slippage
        half_spread = market_price * (self.default_half_spread_bps / 10000.0)
        slippage = market_price * (self.default_slippage_bps / 10000.0)

        if intent.side == OrderSide.BUY:
            # Buyers pay ask + slippage
            raw_fill_price = market_price + half_spread + (slippage if is_aggressive else 0.0)
            if intent.price is not None and not is_aggressive and raw_fill_price > intent.price:
                return None  # Limit buy not filled
        else:
            # Sellers hit bid - slippage
            raw_fill_price = market_price - half_spread - (slippage if is_aggressive else 0.0)
            if intent.price is not None and not is_aggressive and raw_fill_price < intent.price:
                return None  # Limit sell not filled

        # Quantize to instrument tick size
        fill_price = round(raw_fill_price / instrument.tick_size) * instrument.tick_size
        fill_price = round(fill_price, 6)

        # Quantize quantity to lot size
        fill_qty = round(intent.quantity / instrument.lot_size) * instrument.lot_size
        fill_qty = round(fill_qty, 6)

        # Fee calculation
        fee_rate = instrument.taker_fee_rate if is_aggressive else instrument.maker_fee_rate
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
