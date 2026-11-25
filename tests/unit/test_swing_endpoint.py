"""The swing-lane dashboard endpoint reflects signals, held positions and the policy switch."""
from __future__ import annotations

import trading_platform.api.server as srv


def test_swing_endpoint(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(srv, "_daily_trend_state", {"last_run_date": "2026-11-16", "ran_at": "2026-11-16T00:00:05+00:00", "next_try_after": 0.0,
                                                    "signals": {"ADA-USDT": {"direction": "SHORT", "strength": 0.031, "close": 0.15},
                                                                "BTC-USDT": {"direction": "LONG", "strength": 0.002, "close": 90000.0}}})
    monkeypatch.setattr(srv.venue_adapter, "positions", {"ADA-USDT": -400.0})
    monkeypatch.setattr(srv.venue_adapter, "current_market_prices", {"ADA-USDT": 0.14})
    monkeypatch.setattr(srv, "active_position_targets", {"ADA-USDT": {"entry_price": 0.15, "lane": "swing", "setup": srv.DAILY_TREND_SETUP,
                                                                      "opened_at": "2026-11-16T00:00:06+00:00", "stop_loss": 0.18}})
    d = TestClient(srv.app).get("/api/v1/dashboard/swing").json()
    assert d["setup"] == srv.DAILY_TREND_SETUP and d["max_positions"] == srv.MAX_SWING_POSITIONS
    assert [r["instrument_id"] for r in d["rows"]] == ["ADA-USDT", "BTC-USDT"]  # strongest first
    ada = d["rows"][0]
    assert ada["held"] and ada["position"] == "SHORT" and ada["pnl_pct"] == 6.67 and ada["lane"] == "swing"
    assert d["rows"][1]["held"] is False and d["rows"][1]["pnl_pct"] is None
