"""Live-ledger audit: real losing setups get disabled, evidence ages out, replay never overrides it."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

from trading_platform.agents import setup_policy
from trading_platform.learning import live_audit


def _ledger(path, now):
    rows = []
    for i in range(40):  # 40 scalps: 12 small wins, 28 losses -> PF well under 0.75
        pnl = 0.3 if i % 10 < 3 else -0.5
        rows.append({"setup": "Sub1m_MicroMomentum", "realized_pnl": pnl, "fees_usd": 0.15,
                     "close_time": (now - timedelta(hours=i)).strftime("%Y-%m-%d %H:%M:%S")})
    for i in range(5):  # too few trades to judge
        rows.append({"setup": "OpeningRangeBreakout", "realized_pnl": -1.0, "fees_usd": 0.1,
                     "close_time": (now - timedelta(hours=i)).isoformat()})
    path.write_text(json.dumps(rows))


def test_disable_then_restore_after_window(tmp_path, monkeypatch):
    now = datetime(2026, 11, 16, 12, tzinfo=UTC)
    ledger, policy = tmp_path / "ledger.json", tmp_path / "policy.json"
    _ledger(ledger, now)
    monkeypatch.setattr(setup_policy, "_POLICY_PATH", policy)
    setup_policy.reset_cache()

    changes = live_audit.audit(ledger, policy, now=now)
    assert [(c["setup"], c["to"]) for c in changes] == [("Sub1m_MicroMomentum", "DISABLE")]
    doc = json.loads(policy.read_text())
    assert doc["setups"]["Sub1m_MicroMomentum"]["source"] == "live_ledger"
    assert "OpeningRangeBreakout" not in doc["setups"]
    disabled, reason = setup_policy.is_disabled("Sub1m_MicroMomentum")
    assert disabled and "live paper ledger" in reason and "trades=40" in reason

    assert live_audit.audit(ledger, policy, now=now) == []  # idempotent
    later = now + timedelta(days=31)  # evidence aged out of the window
    changes = live_audit.audit(ledger, policy, now=later)
    assert [(c["setup"], c["to"]) for c in changes] == [("Sub1m_MicroMomentum", "ENABLE")]
    assert not setup_policy.is_disabled("Sub1m_MicroMomentum")[0]


def test_early_stop_disables_a_clear_loser_before_30_trades(tmp_path, monkeypatch):
    """13 trades, 2 tiny wins, 11 near-full-stop losses (the real TrendContinuation record) -> disabled now."""
    now = datetime(2026, 11, 17, 0, tzinfo=UTC)
    ledger, policy = tmp_path / "ledger.json", tmp_path / "policy.json"
    rows = []
    for i in range(13):
        pct = 0.12 if i in (3, 9) else -1.1 - 0.05 * (i % 4)
        rows.append({"setup": "TrendContinuation", "realized_pnl": pct * 0.15, "pnl_pct": pct, "fees_usd": 0.03,
                     "close_time": (now - timedelta(hours=i)).isoformat()})
    for i in range(14):  # losing on balance but noisy (t around -1): not enough to act on yet
        pct = 1.4 if i % 2 else -1.9
        rows.append({"setup": "ChartPattern_BearFlag", "realized_pnl": pct * 0.15, "pnl_pct": pct, "fees_usd": 0.03,
                     "close_time": (now - timedelta(hours=i)).isoformat()})
    ledger.write_text(json.dumps(rows))
    monkeypatch.setattr(setup_policy, "_POLICY_PATH", policy)
    setup_policy.reset_cache()

    changes = live_audit.audit(ledger, policy, now=now)
    assert [(c["setup"], c["to"]) for c in changes] == [("TrendContinuation", "DISABLE")]
    assert "early-stop" in changes[0]["evidence"] and "trades=13" in changes[0]["evidence"]
    assert live_audit.audit(ledger, policy, now=now) == []  # stays disabled, no flapping
    setup_policy.reset_cache()


def test_research_service_never_overrides_live_entry(tmp_path):
    from trading_platform.learning.research_service import ResearchService

    policy = tmp_path / "p.json"
    policy.write_text(json.dumps({"setups": {"X": {"status": "DISABLE", "source": "live_ledger", "evidence": "live"}}}))
    svc = ResearchService(state_path=tmp_path / "s.json", runs_dir=tmp_path / "r", policy_path=policy,
                          validation_json=tmp_path / "v.json")
    report = {"by_setup": {"X": {"flag": "KEEP", "overall": {"trades": 50, "win_rate": 0.6, "profit_factor": 1.5, "avg_r": 0.2}}}}
    assert svc._apply_results(report) == []
    assert json.loads(policy.read_text())["setups"]["X"]["status"] == "DISABLE"
