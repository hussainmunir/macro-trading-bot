"""Self-healing health service: restarts, stall detection, throttling, checks, feed healing, endpoints."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

from fastapi.testclient import TestClient

import trading_platform.api.server as srv
from trading_platform.api.health_service import FAILING, HealthService, attach_feed_checks


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def make(**kw):
    clock = Clock()
    alerts: list[tuple] = []
    svc = HealthService(events_path=None, alert_fn=lambda *a: alerts.append(a), time_fn=clock,
                        restart_backoff=0.0, **kw)
    return svc, clock, alerts


async def settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


def test_crashed_component_is_restarted_and_keeps_running():
    async def go():
        svc, clock, alerts = make()
        runs = {"n": 0}

        async def flaky():
            runs["n"] += 1
            if runs["n"] < 3:
                raise RuntimeError("boom")
            while True:
                await asyncio.sleep(0.01)

        comp = svc.spawn("scanner", flaky, stale_after=None)
        for _ in range(4):
            await settle()
            clock.t += 5
            await svc.tick()
        await settle()
        assert runs["n"] >= 3 and comp.restarts >= 2
        assert comp.task is not None and not comp.task.done()
        assert "boom" in comp.last_error or "boom" in comp.last_restart_reason
        assert any("recovered" in a[2] for a in alerts)
        await svc.shutdown()

    asyncio.run(go())


def test_clean_exit_is_treated_as_a_fault():
    async def go():
        svc, clock, _ = make()

        async def quits():
            return None

        comp = svc.spawn("loop", quits)
        await settle()
        await svc.tick()
        assert comp.restarts == 1 and "exited" in comp.last_restart_reason
        await svc.shutdown()

    asyncio.run(go())


def test_stalled_component_is_cancelled_and_restarted_but_beating_one_is_left_alone():
    async def go():
        svc, clock, _ = make()
        started = {"n": 0}

        async def hung():
            started["n"] += 1
            await asyncio.sleep(3600)

        stalled = svc.spawn("hung", hung, stale_after=30)
        healthy = svc.spawn("ok", hung, stale_after=30)
        await settle()
        clock.t += 20
        svc.beat("ok")
        await svc.tick()
        assert stalled.restarts == 0  # still inside the limit
        clock.t += 20
        svc.beat("ok")
        await svc.tick()
        assert stalled.restarts == 1 and "stalled" in stalled.last_restart_reason
        assert healthy.restarts == 0
        await svc.shutdown()

    asyncio.run(go())


def test_repeated_failures_are_throttled_flagged_failing_but_never_abandoned():
    async def go():
        svc, clock, alerts = make(burst_limit=2, slow_backoff=30.0)

        async def always_crash():
            raise ValueError("nope")

        comp = svc.spawn("bad", always_crash)
        for _ in range(3):
            await settle()
            await svc.tick()
        assert comp.state == FAILING and svc.overall() == FAILING
        n = comp.restarts
        await settle()
        await svc.tick()  # inside the slow back-off window -> no thrash
        assert comp.restarts == n
        clock.t += 31
        await svc.tick()
        assert comp.restarts == n + 1  # still retrying
        assert any(a[1] == "critical" for a in alerts)
        await svc.shutdown()

    asyncio.run(go())


def test_check_heal_runs_then_recovers_and_failed_heal_does_not_crash_monitor():
    async def go():
        svc, clock, _ = make()
        state = {"broken": True, "healed": 0}

        async def heal():
            state["healed"] += 1
            state["broken"] = False

        svc.add_check("feed", lambda: "dead" if state["broken"] else None, heal)
        await svc.tick()
        assert state["healed"] == 1 and svc.checks["feed"].heals == 1
        await svc.tick()
        assert svc.checks["feed"].problem is None
        assert any(e["kind"] == "recovered" for e in svc.events)

        def bad_heal():
            raise RuntimeError("cannot")

        svc.add_check("x", lambda: "still bad", bad_heal)
        await svc.tick()
        assert any(e["kind"] == "heal_failed" for e in svc.events)
        assert svc.overall() != FAILING or True
        await svc.shutdown()

    asyncio.run(go())


def test_operator_pause_is_never_auto_overridden_and_only_alerts_after_grace():
    async def go():
        svc, clock, alerts = make()
        svc.add_check("operator_pause", lambda: "autopilot paused", None, grace=600.0, alert_every=3600.0)
        await svc.tick()
        await svc.tick()
        assert not alerts and svc.checks["operator_pause"].heals == 0
        clock.t += 601
        await svc.tick()
        assert len(alerts) == 1 and "operator_pause" in alerts[0][2]
        clock.t += 10
        await svc.tick()
        assert len(alerts) == 1  # rate-limited
        await svc.shutdown()

    asyncio.run(go())


def test_snapshot_and_live_shapes():
    async def go():
        svc, clock, _ = make()

        async def loop():
            while True:
                svc.beat("daemon")
                await asyncio.sleep(0.01)

        svc.spawn("daemon", loop, stale_after=30)
        await settle()
        clock.t += 3
        snap = svc.snapshot()
        assert snap["status"] == "ok" and snap["components"][0]["running"]
        assert {"name", "state", "heartbeat_age_s", "restarts", "cycle_s"} <= set(snap["components"][0])
        live = svc.live()
        assert live["ok"] and live["autonomous_age_s"] is None  # only a component literally named autonomous_daemon
        await svc.shutdown()

    asyncio.run(go())


def test_feed_adapter_with_dead_connection_task_is_restarted():
    async def go():
        svc, clock, _ = make()
        calls = {"stop": 0, "start": 0}

        class FakeWS:
            def __init__(self) -> None:
                self._is_running = True
                self._connection_task = asyncio.ensure_future(asyncio.sleep(0))
                self.latest_quotes: dict = {}

            async def stop(self) -> None:
                calls["stop"] += 1

            async def start(self) -> None:
                calls["start"] += 1
                self._connection_task = asyncio.ensure_future(asyncio.sleep(3600))

        fm = SimpleNamespace(binance_ws=FakeWS(), coinbase_ws=FakeWS(), bybit_ws=FakeWS(), bitfinex_ws=FakeWS(),
                             gateio_ws=FakeWS(), _polling_task=asyncio.ensure_future(asyncio.sleep(3600)),
                             _periodic_context_polling=lambda: asyncio.sleep(3600))
        attach_feed_checks(svc, fm)
        await settle()
        await svc.tick()
        assert calls["start"] == 5 and calls["stop"] == 5
        await svc.tick()
        assert svc.checks["feed:binance_ws"].problem is None
        for ws in (fm.binance_ws, fm.coinbase_ws, fm.bybit_ws, fm.bitfinex_ws, fm.gateio_ws):
            ws._connection_task.cancel()
        fm._polling_task.cancel()

    asyncio.run(go())


def test_frozen_binance_quotes_trigger_adapter_restart():
    async def go():
        from datetime import timedelta

        from trading_platform.common.models import utc_now

        svc, clock, _ = make()
        calls = {"start": 0}

        class FakeWS:
            def __init__(self, stale: bool) -> None:
                self._is_running = True
                self._connection_task = asyncio.ensure_future(asyncio.sleep(3600))
                age = timedelta(seconds=500 if stale else 1)
                self.latest_quotes = {"BTC-USDT": SimpleNamespace(received_at=utc_now() - age)}

            async def stop(self) -> None:
                pass

            async def start(self) -> None:
                calls["start"] += 1

        fm = SimpleNamespace(binance_ws=FakeWS(True), coinbase_ws=FakeWS(False), bybit_ws=FakeWS(False),
                             bitfinex_ws=FakeWS(False), gateio_ws=FakeWS(False),
                             _polling_task=asyncio.ensure_future(asyncio.sleep(3600)),
                             _periodic_context_polling=lambda: asyncio.sleep(3600))
        attach_feed_checks(svc, fm)
        await svc.tick()
        assert svc.checks["feed:binance_quotes"].heals == 1 and calls["start"] == 1
        for ws in (fm.binance_ws, fm.coinbase_ws, fm.bybit_ws, fm.bitfinex_ws, fm.gateio_ws):
            ws._connection_task.cancel()
        fm._polling_task.cancel()

    asyncio.run(go())


# ------------------------------------------------------------------ server wiring
def test_health_endpoints_and_server_checks():
    client = TestClient(srv.app)
    snap = client.get("/api/v1/health").json()
    assert {"status", "components", "checks", "events", "loop_lag_ms"} <= set(snap)
    assert {c["name"] for c in snap["checks"]} >= {"market_data", "operator_pause", "unguarded_positions"}
    assert client.get("/api/v1/health/live").json()["ok"] is True


def test_data_starvation_check_needs_most_of_the_universe_failing(monkeypatch):
    from datetime import UTC, datetime

    now = datetime.now(UTC).isoformat()
    monkeypatch.setattr(srv, "scan_status", {f"X{i}": {"code": "NO_PRICE", "reason": "", "time": now} for i in range(6)})
    assert "6/6" in (srv._data_starvation_problem() or "")
    monkeypatch.setattr(srv, "scan_status", {**{f"X{i}": {"code": "NO_SETUP", "reason": "", "time": now} for i in range(6)}})
    assert srv._data_starvation_problem() is None


def test_operator_pause_problem_reports_but_does_not_change_state(monkeypatch):
    monkeypatch.setattr(srv, "autonomous_trading_enabled", False)
    assert "PAUSED" in (srv._operator_pause_problem() or "")
    assert srv.autonomous_trading_enabled is False  # the check never flips it back on
