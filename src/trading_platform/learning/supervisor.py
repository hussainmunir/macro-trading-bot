"""Live self-learning & monitoring supervisor.

Learns only from clean live trade outcomes (in R multiples), gates setups with
statistically conservative rules, and guards portfolio-level risk. Deterministic,
pure Python, persistent (atomic JSON) and auditable (JSONL event log).
"""

from __future__ import annotations

import json
import math
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from trading_platform.common.models import utc_now

Z80 = 0.8416  # one-sided 80% normal quantile
PRIOR_WEIGHT = 10.0
EWMA_ALPHA = 1.0 - 0.5 ** (1.0 / 30.0)
WINDOW = 50
MIN_N_GATE = 8
MIN_N_DRIFT = 20
MIN_N_STRONG = 20
EXPLORATION_N = 8
LOSS_STREAK = 3
LOSS_STREAK_COOLDOWN = timedelta(minutes=30)
BASE_COOLDOWN_H = 6.0
MAX_COOLDOWN_H = 72.0
PROBATION_TRADES = 8
PROBATION_SIZE = 0.35
EXPLORATION_SIZE = 0.5
MAX_SIZE = 1.25
PH_DELTA = 0.05
PH_LAMBDA = 5.0
PORTFOLIO_LOSS_STREAK = 5
PORTFOLIO_PAUSE = timedelta(minutes=45)
MAX_SAME_DIRECTION = 4
MAX_SAME_CLASS_DIRECTION = 3
DD_SIZE_CUT = 0.03
TUNE_EVERY = 25
PARAM_DECAY_HALF_LIFE_H = 24.0  # tuned params relax toward DEFAULT_PARAMS with this half-life
EVENTS_MAX_LINES = 6000
EVENTS_KEEP_LINES = 5000

DEFAULT_PARAMS: dict[str, float] = {
    "min_conviction_percent": 65.0,
    "risk_per_trade_pct": 1.0,
    "reward_risk_target": 1.8,
}
PARAM_BOUNDS: dict[str, tuple[float, float]] = {
    "min_conviction_percent": (58.0, 80.0),
    "risk_per_trade_pct": (0.25, 1.0),
    "reward_risk_target": (1.8, 3.0),
}


@dataclass
class TradeOutcome:
    trade_id: str
    instrument_id: str
    asset_class: str
    setup: str
    regime: str
    direction: str
    net_pnl: float
    r_multiple: float
    fees: float
    hold_seconds: float
    exit_reason: str
    closed_at: datetime
    entry_features: dict[str, float] = field(default_factory=dict)


@dataclass
class EntryDecision:
    allowed: bool
    size_multiplier: float
    reason: str


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _new_stats() -> dict[str, Any]:
    return {
        "n": 0, "wins": 0, "sum_r": 0.0, "sum_r2": 0.0, "net_pnl": 0.0, "ewma_r": 0.0,
        "last_r": [], "consecutive_losses": 0, "last_trade_at": None,
    }


def mean_r_bounds(stats: dict[str, Any]) -> tuple[float, float, float]:
    """Returns (mean, one-sided 80% lower bound, one-sided 80% upper bound) of R."""
    n = int(stats["n"])
    if n == 0:
        return 0.0, -math.inf, math.inf
    mean = stats["sum_r"] / n
    if n < 2:
        return mean, -math.inf, math.inf
    var = max(0.0, (stats["sum_r2"] - n * mean * mean) / (n - 1))
    half = Z80 * math.sqrt(var / n)
    return mean, mean - half, mean + half


def window_bounds(values: list[float]) -> tuple[float, float, float]:
    return mean_r_bounds({"n": len(values), "sum_r": sum(values), "sum_r2": sum(v * v for v in values)})


def page_hinkley_down(values: list[float], delta: float = PH_DELTA, lam: float = PH_LAMBDA) -> bool:
    """Page-Hinkley test for a downward shift in the mean of R."""
    if len(values) < MIN_N_DRIFT:
        return False
    total, cum, peak = 0.0, 0.0, 0.0
    for i, x in enumerate(values, start=1):
        total += x
        cum += x - total / i + delta
        peak = max(peak, cum)
        if peak - cum > lam:
            return True
    return False


class LiveLearningSupervisor:
    def __init__(
        self,
        state_path: Path = Path("data/supervisor_state.json"),
        events_path: Path = Path("data/supervisor_events.jsonl"),
        now_fn: Callable[[], datetime] = utc_now,
    ) -> None:
        self.state_path = Path(state_path)
        self.events_path = Path(events_path)
        self.now_fn = now_fn
        self._lock = threading.Lock()
        self._recent: list[dict[str, Any]] = []
        self.state: dict[str, Any] = self._load()

    # ------------------------------------------------------------ persistence
    @staticmethod
    def _fresh() -> dict[str, Any]:
        return {
            "version": 1,
            "seen_trade_ids": [],
            "stats": {},
            "gates": {},
            "drift_alarms": {},
            "portfolio": {
                "consecutive_losses": 0, "pause_until": None, "equity_peak": None,
                "drawdown_pct": 0.0, "recent_r": [], "n": 0,
            },
            "params": dict(DEFAULT_PARAMS),
            "last_tune_n": 0,
            "last_tune_at": None,
        }

    def _load(self) -> dict[str, Any]:
        fresh = self._fresh()
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict) or raw.get("version") != 1:
                return fresh
            for k, v in fresh.items():
                raw.setdefault(k, v)
            for k, v in fresh["portfolio"].items():
                raw["portfolio"].setdefault(k, v)
            self._backfill_pooled(raw)
            return raw
        except (OSError, ValueError, TypeError, AttributeError):
            return fresh

    @staticmethod
    def _backfill_pooled(state: dict[str, Any]) -> None:
        """One-time: build the across-regime `setup_all::<setup>` records from the per-regime ones."""
        stats = state.get("stats")
        if not isinstance(stats, dict) or any(k.startswith("setup_all::") for k in stats):
            return
        for key, st in list(stats.items()):
            parts = key.split("::")
            if len(parts) != 3 or parts[0] != "setup" or not isinstance(st, dict) or not st.get("n"):
                continue
            pooled = stats.setdefault(f"setup_all::{parts[1]}", _new_stats())
            for f in ("n", "wins", "sum_r", "sum_r2", "net_pnl"):
                pooled[f] += st.get(f, 0)
            if (st.get("last_trade_at") or "") > (pooled["last_trade_at"] or ""):
                pooled["last_trade_at"] = st["last_trade_at"]
                pooled["ewma_r"] = st.get("ewma_r", 0.0)

    def _save(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(self.state_path.suffix + ".tmp")
        tmp.write_text(json.dumps(self.state, indent=2, default=str), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def _event(self, kind: str, **payload: Any) -> None:
        evt = {"ts": self.now_fn().isoformat(), "event": kind, **payload}
        self._recent = (self._recent + [evt])[-200:]
        try:
            self.events_path.parent.mkdir(parents=True, exist_ok=True)
            with self.events_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(evt, default=str) + "\n")
            lines = self.events_path.read_text(encoding="utf-8").splitlines()
            if len(lines) > EVENTS_MAX_LINES:
                tmp = self.events_path.with_suffix(self.events_path.suffix + ".tmp")
                tmp.write_text("\n".join(lines[-EVENTS_KEEP_LINES:]) + "\n", encoding="utf-8")
                os.replace(tmp, self.events_path)
        except OSError:
            pass

    # --------------------------------------------------------------- learning
    @staticmethod
    def _update(stats: dict[str, Any], r: float, pnl: float, ts: str) -> None:
        stats["n"] += 1
        stats["wins"] += 1 if pnl > 0 else 0
        stats["sum_r"] += r
        stats["sum_r2"] += r * r
        stats["net_pnl"] += pnl
        stats["ewma_r"] = r if stats["n"] == 1 else EWMA_ALPHA * r + (1 - EWMA_ALPHA) * stats["ewma_r"]
        stats["last_r"] = (stats["last_r"] + [r])[-WINDOW:]
        stats["consecutive_losses"] = stats["consecutive_losses"] + 1 if pnl <= 0 else 0
        stats["last_trade_at"] = ts

    def _gate(self, key: str) -> dict[str, Any]:
        return self.state["gates"].setdefault(
            key, {"status": "active", "until": None, "reason": "", "disable_count": 0, "probation_r": []}
        )

    def _disable(self, key: str, reason: str, evidence: dict[str, Any]) -> None:
        g = self._gate(key)
        hours = min(MAX_COOLDOWN_H, BASE_COOLDOWN_H * 2 ** g["disable_count"])
        g.update(status="disabled", reason=reason, probation_r=[],
                 until=(self.now_fn() + timedelta(hours=hours)).isoformat())
        g["disable_count"] += 1
        self.state["stats"][key] = _new_stats()  # require fresh evidence after a disable
        self._event("setup_disabled", key=key, reason=reason, cooldown_hours=hours, evidence=evidence)

    def _refresh_gate(self, key: str) -> dict[str, Any]:
        g = self._gate(key)
        if g["status"] in ("disabled", "cooldown") and g["until"]:
            if self.now_fn() >= datetime.fromisoformat(g["until"]):
                new_status = "probation" if g["status"] == "disabled" else "active"
                g.update(status=new_status, until=None, probation_r=[])
                self._event("gate_released", key=key, new_status=new_status)
        return g

    def _assess_key(self, key: str, r: float) -> None:
        stats = self.state["stats"][key]
        g = self._refresh_gate(key)
        if g["status"] == "probation":
            g["probation_r"].append(r)
            if len(g["probation_r"]) >= PROBATION_TRADES:
                mean_p = sum(g["probation_r"]) / len(g["probation_r"])
                if mean_p > 0:
                    g.update(status="active", reason="", probation_r=[], disable_count=0)
                    self.state["drift_alarms"].pop(key, None)
                    self._event("setup_restored", key=key, probation_mean_r=mean_p)
                else:
                    self._disable(key, "probation_failed", {"probation_mean_r": mean_p})
            return
        if g["status"] != "active":
            return
        mean, _, upper = mean_r_bounds(stats)
        if stats["n"] >= MIN_N_GATE and upper < 0:
            self._disable(key, "negative_expectancy", {"n": stats["n"], "mean_r": mean, "ucb80": upper})
            return
        if page_hinkley_down(stats["last_r"]):
            self.state["drift_alarms"][key] = {"at": self.now_fn().isoformat(), "ewma_r": stats["ewma_r"]}
            self._disable(key, "drift_alarm", {"n": stats["n"], "ewma_r": stats["ewma_r"]})
            return
        if stats["consecutive_losses"] >= LOSS_STREAK:
            g.update(status="cooldown", reason="loss_streak",
                     until=(self.now_fn() + LOSS_STREAK_COOLDOWN).isoformat())
            stats["consecutive_losses"] = 0
            self._event("setup_cooldown", key=key, reason="loss_streak", minutes=30)

    def record_trade(self, outcome: TradeOutcome) -> None:
        """Record a clean LIVE trade outcome. Idempotent on trade_id."""
        with self._lock:
            if outcome.trade_id in self.state["seen_trade_ids"]:
                return
            self.state["seen_trade_ids"] = (self.state["seen_trade_ids"] + [outcome.trade_id])[-20000:]
            r, pnl = float(outcome.r_multiple), float(outcome.net_pnl)
            ts = outcome.closed_at.isoformat()
            setup_key = f"setup::{outcome.setup}::{outcome.regime}"
            # Same setup pooled across regimes: a setup that loses a little in each of three regimes
            # never reached MIN_N_GATE on any single key and kept trading (TrendContinuation, 2026-11-16).
            pooled_key = f"setup_all::{outcome.setup}"
            inst_key = f"instrument::{outcome.instrument_id}"
            class_key = f"asset_class::{outcome.asset_class}"
            for key in (setup_key, pooled_key, inst_key, class_key):
                self._update(self.state["stats"].setdefault(key, _new_stats()), r, pnl, ts)
            for key in (setup_key, pooled_key, inst_key):
                self._assess_key(key, r)
            pf = self.state["portfolio"]
            pf["n"] += 1
            pf["recent_r"] = (pf["recent_r"] + [r])[-WINDOW:]
            pf["consecutive_losses"] = pf["consecutive_losses"] + 1 if pnl <= 0 else 0
            if pf["consecutive_losses"] >= PORTFOLIO_LOSS_STREAK:
                pf["pause_until"] = (self.now_fn() + PORTFOLIO_PAUSE).isoformat()
                pf["consecutive_losses"] = 0
                self._event("portfolio_paused", reason="loss_streak", minutes=45)
            self._event("trade_recorded", trade_id=outcome.trade_id, key=setup_key, r=r, net_pnl=pnl,
                        fees=outcome.fees, exit_reason=outcome.exit_reason)
            self._tune()
            self._save()

    def _decayed_params(self) -> dict[str, float]:
        """Stored params relaxed toward DEFAULT_PARAMS by time since the last tune.

        Prevents a tightened state from locking itself in when strict settings stop entries.
        """
        params = {k: float(v) for k, v in self.state["params"].items()}
        last = self.state.get("last_tune_at")
        if not last:
            return params
        try:
            hours = max(0.0, (self.now_fn() - datetime.fromisoformat(last)).total_seconds() / 3600.0)
        except (TypeError, ValueError):
            return params
        w = 0.5 ** (hours / PARAM_DECAY_HALF_LIFE_H)
        for k, d in DEFAULT_PARAMS.items():
            if k in params:
                params[k] = round(d + (params[k] - d) * w, 4)
        return params

    def _tune(self) -> None:
        pf = self.state["portfolio"]
        if pf["n"] < 30 or pf["n"] - self.state["last_tune_n"] < TUNE_EVERY:
            return
        mean, lower, upper = window_bounds(pf["recent_r"])
        params = self._decayed_params()
        self.state["params"] = params
        self.state["last_tune_at"] = self.now_fn().isoformat()
        before = dict(params)
        # Tighten only on statistically negative expectancy (80% upper bound < 0).
        if upper < 0:
            params["min_conviction_percent"] = min(80.0, params["min_conviction_percent"] + 2)
            params["reward_risk_target"] = min(3.0, round(params["reward_risk_target"] + 0.2, 4))
        elif lower > 0.1:
            params["min_conviction_percent"] = max(58.0, params["min_conviction_percent"] - 1)
            params["reward_risk_target"] = max(1.8, round(params["reward_risk_target"] - 0.1, 4))
        if params != before:
            self.state["last_tune_n"] = pf["n"]
            self._event("params_tuned", before=before, after=dict(params),
                        evidence={"n": pf["n"], "rolling_mean_r": mean, "rolling_lcb80": lower,
                                  "rolling_ucb80": upper})

    # -------------------------------------------------------------- decisions
    def evaluate_entry(
        self, setup: str, regime: str, instrument_id: str, direction: str, asset_class: str,
        check_instrument: bool = True,
    ) -> EntryDecision:
        """check_instrument=False skips the per-coin gate: a strategy on another timeframe (the daily swing
        lane) must not be blocked because intraday setups lost on that coin; its own setup keys still apply."""
        with self._lock:
            size, reasons = 1.0, []
            setup_key = f"setup::{setup}::{regime}"
            keys = [setup_key, f"setup_all::{setup}"] + ([f"instrument::{instrument_id}"] if check_instrument else [])
            for key in keys:
                g = self._refresh_gate(key)
                if g["status"] in ("disabled", "cooldown"):
                    return EntryDecision(False, 0.0, f"{key} {g['status']} ({g['reason']}) until {g['until']}")
                if g["status"] == "probation":
                    size = min(size, PROBATION_SIZE)
                    reasons.append(f"{key} probation")
            stats = self.state["stats"].get(setup_key) or _new_stats()
            if stats["n"] < EXPLORATION_N and size > EXPLORATION_SIZE:
                size = EXPLORATION_SIZE
                reasons.append(f"exploration n={stats['n']}")
            elif not reasons and stats["n"] >= MIN_N_STRONG:
                _, lower, _ = mean_r_bounds(stats)
                if lower > 0.15:
                    size = min(MAX_SIZE, 1.0 + (lower - 0.15))
                    reasons.append(f"strong edge lcb80={lower:.2f}")
            return EntryDecision(True, round(size, 4), "; ".join(reasons) or "ok")

    def portfolio_guard(
        self,
        equity: float,
        day_start_equity: float,
        open_positions: list[dict[str, Any]],
        max_daily_loss_usd: float,
        direction: str | None = None,
        asset_class: str | None = None,
        max_drawdown_percent: float | None = None,
        unlimited_slots: bool = False,
    ) -> EntryDecision:
        """Portfolio-level gate. Pass the candidate's direction/asset_class to apply exposure caps."""
        with self._lock:
            pf = self.state["portfolio"]
            peak = max(float(pf["equity_peak"] or equity), equity)
            pf["equity_peak"] = peak
            pf["drawdown_pct"] = (peak - equity) / peak if peak > 0 else 0.0
            # Never pause (user, Dec 3 2026): daily loss, drawdown and loss streaks cut size to 0.5x, never block.
            if day_start_equity - equity >= max_daily_loss_usd:
                return EntryDecision(True, 0.5, "daily_loss_limit (advisory: half size)")
            if max_drawdown_percent is not None and pf["drawdown_pct"] >= max_drawdown_percent / 100.0:
                return EntryDecision(True, 0.5, f"max_drawdown_breached {pf['drawdown_pct']:.2%} (advisory: half size)")
            if pf["pause_until"] and self.now_fn() < datetime.fromisoformat(pf["pause_until"]):
                return EntryDecision(True, 0.5, f"loss_streak (advisory: half size) until {pf['pause_until']}")
            if direction and not unlimited_slots:
                d = direction.upper()
                same = [p for p in open_positions if str(p.get("direction", "")).upper() == d]
                if len(same) + 1 > MAX_SAME_DIRECTION:
                    return EntryDecision(False, 0.0, "max_same_direction")
                same_class = sum(1 for p in same if p.get("asset_class") == asset_class)
                if asset_class and same_class + 1 > MAX_SAME_CLASS_DIRECTION:
                    return EntryDecision(False, 0.0, "max_same_class_direction")
            if pf["drawdown_pct"] > DD_SIZE_CUT:
                return EntryDecision(True, 0.5, f"drawdown {pf['drawdown_pct']:.2%}")
            return EntryDecision(True, 1.0, "ok")

    def tuned_parameters(self) -> dict[str, float]:
        with self._lock:
            params = self._decayed_params()
            dd = float(self.state["portfolio"]["drawdown_pct"])
            # risk scales linearly 1.0 -> 0.25 as drawdown goes 0% -> 10%
            params["risk_per_trade_pct"] = 1.0 - 0.75 * _clamp(dd / 0.10, 0.0, 1.0)
            return {k: round(_clamp(float(v), *PARAM_BOUNDS[k]), 4) for k, v in params.items()}

    def recent_events(self, limit: int = 50) -> list[dict[str, Any]]:
        with self._lock:
            if not self._recent:
                try:
                    lines = self.events_path.read_text(encoding="utf-8").splitlines()[-200:]
                    self._recent = [json.loads(x) for x in lines if x.strip()]
                except (OSError, ValueError):
                    self._recent = []
            return list(self._recent[-limit:])

    def snapshot(self) -> dict[str, Any]:
        params = self.tuned_parameters()
        events = self.recent_events(50)
        with self._lock:
            stats_out: dict[str, Any] = {}
            for key, s in self.state["stats"].items():
                mean, lower, upper = mean_r_bounds(s)
                n = s["n"]
                stats_out[key] = {
                    "n": n, "wins": s["wins"], "net_pnl": round(s["net_pnl"], 4),
                    "win_rate_bayes": (s["wins"] + 2) / (n + 4),
                    "expectancy_r_shrunk": s["sum_r"] / (n + PRIOR_WEIGHT),
                    "mean_r": mean,
                    "lcb80": None if math.isinf(lower) else lower,
                    "ucb80": None if math.isinf(upper) else upper,
                    "ewma_r": s["ewma_r"], "consecutive_losses": s["consecutive_losses"],
                    "last_trade_at": s["last_trade_at"],
                }
            return {
                "stats": stats_out,
                "disabled": {k: dict(v) for k, v in self.state["gates"].items() if v["status"] != "active"},
                "drift_alarms": dict(self.state["drift_alarms"]),
                "tuned_parameters": params,
                "portfolio": {k: v for k, v in self.state["portfolio"].items() if k != "recent_r"},
                "trades_seen": len(self.state["seen_trade_ids"]),
                "recent_events": events,
            }


__all__ = ["EntryDecision", "LiveLearningSupervisor", "TradeOutcome"]
