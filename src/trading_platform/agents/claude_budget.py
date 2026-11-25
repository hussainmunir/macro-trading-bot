"""Claude usage meter: every paid Claude call goes through here.

Rules
- Claude is a fallback: it is called only when the free models fail or are inconclusive. No cap by default;
  CLAUDE_DAILY_CALL_LIMIT is an optional emergency brake (0 disables Claude).
- Calls are counted per UTC day and per purpose, with input/output tokens, and persisted to
  data/claude_usage.json so a restart does not reset the budget.
- Background health pings never use Claude (see ai_status.probe_all); free models do routine work and
  Claude settles split/borderline/missing free-model verdicts.
"""

from __future__ import annotations

import functools
import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Callable

_PATH = Path(__file__).resolve().parents[3] / "data" / "claude_usage.json"
_lock = threading.Lock()
_state: dict[str, Any] | None = None


class ClaudeBudgetExceeded(RuntimeError):
    pass


def daily_limit() -> int:
    """No cap unless CLAUDE_DAILY_CALL_LIMIT is set (optional emergency brake)."""
    raw = os.getenv("CLAUDE_DAILY_CALL_LIMIT", "").strip()
    try:
        return max(0, int(raw)) if raw else 10**9
    except ValueError:
        return 10**9


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def _load() -> dict[str, Any]:
    global _state
    if _state is None:
        try:
            _state = json.loads(_PATH.read_text(encoding="utf-8"))
        except Exception:
            _state = {}
        _state.setdefault("days", {})
    day = _state["days"].setdefault(_today(), {"calls": 0, "denied": 0, "input_tokens": 0, "output_tokens": 0, "by_purpose": {}})
    # keep 30 days of history
    for k in sorted(_state["days"])[:-30]:
        _state["days"].pop(k, None)
    return day


def _save() -> None:
    try:
        _PATH.parent.mkdir(parents=True, exist_ok=True)
        _PATH.write_text(json.dumps(_state, indent=1), encoding="utf-8")
    except Exception:
        pass


def remaining() -> int:
    with _lock:
        return max(0, daily_limit() - int(_load()["calls"]))


def acquire(purpose: str) -> None:
    """Reserve one Claude call or raise ClaudeBudgetExceeded."""
    with _lock:
        day = _load()
        if day["calls"] >= daily_limit():
            day["denied"] += 1
            _save()
            raise ClaudeBudgetExceeded(f"Claude daily budget used ({day['calls']}/{daily_limit()})")
        day["calls"] += 1
        p = day["by_purpose"].setdefault(purpose, {"calls": 0, "input_tokens": 0, "output_tokens": 0})
        p["calls"] += 1
        _save()


def note_usage(purpose: str, usage: dict[str, Any] | None) -> None:
    if not isinstance(usage, dict):
        return
    i, o = int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0)
    with _lock:
        day = _load()
        day["input_tokens"] += i
        day["output_tokens"] += o
        p = day["by_purpose"].setdefault(purpose, {"calls": 0, "input_tokens": 0, "output_tokens": 0})
        p["input_tokens"] += i
        p["output_tokens"] += o
        _save()


_purpose_local = threading.local()


def current_purpose() -> str:
    return getattr(_purpose_local, "purpose", "") or "unspecified"


def metered(fn: Callable) -> Callable:
    """Outermost decorator for Claude HTTP helpers: enforce the budget before any request is sent.
    Purpose = `purpose=` kwarg if given, else the calling function's name."""

    @functools.wraps(fn)
    def wrapper(*args: Any, purpose: str | None = None, **kwargs: Any) -> Any:
        p = purpose or sys._getframe(1).f_code.co_name
        acquire(p)
        _purpose_local.purpose = p
        try:
            return fn(*args, **kwargs)
        finally:
            _purpose_local.purpose = ""

    return wrapper


def summary() -> dict[str, Any]:
    with _lock:
        day = dict(_load())
        days = {k: {"calls": v.get("calls", 0), "input_tokens": v.get("input_tokens", 0), "output_tokens": v.get("output_tokens", 0)}
                for k, v in sorted((_state or {}).get("days", {}).items())[-7:]}
    return {"date": _today(), "limit": None if daily_limit() >= 10**9 else daily_limit(), "remaining": max(0, daily_limit() - int(day["calls"])),
            "today": day, "last_7_days": days}
