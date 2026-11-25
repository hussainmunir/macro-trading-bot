"""A server that died mid-research must not leave the research service wedged on 'running'."""
from __future__ import annotations

import json

from trading_platform.learning.research_service import ResearchService


def test_interrupted_run_is_cleared_on_boot(tmp_path):
    state = tmp_path / "state.json"
    state.write_text(json.dumps({
        "history": [], "status": "running", "last_run": None, "next_run_at": "2020-01-01T00:00:00+00:00",
        "current_run": {"run_id": "r1", "started_at": "2026-11-14T23:02:36+00:00", "status": "running"},
    }))
    svc = ResearchService(state_path=state, runs_dir=tmp_path / "runs", policy_path=tmp_path / "p.json",
                          validation_json=tmp_path / "v.json")
    st = svc.status()
    assert st["status"] == "idle" and st["current_run"] is None
    assert st["history"][0]["status"] == "interrupted" and "restarted" in st["history"][0]["error"]
    assert json.loads(state.read_text())["status"] == "idle"  # persisted, so the next boot is clean too


def test_clean_state_is_untouched(tmp_path):
    svc = ResearchService(state_path=tmp_path / "s.json", runs_dir=tmp_path / "r", policy_path=tmp_path / "p.json",
                          validation_json=tmp_path / "v.json")
    assert svc.status()["status"] == "idle" and svc.status()["history"] == []
