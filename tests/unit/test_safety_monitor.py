from datetime import UTC, datetime, timedelta

from trading_platform.risk import safety_monitor as sm
from trading_platform.risk.kill_switch import KillSwitch


def _mon(tmp_path, alerts=None):
    ks = KillSwitch(tmp_path / "ks.active")
    return ks, sm.SafetyMonitor(ks, alert_fn=(lambda *a: alerts.append(a)) if alerts is not None else None,
                                kill_file=tmp_path / "KILL", state_path=None)


def test_kill_file_trips_and_alerts(tmp_path):
    alerts = []
    ks, m = _mon(tmp_path, alerts)
    assert not m.check_kill_file() and not ks.is_active()
    (tmp_path / "KILL").write_text("")
    assert m.check_kill_file() and ks.is_active() and alerts[0][1] == "critical"


def test_monthly_loss_trip_respects_limit_window_and_ack(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFETY_MAX_MONTHLY_LOSS_PCT", "10")
    ks, m = _mon(tmp_path)
    now = datetime.now(UTC)
    old = {"close_time": (now - timedelta(days=40)).strftime("%Y-%m-%d %H:%M:%S"), "realized_pnl": -500}
    recent = {"close_time": (now - timedelta(days=2)).strftime("%Y-%m-%d %H:%M:%S"), "realized_pnl": -50}
    assert not m.check_monthly_loss([old, recent], equity=900)   # 50/950 = 5.3%
    recent["realized_pnl"] = -150
    m.acknowledge()
    assert not m.check_monthly_loss([recent], equity=900) and not ks.is_active()
    m.loss_ack_until = 0
    assert m.check_monthly_loss([recent], equity=900) and not ks.is_active()  # 14.3%: warns, never pauses


def test_armed_at_ignores_older_losses():
    now = datetime.now(UTC)
    t = [{"close_time": (now - timedelta(days=5)).isoformat(), "realized_pnl": -100}]
    assert sm.trailing_month_loss(t, 100, since=now - timedelta(days=1)) == (0.0, 0.0)


def test_slippage_direction_and_trip(tmp_path, monkeypatch):
    monkeypatch.setenv("SAFETY_MAX_SLIPPAGE_PCT", "0.5")
    ks, m = _mon(tmp_path)
    assert m.check_fill("X", "buy", 100.0, 99.0) < 0 and not ks.is_active()   # better fill
    assert abs(m.check_fill("X", "sell", 100.0, 99.7) - 0.3) < 1e-9 and not ks.is_active()
    m.check_fill("X", "buy", 100.0, 100.8)
    assert not ks.is_active()  # slippage warns only


def test_deduper_blocks_repeat_and_reused_key(tmp_path):
    d = sm.OrderDeduper(tmp_path / "keys.json", window_s=15)
    assert d.claim("BTC", "buy", True, now=1000) is None
    assert "duplicate" in d.claim("BTC", "buy", True, now=1005)
    assert d.claim("BTC", "buy", True, now=1020) is None
    assert d.claim("BTC", "sell", False, now=1021) is None and d.claim("BTC", "sell", False, now=1022) is None
    assert d.claim("ETH", "buy", True, key="k1", now=2000) is None
    d2 = sm.OrderDeduper(tmp_path / "keys.json")  # persisted across restarts
    assert "k1" in d2.claim("ETH", "buy", True, key="k1", now=2100)
    d2.release("ETH", "buy", "k1")
    assert d2.claim("ETH", "buy", True, key="k1", now=2200) is None
