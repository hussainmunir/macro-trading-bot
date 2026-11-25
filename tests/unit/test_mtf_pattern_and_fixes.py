"""Unit and integration tests for empirically validated MTF pattern strategy and live bug fixes."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from pathlib import Path

from trading_platform.agents import skills_adapter
from trading_platform.agents.mtf_pattern_strategy import (
    MTF_PATTERN_SETUPS,
    evaluate_mtf_pattern_signals,
    resample_1h_to_4h,
)
from trading_platform.api import server
from trading_platform.common.models import MarketEvent, MarketType


def _make_bar(ts_sec: int, o: float, h: float, l: float, c: float, v: float = 100.0) -> dict:
    return {
        "timestamp": datetime.fromtimestamp(ts_sec, tz=UTC).isoformat(),
        "ts": ts_sec,
        "open": o,
        "high": h,
        "low": l,
        "close": c,
        "volume": v,
    }


def _baseline_bars(n: int = 30, start_ts: int = 1_700_000_000, tf_sec: int = 900, price: float = 100.0) -> list[dict]:
    out = []
    for i in range(n):
        p = price + (i % 3) * 0.1
        out.append(_make_bar(start_ts + i * tf_sec, p, p + 0.5, p - 0.5, p + 0.1, 100.0))
    return out


def test_resample_1h_to_4h_preserves_utc_buckets_and_ohlcv() -> None:
    base_ts = 1_700_000_000 - (1_700_000_000 % 14400)
    hourly = [
        _make_bar(base_ts + 0 * 3600, 100.0, 102.0, 99.0, 101.0, 10.0),
        _make_bar(base_ts + 1 * 3600, 101.0, 105.0, 100.5, 103.0, 20.0),
        _make_bar(base_ts + 2 * 3600, 103.0, 104.0, 98.0, 99.5, 30.0),
        _make_bar(base_ts + 3 * 3600, 99.5, 102.5, 99.0, 102.0, 40.0),
        _make_bar(base_ts + 4 * 3600, 102.0, 103.0, 101.0, 102.5, 15.0),
    ]
    bars_4h = resample_1h_to_4h(hourly)
    assert len(bars_4h) == 2
    assert bars_4h[0]["open"] == 100.0
    assert bars_4h[0]["high"] == 105.0
    assert bars_4h[0]["low"] == 98.0
    assert bars_4h[0]["close"] == 102.0
    assert bars_4h[0]["volume"] == 100.0
    assert bars_4h[1]["open"] == 102.0


def test_mtf_pattern_strategy_detects_all_5_setups_and_dedups() -> None:
    tf_sec = 900
    dummy_open_tail = _make_bar(1_700_100_000, 100.0, 100.5, 99.5, 100.1, 50.0)

    # 1. MatHoldBearBreakdown + bar dedup
    bars_mat = _baseline_bars(30, tf_sec=tf_sec, price=100.0)
    bars_mat[-5] = _make_bar(bars_mat[-5]["ts"], 102.0, 102.2, 99.0, 99.2, 120.0)  # big bear bar (>1.2x avg body)
    bars_mat[-4] = _make_bar(bars_mat[-4]["ts"], 99.3, 100.0, 99.2, 99.8, 90.0)
    bars_mat[-3] = _make_bar(bars_mat[-3]["ts"], 99.8, 100.4, 99.7, 100.2, 90.0)
    bars_mat[-2] = _make_bar(bars_mat[-2]["ts"], 100.2, 100.8, 100.1, 100.6, 90.0)
    bars_mat[-1] = _make_bar(bars_mat[-1]["ts"], 100.5, 100.6, 98.5, 98.6, 130.0)  # closes below bars_mat[-5].low (99.0)
    bars_mat.append(dummy_open_tail)

    consumed: set[tuple[str, str, int]] = set()
    m1 = evaluate_mtf_pattern_signals({"15m": bars_mat}, current_price=98.6, instrument_id="BTC-USDT", consumed_keys=consumed)
    assert m1 is not None
    assert m1.setup_name == "Pattern_MatHoldBearBreakdown"
    assert m1.direction == "SHORT"
    assert m1.timeframe == "15m"
    assert m1.stop_loss > 98.6 > m1.take_profit
    consumed.add(("BTC-USDT", m1.timeframe, m1.bar_ts))
    assert evaluate_mtf_pattern_signals({"15m": bars_mat}, current_price=98.6, instrument_id="BTC-USDT", consumed_keys=consumed) is None

    # 2. ThreeCrowsExhaustionShort (+1.5% 5-bar advance -> 3 down bars)
    bars_crows = _baseline_bars(30, tf_sec=tf_sec, price=100.0)
    bars_crows[-6] = _make_bar(bars_crows[-6]["ts"], 99.8, 100.2, 99.5, 100.0, 100.0)
    bars_crows[-4] = _make_bar(bars_crows[-4]["ts"], 100.5, 104.5, 100.4, 104.0, 140.0)
    bars_crows[-3] = _make_bar(bars_crows[-3]["ts"], 104.0, 104.2, 102.9, 103.0, 120.0)
    bars_crows[-2] = _make_bar(bars_crows[-2]["ts"], 103.2, 103.3, 102.1, 102.2, 120.0)
    bars_crows[-1] = _make_bar(bars_crows[-1]["ts"], 102.4, 102.5, 101.6, 101.8, 120.0)  # ret5 = +1.8%
    bars_crows.append(dummy_open_tail)
    m2 = evaluate_mtf_pattern_signals({"15m": bars_crows}, current_price=101.8)
    assert m2 is not None and m2.setup_name == "Pattern_ThreeCrowsExhaustionShort"

    # 3. EveningStarExhaustionShort
    bars_mes = _baseline_bars(30, tf_sec=tf_sec, price=100.0)
    bars_mes[-6] = _make_bar(bars_mes[-6]["ts"], 99.8, 100.1, 99.7, 100.0, 100.0)
    bars_mes[-3] = _make_bar(bars_mes[-3]["ts"], 101.0, 104.5, 100.9, 104.0, 130.0)
    bars_mes[-2] = _make_bar(bars_mes[-2]["ts"], 104.0, 104.4, 103.8, 104.1, 110.0)  # tiny star body (< 0.3 * 3.0)
    bars_mes[-1] = _make_bar(bars_mes[-1]["ts"], 103.9, 104.0, 101.8, 102.0, 140.0)  # < (101+104)/2 = 102.5, ret5 = +2.0%
    bars_mes.append(dummy_open_tail)
    m3 = evaluate_mtf_pattern_signals({"15m": bars_mes}, current_price=102.0)
    assert m3 is not None and m3.setup_name == "Pattern_EveningStarExhaustionShort"

    # 4. EngulfingHighVolShort
    bars_eng_hi = _baseline_bars(30, tf_sec=tf_sec, price=100.0)
    bars_eng_hi[-2] = _make_bar(bars_eng_hi[-2]["ts"], 100.1, 100.6, 100.0, 100.5, 110.0)
    bars_eng_hi[-1] = _make_bar(bars_eng_hi[-1]["ts"], 100.7, 101.0, 99.7, 99.8, 220.0)  # engulfs at 20-bar high with >1.5x vol
    bars_eng_hi.append(dummy_open_tail)
    m4 = evaluate_mtf_pattern_signals({"15m": bars_eng_hi}, current_price=99.8)
    assert m4 is not None and m4.setup_name == "Pattern_EngulfingHighVolShort"

    # 5. DeadCatBounceFadeShort
    bars_trap_lo = _baseline_bars(30, tf_sec=tf_sec, price=100.0)
    bars_trap_lo[-2] = _make_bar(bars_trap_lo[-2]["ts"], 100.1, 100.2, 99.6, 99.7, 110.0)
    bars_trap_lo[-1] = _make_bar(bars_trap_lo[-1]["ts"], 99.5, 100.3, 99.2, 100.2, 220.0)  # bull engulfing at 20-bar low w/ >1.5x vol
    bars_trap_lo.append(dummy_open_tail)
    m5 = evaluate_mtf_pattern_signals({"15m": bars_trap_lo}, current_price=100.2)
    assert m5 is not None and m5.setup_name == "Pattern_DeadCatBounceFadeShort"
    assert {m1.setup_name, m2.setup_name, m3.setup_name, m4.setup_name, m5.setup_name}.issubset(set(MTF_PATTERN_SETUPS))


def test_mtf_pattern_runs_through_analyze_skills_for_market_without_trend_veto(tmp_path: Path, monkeypatch) -> None:
    """Validated MTF exhaustion SHORT executes cleanly through analyze_skills_for_market."""
    from trading_platform.agents import setup_policy as sp

    monkeypatch.setattr(
        skills_adapter,
        "trade_memory_engine",
        skills_adapter.TradeMemoryLearningEngine(persistence_path=str(tmp_path / "mem.json")),
    )
    monkeypatch.setattr(sp, "is_disabled", lambda _name: (False, ""))
    monkeypatch.setattr(server, "_consumed_mtf_bar_signals", set())

    inst = "BTC-USDT"
    base_ts = 1_700_000_000
    # Upward 1m sequence (pushes 1m indicators / Kalman slightly bullish) to confirm
    # exhaustion shorts are NOT killed by 1m trend gates.
    m1_events = [
        MarketEvent(
            event_time=datetime.fromtimestamp(base_ts + i * 60, tz=UTC),
            instrument_id=inst,
            venue="binance",
            market_type=MarketType.CRYPTO_SPOT,
            event_type="candle",
            payload=_make_bar(base_ts + i * 60, 100.0 + i * 0.05, 100.2 + i * 0.05, 99.9 + i * 0.05, 100.1 + i * 0.05, 100.0),
        )
        for i in range(120)
    ]

    bars_15m = _baseline_bars(30, tf_sec=900, price=100.0)
    bars_15m[-5] = _make_bar(bars_15m[-5]["ts"], 102.0, 102.2, 99.0, 99.2, 120.0)
    bars_15m[-4] = _make_bar(bars_15m[-4]["ts"], 99.3, 100.0, 99.2, 99.8, 90.0)
    bars_15m[-3] = _make_bar(bars_15m[-3]["ts"], 99.8, 100.4, 99.7, 100.2, 90.0)
    bars_15m[-2] = _make_bar(bars_15m[-2]["ts"], 100.2, 100.8, 100.1, 100.6, 90.0)
    bars_15m[-1] = _make_bar(bars_15m[-1]["ts"], 100.5, 100.6, 98.5, 98.6, 130.0)
    bars_15m.append(_make_bar(bars_15m[-1]["ts"] + 900, 98.6, 98.8, 98.4, 98.7, 50.0))

    m15_events = [
        MarketEvent(
            event_time=datetime.fromtimestamp(d["ts"], tz=UTC),
            instrument_id=inst,
            venue="binance",
            market_type=MarketType.CRYPTO_SPOT,
            event_type="candle",
            payload=d,
        )
        for d in bars_15m
    ]

    orig_m1 = server._market_candle_history.get(inst)
    orig_15m = server._timeframe_candle_cache.get(f"{inst}:15m")
    orig_1h = server._timeframe_candle_cache.get(f"{inst}:1h")
    orig_4h = server._timeframe_candle_cache.get(f"{inst}:4h")
    orig_px = server.venue_adapter.current_market_prices.get(inst)
    try:
        server._market_candle_history[inst] = m1_events
        server._timeframe_candle_cache[f"{inst}:15m"] = m15_events
        server._timeframe_candle_cache[f"{inst}:1h"] = m1_events
        server._timeframe_candle_cache[f"{inst}:4h"] = []
        server.venue_adapter.current_market_prices[inst] = 98.7

        # Stub Kronos to confirm BEARISH drift in MTF test so the confirmation gate passes
        from trading_platform.learning import kronos_service as ks
        monkeypatch.setattr(
            ks,
            "evaluate_kronos_market_signal",
            lambda *args, **kwargs: {"signal": "BEARISH", "confidence": 0.85, "expected_move_pct": -0.30},
        )
        # Mock Claude/LLM debate judge to approve in unit test environment
        monkeypatch.setattr(
            server,
            "evaluate_claude_research_debate",
            lambda *args, **kwargs: {"active": True, "veto": False, "reason": "Approved", "model_used": "mock"},
        )

        analysis = server.analyze_skills_for_market(inst)
        assert analysis["entry"]["triggered"] is True
        assert analysis["entry"]["setup"] == "Pattern_MatHoldBearBreakdown"
        assert analysis["entry"]["timeframe"] == "15m"
        assert analysis["multi_agent_consensus"]["consensus_action"] == "EXECUTE_SHORT"
        assert analysis["multi_agent_consensus"]["veto_applied"] is False
        assert analysis["exit_plan"]["stop_loss"] > 98.7 > analysis["exit_plan"]["take_profit"]
    finally:
        if orig_m1 is not None:
            server._market_candle_history[inst] = orig_m1
        if orig_15m is not None:
            server._timeframe_candle_cache[f"{inst}:15m"] = orig_15m
        else:
            server._timeframe_candle_cache.pop(f"{inst}:15m", None)
        if orig_1h is not None:
            server._timeframe_candle_cache[f"{inst}:1h"] = orig_1h
        else:
            server._timeframe_candle_cache.pop(f"{inst}:1h", None)
        if orig_4h is not None:
            server._timeframe_candle_cache[f"{inst}:4h"] = orig_4h
        else:
            server._timeframe_candle_cache.pop(f"{inst}:4h", None)
        if orig_px is not None:
            server.venue_adapter.current_market_prices[inst] = orig_px


def test_get_positions_equity_matches_signed_mark_to_market(monkeypatch) -> None:
    """GET /positions must report cash + signed position mark-to-market (identical to compute_equity)."""
    monkeypatch.setattr(server.venue_adapter, "cash", 461.40, raising=False)
    monkeypatch.setattr(
        server.venue_adapter,
        "positions",
        {"BTC-USDT": 0.0003, "BNB-USDT": -0.13},
        raising=False,
    )
    monkeypatch.setattr(
        server.venue_adapter,
        "current_market_prices",
        {"BTC-USDT": 65000.0, "BNB-USDT": 600.0},
        raising=False,
    )
    monkeypatch.setattr(server, "position_entry_history", {
        "BTC-USDT": [{"price": 65200.0, "qty": 0.0003, "direction": "LONG"}],
        "BNB-USDT": [{"price": 592.0, "qty": 0.13, "direction": "SHORT"}],
    })
    monkeypatch.setattr(server, "active_position_targets", {
        "BTC-USDT": {"direction": "LONG", "stop_loss": 64000.0, "take_profit": 67000.0},
        "BNB-USDT": {"direction": "SHORT", "stop_loss": 610.0, "take_profit": 570.0},
    })
    # Expected equity = 461.40 + 0.0003*65000 - 0.13*600 = 461.40 + 19.50 - 78.00 = 402.90
    res = asyncio.run(server.get_positions())
    assert res["total_equity_usd"] == 402.90
    assert res["total_exposure_usd"] == 97.50


def test_position_management_regime_uses_scalar_volatility_not_list(monkeypatch) -> None:
    """Regression test: _evaluate_and_manage_positions_locked passes scalar float volatility."""
    seen_vols: list[object] = []
    orig_detect = skills_adapter.detect_market_regime

    def _spy_detect(prices, volatility, **kwargs):
        seen_vols.append(volatility)
        return orig_detect(prices, float(volatility), **kwargs)

    monkeypatch.setattr(skills_adapter, "detect_market_regime", _spy_detect)
    monkeypatch.setattr(server, "save_persistent_positions", lambda: None)
    monkeypatch.setattr(server, "get_exit_price", lambda inst: (99.0, "test"))
    monkeypatch.setattr(server.venue_adapter, "positions", {"BTC-USDT": -0.1}, raising=False)
    monkeypatch.setattr(
        server,
        "active_position_targets",
        {
            "BTC-USDT": {
                "entry_price": 100.0,
                "direction": "SHORT",
                "stop_loss": 102.0,
                "take_profit": 96.0,
                "initial_risk": 2.0,
                "highest_price": 100.0,
                "lowest_price": 99.0,
                "timeframe": "15m",
                "entry_atr": 1.0,
                "setup": "Pattern_MatHoldBearBreakdown",
            }
        },
    )
    inst_bars = [
        MarketEvent(
            event_time=datetime.fromtimestamp(1_700_000_000 + i * 60, tz=UTC),
            instrument_id="BTC-USDT",
            venue="binance",
            market_type=MarketType.CRYPTO_SPOT,
            event_type="candle",
            payload=_make_bar(1_700_000_000 + i * 60, 100.0, 100.5, 99.5, 100.0, 100.0),
        )
        for i in range(40)
    ]
    monkeypatch.setitem(server._market_candle_history, "BTC-USDT", inst_bars)
    asyncio.run(server._evaluate_and_manage_positions_locked())
    assert seen_vols and all(isinstance(v, float) for v in seen_vols)
