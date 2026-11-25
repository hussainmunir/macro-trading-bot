"""Tests for dashboard logic, the alert center and the dashboard endpoints."""
from __future__ import annotations

from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

import trading_platform.api.server as srv
from trading_platform.api import alerts as alerts_mod
from trading_platform.api import dashboard_logic as dl


def _trade(i, pnl, inst="BTC-USDT", action="CLOSED_LONG", risk=0.5, setup="SetupA",
           opened="2026-11-14 10:00:00", closed="2026-11-14 10:30:00"):
    return {"trade_id": f"t{i}", "instrument_id": inst, "action": action, "realized_pnl": pnl,
            "initial_risk_usd": risk, "setup": setup, "open_time": opened, "close_time": closed,
            "entry_price": 100.0, "exit_price": 101.0, "trigger": "TP"}


# ------------------------------------------------------------------ pure logic
def test_parse_dt_assumes_utc_for_naive_and_handles_garbage():
    assert dl.parse_dt("2026-11-14 10:00:00").utcoffset().total_seconds() == 0
    assert dl.parse_dt("2026-11-14T10:00:00+00:00").timestamp() == dl.parse_dt("2026-11-14 10:00:00").timestamp()
    assert dl.parse_dt("nonsense") is None and dl.parse_dt(None) is None


def test_trade_markers_filter_instrument_and_order_entry_before_exit():
    m = dl.trade_markers([_trade(1, 0.4), _trade(2, -0.2, inst="ETH-USDT")], "BTC-USDT")
    assert [x["kind"] for x in m] == ["entry", "exit"]
    assert m[0]["time"] < m[1]["time"] and m[1]["r"] == 0.8 and m[0]["direction"] == "LONG"


def test_performance_equity_drawdown_and_profit_factor():
    trades = [_trade(1, 2.0, closed="2026-11-14 10:00:00"), _trade(2, -3.0, closed="2026-11-14 11:00:00"),
              _trade(3, 1.0, closed="2026-11-14 12:00:00", setup="SetupB")]
    p = dl.performance(trades, start_equity=100.0)
    assert [round(c["equity"], 2) for c in p["curve"]] == [102.0, 99.0, 100.0]
    assert p["max_drawdown_pct"] == pytest.approx((102 - 99) / 102 * 100, abs=0.01)
    assert p["totals"]["profit_factor"] == 1.0 and p["totals"]["win_rate"] == 66.7
    assert {r["setup"] for r in p["by_setup"]} == {"SetupA", "SetupB"}


def test_performance_empty_is_safe():
    p = dl.performance([])
    assert p["curve"] == [] and p["totals"]["trades"] == 0 and p["max_drawdown_pct"] == 0.0


def test_sparkline_downsamples_and_keeps_endpoints():
    s = dl.sparkline(list(range(100)), 10)
    assert len(s) == 10 and s[0] == 0 and s[-1] == 99
    assert dl.sparkline([1.0, 2.0], 10) == [1.0, 2.0]


def test_diff_config_reports_only_changes():
    assert dl.diff_config({"a": 1, "b": 2}, {"a": 1, "b": 3}) == {"b": (2, 3)}


# ------------------------------------------------------------------ alert center
def test_alert_dedup_unread_and_persistence(tmp_path):
    a = alerts_mod.AlertCenter(tmp_path / "a.jsonl", tmp_path / "s.json")
    assert a.raise_alert("x", "info", "one", key="k1") is not None
    assert a.raise_alert("x", "info", "dup", key="k1") is None
    a.raise_alert("x", "bogus-severity", "two")
    assert a.unread_count() == 2 and a.list()[0]["title"] == "two" and a.list()[0]["severity"] == "info"
    a.mark_all_read()
    assert a.unread_count() == 0
    b = alerts_mod.AlertCenter(tmp_path / "a.jsonl", tmp_path / "s.json")  # restart
    assert b.unread_count() == 0 and len(b.list()) == 2
    b.raise_alert("x", "info", "three")
    assert b.unread_count() == 1


# ------------------------------------------------------------------ endpoints
@pytest.fixture()
def client():
    return TestClient(srv.app)  # no `with`: do not start the trading daemon


def test_watchlist_and_why_no_trades_cover_the_universe(client):
    wl = client.get("/api/v1/dashboard/watchlist").json()["items"]
    assert {i["instrument_id"] for i in wl} == set(srv.AVAILABLE_INSTRUMENTS)
    srv._note("BTC-USDT", "RR_TOO_LOW", "reward/risk 0.5 below the 1.8 minimum.")
    why = client.get("/api/v1/dashboard/why-no-trades").json()
    assert len(why["rows"]) == len(srv.AVAILABLE_INSTRUMENTS) and why["counts"]
    row = next(r for r in why["rows"] if r["instrument_id"] == "BTC-USDT")
    assert row["code"] in {"RR_TOO_LOW", "POSITION_OPEN", "COOLDOWN", "MARKET_CLOSED", "CATEGORY_OFF"}


def test_performance_and_markers_endpoints(client, monkeypatch):
    monkeypatch.setattr(srv, "trade_pnl_history", [_trade(1, 0.5), _trade(2, -0.25)])
    # isolate from the running bot's live book: an open BTC position would add a 5th (open-entry) marker
    monkeypatch.setattr(srv, "active_position_targets", {})
    monkeypatch.setattr(srv.venue_adapter, "positions", {})
    perf = client.get("/api/v1/dashboard/performance").json()
    assert perf["totals"]["trades"] == 2 and "live_equity" in perf
    mk = client.get("/api/v1/dashboard/trade-markers", params={"instrument_id": "BTC-USDT"}).json()["markers"]
    assert len(mk) == 4 and mk[0]["kind"] == "entry"


def test_drawings_roundtrip_and_limit(client):
    d = [{"id": "d1", "type": "hline", "points": [{"time": 1, "price": 2.0}]}]
    assert client.put("/api/v1/dashboard/drawings/BTC-USDT", json={"drawings": d}).json()["saved"] == 1
    assert client.get("/api/v1/dashboard/drawings/BTC-USDT").json()["drawings"] == d
    assert client.get("/api/v1/dashboard/drawings/ETH-USDT").json()["drawings"] == []
    assert client.put("/api/v1/dashboard/drawings/BTC-USDT", json={"drawings": [{}] * 201}).status_code == 422


def test_setup_health_endpoint_shape(client):
    r = client.get("/api/v1/dashboard/setup-health").json()
    assert {"rows", "enabled", "disabled", "research"} <= set(r)


def test_settings_change_raises_alert_with_caller_and_field_diff(client, monkeypatch):
    cur = client.get("/settings/trading").json()
    monkeypatch.setattr(srv, "active_trading_config", srv.TradingConfigPayload(**cur))
    cur["max_position_hold_minutes"] = float(cur["max_position_hold_minutes"]) + 7.0
    assert client.post("/settings/trading", json=cur).status_code == 200
    items = client.get("/api/v1/alerts").json()["alerts"]
    hit = [a for a in items if a["kind"] == "settings"]
    assert hit and "max_position_hold_minutes" in hit[0]["detail"] and "from " in hit[0]["detail"]
    # re-posting identical settings must not raise a second alert
    n = len(hit)
    client.post("/settings/trading", json=cur)
    assert len([a for a in client.get("/api/v1/alerts").json()["alerts"] if a["kind"] == "settings"]) == n


def test_alerts_read_endpoint(client, monkeypatch, tmp_path):
    # isolated alert store: the test must not read, write or mark-read the real data/alerts.jsonl
    monkeypatch.setattr(alerts_mod, "alert_center", alerts_mod.AlertCenter(tmp_path / "a.jsonl", tmp_path / "s.json"))
    alerts_mod.raise_alert("test", "warning", "hello")
    assert client.get("/api/v1/alerts").json()["unread"] >= 1
    assert client.post("/api/v1/alerts/read").json()["unread"] == 0


def test_snapshot_payload_and_mobile_page(client):
    s = client.get("/api/v1/dashboard/snapshot").json()
    assert {"equity", "cash", "autopilot", "kill_switch", "positions", "prices", "unread_alerts"} <= set(s)
    assert client.get("/mobile").status_code == 200


def test_trade_replay_404_for_unknown_trade(client):
    assert client.get("/api/v1/dashboard/trade-replay/does-not-exist").status_code == 404


def test_trade_replay_reconstructs_analysis_when_none_saved(client, monkeypatch):
    import math

    base = 1_763_100_000
    candles = [{"time": base + i * 300, "open": 100 + math.sin(i / 3) * 3, "close": 100 + math.sin(i / 3) * 3 + 0.2,
                "high": 100 + math.sin(i / 3) * 3 + 1, "low": 100 + math.sin(i / 3) * 3 - 1, "volume": 1.0}
               for i in range(200)]
    t = _trade(9, 1.0)
    t["open_time"] = datetime.fromtimestamp(base + 150 * 300, UTC).isoformat()
    t["close_time"] = datetime.fromtimestamp(base + 170 * 300, UTC).isoformat()
    monkeypatch.setattr(srv, "trade_pnl_history", [t])
    monkeypatch.setattr("trading_platform.api.dashboard_api._binance_window", lambda *a, **k: candles)
    r = client.get("/api/v1/dashboard/trade-replay/t9").json()
    assert r["analysis"]["ok"] and "reconstructed" in r["analysis_source"] and r["trade"]["r_multiple"] == 2.0
    # saved snapshots win over reconstruction and never leak into the trade payload
    t["entry_analysis"] = {"ok": True, "levels": [], "marker": "saved"}
    r2 = client.get("/api/v1/dashboard/trade-replay/t9").json()
    assert r2["analysis"]["marker"] == "saved" and "entry_analysis" not in r2["trade"]


def test_watchlist_change_falls_back_to_candle_window_and_says_so(client, monkeypatch):
    from types import SimpleNamespace

    ev = lambda c: SimpleNamespace(payload={"close": c})  # noqa: E731
    monkeypatch.setitem(srv._market_candle_history, "ETH-USDT", [ev(100.0), ev(105.0)])
    monkeypatch.setitem(srv._ticker_cache, "ETH-USDT", (105.0, 0.0))  # 0.0 == "no real 24h figure"
    row = next(i for i in client.get("/api/v1/dashboard/watchlist").json()["items"] if i["instrument_id"] == "ETH-USDT")
    assert row["change_24h_pct"] == 5.0 and "window" in row["change_basis"]
    monkeypatch.setitem(srv._ticker_cache, "ETH-USDT", (105.0, 2.5))
    row = next(i for i in client.get("/api/v1/dashboard/watchlist").json()["items"] if i["instrument_id"] == "ETH-USDT")
    assert row["change_24h_pct"] == 2.5 and row["change_basis"] == "24h"
