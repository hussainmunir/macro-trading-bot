"""Daily trend lane: signal, entry, flip on the opposite cross, guardian leaves it alone, disaster stop."""
from __future__ import annotations

import asyncio
from typing import Any

import pytest

import trading_platform.api.server as srv
from test_server_v2 import INST, env  # noqa: F401  (shared fixture: fake prices, tmp persistence)


def _daily(trend: str, n: int = 80) -> list[Any]:
    ev = srv.generate_synthetic_candles(instrument_id=INST, num_candles=n, interval_seconds=86400, start_price=50000.0)
    for i, c in enumerate(ev):
        px = 40000.0 + i * 300.0 if trend == "up" else 64000.0 - i * 300.0
        c.payload.update(open=px, high=px * 1.01, low=px * 0.99, close=px)
    return ev


def test_signal_direction_and_strength():
    assert srv.daily_trend_signal([100.0 + i for i in range(60)])[0] == "LONG"
    assert srv.daily_trend_signal([200.0 - i for i in range(60)])[0] == "SHORT"
    assert srv.daily_trend_signal([100.0] * 60) == (None, 0.0)
    assert srv.daily_trend_signal([100.0] * 20) == (None, 0.0)


@pytest.fixture
def lane_enabled(monkeypatch: pytest.MonkeyPatch) -> None:
    """The live data/setup_policy.json may carry an operator DISABLE for the lane; tests must not depend on it."""
    from trading_platform.agents import setup_policy

    monkeypatch.setattr(setup_policy, "is_disabled", lambda name: (False, ""))


def test_lane_opens_flips_and_stops(env: dict[str, Any], lane_enabled: None, monkeypatch: pytest.MonkeyPatch) -> None:
    trend = {"v": "up"}
    monkeypatch.setattr(srv, "fetch_candles_for_instrument", lambda inst, limit=80, timeframe="1m": _daily(trend["v"]) if inst == INST else None)
    monkeypatch.setattr(srv, "autonomous_trading_enabled", True)
    monkeypatch.setattr(srv, "_daily_trend_state", {"last_run_date": None, "next_try_after": 0.0, "signals": {}, "ran_at": None})

    out = asyncio.run(srv.run_daily_trend_lane())
    assert out["status"] == "ok" and out["opened"] == [INST]
    tg = srv.active_position_targets[INST]
    assert tg["lane"] == "swing" and tg["setup"] == srv.DAILY_TREND_SETUP and tg["direction"] == "LONG"
    assert srv.venue_adapter.positions[INST] > 0
    assert tg["stop_loss"] == pytest.approx(tg["entry_price"] * 0.8)
    # a steady ramp has almost no realised vol -> the vol-target multiplier clamps at 2x the $150 slot
    assert tg["vol_scale"] == 2.0 and tg["allocated_usd"] == pytest.approx(300.0, rel=0.02)
    assert srv.swing_vol_scale([100.0 * (1.15 ** (i % 2)) for i in range(40)]) == 0.25  # +-15%/day chop -> floor
    assert asyncio.run(srv.run_daily_trend_lane())["status"] == "skipped"  # once per day

    # a -10% day is a normal trend-following drawdown: the guardian must NOT touch it
    env["prices"][INST] = 45000.0
    srv._live_price_cache.clear()
    asyncio.run(srv.evaluate_and_manage_positions())
    assert srv.venue_adapter.positions[INST] > 0

    # the daily cross turns: the long is closed and a short opened in the same pass
    trend["v"] = "down"
    out = asyncio.run(srv.run_daily_trend_lane(force=True))
    assert out["closed"] == [INST] and out["opened"] == [INST]
    assert srv.venue_adapter.positions[INST] < 0 and srv.active_position_targets[INST]["direction"] == "SHORT"
    flips = [t for t in srv.trade_pnl_history if str(t.get("trigger", "")).startswith("DAILY_TREND_FLIP")]
    assert len(flips) == 1 and flips[0]["setup"] == srv.DAILY_TREND_SETUP

    # disaster stop: +25% against the short closes it
    env["prices"][INST] = 45000.0 * 1.25
    srv._live_price_cache.clear()
    asyncio.run(srv.evaluate_and_manage_positions())
    assert abs(srv.venue_adapter.positions.get(INST, 0.0)) < 1e-12
    assert any(str(t.get("trigger", "")).startswith("SWING_DISASTER_STOP") for t in srv.trade_pnl_history)


def test_profit_lock_exit_then_wait_for_fresh_cross(env: dict[str, Any], lane_enabled: None, monkeypatch: pytest.MonkeyPatch) -> None:
    trend = {"v": "up"}
    monkeypatch.setattr(srv, "fetch_candles_for_instrument", lambda inst, limit=80, timeframe="1m": _daily(trend["v"]) if inst == INST else None)
    monkeypatch.setattr(srv, "autonomous_trading_enabled", True)
    monkeypatch.setattr(srv, "_daily_trend_state", {"last_run_date": None, "next_try_after": 0.0, "signals": {}, "ran_at": None})
    assert asyncio.run(srv.run_daily_trend_lane())["opened"] == [INST]
    entry = srv.active_position_targets[INST]["entry_price"]

    # +5% peak ratchets the stop to +2%; a fade back to +1% is a profit-defense exit, not a loss
    env["prices"][INST] = entry * 1.05
    srv._live_price_cache.clear()
    asyncio.run(srv.evaluate_and_manage_positions())
    assert srv.venue_adapter.positions[INST] > 0
    assert srv.active_position_targets[INST]["stop_loss"] == pytest.approx(entry * 1.02, rel=1e-3)
    env["prices"][INST] = entry * 1.01
    srv._live_price_cache.clear()
    asyncio.run(srv.evaluate_and_manage_positions())
    assert abs(srv.venue_adapter.positions.get(INST, 0.0)) < 1e-12
    last = srv.trade_pnl_history[0]  # newest first
    assert str(last["trigger"]).startswith("SWING_PROFIT_DEFENSE") and last["realized_pnl"] > 0

    # same cross still LONG: the lane must not buy straight back in
    out = asyncio.run(srv.run_daily_trend_lane(force=True))
    assert out["opened"] == [] and abs(srv.venue_adapter.positions.get(INST, 0.0)) < 1e-12
    assert srv._daily_trend_state["wait_for_cross"] == {INST: "LONG"}

    # a fresh cross (SHORT) is tradeable again and clears the wait
    trend["v"] = "down"
    out = asyncio.run(srv.run_daily_trend_lane(force=True))
    assert out["opened"] == [INST] and srv.venue_adapter.positions[INST] < 0
    assert INST not in srv._daily_trend_state["wait_for_cross"]


def test_policy_switch_turns_lane_off(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    from trading_platform.agents import setup_policy

    monkeypatch.setattr(srv, "fetch_candles_for_instrument", lambda inst, limit=80, timeframe="1m": _daily("up") if inst == INST else None)
    monkeypatch.setattr(srv, "autonomous_trading_enabled", True)
    monkeypatch.setattr(srv, "_daily_trend_state", {"last_run_date": None, "next_try_after": 0.0, "signals": {}, "ran_at": None})
    monkeypatch.setattr(setup_policy, "is_disabled", lambda name: (name == srv.DAILY_TREND_SETUP, "test"))
    assert asyncio.run(srv.run_daily_trend_lane())["status"] == "disabled"
    assert not srv.venue_adapter.positions
