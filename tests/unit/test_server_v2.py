"""v2 server integration tests: real-price gating, net P&L, single learning ingest, supervisor API.

All network fetchers are monkeypatched; all persistence is redirected to tmp_path.
"""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

import trading_platform.api.server as srv
from trading_platform.agents.ai_trade_gate import AITradeDecision
from trading_platform.common.models import Order, OrderState
from trading_platform.learning.supervisor import LiveLearningSupervisor

INST = "BTC-USDT"


@pytest.fixture()
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    prices: dict[str, float | None] = {INST: 50000.0}

    def fake_raw(inst_id: str) -> tuple[float | None, str]:
        p = prices.get(inst_id)
        return (p, "test_feed") if p else (None, "no_live_price")

    monkeypatch.setattr(srv, "_fetch_live_price_raw", fake_raw)
    monkeypatch.setattr(srv, "_fetch_delayed_exit_price", lambda inst_id: None)
    monkeypatch.setattr(srv, "is_instrument_market_open", lambda inst_id, now=None: True)
    monkeypatch.setattr(srv, "TRADES_LEDGER_PATH", tmp_path / "ledger.json")
    monkeypatch.setattr(srv, "POSITIONS_PERSISTENCE_PATH", tmp_path / "positions.json")
    monkeypatch.setattr(srv, "AUDIT_LOG_PATH", tmp_path / "audit.json")
    monkeypatch.setattr(srv.skills_adapter.trade_memory_engine, "persistence_path", tmp_path / "memory.json")
    sup = LiveLearningSupervisor(tmp_path / "sup.json", tmp_path / "sup_events.jsonl")
    monkeypatch.setattr(srv, "supervisor", sup)
    monkeypatch.setattr(srv.kill_switch, "is_active", lambda: False)
    # Fresh dedupe window per test, and safety trips go to a temp kill switch, never the real one.
    from trading_platform.risk.kill_switch import KillSwitch
    from trading_platform.risk.safety_monitor import OrderDeduper, SafetyMonitor
    monkeypatch.setattr(srv, "order_deduper", OrderDeduper(None, window_s=0.0))
    monkeypatch.setattr(srv, "safety_monitor", SafetyMonitor(KillSwitch(tmp_path / "ks.active"), kill_file=tmp_path / "KILL", state_path=None))
    monkeypatch.setattr(srv.discord_notify, "send", lambda *a, **k: False)

    srv._live_price_cache.clear()
    srv._reentry_cooldown_until.clear()
    monkeypatch.setattr(srv.venue_adapter, "positions", {})
    monkeypatch.setattr(srv.venue_adapter, "cash", 1000.0)
    monkeypatch.setattr(srv, "position_entry_history", {})
    monkeypatch.setattr(srv, "active_position_targets", {})
    # daily-trend signals gate intraday entries; never inherit them from another test or the live state
    from trading_platform.learning.trade_postmortem import MistakeMemory
    monkeypatch.setattr(srv, "mistake_memory", MistakeMemory(tmp_path / "mistakes.json", tmp_path / "postmortems.jsonl"))
    monkeypatch.setattr(srv, "_crypto_loss_cooldown", {})
    monkeypatch.setattr(srv._trade_rules, "session_and_daily_loss_block", lambda now, trades: None)  # clock-independent
    monkeypatch.setattr(srv._win_model, "DEFAULT_PATH", tmp_path / "win_model.json")
    monkeypatch.setattr(srv._win_model.evaluate, "__defaults__", (tmp_path / "win_model.json",))
    monkeypatch.setattr(srv, "record_ai_trade_lesson", lambda **k: None)
    monkeypatch.setattr(srv, "_daily_trend_state", {"last_run_date": None, "next_try_after": 0.0, "signals": {}, "ran_at": None, "wait_for_cross": {}})
    srv.trade_pnl_history.clear()
    srv.feed_manager.binance_ws.latest_quotes.pop(INST, None)
    return {"prices": prices, "supervisor": sup, "client": TestClient(srv.app)}


def test_rejected_fill_creates_no_ledger_or_lots(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    async def reject(intent: Any, risk: Any, inst: Any) -> Any:
        order = Order(
            client_order_id=intent.client_order_id, venue="paper", instrument_id=intent.instrument_id,
            side=intent.side, order_type=intent.order_type, quantity=intent.quantity,
            remaining_quantity=intent.quantity, state=OrderState.REJECTED,
            proposal_id=intent.proposal_id, risk_decision_id=intent.risk_decision_id,
        )
        return order

    monkeypatch.setattr(srv.order_manager, "execute_intent", reject)
    res = env["client"].post("/orders", json={"instrument_id": INST, "side": "buy", "amount_usd": 50.0})
    assert res.status_code == 200
    assert res.json()["status"] == "rejected"
    assert srv.position_entry_history.get(INST, []) == []
    assert srv.trade_pnl_history == []


def test_round_trip_pnl_is_net_of_fees_and_recorded_once(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        srv.skills_adapter.trade_memory_engine, "record_completed_trade",
        lambda **kw: calls.append(kw) or True,
    )
    client = env["client"]
    opened = client.post("/orders", json={"instrument_id": INST, "side": "buy", "amount_usd": 100.0})
    assert opened.status_code == 200 and opened.json()["status"] == "executed"
    srv.active_position_targets[INST] = {
        "setup": "DonchianATRBreakoutLong", "regime": "BULLISH_TREND", "direction": "LONG",
        "initial_risk_usd": 1.0, "opened_at": srv.utc_now().isoformat(),
    }
    # Price does not move: a flat round trip must be a LOSS equal to the fees paid.
    closed = client.post("/positions/close", json={"instrument_id": INST, "exit_trigger": "TEST_EXIT"})
    assert closed.json()["status"] == "executed"
    assert len(srv.trade_pnl_history) == 1
    tr = srv.trade_pnl_history[0]
    assert tr["fees_usd"] > 0
    assert tr["realized_pnl"] == pytest.approx(tr["gross_pnl"] - tr["fees_usd"], abs=1e-5)
    assert tr["realized_pnl"] < tr["gross_pnl"]
    assert tr["status"] == "LOSS"
    assert tr["trigger"] == "TEST_EXIT"
    assert tr["code_version"] == "v2-supervisor" and tr["trade_id"]
    assert tr["setup"] == "DonchianATRBreakoutLong"
    # Exactly once into memory (live source) and into the supervisor
    assert len(calls) == 1 and calls[0]["source"] == "live" and calls[0]["trade_id"] == tr["trade_id"]
    snap = env["supervisor"].snapshot()
    assert snap["stats"]["setup::DonchianATRBreakoutLong::BULLISH_TREND"]["n"] == 1
    # Cash reconciles with net P&L
    assert srv.venue_adapter.cash == pytest.approx(1000.0 + tr["realized_pnl"], abs=1e-3)
    # Loss -> 15 minute re-entry cooldown
    assert srv._reentry_cooldown_until[INST] > srv.utc_now()


def test_closed_market_blocks_entry(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(srv, "is_instrument_market_open", lambda inst_id, now=None: False)
    res = env["client"].post("/orders", json={"instrument_id": INST, "side": "buy", "amount_usd": 50.0})
    assert res.status_code == 409
    assert srv.venue_adapter.positions == {}


def test_no_live_price_blocks_entry_and_cycle_skips(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    env["prices"][INST] = None
    res = env["client"].post("/orders", json={"instrument_id": INST, "side": "buy", "amount_usd": 50.0})
    assert res.status_code == 409

    analyzed: list[str] = []
    monkeypatch.setattr(srv, "analyze_skills_for_market", lambda inst_id: analyzed.append(inst_id) or {})
    monkeypatch.setattr(srv, "autonomous_trading_enabled", True)
    monkeypatch.setattr(srv, "_fetch_live_price_raw", lambda inst_id: (None, "no_live_price"))
    import asyncio

    asyncio.run(srv.execute_autonomous_cycle())
    assert analyzed == []


def test_live_price_never_returns_start_prices(env: dict[str, Any]) -> None:
    env["prices"][INST] = None
    assert srv.get_live_price(INST) == (None, "no_live_price")


def test_open_position_held_when_no_live_price(env: dict[str, Any]) -> None:
    client = env["client"]
    assert client.post("/orders", json={"instrument_id": INST, "side": "buy", "amount_usd": 100.0}).json()["status"] == "executed"
    srv.active_position_targets[INST] = {"direction": "LONG", "entry_price": 50000.0, "stop_loss": 60000.0,
                                         "take_profit": 70000.0, "initial_risk": 500.0}
    srv._live_price_cache.clear()
    env["prices"][INST] = None
    import asyncio

    asyncio.run(srv.evaluate_and_manage_positions())
    assert srv.venue_adapter.positions[INST] > 0  # stop "breach" ignored without a live price
    assert srv.trade_pnl_history == []


def test_supervisor_endpoints(env: dict[str, Any]) -> None:
    client = env["client"]
    res = client.get("/supervisor/status")
    assert res.status_code == 200 and "stats" in res.json()
    assert client.get("/supervisor/events?limit=5").status_code == 200


def test_config_defaults() -> None:
    cfg = srv.TradingConfigPayload()
    assert cfg.default_stop_loss_pct == 1.0 and cfg.default_take_profit_pct == 2.0
    assert cfg.min_conviction_percent == 62.0 and cfg.max_concurrent_positions == 6
    assert cfg.max_position_hold_minutes == 45.0 and cfg.risk_per_trade_pct == 0.5
    assert isinstance(datetime.now(), datetime)


def _fake_candles(n: int = 15, price: float = 50000.0, inst_id: str = "BTC-USDT") -> list[Any]:
    from datetime import timedelta

    from trading_platform.common.models import MarketEvent, MarketType
    # Price must match the fixture's fake quote (50000.0) -- the AI pre-trade gate
    # correctly vetoes a 500x mismatch between recent closes and the live price as
    # data corruption, so a stale 100.0 fixture here silently blocks every order.
    t0 = datetime.now(UTC) - timedelta(minutes=n)
    return [MarketEvent(venue="test", market_type=MarketType.CRYPTO_SPOT, instrument_id=inst_id, event_type="candle",
                        event_time=t0 + timedelta(minutes=i),
                        payload={"open": price, "high": price * 1.01, "low": price * 0.99, "close": price, "volume": 1.0})
            for i in range(n)]


def _fake_analysis(action: str, conviction: float, setup: str = "TestSetup") -> dict[str, Any]:
    price = 50000.0
    is_long = action == "EXECUTE_LONG"
    stop = price * 0.99 if is_long else price * 1.01
    tp = price * 1.03 if is_long else price * 0.97
    return {
        "entry": {"triggered": True, "setup": setup},
        "multi_agent_consensus": {
            "consensus_action": action, "conviction_score": conviction,
            "composite_score": conviction, "veto_applied": False,
        },
        "market_regime": {"regime": "BULLISH_TREND" if is_long else "BEARISH_TREND"},
        "order_book_toxicity": {"toxicity_state": "NORMAL"},
        "exit_plan": {"stop_loss": stop, "take_profit": tp, "rr_ok": True},
    }


def test_swarm_scan_covers_all_candidates_and_trades_highest_conviction_first(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two instruments both pass every gate; with room for only one position, the swarm scan must
    have evaluated both concurrently and the higher-conviction one must win the slot -- not
    whichever happened to be first in iteration order.
    """
    import asyncio

    monkeypatch.setattr(srv, "_scores_antipredictive", lambda: False)  # ranking by conviction, not the live audit
    weak_id, strong_id = "BTC-USDT", "ETH-USDT"
    env["prices"][weak_id] = 50000.0
    env["prices"][strong_id] = 50000.0
    scanned: list[str] = []

    def fake_candles(inst_id: str, limit: int, timeframe: str) -> list[Any] | None:
        return _fake_candles(inst_id=inst_id) if inst_id in (weak_id, strong_id) else None

    def fake_analyze(inst_id: str) -> dict[str, Any]:
        scanned.append(inst_id)
        if inst_id == strong_id:
            return _fake_analysis("EXECUTE_LONG", conviction=4.8, setup="StrongSetup")
        return _fake_analysis("EXECUTE_LONG", conviction=3.5, setup="WeakSetup")

    monkeypatch.setattr(srv, "fetch_candles_for_instrument", fake_candles)
    monkeypatch.setattr(srv, "fast_scout_instrument", lambda inst_id: {"triggered": True, "setup": "Mock", "direction": "LONG", "domain_agent": "mock"})
    monkeypatch.setattr(srv, "analyze_skills_for_market", fake_analyze)
    # The AI pre-trade confirmation gate calls a real Groq LLM, which is a network
    # fetcher like any other and reasons about signal quality -- it has no reason to
    # approve a synthetic flat-price fixture, so it must be mocked like every other
    # network call in this module (see the file docstring).
    monkeypatch.setattr(
        srv, "evaluate_ai_trade_gate",
        lambda **kw: AITradeDecision(approved=True, reason="test", model_used="none", latency_ms=0.0),
    )
    monkeypatch.setattr(srv, "autonomous_trading_enabled", True)
    # the daily swing lane runs first in the cycle; it has its own tests and must not take the only slot here
    async def _no_lane(force: bool = False) -> dict[str, Any]:
        return {"status": "skipped"}
    monkeypatch.setattr(srv, "run_daily_trend_lane", _no_lane)
    # the LLM research debate is a live network judge (it flipped this test ~1 run in 5): approve deterministically
    monkeypatch.setattr(srv, "evaluate_claude_research_debate", lambda **kw: {"veto": False, "model_used": "none", "reason": "test", "confidence": 0.9})
    monkeypatch.setattr(active_config := srv.active_trading_config, "max_concurrent_positions", 1)

    asyncio.run(srv.execute_autonomous_cycle())

    # Both candidates were scanned concurrently (the swarm fan-out), regardless of who wins.
    assert set(scanned) == {weak_id, strong_id}
    # Only one position opened (cap=1), and it is the higher-conviction instrument.
    open_positions = {i for i, q in srv.venue_adapter.positions.items() if abs(q) > 1e-12}
    assert open_positions == {strong_id}, {i: srv.scan_status.get(i) for i in (weak_id, strong_id)}
    assert srv.active_position_targets[strong_id]["setup"] == "StrongSetup"


def test_scan_one_instrument_skips_cleanly_with_no_live_price(
    env: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    env["prices"][INST] = None
    called: list[str] = []
    monkeypatch.setattr(srv, "analyze_skills_for_market", lambda inst_id: called.append(inst_id) or {})
    result = asyncio.run(srv._scan_one_instrument(INST, asyncio.Semaphore(1)))
    assert result is None
    assert called == []
