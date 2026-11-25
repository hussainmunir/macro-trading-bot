"""Strategy parameter registry: dynamically loads and persists backtest-optimized parameters
for live strategy execution and multi-agent consensus.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

STRATEGY_PARAMS_FILE = Path("data/optimized_strategy_params.json")

# Sensible default parameters for entry timing, exit planning, and trailing profit protection
DEFAULT_STRATEGY_PARAMS: dict[str, Any] = {
    "fast_period": 9,
    "slow_period": 21,
    "rsi_threshold": 50.0,
    "stop_multiplier": 2.0,
    "target_multiplier": 4.0,
    "conviction_hurdle": 2.5,
    "trailing_stop_activation": 1.5,
    "pct_trail_activation": None,
    "pct_trail_gap": 0.0006,
    "pct_trail_min_lock": 0.0022,
}


class StrategyParameterRegistry:
    """Thread-safe persistent registry storing the best backtested strategy parameters per instrument."""

    def __init__(self, persistence_path: Path = STRATEGY_PARAMS_FILE) -> None:
        self.persistence_path = persistence_path
        self._lock = threading.RLock()
        self._params: dict[str, dict[str, Any]] = {}
        self.load()

    def load(self) -> None:
        """Load optimized parameters from disk."""
        with self._lock:
            if self.persistence_path.exists():
                try:
                    with open(self.persistence_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                        if isinstance(data, dict):
                            self._params = data
                            logger.info(f"Loaded optimized strategy parameters for {len(self._params)} instruments.")
                except Exception as e:
                    logger.warning(f"Failed to load optimized strategy parameters from {self.persistence_path}: {e}")

    def save(self) -> None:
        """Atomically persist strategy parameters to disk."""
        with self._lock:
            try:
                self.persistence_path.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.persistence_path.with_name(
                    f"{self.persistence_path.stem}.{os.getpid()}.{threading.get_ident()}.tmp"
                )
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(self._params, f, indent=2)
                tmp.replace(self.persistence_path)
            except Exception as e:
                logger.error(f"Error saving optimized strategy parameters to {self.persistence_path}: {e}")

    def get_params(self, instrument_id: str) -> dict[str, Any]:
        """Get strategy parameters for an instrument, merged with global defaults."""
        with self._lock:
            merged = dict(DEFAULT_STRATEGY_PARAMS)
            if instrument_id in self._params:
                merged.update(self._params[instrument_id].get("parameters", {}))
            return merged

    def update_params(
        self,
        instrument_id: str,
        parameters: dict[str, Any],
        oos_metrics: dict[str, Any] | None = None,
        source: str = "adaptive_backtest",
    ) -> None:
        """Register newly verified and promoted parameters for an instrument."""
        from trading_platform.common.models import utc_now

        valid_keys = set(DEFAULT_STRATEGY_PARAMS.keys())
        filtered = {k: v for k, v in parameters.items() if k in valid_keys}

        with self._lock:
            self._params[instrument_id] = {
                "parameters": filtered,
                "updated_at": utc_now().isoformat(),
                "source": source,
                "oos_metrics": oos_metrics or {},
            }
            self.save()
        logger.info(f"[StrategyRegistry] Updated active parameters for {instrument_id}: {filtered}")

    def all_params(self) -> dict[str, dict[str, Any]]:
        """Return snapshot of all registered instrument parameters."""
        with self._lock:
            return dict(self._params)


strategy_registry = StrategyParameterRegistry()
