"""Unit tests for fill simulation and cost modeling."""

from trading_platform.common.models import (
    Instrument,
    MarketType,
    OrderIntent,
    OrderSide,
    OrderType,
)
from trading_platform.simulation.fill_model import FillSimulator


def test_fill_simulator_spread_and_fees() -> None:
    """Test that taker orders incur half-spread, slippage, and taker fee."""
    inst = Instrument(
        instrument_id="BTC-USDT",
        venue="paper",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.0001,
        min_notional=10.0,
        maker_fee_rate=0.001,
        taker_fee_rate=0.001,
    )
    sim = FillSimulator(default_slippage_bps=2.0, default_half_spread_bps=1.0)

    intent = OrderIntent(
        client_order_id="buy-001",
        risk_decision_id="risk-001",
        proposal_id="prop-001",
        instrument_id="BTC-USDT",
        venue="paper",
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        quantity=0.01,
    )

    market_price = 50000.0
    fill = sim.simulate_fill(intent, inst, market_price=market_price, is_aggressive=True)

    assert fill is not None
    # Price must be higher than market price due to spread + slippage
    assert fill.price > market_price
    # Fee is 0.1% of value
    expected_fee = round(fill.quantity * fill.price * 0.001, 4)
    assert fill.fee_amount == expected_fee


def test_fill_simulator_rejects_below_min_notional() -> None:
    """Test rejection if order value is below min_notional."""
    inst = Instrument(
        instrument_id="BTC-USDT",
        venue="paper",
        market_type=MarketType.CRYPTO_SPOT,
        base_asset="BTC",
        quote_asset="USDT",
        tick_size=0.01,
        lot_size=0.0001,
        min_notional=100.0,  # $100 min notional
    )
    sim = FillSimulator()

    # $50 notional
    intent = OrderIntent(
        client_order_id="buy-small",
        risk_decision_id="risk-001",
        proposal_id="prop-001",
        instrument_id="BTC-USDT",
        venue="paper",
        side=OrderSide.BUY,
        order_type=OrderType.MARKET,
        quantity=0.001,  # 0.001 * 50000 = $50
    )

    fill = sim.simulate_fill(intent, inst, market_price=50000.0)
    assert fill is None
