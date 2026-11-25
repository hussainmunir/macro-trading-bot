"""The swarm feed routes real scan decisions between agents and never breaks the scan path."""
from __future__ import annotations

from trading_platform.api import dashboard_api as da


def test_scan_notes_become_routed_messages():
    da._SWARM.clear()
    status: dict = {}
    da.note_scan(status, "BTC-USDT", "AI_VETO", "AI pre-trade gate vetoed: weak")
    da.note_scan(status, "ETH-USDT", "SIGNAL_TAKEN", "Opened LONG on orb.")
    da.note_scan(status, "SOL-USDT", "SOMETHING_NEW", "unmapped codes are ignored")
    msgs = list(da._SWARM)
    assert [(m["from"], m["to"], m["tone"]) for m in msgs] == [("aigate", "scanner", "warn"), ("scanner", "venue", "ok")]
    assert status["SOL-USDT"]["code"] == "SOMETHING_NEW"  # scan status itself is unaffected
    assert len({m["id"] for m in msgs}) == 2


def test_swarm_endpoint_shape_and_since():
    from fastapi.testclient import TestClient

    from trading_platform.api.server import app

    da._SWARM.clear()
    da.swarm_emit("risk", "scanner", "warn", "x1")
    c = TestClient(app)
    d = c.get("/api/v1/dashboard/swarm").json()
    assert {"scanner", "venue", "risk", "health"} <= set(d["agents"])
    last = d["messages"][-1]["id"]
    da.swarm_emit("risk", "scanner", "warn", "x2")
    d2 = c.get(f"/api/v1/dashboard/swarm?since={last}").json()
    assert [m["text"] for m in d2["messages"] if m["kind"] == "msg"] == ["x2"]
