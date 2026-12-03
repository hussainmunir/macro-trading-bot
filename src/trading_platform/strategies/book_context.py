"""Book context tags for an entry (ICT / SMC ebooks, Dec 2026).

Shared by scripts/research_book_filters.py (which measures whether each tag improves a setup) and the live
entry gate (which applies only the tags that research adopted for a setup, from data/research/book_filters.json).

``bars`` are CLOSED 15m bars ``(ts_ms, open, high, low, close)`` before the entry, oldest first (>= 200 bars).
"""
from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trading_platform.strategies.book_setups import atr, structure

FILTERS = ("discount_premium", "htf_bias", "killzone", "liquidity_taken", "displacement", "structure_aligned")
ADOPTED_PATH = Path(__file__).resolve().parents[3] / "data" / "research" / "book_filters.json"


def _ema(values: list[float], n: int) -> float:
    k = 2.0 / (n + 1)
    e = values[0]
    for v in values[1:]:
        e = v * k + e * (1 - k)
    return e


def book_context(bars: list[tuple], direction: int, entry_ts_ms: int | None = None) -> dict[str, bool]:
    if len(bars) < 60:
        return {f: True for f in FILTERS}          # not enough history: never block on missing data
    c = bars[-1][4]
    day = bars[-96:]
    hi, lo = max(b[2] for b in day), min(b[3] for b in day)
    pos = (c - lo) / (hi - lo) if hi > lo else 0.5
    ema = _ema([b[4] for b in bars[-200:]], 200)
    hour = datetime.fromtimestamp((entry_ts_ms or bars[-1][0] + 900_000) / 1000, UTC).hour
    n = len(bars)
    swept = False
    for i in range(max(41, n - 8), n):
        ref = bars[i - 40:i]
        if direction == 1 and bars[i][3] < min(b[3] for b in ref) and bars[i][4] > min(b[3] for b in ref):
            swept = True
        if direction == -1 and bars[i][2] > max(b[2] for b in ref) and bars[i][4] < max(b[2] for b in ref):
            swept = True
    a = atr(bars, n - 1)
    disp = a > 0 and any(direction * (b[4] - b[1]) >= 1.5 * a for b in bars[-4:])
    trend = 0
    for _, t, _, _ in structure(bars):
        trend = t
    return {
        "discount_premium": pos < 0.5 if direction == 1 else pos > 0.5,
        "htf_bias": c > ema if direction == 1 else c < ema,
        "killzone": 7 <= hour < 10 or 12 <= hour < 15,
        "liquidity_taken": swept,
        "displacement": bool(disp),
        "structure_aligned": trend == direction,
    }


_cache: dict[str, Any] = {"mtime": None, "adopted": {}}


def adopted_filters(setup: str, path: Path = ADOPTED_PATH) -> list[str]:
    """Filters research adopted for this setup (empty when none / file missing)."""
    try:
        m = path.stat().st_mtime
        if _cache["mtime"] != m:
            _cache["adopted"] = json.loads(path.read_text(encoding="utf-8")).get("adopted", {}) or {}
            _cache["mtime"] = m
    except (OSError, ValueError):
        return []
    return [f for f in _cache["adopted"].get(setup, []) if f in FILTERS]


def book_filter_block(setup: str, direction: str, bars: list[tuple], path: Path = ADOPTED_PATH) -> str | None:
    """Reason string when an adopted book filter rejects this entry of this setup; None to allow."""
    wanted = adopted_filters(setup, path)
    if not wanted or len(bars) < 60:
        return None
    ctx = book_context(bars, 1 if str(direction).upper() == "LONG" else -1)
    failed = [f for f in wanted if not ctx.get(f, True)]
    if failed:
        return f"{setup}: book filter {', '.join(failed)} not met (adopted by research, data/research/book_filters.json)"
    return None
