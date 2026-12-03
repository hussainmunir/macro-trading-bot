"""Ebook setups (shadow logger) and adopted book filters."""
from __future__ import annotations

import json

from trading_platform.learning import shadow_setups as ss
from trading_platform.strategies import book_context as bc
from trading_platform.strategies import book_setups as bs


def _bars(n, start=100.0, step=0.0, t0=1_700_000_000_000):
    out = []
    p = start
    for i in range(n):
        o = p
        p = p + step
        out.append((t0 + i * 900_000, o, max(o, p) + 0.2, min(o, p) - 0.2, p))
    return out


def test_book_context_short_history_never_blocks():
    assert all(bc.book_context(_bars(10), 1).values())


def test_book_filter_block_uses_adopted_file(tmp_path):
    f = tmp_path / "bf.json"
    f.write_text(json.dumps({"adopted": {"SetupX": ["htf_bias"]}}))
    falling = _bars(220, start=200.0, step=-0.3)
    assert bc.book_filter_block("SetupX", "LONG", falling, path=f)          # long below EMA200 -> blocked
    assert bc.book_filter_block("SetupX", "SHORT", falling, path=f) is None
    assert bc.book_filter_block("OtherSetup", "LONG", falling, path=f) is None


def test_rejected_setups_are_not_shadowed():
    act = ss.active_setups()
    assert "Book_S4_CHoCH_OTE" in act and "Book_N1_InversionFVG" in act
    assert "Book_N2_SMTDivergence" not in act and "Book_N3_InducementSweep" not in act


def test_resolve_stop_first_and_target():
    t = {"direction": 1, "entry": 100.0, "stop": 99.0, "target": 102.0, "signal_ts": 0, "max_bars": 10}
    both = [(1, 100, 102.5, 98.5, 100)]
    assert ss.ShadowSetupLogger.resolve(t, both)["exit_reason"] == "STOP"
    win = [(1, 100, 100.5, 99.5, 100), (2, 100, 102.5, 99.8, 102)]
    r = ss.ShadowSetupLogger.resolve(t, win)
    assert r["exit_reason"] == "TARGET" and 1.5 < r["r"] < 2.0
    assert ss.ShadowSetupLogger.resolve(t, [(1, 100, 100.5, 99.5, 100)]) is None   # still open


def test_shadow_cycle_logs_and_scores(tmp_path, monkeypatch):
    bars = _bars(300)

    def fake_gen(b):
        yield len(b) - 1, 1, b[-1][4], b[-1][4] - 1.0, b[-1][4] + 2.0, 20

    monkeypatch.setattr(bs, "SHADOW_SETUPS", {"Fake": {"fn": fake_gen, "tf": "15m", "symbols": ["BTCUSDT"]}})
    data = {"bars": bars}
    lg = ss.ShadowSetupLogger(tmp_path / "st.json", tmp_path / "tr.jsonl", fetcher=lambda s, n: data["bars"])
    assert lg.run_cycle() == {"opened": 1, "closed": 0, "open": 1}
    assert lg.run_cycle()["opened"] == 0                                         # deduped
    last = bars[-1]
    data["bars"] = bars + [(last[0] + 900_000, last[4], last[4] + 3, last[4] - 0.1, last[4] + 2.5)]
    res = lg.run_cycle()
    assert res["closed"] == 1
    rep = lg.report()["setups"]["Fake"]
    assert rep["trades"] == 1 and rep["status"] == "COLLECTING" and rep["expectancy_r"] > 1.5


def test_generators_run_on_real_shaped_data():
    import math
    bars = []
    p = 100.0
    for i in range(600):
        o = p
        p = 100 + 8 * math.sin(i / 15) + 3 * math.sin(i / 4)
        bars.append((i * 900_000, o, max(o, p) + 0.3, min(o, p) - 0.3, p))
    for name in bs.SHADOW_SETUPS:
        sigs = bs.run_setup(name, bars, bars if bs.SHADOW_SETUPS[name].get("ref") else None)
        for i, d, e, s, t, mb in sigs:
            assert d in (1, -1) and (e - s) * d > 0 and (t - e) * d > 0


def test_chart_read_series_and_summary():
    import math
    from trading_platform.features import chart_read as cr
    bars, p = [], 100.0
    for i in range(900):
        o = p
        p = 100 + 0.02 * i + 4 * math.sin(i / 20)
        bars.append((1_700_000_000_000 + i * 3_600_000, o, max(o, p) + 0.3, min(o, p) - 0.3, p))
    s = cr.chart_read_series(bars)
    assert s[100] is None and s[-1] is not None and set(s[-1]) == set(cr.FEATURES)
    res = cr.chart_read(bars)
    assert res["available"] and res["summary"] and res["features"]["ema_stack"] == 1.0


def test_fundamental_features_math():
    from datetime import date
    from trading_platform.features import fundamental_read as fr
    days = [(date(2026, 1, 1).fromordinal(date(2026, 1, 1).toordinal() + i), 2.0 - 0.01 * i) for i in range(40)]
    usd = [(d, 120.0) for d, _ in days]
    f = fr.gold_features(days[-1][0], days, usd, days)
    assert f["real_yield_chg_20d"] < 0 and f["dollar_chg_20d"] == 0
    hist = [(i, 0.0001) for i in range(300)] + [(300, 0.001)]
    ff = fr.funding_features(hist, 300)
    assert ff["funding_z"] > 0


def test_snapshot_includes_chart_and_fundamental_reads():
    from trading_platform.learning import prediction_audit as pa
    snap = pa.snapshot_from_analysis({"chart_read": {"features": {"struct_1h": 1.0}},
                                      "fundamental_read": {"features": {"crowding_tilt": 0.5, "funding_7d": 1.2}}},
                                     "SHORT", "X", "NEUTRAL")
    assert snap["features"]["cr_struct_1h"] == -1.0 and snap["features"]["fr_crowding_tilt"] == -0.5
