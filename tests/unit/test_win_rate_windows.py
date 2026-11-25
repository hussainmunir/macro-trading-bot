from datetime import UTC, datetime, timedelta

from trading_platform.api.dashboard_logic import win_rate_windows


def test_windows_split_by_close_time():
    now = datetime(2026, 11, 21, tzinfo=UTC)
    def t(days_ago, pnl):
        return {"close_time": (now - timedelta(days=days_ago)).isoformat(), "realized_pnl": pnl}
    w = win_rate_windows([t(0.5, 1), t(2, -1), t(5, 1), t(20, -1), t(100, 1)], now)
    assert (w["1d"]["trades"], w["1d"]["win_rate_pct"]) == (1, 100.0)
    assert w["3d"]["trades"] == 2 and w["1w"]["trades"] == 3
    assert w["1m"]["trades"] == 4 and w["all"]["trades"] == 5
    assert w["all"]["win_rate_pct"] == 60.0
