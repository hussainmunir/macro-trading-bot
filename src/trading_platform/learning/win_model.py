"""Learned win-probability model over the entry-time prediction snapshot.

Why: the prediction audit (2026-12-01, 240 trades) showed the old ML probability always said 50%, and the
bot's own ranking scores were *anti*-predictive (composite_score r=-0.22, conviction_score r=-0.16), while
pattern confirmation (+0.20), top pattern confidence (+0.17) and order-book imbalance (+0.11) helped. The
bot had the right inputs but weighted them the wrong way.

This fits a small L2-regularised logistic regression on the snapshots the bot already records, validates it
walk-forward (train only on trades closed before each scored trade), and only becomes active when that
out-of-sample test shows real skill. Active entries whose probability falls in the worst third of the
out-of-sample distribution are refused.
"""
from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path
from typing import Any

FEATURES = ("rsi_14", "macd_hist", "vpin", "cvd_buy_ratio", "htf_aligned", "obi_ratio", "composite_score",
            "conviction_score", "top_pattern_conf", "patterns_confirmed", "kalman_trend")
DEFAULT_PATH = Path("data/win_model.json")
MIN_TRAIN = 150          # trades with snapshots needed before the model may gate anything
WARMUP = 80              # walk-forward: first trade scored out-of-sample
MIN_AUC = 0.58
L2 = 20.0
_cache: dict[str, Any] = {"mtime": None, "doc": None}


def _vec(features: dict[str, Any], direction: str) -> list[float]:
    x = []
    for k in FEATURES:
        try:
            v = float(features.get(k) or 0.0)
        except (TypeError, ValueError):
            v = 0.0
        if not math.isfinite(v):
            v = 0.0
        if k == "obi_ratio":
            v = math.log(max(0.05, min(20.0, v or 1.0)))
        x.append(v)
    x.append(1.0 if str(direction).upper() == "SHORT" else 0.0)
    return x


def _fit(X: list[list[float]], Y: list[int], l2: float = L2, iters: int = 400, lr: float = 0.1) -> dict[str, Any]:
    d, n = len(X[0]), len(X)
    mu = [sum(x[j] for x in X) / n for j in range(d)]
    sd = [max(1e-9, math.sqrt(sum((x[j] - mu[j]) ** 2 for x in X) / n)) for j in range(d)]
    Z = [[(x[j] - mu[j]) / sd[j] for j in range(d)] for x in X]
    w = [0.0] * d
    pos = sum(Y)
    b = math.log((pos + 1.0) / (n - pos + 1.0))
    for _ in range(iters):
        gw, gb = [0.0] * d, 0.0
        for z, y in zip(Z, Y):
            e = _sigmoid(b + sum(a * c for a, c in zip(w, z))) - y
            gb += e
            for j in range(d):
                gw[j] += e * z[j]
        b -= lr * gb / n
        for j in range(d):
            w[j] -= lr * (gw[j] / n + l2 * w[j] / n)
    return {"w": w, "b": b, "mu": mu, "sd": sd}


def _sigmoid(t: float) -> float:
    t = max(-30.0, min(30.0, t))
    return 1.0 / (1.0 + math.exp(-t))


def _prob(m: dict[str, Any], x: list[float]) -> float:
    return _sigmoid(m["b"] + sum(a * (x[j] - m["mu"][j]) / m["sd"][j] for j, a in enumerate(m["w"])))


def train(trades: list[dict[str, Any]]) -> dict[str, Any]:
    rows = [t for t in trades if isinstance(t.get("prediction"), dict) and t.get("realized_pnl") is not None
            and isinstance(t["prediction"].get("features"), dict)]
    rows.sort(key=lambda t: str(t.get("close_time") or ""))
    n = len(rows)
    doc: dict[str, Any] = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "n": n,
                           "features": list(FEATURES) + ["is_short"], "active": False}
    if n < MIN_TRAIN:
        doc["reason"] = f"only {n} trades with snapshots (need {MIN_TRAIN})"
        return doc
    X = [_vec(t["prediction"]["features"], t["prediction"].get("direction", "LONG")) for t in rows]
    Y = [1 if float(t["realized_pnl"]) > 0 else 0 for t in rows]
    pairs: list[tuple[float, int, float]] = []
    bs = bb = 0.0
    m: dict[str, Any] = {}
    for i in range(WARMUP, n):
        if not m or (i - WARMUP) % 10 == 0:
            m = _fit(X[:i], Y[:i])
        p = _prob(m, X[i])
        base = sum(Y[:i]) / i
        bs += (p - Y[i]) ** 2
        bb += (base - Y[i]) ** 2
        pairs.append((p, Y[i], float(rows[i]["realized_pnl"])))
    pos = [p for p, y, _ in pairs if y]
    neg = [p for p, y, _ in pairs if not y]
    auc = (sum((a > c) + 0.5 * (a == c) for a in pos for c in neg) / (len(pos) * len(neg))) if pos and neg else 0.5
    skill = 1.0 - bs / bb if bb > 0 else 0.0
    ps = sorted(p for p, _, _ in pairs)
    cutoff = ps[len(ps) // 3]
    kept = [(y, pnl) for p, y, pnl in pairs if p >= cutoff]
    cut = [(y, pnl) for p, y, pnl in pairs if p < cutoff]
    final = _fit(X, Y)
    doc.update(
        model=final, cutoff=round(cutoff, 4), oos_n=len(pairs), oos_auc=round(auc, 3), oos_skill=round(skill, 4),
        oos_kept={"n": len(kept), "win_rate": round(sum(y for y, _ in kept) / max(1, len(kept)), 3),
                  "pnl": round(sum(p for _, p in kept), 2)},
        oos_refused={"n": len(cut), "win_rate": round(sum(y for y, _ in cut) / max(1, len(cut)), 3),
                     "pnl": round(sum(p for _, p in cut), 2)},
        weights={k: round(v, 3) for k, v in zip(list(FEATURES) + ["is_short"], final["w"])},
    )
    doc["active"] = auc >= MIN_AUC and skill > 0
    doc["reason"] = (f"walk-forward AUC {auc:.3f}, Brier skill {skill:+.3f} on {len(pairs)} unseen trades"
                     + ("" if doc["active"] else " - not good enough to gate"))
    return doc


def write(doc: dict[str, Any], path: Path | str = DEFAULT_PATH) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    os.replace(tmp, p)
    _cache.update(mtime=None, doc=None)


def load(path: Path | str = DEFAULT_PATH) -> dict[str, Any] | None:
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


def evaluate(snapshot: dict[str, Any] | None, path: Path | str = DEFAULT_PATH) -> tuple[bool, float | None, str]:
    """(allowed, win_probability, reason). Fail-open when there is no active model or no snapshot."""
    doc = load(path)
    if not doc or not doc.get("active") or not snapshot or not isinstance(snapshot.get("features"), dict):
        return True, None, "win model inactive"
    p = _prob(doc["model"], _vec(snapshot["features"], snapshot.get("direction", "LONG")))
    cutoff = float(doc.get("cutoff", 0.0))
    if p < cutoff:
        return False, p, f"learned win probability {p * 100:.0f}% is in the worst third (< {cutoff * 100:.0f}%)"
    return True, p, f"learned win probability {p * 100:.0f}%"
