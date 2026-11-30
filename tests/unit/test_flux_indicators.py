import random

from trading_platform.features.flux_indicators import (
    compute_fair_value_gaps,
    compute_flux_suite,
    compute_kalman_bollinger,
    compute_liquidity_sweep,
)


def _walk(n=150, seed=3):
    random.seed(seed)
    p, o, h, lo, c, v = 100.0, [], [], [], [], []
    for _ in range(n):
        op = p
        p *= 1 + random.uniform(-0.004, 0.004)
        o.append(op); c.append(p)
        h.append(max(op, p) * 1.001); lo.append(min(op, p) * 0.999); v.append(10 + random.random() * 5)
    return o, h, lo, c, v


def test_suite_runs_and_is_finite():
    out = compute_flux_suite(*_walk())
    assert "kalman_mid" in out and "ratr_pos" in out and "st_dir" in out
    assert all(x == x for x in out.values())  # no NaN


def test_bullish_fvg_detected_with_quality():
    o, h, lo, c, v = ([100.0] * 60, [100.5] * 60, [99.5] * 60, [100.0] * 60, [10.0] * 60)
    # force a displacement gap on bars 40-42, then drift above it
    for i, (op, hi, low, cl, vol) in {40: (100, 100.5, 99.5, 100, 10), 41: (100, 104, 100, 103.9, 40), 42: (103.9, 105, 102, 104.5, 10)}.items():
        o[i], h[i], lo[i], c[i], v[i] = op, hi, low, cl, vol
    for i in range(43, 60):
        o[i] = h[i] = c[i] = 106.0; lo[i] = 103.0; v[i] = 10
    r = compute_fair_value_gaps(o, h, lo, c, v)
    assert r and r["fvg_bull_quality"] >= 2 and r["fvg_bull_dist_atr"] > 0


def test_liquidity_sweep_bull():
    o, h, lo, c, v = _walk(80)
    base = min(lo[-30:-8])
    lo[-1] = base * 0.99; c[-1] = base * 1.01; h[-1] = base * 1.02; o[-1] = base * 1.0
    r = compute_liquidity_sweep(h, lo, c)
    assert r is not None and r["liq_sweep_bull"] == 1.0


def test_kalman_bb_ordering():
    r = compute_kalman_bollinger(_walk()[3])
    assert r["kalman_bb_lower"] < r["kalman_mid"] < r["kalman_bb_upper"]


def test_flux_gate_blocks_adverse_and_ignores_missing():
    from trading_platform.agents.skills_adapter import evaluate_hummingbot_strategies as ev

    base = {"bb_percent_b": 0.5, "macd_hist": 0.1, "macd": 0.1, "supertrend_direction": 1.0, "supertrend_distance_pct": 1.0,
            "bb_width": 0.01, "natr_14": 0.5, "adx_14": 30, "plus_di": 30, "minus_di": 10}
    clean = ev(100.0, base, "LONG")
    assert clean["total_strategies_count"] == 5 and clean["is_authorized"]
    bad = ev(100.0, {**base, "liq_sweep_bear": 1.0, "kalman_bb_pos": 0.99}, "LONG")
    flux = next(v for v in bad["verdicts"] if v["strategy"] == "flux_smart_money")
    assert not flux["passed"] and bad["total_strategies_count"] == 6 and bad["is_authorized"]  # 5/6 still passes
    worse = ev(100.0, {**base, "liq_sweep_bear": 1.0, "adx_14": 5}, "LONG")
    assert not worse["is_authorized"]
    ok = ev(100.0, {**base, "liq_sweep_bull": 1.0, "kalman_bb_pos": 0.5}, "LONG")
    assert ok["is_authorized"] and ok["passed_strategies_count"] == 6


def test_flux_signals_are_generated_and_regime_gated(monkeypatch):
    from trading_platform.agents import setup_policy
    from trading_platform.agents.skills_adapter import evaluate_entry_timing

    # detector test: isolate from the live fail-closed policy file (Flux setups are not validated yet)
    monkeypatch.setattr(setup_policy, "is_disabled", lambda name: (False, ""))

    ind = {"rsi_14": 40.0, "kalman_bb_pos": 0.2, "liq_sweep_bull": 1.0, "sma_9": 100.0, "sma_21": 100.0, "atr_14": 1.0}
    sig = evaluate_entry_timing("BTC-USDT", 100.0, ind, regime="MEAN_REVERSION_RANGE")
    assert sig.triggered and sig.setup_name == "FluxLiquiditySweepLong" and sig.direction == "LONG"
    # trend-family flux signal is blocked in a range regime (agents/regime gate still apply)
    ind2 = {"rsi_14": 55.0, "st_flip_confirmed": 1.0, "adx_14": 30.0, "macd_hist": 0.2, "sma_9": 100.0, "sma_21": 100.0}
    assert not evaluate_entry_timing("BTC-USDT", 100.0, ind2, regime="MEAN_REVERSION_RANGE").triggered
    from trading_platform.agents.skills_adapter import _iter_entry_candidates
    assert "FluxSuperTrendVolumeLong" in [c.setup_name for c in _iter_entry_candidates("BTC-USDT", 100.0, ind2)]


def test_4h_trend_setups_fire_in_downtrend():
    from trading_platform.agents.mtf_pattern_strategy import OHLCVBar, detect_trend_4h_signals

    bars, p = [], 200.0
    for i in range(230):
        p *= 0.997
        bars.append(OHLCVBar(ts=i * 14400, open=p * 1.002, high=p * 1.006, low=p * 0.994, close=p, volume=10))
    # mother bar, inside bar, breakdown bar
    m = bars[-1].close
    bars += [OHLCVBar(230 * 14400, m, m * 1.02, m * 0.98, m * 0.99, 10),
             OHLCVBar(231 * 14400, m * 0.99, m * 1.01, m * 0.985, m * 0.995, 10),
             OHLCVBar(232 * 14400, m * 0.995, m * 0.996, m * 0.97, m * 0.975, 10)]
    hit = detect_trend_4h_signals(bars, m * 0.975)
    assert hit and hit.setup_name == "Pattern_InsideBarBreakdownShort4h" and hit.direction == "SHORT"
    assert hit.stop_loss > m * 0.975 > hit.take_profit
    assert detect_trend_4h_signals(bars[:100], m) is None  # not enough history
