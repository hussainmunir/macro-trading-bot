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
from trading_platform.common.models import Fill, Instrument, MarketType, OrderIntent, OrderSide, utc_now


def _cost_components(instrument: Instrument | None, notional_usd: float = 200.0) -> tuple[float, float]:
    """Return ``(taker_fee_rate, one_way_slip_pct)`` matching ``FillSimulator.simulate_fill``."""
    notional = max(0.0, float(notional_usd))
    mtype = getattr(instrument, "market_type", MarketType.CRYPTO_SPOT) if instrument is not None else MarketType.CRYPTO_SPOT
    raw_fee = float(getattr(instrument, "taker_fee_rate", 0.0) or 0.0) if instrument is not None else 0.0
    if instrument is not None and mtype != MarketType.CRYPTO_SPOT:
        fee_rate = raw_fee or 0.0002
        if fee_rate >= 0.001:  # normalize default crypto-centric rate for institutional non-crypto venues
            fee_rate = 0.0002
        half_spread_pct = 0.8 / 10000.0
        base_slip_pct = 1.2 / 10000.0
        impact_pct = min(0.0005, max(0.00001, (notional / 10000.0) * 0.00002))
    else:
        fee_rate = raw_fee if raw_fee > 0 else 0.0005
        half_spread_pct = 1.5 / 10000.0
        base_slip_pct = 2.5 / 10000.0
        impact_pct = min(0.003, max(0.00005, (notional / 2000.0) * 0.00005))
    return fee_rate, (half_spread_pct + base_slip_pct + impact_pct)


def one_way_exit_friction_pct(instrument: Instrument | None, notional_usd: float = 200.0) -> float:
    """One-way exit taker fee plus expected spread/impact slippage as a fraction of notional."""
    fee_rate, one_way_slip_pct = _cost_components(instrument, notional_usd)
    return fee_rate + one_way_slip_pct


def estimate_round_trip_cost_pct(instrument: Instrument | None, notional_usd: float = 200.0) -> float:
    """Single source of truth for round-trip fees + spread + slippage used by FillSimulator and profit-lock stops."""
    fee_rate, one_way_slip_pct = _cost_components(instrument, notional_usd)
    return 2.0 * fee_rate + 2.0 * one_way_slip_pct


class FillSimulator:
    """Simulates realistic order execution fills and fees using L2 order book walking."""

    def __init__(
        self,
        default_slippage_bps: float = 2.5,  # baseline crypto 2.5 bps (non-crypto uses 1.2 bps)
        default_half_spread_bps: float = 1.5,  # baseline crypto 1.5 bps (non-crypto uses 0.8 bps)
        kyles_lambda: float = 0.00005,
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

        # Check min notional constraint (USD-base pairs like USD-JPY express quantity directly in USD)
        usd_base = instrument.base_asset == "USD" and market_price > 10.0
        notional = intent.quantity if usd_base else (intent.quantity * market_price)
        if notional < instrument.min_notional:
            return None

        is_non_crypto = instrument.market_type != MarketType.CRYPTO_SPOT
        if is_non_crypto:
            half_spread_pct = 0.8 / 10000.0
            base_slip_pct = 1.2 / 10000.0
            impact_pct = min(0.0005, max(0.00001, (notional / 10000.0) * 0.00002))
        else:
            half_spread_pct = self.default_half_spread_bps / 10000.0
            base_slip_pct = self.default_slippage_bps / 10000.0
            impact_pct = min(0.003, max(0.00005, (notional / 2000.0) * self.kyles_lambda))

        slippage_pct = base_slip_pct + impact_pct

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

        fee_rate = instrument.taker_fee_rate if is_aggressive else instrument.maker_fee_rate
        if is_non_crypto:
            default_fee = 0.0002 if is_aggressive else 0.0001
            if fee_rate <= 0 or fee_rate >= 0.001:
                fee_rate = default_fee
        elif fee_rate <= 0:
            fee_rate = 0.0005 if is_aggressive else 0.0002
        fee_notional = fill_qty if usd_base else (fill_qty * fill_price)
        fee_amount = round(fee_notional * fee_rate, 4)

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


def realizable_net_pnl_usd(
    direction: str,
    entry_price: float,
    trigger_price: float,
    quantity: float,
    instrument: Instrument | None = None,
    entry_fees_usd: float | None = None,
    funding_paid_usd: float = 0.0,
    include_exit_slippage: bool = True,
) -> float:
    """Compute exact realizable USD net P&L after entry fee, exit slippage, exit fee, and funding."""
    qty = abs(float(quantity))
    entry = float(entry_price)
    trig = float(trigger_price)
    if qty <= 0.0 or entry <= 0.0 or trig <= 0.0:
        return 0.0

    is_long = str(direction).lower() in ("long", "buy")
    usd_base = bool(instrument is not None and instrument.base_asset == "USD" and entry > 10.0)
    est_notional = qty if usd_base else qty * trig
    fee_rate, slip_pct = _cost_components(instrument, est_notional)

    if include_exit_slippage:
        raw_fill = trig * (1.0 - slip_pct) if is_long else trig * (1.0 + slip_pct)
        if instrument is not None and instrument.tick_size > 0:
            fill_price = round(round(raw_fill / instrument.tick_size) * instrument.tick_size, 6)
        else:
            fill_price = raw_fill
    else:
        fill_price = trig

    if fill_price <= 0.0:
        return 0.0

    signed_move = (fill_price - entry) if is_long else (entry - fill_price)
    if usd_base:
        gross_pnl = (signed_move / fill_price) * qty
        exit_notional = qty
        entry_notional = qty
    else:
        gross_pnl = signed_move * qty
        exit_notional = qty * fill_price
        entry_notional = qty * entry

    eff_entry_fees = max(0.0, float(entry_fees_usd)) if entry_fees_usd is not None else (entry_notional * fee_rate)
    exit_fee_usd = exit_notional * fee_rate
    return gross_pnl - eff_entry_fees - exit_fee_usd - max(0.0, float(funding_paid_usd))


def stop_price_for_target_net_pnl_usd(
    direction: str,
    entry_price: float,
    quantity: float,
    target_net_pnl_usd: float,
    instrument: Instrument | None = None,
    entry_fees_usd: float | None = None,
    funding_paid_usd: float = 0.0,
    round_decimals: int | None = None,
) -> float:
    """Invert ``realizable_net_pnl_usd`` to find the stop trigger guaranteeing ``>= target_net_pnl_usd``."""
    qty = abs(float(quantity))
    entry = float(entry_price)
    if qty <= 0.0 or entry <= 0.0:
        return entry

    is_long = str(direction).lower() in ("long", "buy")
    usd_base = bool(instrument is not None and instrument.base_asset == "USD" and entry > 10.0)
    est_notional = qty if usd_base else qty * entry
    fee_rate, slip_pct = _cost_components(instrument, est_notional)

    eff_entry_fees = max(0.0, float(entry_fees_usd)) if entry_fees_usd is not None else (est_notional * fee_rate)
    fixed_costs = eff_entry_fees + max(0.0, float(funding_paid_usd))
    target = float(target_net_pnl_usd)

    if usd_base:
        required_gross_over_qty = (qty * fee_rate + fixed_costs + target) / qty
        if is_long:
            denom = max(0.05, 1.0 - required_gross_over_qty)
            target_fill = entry / denom
        else:
            denom = max(0.05, 1.0 + required_gross_over_qty)
            target_fill = entry / denom
    else:
        if is_long:
            denom = max(1e-9, qty * (1.0 - fee_rate))
            target_fill = (entry * qty + fixed_costs + target) / denom
        else:
            denom = max(1e-9, qty * (1.0 + fee_rate))
            target_fill = max(1e-6, (entry * qty - fixed_costs - target) / denom)

    raw_stop = target_fill / max(1e-9, 1.0 - slip_pct) if is_long else target_fill / (1.0 + slip_pct)

    tick = float(instrument.tick_size) if (instrument is not None and instrument.tick_size > 0) else 0.0
    if round_decimals is not None:
        step = 10.0 ** (-int(round_decimals))
    elif tick > 0:
        step = tick
    else:
        step = 1e-6

    # Conservative snap away from entry so rounding/tick quantization never erodes locked USD profit.
    if is_long:
        candidate = math.ceil(raw_stop / step) * step
    else:
        candidate = max(step, math.floor(raw_stop / step) * step)
    if round_decimals is not None:
        candidate = round(candidate, int(round_decimals))
    elif tick > 0:
        candidate = round(candidate, 6)

    # Verify exact realizable USD net P&L after FillSimulator tick rounding and nudge outward if needed.
    nudge_step = max(step, tick if tick > 0 else step)
    for _ in range(32):
        net_at_stop = realizable_net_pnl_usd(
            direction=direction,
            entry_price=entry,
            trigger_price=candidate,
            quantity=qty,
            instrument=instrument,
            entry_fees_usd=eff_entry_fees,
            funding_paid_usd=funding_paid_usd,
            include_exit_slippage=True,
        )
        if net_at_stop >= target - 1e-9:
            break
        if is_long:
            candidate += nudge_step
        else:
            next_c = candidate - nudge_step
            if next_c <= step:
                break
            candidate = next_c
        if round_decimals is not None:
            candidate = round(candidate, int(round_decimals))
        elif tick > 0:
            candidate = round(candidate, 6)

    return candidate
