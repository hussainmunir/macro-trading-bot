"""Rules from the 2026-11-30 loss review: cost-aware stops, daily-trend filter, correlated cap,
no profit lock before +1R, wide swing locks, fast stop exits + overshoot flag, MANUAL positions."""
from __future__ import annotations

import asyncio
from typing import Any

import pytest

import trading_platform.api.server as srv
from trading_platform.execution import trade_rules as tr
from trading_platform.execution.chandelier_exit import compute_target_locked_profit_usd, evaluate_swing_profit_math
from test_server_v2 import INST, env  # noqa: F401


# --- pure rules -----------------------------------------------------------------
def test_cost_aware_stop_widens_and_rejects() -> None:
    # 0.3% stop with 0.26% round trip -> widened to 1.04% (4x cost); 3% target still pays 2.9R
    d, ok, why = tr.cost_aware_stop(100.0, 0.30, 3.0, 0.0026)
    assert ok and d == pytest.approx(1.04) and "widened" in why
    # same stop but a 1.2% target: after widening reward/risk 1.15 < 1.5 -> rejected
    _, ok2, why2 = tr.cost_aware_stop(100.0, 0.30, 1.2, 0.0026)
    assert not ok2 and "reward/risk" in why2
    # a stop already wide enough is untouched
    assert tr.cost_aware_stop(100.0, 2.0, 4.0, 0.0026) == (2.0, True, "")


def test_daily_trend_conflict_and_overshoot() -> None:
    assert tr.daily_trend_conflict("LONG", {"direction": "SHORT"})
    assert not tr.daily_trend_conflict("SHORT", {"direction": "SHORT"})
    assert not tr.daily_trend_conflict("LONG", None)
    assert tr.stop_overshoot_r("LONG", 99.0, 98.5, 1.0) == pytest.approx(0.5)
    assert tr.stop_overshoot_r("SHORT", 101.0, 101.2, 1.0) == pytest.approx(0.2)
    assert tr.stop_overshoot_r("LONG", 99.0, 99.2, 1.0) == 0.0
    assert tr.stop_touched("LONG", 98.9, 99.0) and not tr.stop_touched("SHORT", 100.9, 101.0)


def test_no_dollar_lock_before_one_r() -> None:
    # +$0.30 peak at 0.4R used to lock +$0.18; now nothing locks before +1R
    assert compute_target_locked_profit_usd(0.30, peak_r=0.4) is None
    assert compute_target_locked_profit_usd(0.10, peak_r=0.6) is None
    assert compute_target_locked_profit_usd(0.30, peak_r=1.1) is not None
    # after the partial bank the runner keeps its own (looser) ladder
    assert compute_target_locked_profit_usd(0.30, peak_r=0.4, runner_mode=True) == 0.12


def _swing(peak_pct: float, cur_pct: float) -> Any:
    e = 100.0
    return evaluate_swing_profit_math(
        direction="LONG", entry_price=e, current_price=e * (1 + cur_pct), highest_price=e * (1 + peak_pct),
        lowest_price=e, current_stop=95.0, current_tp=110.0, initial_risk=5.0, held_seconds=600.0,
        allocated_usd=100.0, quantity=1.0)


def test_swing_lock_waits_for_four_percent() -> None:
    early = _swing(0.0088, 0.006)  # the ETH case: +0.88% after 10 minutes
    assert early.trigger_reason is None and early.new_stop_loss == 95.0
    late = _swing(0.06, 0.055)     # +6% peak: stop ratchets into profit, still below price
    assert 100.2 < late.new_stop_loss < 105.5


# --- server integration ----------------------------------------------------------
def _gate(direction: str, inst: str = INST, lane: str = "intraday") -> tuple[bool, str, float, dict[str, Any]]:
    return srv.validate_unified_entry_confluence(inst_id=inst, direction=direction, setup_name="T", cur_price=50000.0,
                                                 conviction_pct=90.0, regime="NEUTRAL", lane=lane, htf_snap={},
                                                 adx_val=30.0)


def test_gate_blocks_counter_daily_trend_but_not_swing(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(srv, "_daily_trend_state", {"signals": {INST: {"direction": "SHORT"}}})
    ok, why, _m, meta = _gate("LONG")
    assert not ok and meta["code"] == "DAILY_TREND_COUNTER", why
    _ok2, _w2, _m2, meta2 = _gate("LONG", lane="swing")
    assert meta2.get("code") != "DAILY_TREND_COUNTER"


def test_gate_caps_same_direction_crypto_at_two(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(srv, "_daily_trend_state", {"signals": {}})
    monkeypatch.setattr(srv, "_open_positions_summary", lambda: [
        {"instrument_id": "ETH-USDT", "direction": "SHORT", "asset_class": "CRYPTO"},
        {"instrument_id": "SOL-USDT", "direction": "SHORT", "asset_class": "CRYPTO"}])
    monkeypatch.setattr(srv, "asset_class_of", lambda i: "CRYPTO")
    monkeypatch.setattr(srv.active_trading_config, "max_concurrent_positions", 0)  # unlimited slots: isolate the cap
    ok, why, _m, meta = _gate("SHORT")
    assert not ok and meta["code"] == "CORRELATED_CRYPTO_CAP", why


def _open(env: dict[str, Any], side: str = "buy") -> None:
    res = env["client"].post("/orders", json={"instrument_id": INST, "side": side, "amount_usd": 100.0})
    assert res.json()["status"] == "executed"


def test_fast_stop_exits_on_touch_and_flags_overshoot(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    raised: list[tuple[str, str]] = []
    monkeypatch.setattr(srv.alerts_mod, "raise_alert", lambda kind, sev, title, *a, **k: raised.append((kind, title)))
    _open(env)
    srv.active_position_targets[INST] = {"setup": "S", "regime": "R", "direction": "LONG", "entry_price": 50000.0,
                                         "stop_loss": 49500.0, "initial_risk": 500.0, "initial_risk_usd": 1.0,
                                         "opened_at": srv.utc_now().isoformat()}
    env["prices"][INST] = 49800.0
    srv._live_price_cache.clear()
    assert asyncio.run(srv.fast_stop_check_once()) == []  # above the stop: nothing
    env["prices"][INST] = 49300.0  # gapped 0.4R through the stop
    srv._live_price_cache.clear()
    assert asyncio.run(srv.fast_stop_check_once()) == [INST]
    assert abs(srv.venue_adapter.positions.get(INST, 0.0)) < 1e-12
    t = srv.trade_pnl_history[0]
    assert t["trigger"].startswith("STOP_LOSS_HIT") and t["stop_overshoot_r"] > 0.25
    assert any(k == "safety" and "overshoot" in title.lower() for k, title in raised)


def test_untracked_position_is_tagged_manual_and_kept_out_of_stats(env: dict[str, Any], monkeypatch: pytest.MonkeyPatch) -> None:
    _open(env)  # an API order: no targets, no setup
    srv.active_position_targets.pop(INST, None)
    asyncio.run(srv.evaluate_and_manage_positions())
    tg = srv.active_position_targets[INST]
    assert tg["setup"] == tr.MANUAL_SETUP and tg["lane"] == "manual" and tg["initial_risk_usd"] > 0
    # stop at least 4x round-trip costs away
    entry = float(tg["entry_price"])
    assert (entry - float(tg["stop_loss"])) / entry >= 4 * srv.estimate_round_trip_cost_pct(srv.AVAILABLE_INSTRUMENTS[INST], 100.0) - 1e-9
    env["client"].post("/positions/close", json={"instrument_id": INST, "exit_trigger": "TEST_EXIT"})
    assert srv.trade_pnl_history[0]["setup"] == tr.MANUAL_SETUP
    assert not any(k.startswith("setup::MANUAL") for k in env["supervisor"].snapshot()["stats"])


def test_jarvis_reads_trades_in_close_order(tmp_path: Any) -> None:
    """The ledger file is not chronological; Jarvis must judge the latest closes, not the file tail."""
    import json as _json
    from trading_platform.learning.jarvis_agent import JarvisAgent
    rows = [{"close_time": "2026-11-30T10:00", "realized_pnl": 1.0, "setup": "A"},
            {"close_time": "2026-11-29T10:00", "realized_pnl": -1.0, "setup": "A"},
            {"close_time": "2026-11-30T11:00", "realized_pnl": -0.5, "setup": "MANUAL"}]
    p = tmp_path / "ledger.json"
    p.write_text(_json.dumps(rows), encoding="utf-8")
    ag = JarvisAgent.__new__(JarvisAgent)
    ag.ledger_path = p
    got = ag._load_recent_trades(5)
    assert [t["close_time"] for t in got] == ["2026-11-29T10:00", "2026-11-30T10:00"]


def test_policy_fail_closed_blocks_unvalidated_setups(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    import json as _json
    from trading_platform.agents import setup_policy as sp
    p = tmp_path / "policy.json"
    p.write_text(_json.dumps({"default": "DISABLE", "setups": {"Good": {"status": "ENABLE"}}}), encoding="utf-8")
    monkeypatch.setattr(sp, "_POLICY_PATH", p)
    sp.reset_cache()
    try:
        assert sp.is_disabled("Good") == (False, "")
        assert sp.is_disabled("NeverGraded")[0]
        assert not sp.is_disabled("Hist5Y_1d_Something")[0] and not sp.is_disabled("MANUAL")[0]
    finally:
        sp.reset_cache()


def test_postmortem_tags_and_repeat_guard(tmp_path: Any) -> None:
    """Nov 30 XAU case: a long gave back +0.84R, then a second long 94m later was stopped again."""
    from datetime import UTC, datetime
    from trading_platform.learning import trade_postmortem as pm
    mem = pm.MistakeMemory(tmp_path / "m.json", tmp_path / "pm.jsonl")
    t1 = {"trade_id": "1", "instrument_id": "XAU-USD", "action": "CLOSED_LONG", "setup": "AI_Vision_5m_Trend",
          "open_time": "2026-11-30T12:18:41+00:00", "close_time": "2026-11-30 13:33:01", "realized_pnl": -0.85,
          "initial_risk_usd": 0.718, "peak_gross_pnl": 0.6048, "fees_usd": 0.087, "trigger": "STOP_LOSS_HIT"}
    r1 = mem.record(t1)
    assert [t["code"] for t in r1["tags"]] == ["GAVE_BACK_WINNER"]
    # 94 minutes later the same idea is blocked
    at = datetime(2026, 11, 30, 15, 7, tzinfo=UTC)
    assert "stopped out" in mem.entry_block("XAU-USD", "LONG", at)
    assert mem.entry_block("XAU-USD", "SHORT", at) is None
    t2 = {**t1, "trade_id": "2", "open_time": "2026-11-30T15:07:54+00:00", "close_time": "2026-11-30 16:26:39",
          "realized_pnl": -0.96, "initial_risk_usd": 0.835, "peak_gross_pnl": 0.04}
    codes = [t["code"] for t in mem.record(t2, [t1])["tags"]]
    assert "NEVER_WORKED" in codes and "REPEATED_LOSING_IDEA" in codes
    # two losses in 24h: blocked for a day, not just 4h
    assert "24h" in mem.entry_block("XAU-USD", "LONG", datetime(2026, 11, 30, 22, 0, tzinfo=UTC))
    assert mem.entry_block("XAU-USD", "LONG", datetime(2026, 12, 1, 17, 0, tzinfo=UTC)) is None
    assert mem.record({**t1, "setup": "MANUAL"}) is None


def test_breakeven_shield_at_point_eight_r() -> None:
    """XAU 2026-11-30: peaked +0.84R then hit the full stop. Now the stop moves to net breakeven at +0.8R."""
    from trading_platform.execution.chandelier_exit import evaluate_chandelier_trailing_stop
    def ev(peak: float) -> float:
        return evaluate_chandelier_trailing_stop(
            direction="LONG", entry_price=3649.9, current_price=3655.0, highest_price=peak, lowest_price=3649.9,
            current_stop=3637.93, take_profit=3677.99, atr_14=2.0, ticks_held=100, initial_risk=11.97,
            round_trip_cost_pct=0.0002, lock_at_r=1.30, profit_lock_at_r=1.60,
            early_lock_at_r=tr.BREAKEVEN_SHIELD_R).new_trailing_stop
    assert ev(3649.9 + 0.6 * 11.97) == 3637.93           # +0.6R: stop untouched
    assert ev(3659.98) > 3649.9                           # +0.84R: stop at/above net breakeven
