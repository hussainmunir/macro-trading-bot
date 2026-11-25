"""Prediction audit: snapshot orientation, Brier skill verdicts, and the fail-open usability gate."""
from __future__ import annotations

from pathlib import Path

from trading_platform.learning import prediction_audit as pa


def _trade(i: int, p: float, win: bool, feat: float = 0.0) -> dict:
    return {"close_time": f"2026-11-{1 + i // 24:02d}T{i % 24:02d}:00:00", "realized_pnl": 1.0 if win else -1.0,
            "prediction": {"win_probability_pct": p, "features": {"rsi_14": feat}}}


def test_snapshot_orients_features_to_the_trade() -> None:
    analysis = {"indicators": {"rsi_14": 61, "macd_hist": 0.4}, "cvd_analysis": {"buy_ratio_pct": 70},
                "ml_probabilities": {"win_probability_pct": 58.0, "empirical": True, "sample_size": 25},
                "multi_agent_consensus": {"composite_score": 2.0}, "kalman_trend": {"trend_state": "STRONG_UPTREND"}}
    s = pa.snapshot_from_analysis(analysis, "SHORT", "X", "R")
    assert s["win_probability_pct"] == 58.0 and s["sample_size"] == 25
    f = s["features"]
    assert f["cvd_buy_ratio"] == 30.0 and f["macd_hist"] == -0.4 and f["kalman_trend"] == -1.0 and f["composite_score"] == -2.0


def test_verdicts() -> None:
    assert pa.audit([])["verdict"] == "no_data"
    assert pa.audit([_trade(i, 50.0, i % 2 == 0) for i in range(40)])["verdict"] == "neutral_only"
    assert pa.audit([_trade(i, 70.0, True) for i in range(10)])["verdict"] == "insufficient"
    good = pa.audit([_trade(i, 75.0 if i % 2 else 25.0, bool(i % 2), feat=float(i % 2)) for i in range(60)])
    assert good["verdict"] == "usable" and good["skill"] > 0.5
    assert good["features"][0]["feature"] == "rsi_14" and good["features"][0]["r"] > 0.9
    bad = pa.audit([_trade(i, 25.0 if i % 2 else 75.0, bool(i % 2)) for i in range(60)])
    assert bad["verdict"] == "no_skill" and bad["skill"] < 0


def test_usability_gate_is_fail_open(tmp_path: Path) -> None:
    p = tmp_path / "a.json"
    assert pa.model_is_usable(p)[0] is True  # no audit yet
    pa.write({"verdict": "neutral_only", "scored": 40, "skill": 0.0}, p)
    assert pa.model_is_usable(p)[0] is True
    pa.write({"verdict": "no_skill", "scored": 60, "skill": -0.4}, p)
    ok, why = pa.model_is_usable(p)
    assert ok is False and "skill" in why
