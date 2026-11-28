"""Self-healing health service: keeps every background agent of the bot alive.

Two kinds of things are watched:

* **Components** - long-running asyncio loops (autonomous scanner, trade guardian, research loop,
  feed poller).  They are started *through* the service (``spawn``), report liveness with ``beat``,
  and are restarted automatically when the task died/exited or stopped beating (stalled).
* **Checks** - cheap predicates (websocket adapter dead, quotes frozen, data starvation, ...) with an
  optional async ``heal`` action.

Rules that make it safe to leave running unattended:

* It never gives up: after repeated failures restarts are slowed to ``slow_backoff`` seconds, not stopped.
* It never overrides a deliberate operator control.  Pause / kill-switch / emergency-stop are not
  "faults"; a ``heal=None`` check only raises a (throttled) alert about them.
* Every action is written to ``data/health_events.jsonl`` and (rate-limited) to the alert center.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

OK, DEGRADED, FAILING = "ok", "degraded", "failing"
_RANK = {OK: 0, DEGRADED: 1, FAILING: 2}


@dataclass
class Component:
    name: str
    factory: Callable[[], Awaitable[Any]]
    stale_after: float | None
    critical: bool = True
    task: asyncio.Task[Any] | None = None
    started_at: float = 0.0
    last_beat: float = 0.0
    beats: int = 0
    last_interval: float = 0.0
    max_interval: float = 0.0
    restarts: int = 0
    restart_times: deque[float] = field(default_factory=lambda: deque(maxlen=50))
    last_error: str = ""
    last_restart_reason: str = ""
    next_restart_at: float = 0.0
    state: str = OK


@dataclass
class Check:
    name: str
    check: Callable[[], str | None]
    heal: Callable[[], Awaitable[Any] | Any] | None
    critical: bool = False
    alert_every: float = 1800.0
    problem: str | None = None
    since: float = 0.0
    heals: int = 0
    last_heal_at: float = 0.0
    last_alert_at: float = 0.0
    heal_cooldown: float = 20.0
    grace: float = 0.0


class HealthService:
    def __init__(
        self,
        *,
        events_path: Path | None = Path("data/health_events.jsonl"),
        alert_fn: Callable[..., Any] | None = None,
        time_fn: Callable[[], float] = time.monotonic,
        interval: float = 5.0,
        restart_backoff: float = 1.0,
        slow_backoff: float = 30.0,
        burst_limit: int = 5,
        burst_window: float = 600.0,
    ) -> None:
        self.events_path = events_path
        self.alert_fn = alert_fn
        self.now = time_fn
        self.interval = interval
        self.restart_backoff = restart_backoff
        self.slow_backoff = slow_backoff
        self.burst_limit = burst_limit
        self.burst_window = burst_window
        self.components: dict[str, Component] = {}
        self.checks: dict[str, Check] = {}
        self.events: deque[dict[str, Any]] = deque(maxlen=200)
        self.started_at = self.now()
        self.last_tick = self.started_at
        self.loop_lag_ms = 0.0
        self._pulse = time.monotonic()
        self._pulse_task: asyncio.Task[Any] | None = None
        self.max_loop_lag_ms = 0.0
        self._stopping = False
        self._monitor: asyncio.Task[Any] | None = None
        self._last_alert: dict[str, float] = {}

    # ------------------------------------------------------------------ registration
    def spawn(self, name: str, factory: Callable[[], Awaitable[Any]], *, stale_after: float | None = None,
              critical: bool = True) -> Component:
        """Start `factory()` as a supervised task.  `stale_after` seconds without ``beat`` = stalled."""
        comp = Component(name=name, factory=factory, stale_after=stale_after, critical=critical)
        self.components[name] = comp
        self._start(comp)
        return comp

    def beat(self, name: str) -> None:
        comp = self.components.get(name)
        if comp is None:
            return
        t = self.now()
        if comp.beats:
            comp.last_interval = t - comp.last_beat
            comp.max_interval = max(comp.max_interval, comp.last_interval)
        comp.last_beat = t
        comp.beats += 1

    def add_check(self, name: str, check: Callable[[], str | None],
                  heal: Callable[[], Awaitable[Any] | Any] | None = None, *, critical: bool = False,
                  alert_every: float = 1800.0, heal_cooldown: float = 20.0, grace: float = 0.0) -> Check:
        chk = Check(name=name, check=check, heal=heal, critical=critical, alert_every=alert_every,
                    heal_cooldown=heal_cooldown, grace=grace)
        self.checks[name] = chk
        return chk

    # ------------------------------------------------------------------ events / alerts
    def _event(self, kind: str, component: str, detail: str, severity: str = "info") -> None:
        item = {"time": datetime.now(UTC).isoformat(), "kind": kind, "component": component,
                "detail": detail[:300], "severity": severity}
        self.events.appendleft(item)
        log = logger.error if severity == "critical" else logger.warning if severity == "warning" else logger.info
        log("[Health] %s %s: %s", kind, component, detail)
        if self.events_path is not None:
            try:
                self.events_path.parent.mkdir(parents=True, exist_ok=True)
                with self.events_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(item) + "\n")
            except OSError:
                pass

    def _alert(self, key: str, severity: str, title: str, detail: str, every: float = 300.0) -> None:
        """Rate-limited alert (an unhealthy loop must not spam the bell)."""
        if self.alert_fn is None:
            return
        t = self.now()
        if t - self._last_alert.get(key, -1e12) < every:
            return
        self._last_alert[key] = t
        try:
            self.alert_fn("health", severity, title, detail)
        except Exception:  # noqa: BLE001 - alerting must never break healing
            logger.exception("[Health] alert_fn failed")

    # ------------------------------------------------------------------ component supervision
    def _start(self, comp: Component) -> None:
        t = self.now()
        comp.started_at = comp.last_beat = t
        comp.beats = 0
        comp.task = asyncio.create_task(self._guard(comp), name=f"health:{comp.name}")

    async def _guard(self, comp: Component) -> None:
        """Run the factory; record the reason when it crashes so the monitor can restart it."""
        try:
            await comp.factory()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            comp.last_error = f"{type(exc).__name__}: {exc}"
            raise

    async def _stop_task(self, task: asyncio.Task[Any] | None) -> None:
        if task is None or task.done():
            return
        task.cancel()
        await asyncio.wait({task}, timeout=5.0)

    def _problem(self, comp: Component) -> str | None:
        task = comp.task
        if task is None:
            return "not started"
        if task.done():
            if task.cancelled():
                return "task was cancelled"
            exc = task.exception()
            return f"crashed ({type(exc).__name__}: {exc})" if exc else "exited unexpectedly"
        if comp.stale_after is not None:
            age = self.now() - comp.last_beat
            if age > comp.stale_after:
                return f"stalled (no heartbeat for {age:.0f}s, limit {comp.stale_after:.0f}s)"
        return None

    async def _restart(self, comp: Component, reason: str) -> None:
        t = self.now()
        recent = [x for x in comp.restart_times if t - x < self.burst_window]
        in_burst = len(recent) >= self.burst_limit
        wait = self.slow_backoff if in_burst else self.restart_backoff * (2 ** min(len(recent), 4))
        if t < comp.next_restart_at:
            return
        await self._stop_task(comp.task)
        comp.restarts += 1
        comp.restart_times.append(t)
        comp.last_restart_reason = reason
        comp.next_restart_at = t + wait
        self._start(comp)
        sev = "critical" if in_burst else "warning"
        self._event("restart", comp.name, f"{reason}; restarted (#{comp.restarts}"
                    f"{', repeated failures - throttled' if in_burst else ''})", sev)
        title = f"Agent '{comp.name}' recovered" if not in_burst else f"Agent '{comp.name}' keeps failing"
        self._alert(f"restart:{comp.name}:{'burst' if in_burst else 'norm'}", "critical" if in_burst else "warning", title,
                    f"{reason}. Restarted automatically (restart #{comp.restarts}).", every=120.0 if in_burst else 60.0)

    def _comp_state(self, comp: Component) -> str:
        t = self.now()
        recent = [x for x in comp.restart_times if t - x < self.burst_window]
        if len(recent) >= self.burst_limit:
            return FAILING
        if recent and t - recent[-1] < 60.0:
            return DEGRADED
        return OK

    # ------------------------------------------------------------------ checks
    async def _run_check(self, chk: Check) -> None:
        try:
            problem = chk.check()
        except Exception as exc:  # noqa: BLE001 - a broken check is itself a finding, not a crash
            problem = f"check raised {type(exc).__name__}: {exc}"
        t = self.now()
        if problem is None:
            if chk.problem is not None:
                self._event("recovered", chk.name, f"was: {chk.problem}")
            chk.problem = None
            return
        if chk.problem is None:
            chk.since = t
            self._event("problem", chk.name, problem, "critical" if chk.critical else "warning")
        chk.problem = problem
        if chk.heal is not None and t - chk.last_heal_at >= chk.heal_cooldown:
            chk.last_heal_at = t
            chk.heals += 1
            try:
                res = chk.heal()
                if inspect.isawaitable(res):
                    await asyncio.wait_for(res, timeout=30.0)
                self._event("heal", chk.name, f"healing action run for: {problem}", "warning")
                self._alert(f"heal:{chk.name}", "warning", f"Self-heal: {chk.name}", f"{problem}. Healing action executed.",
                            every=300.0)
            except Exception as exc:  # noqa: BLE001
                self._event("heal_failed", chk.name, f"{type(exc).__name__}: {exc}", "critical")
                self._alert(f"healfail:{chk.name}", "critical", f"Self-heal FAILED: {chk.name}",
                            f"{problem}. Healing raised {type(exc).__name__}: {exc}", every=300.0)
        elif chk.heal is None and t - chk.since >= chk.grace:
            self._alert(f"check:{chk.name}", "warning", f"Attention: {chk.name}", problem, every=chk.alert_every)

    # ------------------------------------------------------------------ main loop
    async def tick(self) -> None:
        """One monitoring pass (public so tests can drive it deterministically)."""
        self.last_tick = self.now()
        for comp in list(self.components.values()):
            problem = self._problem(comp)
            if problem and not self._stopping:
                await self._restart(comp, problem)
            comp.state = self._comp_state(comp)
        for chk in list(self.checks.values()):
            await self._run_check(chk)

    async def monitor_loop(self) -> None:
        logger.info("[Health] monitor started (%d components, %d checks).", len(self.components), len(self.checks))
        while True:
            t0 = time.monotonic()
            try:
                await asyncio.sleep(self.interval)
                lag = (time.monotonic() - t0 - self.interval) * 1000.0
                self.loop_lag_ms = max(0.0, lag)
                self.max_loop_lag_ms = max(self.max_loop_lag_ms, self.loop_lag_ms)
                if self.loop_lag_ms > 3000:
                    self._event("loop_lag", "event_loop", f"event loop was blocked for ~{self.loop_lag_ms / 1000:.1f}s",
                                "warning")
                    self._alert("loop_lag", "warning", "Event loop was blocked",
                                f"The server stalled ~{self.loop_lag_ms / 1000:.1f}s (a blocking call somewhere).", every=600.0)
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - the monitor itself must never die
                logger.error("[Health] monitor tick failed: %s", exc)
                await asyncio.sleep(1.0)

    async def _pulse_loop(self) -> None:
        while True:
            self._pulse = time.monotonic()
            await asyncio.sleep(0.5)

    def _stall_sampler(self, loop_thread_id: int, path: Path) -> None:
        """Daemon thread: while the event loop is frozen, record WHERE it is stuck (stack of the loop thread)."""
        import sys
        import traceback

        last_dump = 0.0
        while not self._stopping:
            time.sleep(1.0)
            stale = time.monotonic() - self._pulse
            if stale > 2.0 and time.monotonic() - last_dump > 2.0:
                last_dump = time.monotonic()
                frame = sys._current_frames().get(loop_thread_id)
                if frame is None:
                    continue
                try:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    with open(path, "a", encoding="utf-8") as fh:
                        fh.write(f"--- {datetime.now(UTC).isoformat()} loop stalled {stale:.1f}s ---\n")
                        fh.write("".join(traceback.format_stack(frame)[-14:]) + "\n")
                except OSError:
                    pass

    def start_monitor(self) -> asyncio.Task[Any]:
        import threading

        self._pulse = time.monotonic()
        self._pulse_task = asyncio.create_task(self._pulse_loop(), name="health:pulse")
        threading.Thread(target=self._stall_sampler, args=(threading.get_ident(), Path("data/loop_stalls.log")),
                         daemon=True, name="health-stall-sampler").start()
        self._monitor = asyncio.create_task(self.monitor_loop(), name="health:monitor")
        return self._monitor

    async def shutdown(self) -> None:
        self._stopping = True
        tasks = [c.task for c in self.components.values()] + [self._monitor, self._pulse_task]
        for t in tasks:
            if t is not None and not t.done():
                t.cancel()
        for t in tasks:
            if t is not None:
                try:
                    await t
                except BaseException:  # noqa: BLE001
                    pass

    # ------------------------------------------------------------------ reporting
    def overall(self) -> str:
        worst = OK
        for comp in self.components.values():
            st = comp.state
            if self._problem(comp):
                st = FAILING if comp.critical else DEGRADED
            if _RANK[st] > _RANK[worst]:
                worst = st
        for chk in self.checks.values():
            if chk.problem:
                st = FAILING if chk.critical else DEGRADED
                if _RANK[st] > _RANK[worst]:
                    worst = st
        return worst

    def live(self) -> dict[str, Any]:
        """Tiny payload for the external watchdog: is the loop itself responsive?"""
        t = self.now()
        auto = self.components.get("autonomous_daemon")
        return {"ok": True, "monitor_age_s": round(t - self.last_tick, 1),
                "autonomous_age_s": round(t - auto.last_beat, 1) if auto else None,
                "status": self.overall()}

    def snapshot(self) -> dict[str, Any]:
        t = self.now()
        comps = []
        for c in self.components.values():
            prob = self._problem(c)
            comps.append({
                "name": c.name, "state": FAILING if prob and c.critical else DEGRADED if prob else c.state,
                "running": bool(c.task and not c.task.done()), "problem": prob,
                "heartbeat_age_s": round(t - c.last_beat, 1), "stale_after_s": c.stale_after,
                "beats": c.beats, "cycle_s": round(c.last_interval, 2), "max_cycle_s": round(c.max_interval, 2),
                "restarts": c.restarts, "last_restart_reason": c.last_restart_reason, "last_error": c.last_error,
                "uptime_s": round(t - c.started_at, 0),
            })
        checks = [{"name": k.name, "problem": k.problem, "heals": k.heals, "critical": k.critical,
                   "since_s": round(t - k.since, 0) if k.problem else None, "auto_heal": k.heal is not None}
                  for k in self.checks.values()]
        return {"status": self.overall(), "uptime_s": round(t - self.started_at, 0),
                "loop_lag_ms": round(self.loop_lag_ms, 1), "max_loop_lag_ms": round(self.max_loop_lag_ms, 1),
                "components": comps, "checks": checks, "events": list(self.events)[:40],
                "restarts_total": sum(c.restarts for c in self.components.values()),
                "heals_total": sum(k.heals for k in self.checks.values())}


# ---------------------------------------------------------------------- feed supervision
def attach_feed_checks(svc: HealthService, fm: Any, quote_stale_after: float = 45.0) -> None:
    """Watch every websocket adapter and the context poller of a MarketFeedManager and heal them."""
    from trading_platform.common.models import utc_now

    adapters = {"binance_ws": fm.binance_ws, "coinbase_ws": fm.coinbase_ws, "bybit_ws": fm.bybit_ws,
                "bitfinex_ws": fm.bitfinex_ws, "gateio_ws": fm.gateio_ws}

    async def restart_adapter(ad: Any) -> None:
        refresh_fn = getattr(ad, "refresh_quotes_via_rest", None)
        if callable(refresh_fn):
            try:
                await refresh_fn()
            except Exception:  # noqa: BLE001
                pass
        try:
            await ad.stop()
        except Exception:  # noqa: BLE001 - a dead task re-raises its old error on await
            pass
        await ad.start()

    for name, ad in adapters.items():
        def check(ad: Any = ad) -> str | None:
            if not getattr(ad, "_is_running", False):
                return None  # deliberately stopped
            task = getattr(ad, "_connection_task", None)
            if task is None or task.done():
                return "websocket connection task is dead"
            return None

        svc.add_check(f"feed:{name}", check, lambda ad=ad: restart_adapter(ad), heal_cooldown=15.0)

    def quotes_frozen() -> str | None:
        ws = adapters["binance_ws"]
        if not getattr(ws, "_is_running", False):
            return None
        quotes = list(getattr(ws, "latest_quotes", {}).values())
        if not quotes:
            return "no quotes received from Binance" if svc.now() - svc.started_at > 120 else None
        newest = min((utc_now() - q.received_at).total_seconds() for q in quotes)
        return f"Binance quotes frozen for {newest:.0f}s" if newest > quote_stale_after else None

    svc.add_check("feed:binance_quotes", quotes_frozen, lambda: restart_adapter(adapters["binance_ws"]),
                  critical=True, heal_cooldown=25.0)

    def poller_dead() -> str | None:
        task = getattr(fm, "_polling_task", None)
        return "context poller task is dead" if task is None or task.done() else None

    def revive_poller() -> None:
        fm._polling_task = asyncio.create_task(fm._periodic_context_polling())

    svc.add_check("feed:context_poller", poller_dead, revive_poller, heal_cooldown=15.0)
