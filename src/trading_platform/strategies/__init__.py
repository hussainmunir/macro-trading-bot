"""Strategies package exports."""

from trading_platform.strategies.baseline import (
    BaselineMomentumStrategy,
    BaseStrategy,
)

__all__ = [
    "BaseStrategy",
    "BaselineMomentumStrategy",
]
