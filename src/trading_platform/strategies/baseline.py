"""Strategy abstraction and baseline momentum test strategy."""

from abc import ABC, abstractmethod
from datetime import timedelta

from trading_platform.common.models import (
    FeatureSnapshot,
    Instrument,
    OrderSide,
    OrderType,
    TradeProposal,
)


class BaseStrategy(ABC):
    """Abstract base class for all deterministic strategies."""

    def __init__(self, strategy_id: str, version: str = "1.0.0") -> None:
        self.strategy_id = strategy_id
        self.version = version

    @abstractmethod
    def evaluate(
        self,
        snapshot: FeatureSnapshot,
        instrument: Instrument,
        current_position: float = 0.0,
    ) -> TradeProposal | None:
        """Evaluate market features and return candidate TradeProposal or None."""
        ...


class BaselineMomentumStrategy(BaseStrategy):
    """Transparent SMA crossover baseline strategy for simulation and testing.

    Entry: Fast SMA (9) crosses above Slow SMA (21) and RSI > 50 -> BUY.
    Exit: Stop loss at 1.5x ATR, Take profit at 3.0x ATR.
    """

    def __init__(
        self,
        fast_period: int = 9,
        slow_period: int = 21,
        strategy_id: str = "baseline_momentum",
        version: str = "1.0.0",
    ) -> None:
        super().__init__(strategy_id, version)
        self.fast_period = fast_period
        self.slow_period = slow_period

    def evaluate(
        self,
        snapshot: FeatureSnapshot,
        instrument: Instrument,
        current_position: float = 0.0,
    ) -> TradeProposal | None:
        values = snapshot.values
        if "sma_9" not in values or "sma_21" not in values or "atr_14" not in values:
            return None

        sma_fast = values["sma_9"]
        sma_slow = values["sma_21"]
        close = values["close"]
        atr = values["atr_14"]
        rsi = values.get("rsi_14", 50.0)

        # Bullish signal condition
        if sma_fast > sma_slow and rsi > 50.0 and current_position <= 0.0:
            stop_distance = atr * 1.5
            target_distance = atr * 3.0

            stop_price = round(close - stop_distance, 2)
            target_price = round(close + target_distance, 2)

            # Minimum edge expectation after fees in basis points
            expected_edge_bps = ((target_price - close) / close) * 10000.0

            # Default test quantity respect instrument lot size
            qty = max(instrument.lot_size, round(instrument.min_notional / close, 4))

            return TradeProposal(
                strategy_id=self.strategy_id,
                strategy_version=self.version,
                instrument_id=instrument.instrument_id,
                side=OrderSide.BUY,
                order_type_candidate=OrderType.LIMIT,
                suggested_price=close,
                suggested_quantity=qty,
                entry_condition=f"sma_fast({sma_fast:.2f}) > sma_slow({sma_slow:.2f}) and rsi > 50",
                invalidation_condition=f"price_below_{stop_price}",
                stop_policy={"type": "fixed", "stop_price": stop_price},
                exit_policy={"type": "take_profit", "target_price": target_price},
                max_holding_time_seconds=3600,
                expected_edge_after_costs=expected_edge_bps,
                evidence_refs=[snapshot.snapshot_id],
                created_at=snapshot.as_of,
                expires_at=snapshot.as_of + timedelta(minutes=5),
            )

        return None
