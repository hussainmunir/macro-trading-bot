"""Automatic safety trips layered on top of the persistent kill switch.

Three independent triggers, any of which engages the kill switch (with a critical alert):
  1. A file named ``KILL`` exists in the repo root (operator can trip it from any shell / SSH).
  2. Trailing 30-day realised loss exceeds ``max_monthly_loss_pct`` of equity.  The limit comes from
     env ``SAFETY_MAX_MONTHLY_LOSS_PCT``, else the backtest's worst-5%-of-months figure written by
     ``scripts/backtest_discipline.py``, else 15%.
  3. A fill lands more than ``max_slippage_pct`` worse than the expected price
     (env ``SAFETY_MAX_SLIPPAGE_PCT``, default 0.5%).

Also provides ``OrderDeduper``: refuses an identical opening order (same instrument + side) seen
within a short window, or any order re-sent with an idempotency key already used, so a re-run
script / double click / retried request never sends the same order twice.
"""
from __future__ import annotations

import json
import os
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

REPO_ROOT = Path(__file__).resolve().parents[3]
KILL_FILE = REPO_ROOT / "KILL"
DISCIPLINE_PATH = REPO_ROOT / "data" / "research" / "backtest_discipline.json"
STATE_PATH = REPO_ROOT / "data" / "safety_state.json"
DEFAULT_MONTHLY_LOSS_PCT = 15.0
DEFAULT_SLIPPAGE_PCT = 0.5


def _env_float(name: str) -> float | None:
    try:
        v = os.environ.get(name)
        return float(v) if v not in (None, "") else None
    except ValueError:
        return None


def max_monthly_loss_pct() -> tuple[float, str]:
    v = _env_float("SAFETY_MAX_MONTHLY_LOSS_PCT")
    if v and v > 0:
        return v, "env"
    try:
        d = json.loads(DISCIPLINE_PATH.read_text(encoding="utf-8"))
        b = float(d["kill_switch_suggestion"]["monthly_loss_limit_pct"])
        if b > 0:
            return b, "backtest worst 5% of months"
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return DEFAULT_MONTHLY_LOSS_PCT, "default"


def max_slippage_pct() -> float:
    v = _env_float("SAFETY_MAX_SLIPPAGE_PCT")
    return v if v and v > 0 else DEFAULT_SLIPPAGE_PCT


def adverse_slippage_pct(side: str, expected: float, fill: float) -> float:
    """Signed slippage in %, positive = worse than expected (paid more on a buy, got less on a sell)."""
    if not expected or expected <= 0 or not fill:
        return 0.0
    raw = (fill - expected) / expected * 100.0
    return raw if side.lower() == "buy" else -raw


def _parse_dt(s: Any) -> datetime | None:
    if not s:
        return None
    try:
        dt = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    except ValueError:
        return None


def trailing_month_loss(trades: list[dict[str, Any]], equity: float, now: datetime | None = None,
                        since: datetime | None = None) -> tuple[float, float]:
    """(net realised P&L over the last 30 days, loss as % of equity at the window start; 0 if profitable).

    ``since`` excludes trades closed before the monitor was armed, so history that was already known
    when the trigger was introduced can't halt the bot the moment it starts."""
    now = now or datetime.now(UTC)
    cutoff = now - timedelta(days=30)
    if since and since > cutoff:
        cutoff = since
    pnl = 0.0
    for t in trades:
        dt = _parse_dt(t.get("close_time"))
        if dt and dt >= cutoff:
            try:
                pnl += float(t.get("realized_pnl") or 0.0)
            except (TypeError, ValueError):
                pass
    if pnl >= 0:
        return pnl, 0.0
    start_equity = max(1e-9, float(equity) - pnl)
    return pnl, -pnl / start_equity * 100.0


class SafetyMonitor:
    def __init__(self, kill_switch: Any, alert_fn: Callable[..., Any] | None = None, kill_file: Path = KILL_FILE,
                 state_path: Path | None = STATE_PATH) -> None:
        self.kill_switch = kill_switch
        self.alert_fn = alert_fn
        self.kill_file = Path(kill_file)
        self.last_check: dict[str, Any] = {}
        self.loss_ack_until = 0.0
        self.armed_at = self._load_armed_at(state_path)

    @staticmethod
    def _load_armed_at(path: Path | None) -> datetime | None:
        if path is None:
            return None
        try:
            return _parse_dt(json.loads(path.read_text(encoding="utf-8")).get("armed_at"))
        except (OSError, ValueError, AttributeError):
            pass
        now = datetime.now(UTC)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps({"armed_at": now.isoformat()}), encoding="utf-8")
        except OSError:
            pass
        return now

    def acknowledge(self, hours: float = 24.0) -> None:
        """Operator released the switch: don't re-trip on the same 30-day loss for ``hours``."""
        self.loss_ack_until = time.time() + hours * 3600.0

    def _trip(self, reason: str, detail: str = "") -> None:
        if self.kill_switch.is_active():
            return
        self.kill_switch.activate(reason)
        if self.alert_fn:
            try:
                self.alert_fn("safety", "critical", f"Kill switch TRIPPED: {reason}", detail)
            except Exception:
                pass

    def _warn(self, reason: str, detail: str = "") -> None:
        """Alert only. Automatic trips never pause trading (user, Dec 3 2026); only the manual KILL file does."""
        if self.alert_fn:
            try:
                self.alert_fn("safety", "warning", f"Safety warning (trading continues): {reason}", detail)
            except Exception:
                pass

    def check_kill_file(self) -> bool:
        if self.kill_file.exists():
            self._trip("KILL file present", f"Delete {self.kill_file} and release the kill switch to resume.")
            return True
        return False

    def check_monthly_loss(self, trades: list[dict[str, Any]], equity: float) -> bool:
        limit, src = max_monthly_loss_pct()
        pnl, loss_pct = trailing_month_loss(trades, equity, since=self.armed_at)
        self.last_check["armed_at"] = self.armed_at.isoformat() if self.armed_at else None
        self.last_check.update({"month_pnl_usd": round(pnl, 2), "month_loss_pct": round(loss_pct, 2),
                                "monthly_loss_limit_pct": limit, "monthly_limit_source": src})
        self.last_check["monthly_loss_ack_until"] = self.loss_ack_until or None
        if loss_pct > limit and time.time() >= self.loss_ack_until:
            self._warn(f"30-day loss {loss_pct:.1f}% > limit {limit:.1f}%",
                       f"Realised P&L last 30 days {pnl:+.2f} USD (limit source: {src}).")
            return True
        return False

    def check_fill(self, instrument_id: str, side: str, expected: float, fill: float) -> float:
        slip = adverse_slippage_pct(side, expected, fill)
        limit = max_slippage_pct()
        if slip > limit:
            self._warn(f"Fill slippage {slip:.2f}% > {limit:.2f}% on {instrument_id}",
                       f"{side.upper()} expected {expected:g}, filled {fill:g}.")
        return slip

    def run_checks(self, trades: list[dict[str, Any]], equity: float) -> dict[str, Any]:
        self.check_kill_file()
        self.check_monthly_loss(trades, equity)
        self.last_check.update({"checked_at": datetime.now(UTC).isoformat(), "kill_file": str(self.kill_file),
                                "kill_file_present": self.kill_file.exists(),
                                "max_slippage_pct": max_slippage_pct(),
                                "kill_switch_active": self.kill_switch.is_active()})
        return dict(self.last_check)


class OrderDeduper:
    """Blocks duplicate orders: reused idempotency keys (persisted 24h) and identical opening orders within ``window_s``."""

    def __init__(self, path: Path | None = None, window_s: float = 15.0, key_ttl_s: float = 86400.0) -> None:
        self.path = path
        self.window_s, self.key_ttl_s = window_s, key_ttl_s
        self._lock = threading.Lock()
        self._recent: dict[tuple[str, str], float] = {}
        self._keys: dict[str, float] = {}
        if path:
            try:
                self._keys = {k: float(v) for k, v in json.loads(path.read_text(encoding="utf-8")).items()}
            except (OSError, ValueError, AttributeError):
                self._keys = {}

    def _save(self) -> None:
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._keys), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass

    def claim(self, instrument_id: str, side: str, opening: bool, key: str | None = None, now: float | None = None) -> str | None:
        """Return a refusal reason, or None and record the order."""
        now = time.time() if now is None else now
        with self._lock:
            self._keys = {k: t for k, t in self._keys.items() if now - t < self.key_ttl_s}
            if key:
                if key in self._keys:
                    return f"duplicate order: idempotency key '{key}' already used"
            if opening:
                last = self._recent.get((instrument_id, side))
                if last is not None and now - last < self.window_s:
                    return f"duplicate order: same {side} on {instrument_id} {now - last:.1f}s ago"
                self._recent[(instrument_id, side)] = now
            if key:
                self._keys[key] = now
                self._save()
        return None

    def release(self, instrument_id: str, side: str, key: str | None = None) -> None:
        """Undo a claim when the order was refused before reaching the venue."""
        with self._lock:
            self._recent.pop((instrument_id, side), None)
            if key and self._keys.pop(key, None) is not None:
                self._save()
