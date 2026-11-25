"""Data-driven setup allowlist/blocklist, loaded from data/setup_policy.json.

The offline validator (scripts/validate_setups.py) replays live entry/exit logic on
real historical bars and flags each setup KEEP / DISABLE / INSUFFICIENT. Setups marked
DISABLE here are blocked at the regime gate regardless of what the live regime/bias
would otherwise allow; INSUFFICIENT or unlisted setups are left alone (the live
supervisor's exploration sizing handles cold-start risk for those).
"""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

# src/trading_platform/agents/setup_policy.py -> parents[3] is the repo root.
_REPO_ROOT = Path(__file__).resolve().parents[3]
_POLICY_PATH = _REPO_ROOT / "data" / "setup_policy.json"

_lock = threading.Lock()
_cache: dict[str, Any] | None = None
_cache_path: Path | None = None


def _load(path: Path) -> dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data: dict[str, Any] = json.load(fh)
            return data
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {"validator_version": None, "setups": {}}


def load_policy(path: Path | None = None, force_reload: bool = False) -> dict[str, Any]:
    """Load (and cache) the setup policy document."""
    global _cache, _cache_path
    target = path or _POLICY_PATH
    with _lock:
        if _cache is None or force_reload or _cache_path != target:
            _cache = _load(target)
            _cache_path = target
        return _cache


def is_disabled(setup_name: str) -> tuple[bool, str]:
    """Return (disabled, reason) for a setup name per the current policy."""
    policy = load_policy()
    entry = (policy.get("setups") or {}).get(setup_name)
    if not entry:
        return False, ""
    if str(entry.get("status", "")).upper() == "DISABLE":
        evidence = entry.get("evidence", "no evidence recorded")
        return True, f"validation: disabled ({evidence})"
    return False, ""


def reset_cache() -> None:
    """Test helper: clear the cached policy so the next load re-reads the file."""
    global _cache, _cache_path
    with _lock:
        _cache = None
        _cache_path = None
