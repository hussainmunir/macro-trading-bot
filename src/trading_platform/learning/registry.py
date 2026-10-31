"""Offline experiment registry and walk-forward validation framework."""

from datetime import datetime

from pydantic import BaseModel, Field

from trading_platform.common.models import Instrument, MarketEvent, utc_now
from trading_platform.simulation.backtest import BacktestEngine, BacktestSummary
from trading_platform.strategies.baseline import BaseStrategy


class ExperimentRecord(BaseModel):
    """Immutable experiment metadata tracking parameters and results."""

    experiment_id: str
    strategy_id: str
    strategy_version: str
    parameters: dict[str, float | int | str]
    dataset_window: str
    created_at: datetime = Field(default_factory=utc_now)
    train_summary: BacktestSummary
    test_summary: BacktestSummary
    promoted: bool = False


class ExperimentRegistry:
    """Manages offline strategy experiments and out-of-sample walk-forward validation."""

    def __init__(self) -> None:
        self.experiments: dict[str, ExperimentRecord] = {}

    def run_walk_forward_trial(
        self,
        experiment_id: str,
        strategy: BaseStrategy,
        instrument: Instrument,
        events: list[MarketEvent],
        train_split_ratio: float = 0.7,
        parameters: dict[str, float | int | str] | None = None,
    ) -> ExperimentRecord:
        """Run strict chronological train/test walk-forward validation without data leakage."""
        if len(events) < 10:
            raise ValueError("Insufficient events for walk-forward trial")

        split_idx = int(len(events) * train_split_ratio)
        train_events = events[:split_idx]
        test_events = events[split_idx:]

        # 1. In-sample train run
        train_engine = BacktestEngine(instrument=instrument, strategy=strategy)
        train_summary = train_engine.run(train_events)

        # 2. Out-of-sample holdout test run
        test_engine = BacktestEngine(instrument=instrument, strategy=strategy)
        test_summary = test_engine.run(test_events)

        record = ExperimentRecord(
            experiment_id=experiment_id,
            strategy_id=strategy.strategy_id,
            strategy_version=strategy.version,
            parameters=parameters or {},
            dataset_window=f"{len(train_events)} train bars / {len(test_events)} test bars",
            train_summary=train_summary,
            test_summary=test_summary,
            promoted=False,
        )
        self.experiments[experiment_id] = record
        return record
