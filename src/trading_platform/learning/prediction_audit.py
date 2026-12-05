"""Prediction audit: does the bot's stated win probability (and the features behind it) actually predict outcomes?

Two jobs:
1. `snapshot_from_analysis` captures, at entry, the inputs and output of `compute_ml_win_probability` plus the
   consensus score, so each closed trade carries what the model believed when it entered. Without this the model
   can never be trained or scored (until 2026-11-16 nothing was recorded).
2. `audit` scores those records: Brier score of the stated probability vs a no-skill baseline (the expanding
   win rate known at that time), reliability buckets, and each feature's separation between wins and losses.
   The ML critic's vote is only trusted while the audit is not negative (see `model_is_usable`).
"""
from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path
from typing import Any

MIN_SCORED = 30  # a verdict needs at least this many scored trades
DEFAULT_PATH = Path("data/prediction_audit.json")
_cache: dict[str, Any] = {"mtime": None, "doc": None}

FEATURE_KEYS = ("rsi_14", "macd_hist", "vpin", "cvd_buy_ratio", "htf_aligned", "lead_lag_boost", "obi_ratio",
                "composite_score", "conviction_score", "top_pattern_conf", "patterns_confirmed", "kalman_trend")


def snapshot_from_analysis(analysis: dict[str, Any], direction: str, setup: str, regime: str) -> dict[str, Any]:
    """Point-in-time record of what the prediction model saw and said for this entry."""
    g = lambda k: analysis.get(k) or {}  # noqa: E731
    ind, ml, cons = g("indicators"), g("ml_probabilities"), g("multi_agent_consensus")
    cp = g("chart_patterns") if isinstance(g("chart_patterns"), dict) else {}
    pats = cp.get("all_patterns") or cp.get("patterns") or []  # the pattern scanner reports `all_patterns`
    confs = [float(p.get("confidence_pct", 0.0) or 0.0) for p in pats if isinstance(p, dict)]
    kal = str(g("kalman_trend").get("trend_state", "FLAT") or "FLAT")
    feats: dict[str, Any] = {
        "rsi_14": _f(ind.get("rsi_14"), 50.0), "macd_hist": _f(ind.get("macd_hist"), 0.0),
        "vpin": _f(g("order_book_toxicity").get("vpin_proxy"), 0.15),
        "cvd_buy_ratio": _f(g("cvd_analysis").get("buy_ratio_pct"), 50.0),
        "htf_aligned": 1.0 if g("htf_volume_profile").get("htf_aligned", True) else 0.0,
        "lead_lag_boost": _f(g("lead_lag_macro").get("conviction_boost"), 0.0),
        "obi_ratio": _f(g("order_book_toxicity").get("obi_depth_ratio"), 1.0),
        "composite_score": _f(cons.get("composite_score"), 0.0), "conviction_score": _f(cons.get("conviction_score"), 0.0),
        "top_pattern_conf": max(confs) if confs else 0.0,
        "patterns_confirmed": float(sum(1 for p in pats if isinstance(p, dict) and p.get("breakout_confirmed"))),
        "kalman_trend": 1.0 if "UP" in kal or "BULL" in kal else (-1.0 if "DOWN" in kal or "BEAR" in kal else 0.0),
    }
    cr = (g("chart_read").get("features") or {}) if isinstance(g("chart_read"), dict) else {}
    sign = -1.0 if direction == "SHORT" else 1.0
    for k, v in cr.items():   # book-style chart read (features/chart_read.py), stored "in favour of the trade"
        feats[f"cr_{k}"] = sign * _f(v, 0.0)
    fund = g("fundamental_read").get("features") if isinstance(g("fundamental_read"), dict) else None
    if fund and "crowding_tilt" in fund:
        feats["fr_crowding_tilt"] = sign * _f(fund.get("crowding_tilt"), 0.0)
        feats["fr_funding_7d"] = _f(fund.get("funding_7d"), 0.0)
    if fund and "y2_tilt" in fund:
        feats["fr_y2_tilt"] = sign * _f(fund.get("y2_tilt"), 0.0)
    if fund and "whale_tilt" in fund:
        feats["fr_whale_tilt"] = sign * _f(fund.get("whale_tilt"), 0.0)
    if fund and "flow_tilt" in fund:
        feats["fr_flow_tilt"] = sign * _f(fund.get("flow_tilt"), 0.0)
    if direction == "SHORT":  # make directional features "in favour of the trade" so wins/losses are comparable
        feats["cvd_buy_ratio"] = 100.0 - feats["cvd_buy_ratio"]
        feats["macd_hist"], feats["kalman_trend"] = -feats["macd_hist"], -feats["kalman_trend"]
        feats["composite_score"] = -feats["composite_score"]
    return {
        "version": 1, "direction": direction, "setup": setup, "regime": regime,
        "win_probability_pct": _f(ml.get("win_probability_pct"), 50.0), "empirical": bool(ml.get("empirical", False)),
        "sample_size": int(ml.get("sample_size", 0) or 0), "tier": str(ml.get("confidence_tier", "UNCALIBRATED")),
        "expected_value_r": _f(ml.get("expected_value_r"), 0.0), "features": feats,
    }


def audit(trades: list[dict[str, Any]]) -> dict[str, Any]:
    """Score every closed trade that carries a `prediction` snapshot, oldest first."""
    rows = [t for t in trades if isinstance(t.get("prediction"), dict) and t.get("realized_pnl") is not None]
    rows.sort(key=lambda t: str(t.get("close_time") or t.get("time") or ""))
    n = len(rows)
    out: dict[str, Any] = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "scored": n,
                           "min_scored": MIN_SCORED, "with_prediction_total": n, "legacy_features": _legacy(trades)}
    if n == 0:
        out.update(verdict="no_data", skill=None, brier_model=None, brier_baseline=None, reliability=[], features=[])
        return out
    bs_model = bs_base = 0.0
    wins_so_far = 0
    stated_only: list[tuple[float, int]] = []
    for i, t in enumerate(rows):
        y = 1 if float(t["realized_pnl"]) > 0 else 0
        p = float(t["prediction"].get("win_probability_pct", 50.0)) / 100.0
        p = min(0.99, max(0.01, p))
        base = (wins_so_far + 1.0) / (i + 2.0)  # Laplace expanding win rate: what a no-model forecaster knew then
        bs_model += (p - y) ** 2
        bs_base += (base - y) ** 2
        wins_so_far += y
        stated_only.append((p, y))
    brier_model, brier_base = bs_model / n, bs_base / n
    skill = 1.0 - brier_model / brier_base if brier_base > 0 else 0.0
    non_neutral = sum(1 for p, _ in stated_only if abs(p - 0.5) > 1e-9)
    out.update(brier_model=round(brier_model, 4), brier_baseline=round(brier_base, 4), skill=round(skill, 4),
               win_rate=round(wins_so_far / n, 4), non_neutral_forecasts=non_neutral,
               reliability=_reliability(stated_only), features=_feature_table(rows))
    if n < MIN_SCORED:
        out["verdict"] = "insufficient"
    elif non_neutral < MIN_SCORED:
        out["verdict"] = "neutral_only"  # the model has only ever said 50%: nothing to trust or distrust
    else:
        out["verdict"] = "usable" if skill > 0 else "no_skill"
    return out


def model_is_usable(path: Path | str = DEFAULT_PATH, max_age_s: float = 300.0) -> tuple[bool, str]:
    """Fail-open: True unless a recent audit with enough non-neutral forecasts shows no skill."""
    doc = load(path, max_age_s)
    if not doc:
        return True, "no audit yet"
    v = str(doc.get("verdict", "no_data"))
    if v == "no_skill":
        return False, f"prediction audit: Brier skill {doc.get('skill')} on n={doc.get('scored')} (model worse than base rate)"
    return True, f"prediction audit: {v} (n={doc.get('scored')}, skill={doc.get('skill')})"


def feature_is_antipredictive(feature: str, min_n: int = 50, r_max: float = -0.15,
                              path: Path | str = DEFAULT_PATH, max_age_s: float = 900.0) -> bool:
    """True when a recent audit shows this feature correlating NEGATIVELY with winning on enough trades.

    Fail-open: returns False when there is no audit or not enough data. Used to stop ranking entries by a
    score that has been losing more often the higher it is, without flipping it (that would overfit).
    """
    doc = load(path, max_age_s)
    if not doc:
        return False
    for row in doc.get("features") or []:
        if row.get("feature") == feature:
            return int(row.get("n", 0)) >= min_n and float(row.get("r", 0.0)) <= r_max
    return False


def write(report: dict[str, Any], path: Path | str = DEFAULT_PATH) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(report, indent=1, default=float), encoding="utf-8")
    os.replace(tmp, p)
    _cache.update(mtime=None, doc=None)


def load(path: Path | str = DEFAULT_PATH, max_age_s: float = 300.0) -> dict[str, Any] | None:
    p = Path(path)
    try:
        mtime = p.stat().st_mtime
    except OSError:
        return None
    if _cache["doc"] is not None and _cache["mtime"] == mtime and _cache.get("path") == str(p):
        return _cache["doc"]
    try:
        doc = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    _cache.update(mtime=mtime, doc=doc, path=str(p))
    return doc


# ----------------------------------------------------------------------------- helpers
def _f(v: Any, default: float) -> float:
    try:
        x = float(v)
        return x if math.isfinite(x) else default
    except (TypeError, ValueError):
        return default


def _reliability(pairs: list[tuple[float, int]]) -> list[dict[str, Any]]:
    bins = [(0.0, 0.4), (0.4, 0.48), (0.48, 0.52), (0.52, 0.6), (0.6, 1.01)]
    out = []
    for lo, hi in bins:
        sel = [(p, y) for p, y in pairs if lo <= p < hi]
        if sel:
            out.append({"bin": f"{lo*100:.0f}-{min(hi,1.0)*100:.0f}%", "n": len(sel),
                        "predicted": round(sum(p for p, _ in sel) / len(sel) * 100.0, 1),
                        "observed": round(sum(y for _, y in sel) / len(sel) * 100.0, 1)})
    return out


def _separation(vals: list[tuple[float, int]]) -> dict[str, Any] | None:
    """Point-biserial correlation between a feature and the win/loss outcome, with group means."""
    if len(vals) < 10:
        return None
    w = [v for v, y in vals if y]
    l_ = [v for v, y in vals if not y]
    if not w or not l_:
        return None
    xs = [v for v, _ in vals]
    mean, var = sum(xs) / len(xs), 0.0
    var = sum((x - mean) ** 2 for x in xs) / len(xs)
    if var <= 0:
        return {"n": len(vals), "mean_win": round(sum(w) / len(w), 3), "mean_loss": round(sum(l_) / len(l_), 3), "r": 0.0}
    p = len(w) / len(vals)
    r = (sum(w) / len(w) - sum(l_) / len(l_)) * math.sqrt(p * (1 - p)) / math.sqrt(var)
    return {"n": len(vals), "mean_win": round(sum(w) / len(w), 3), "mean_loss": round(sum(l_) / len(l_), 3), "r": round(r, 3)}


def _feature_table(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    table = []
    for k in FEATURE_KEYS:
        vals = [(_f(t["prediction"].get("features", {}).get(k), float("nan")), 1 if float(t["realized_pnl"]) > 0 else 0) for t in rows]
        vals = [(v, y) for v, y in vals if math.isfinite(v)]
        s = _separation(vals)
        if s:
            table.append({"feature": k, **s})
    table.sort(key=lambda d: -abs(d["r"]))
    return table


def _legacy(trades: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The chart-analysis fields that were recorded before predictions were: do any of them separate wins from losses?"""
    rows = [t for t in trades if isinstance(t.get("entry_analysis"), dict) and t.get("realized_pnl") is not None]
    if not rows:
        return []
    out = []
    for name, fn in (("top_pattern_conf", lambda e: max([float(p.get("confidence_pct", 0) or 0) for p in e.get("patterns", []) if isinstance(p, dict)] or [0.0])),
                     ("patterns_confirmed", lambda e: float(sum(1 for p in e.get("patterns", []) if isinstance(p, dict) and p.get("breakout_confirmed")))),
                     ("n_levels", lambda e: float(len(e.get("levels", []) or []))),
                     ("atr_pct", lambda e: _f(e.get("atr"), 0.0) / max(1e-9, _f(e.get("price"), 1.0)) * 100.0)):
        vals = [(fn(t["entry_analysis"]), 1 if float(t["realized_pnl"]) > 0 else 0) for t in rows]
        s = _separation(vals)
        if s:
            out.append({"feature": name, **s})
    return out
