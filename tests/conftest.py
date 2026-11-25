"""Global test isolation: never let the suite write into the real data/ learning stores."""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_live_stores(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    try:
        import trading_platform.api.server as srv
    except Exception:  # pragma: no cover - server import failure surfaces in its own tests
        return
    from trading_platform.learning.supervisor import LiveLearningSupervisor

    iso = tmp_path / "_isolated_data"
    iso.mkdir(exist_ok=True)
    monkeypatch.setattr(srv, "TRADES_LEDGER_PATH", iso / "ledger.json")
    monkeypatch.setattr(srv, "POSITIONS_PERSISTENCE_PATH", iso / "positions.json")
    monkeypatch.setattr(srv, "AUDIT_LOG_PATH", iso / "audit.json")
    monkeypatch.setattr(srv, "CONFIG_PERSISTENCE_PATH", iso / "config.json")
    monkeypatch.setattr(srv.skills_adapter.trade_memory_engine, "persistence_path", iso / "memory.json")
    monkeypatch.setattr(
        srv, "supervisor", LiveLearningSupervisor(iso / "sup.json", iso / "sup_events.jsonl")
    )
    from trading_platform.api import alerts as alerts_mod
    from trading_platform.api import dashboard_api

    monkeypatch.setattr(alerts_mod, "alert_center", alerts_mod.AlertCenter(iso / "alerts.jsonl", iso / "alerts_state.json"))
    monkeypatch.setattr(dashboard_api, "DRAWINGS_PATH", iso / "drawings.json")
    dashboard_api._SEEN_SUP_TS.clear()
    srv.scan_status.clear()
    monkeypatch.setattr(srv.venue_adapter, "cash", 1000.0)
    monkeypatch.setattr(srv.venue_adapter, "positions", {})
    monkeypatch.setattr(srv, "active_position_targets", {})
    monkeypatch.setattr(srv, "position_entry_history", {})
