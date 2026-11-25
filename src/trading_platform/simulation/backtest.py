"""Event-driven historical backtester and simulation runner."""

from dataclasses import dataclass, field

from pydantic import BaseModel

from trading_platform.common.models import (
    Instrument,
    MarketEvent,
    OrderIntent,
    OrderSide,
    OrderType,
    TimeInForce,
)
from trading_platform.features.engine import FeatureEngine
from trading_platform.simulation.fill_model import FillSimulator
from trading_platform.strategies.baseline import BaseStrategy


class BacktestSummary(BaseModel):
    """Realized simulation outcomes and performance metrics net of costs."""

    initial_cash: float
    ending_cash: float
    total_trades: int
    winning_trades: int
    losing_trades: int
    win_rate: float
    gross_pnl: float
    total_fees: float
    net_pnl: float
    max_drawdown_usd: float
    max_drawdown_pct: float
    total_volume_traded: float


@dataclass
class BacktestEngine:
    """Event-driven simulator running strategies over historical candle fixtures."""

    instrument: Instrument
    strategy: BaseStrategy
    initial_cash: float = 1000.0
    fill_simulator: FillSimulator = field(default_factory=FillSimulator)
    feature_engine: FeatureEngine = field(default_factory=FeatureEngine)

    def run(self, events: list[MarketEvent]) -> BacktestSummary:
        """Execute backtest over historical events."""
        cash = self.initial_cash
        position_qty = 0.0
        entry_price = 0.0
        peak_equity = self.initial_cash
        max_drawdown_usd = 0.0
        max_drawdown_pct = 0.0

        total_trades = 0
        winning_trades = 0
        losing_trades = 0
        gross_pnl = 0.0
        total_fees = 0.0
        total_volume = 0.0

        current_stop_price: float | None = None
        current_target_price: float | None = None
        # Scalping exit management (optional, driven by proposal.exit_policy)
        breakeven_trigger: float | None = None
        time_stop_seconds: float | None = None
        entry_time = None

        processed_events: list[MarketEvent] = []

        for ev in events:
            if ev.instrument_id != self.instrument.instrument_id or ev.event_type != "candle":
                continue

            processed_events.append(ev)
            current_close = float(ev.payload["close"])
            current_high = float(ev.payload.get("high", current_close))
            current_low = float(ev.payload.get("low", current_close))

            # 1. Check existing position exit triggers (Stop Loss or Take Profit)
            if position_qty > 0.0:
                exit_reason: str | None = None
                exit_price = current_close

                if current_stop_price is not None and current_low <= current_stop_price:
                    exit_reason = "stop_loss"
                    exit_price = current_stop_price
                elif current_target_price is not None and current_high >= current_target_price:
                    exit_reason = "take_profit"
                    exit_price = current_target_price
                elif (
                    time_stop_seconds is not None
                    and entry_time is not None
                    and (ev.event_time - entry_time).total_seconds() >= time_stop_seconds
                ):
                    exit_reason = "time_stop"
                    exit_price = current_close

                # Breakeven: once price has travelled far enough, lock the stop at entry.
                # Applied after this bar's exit checks so the same bar can't both arm and hit it.
                if (
                    exit_reason is None
                    and breakeven_trigger is not None
                    and current_high >= breakeven_trigger
                ):
                    current_stop_price = max(current_stop_price or 0.0, entry_price)
                    breakeven_trigger = None

                if exit_reason is not None:
                    # Execute sell intent
                    sell_intent = OrderIntent(
                        client_order_id=f"exit-{ev.event_id}",
                        risk_decision_id="risk-sim-exit",
                        proposal_id="prop-sim-exit",
                        instrument_id=self.instrument.instrument_id,
                        venue=self.instrument.venue,
                        side=OrderSide.SELL,
                        order_type=OrderType.MARKET,
                        quantity=position_qty,
                        time_in_force=TimeInForce.IOC,
                        created_at=ev.event_time,
                    )
                    fill = self.fill_simulator.simulate_fill(
                        sell_intent,
                        self.instrument,
                        market_price=exit_price,
                        is_aggressive=True,
                    )
                    if fill is not None:
                        realized_gross = (fill.price - entry_price) * fill.quantity
                        net_trade_pnl = realized_gross - fill.fee_amount
                        cash += (fill.price * fill.quantity) - fill.fee_amount

                        gross_pnl += realized_gross
                        total_fees += fill.fee_amount
                        total_volume += fill.price * fill.quantity
                        total_trades += 1

                        if net_trade_pnl > 0:
                            winning_trades += 1
                        else:
                            losing_trades += 1

                        position_qty = 0.0
                        entry_price = 0.0
                        current_stop_price = None
                        current_target_price = None
                        breakeven_trigger = None
                        time_stop_seconds = None
                        entry_time = None

            # 2. Track equity & drawdown
            current_equity = cash + (position_qty * current_close)
            if current_equity > peak_equity:
                peak_equity = current_equity
            dd_usd = peak_equity - current_equity
            dd_pct = (dd_usd / peak_equity * 100.0) if peak_equity > 0 else 0.0
            if dd_usd > max_drawdown_usd:
                max_drawdown_usd = dd_usd
            if dd_pct > max_drawdown_pct:
                max_drawdown_pct = dd_pct

            # 3. If flat, compute feature snapshot and evaluate strategy proposal
            if position_qty == 0.0:
                snapshot = self.feature_engine.compute_snapshot(
                    self.instrument.instrument_id,
                    processed_events,
                    as_of=ev.event_time,
                )
                if snapshot is not None:
                    proposal = self.strategy.evaluate(
                        snapshot,
                        self.instrument,
                        current_position=position_qty,
                    )
                    if proposal is not None and proposal.side == OrderSide.BUY:
                        buy_intent = OrderIntent(
                            client_order_id=f"entry-{ev.event_id}",
                            risk_decision_id="risk-sim-entry",
                            proposal_id=proposal.proposal_id,
                            instrument_id=self.instrument.instrument_id,
                            venue=self.instrument.venue,
                            side=OrderSide.BUY,
                            order_type=proposal.order_type_candidate,
                            quantity=proposal.suggested_quantity,
                            price=proposal.suggested_price,
                            time_in_force=TimeInForce.GTC,
                            created_at=ev.event_time,
                        )
                        buy_fill = self.fill_simulator.simulate_fill(
                            buy_intent,
                            self.instrument,
                            market_price=current_close,
                            is_aggressive=True,
                        )
                        if buy_fill is not None:
                            total_cost = (buy_fill.price * buy_fill.quantity) + buy_fill.fee_amount
                            if cash >= total_cost:
                                cash -= total_cost
                                position_qty = buy_fill.quantity
                                entry_price = buy_fill.price
                                total_fees += buy_fill.fee_amount
                                total_volume += buy_fill.price * buy_fill.quantity

                                current_stop_price = proposal.stop_policy.get("stop_price")
                                current_target_price = proposal.exit_policy.get("target_price")
                                breakeven_trigger = proposal.exit_policy.get(
                                    "breakeven_trigger_price"
                                )
                                time_stop_seconds = proposal.exit_policy.get("time_stop_seconds")
                                entry_time = ev.event_time

        # Close out remaining position at final price if any
        if position_qty > 0.0 and processed_events:
            last_price = float(processed_events[-1].payload["close"])
            cash += position_qty * last_price
            gross_pnl += (last_price - entry_price) * position_qty

        win_rate = (winning_trades / total_trades * 100.0) if total_trades > 0 else 0.0
        net_pnl = gross_pnl - total_fees

        return BacktestSummary(
            initial_cash=self.initial_cash,
            ending_cash=round(cash, 2),
            total_trades=total_trades,
            winning_trades=winning_trades,
            losing_trades=losing_trades,
            win_rate=round(win_rate, 2),
            gross_pnl=round(gross_pnl, 2),
            total_fees=round(total_fees, 2),
            net_pnl=round(net_pnl, 2),
            max_drawdown_usd=round(max_drawdown_usd, 2),
            max_drawdown_pct=round(max_drawdown_pct, 2),
            total_volume_traded=round(total_volume, 2),
        )
