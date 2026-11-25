"""Persistent state management for enabled/disabled AI models.

Tracks toggle states in `data/ai_model_policy.json`.
Provides fast lookup `is_model_enabled(key)` used by parallel ensembles and position reviews.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_POLICY_FILE = Path(__file__).resolve().parents[3] / "data" / "ai_model_policy.json"
_lock = threading.Lock()
_disabled_models: set[str] = set()


def _load() -> None:
    global _disabled_models
    try:
        if _POLICY_FILE.exists():
            data = json.loads(_POLICY_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                _disabled_models = set(data.get("disabled", []))
            elif isinstance(data, list):
                _disabled_models = set(data)
    except Exception as e:
        logger.warning(f"[ai_model_policy] Failed to load policy: {e}")


def _save() -> None:
    try:
        _POLICY_FILE.parent.mkdir(parents=True, exist_ok=True)
        _POLICY_FILE.write_text(
            json.dumps({"disabled": sorted(list(_disabled_models))}, indent=2),
            encoding="utf-8",
        )
    except Exception as e:
        logger.warning(f"[ai_model_policy] Failed to save policy: {e}")


_load()


def is_model_enabled(model_key: str) -> bool:
    """Return True if model_key is enabled (default True unless explicitly disabled)."""
    with _lock:
        return model_key not in _disabled_models


def set_model_enabled(model_key: str, enabled: bool) -> bool:
    """Set model_key to enabled or disabled and persist to disk."""
    with _lock:
        if enabled:
            _disabled_models.discard(model_key)
        else:
            _disabled_models.add(model_key)
        _save()
    return enabled


def get_disabled_models() -> set[str]:
    with _lock:
        return set(_disabled_models)
