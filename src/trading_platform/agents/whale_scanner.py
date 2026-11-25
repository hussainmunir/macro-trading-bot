"""WHALE agent: summarises smart-money positioning across the enabled crypto markets for the desk.

Pure summariser over `WhaleIntelligenceReport` objects (top-trader long/short, taker aggression, order-book
walls, mempool transfers). It reads what the whale adapter already fetches; it adds no trading logic.
"""

from __future__ import annotations

from typing import Any


def _lean(rep: Any) -> int:
    s = str(getattr(rep, "whale_sentiment", "") or "").upper()
    return 1 if "BULL" in s else -1 if "BEAR" in s else 0


def summarize(reports: dict[str, Any]) -> dict[str, Any]:
    """reports: instrument_id -> WhaleIntelligenceReport. Returns status, score (-100..100) and a message."""
    rows = [(i, r, _lean(r), float(getattr(r, "whale_conviction_boost", 0.0) or 0.0)) for i, r in reports.items() if r is not None]
    if not rows:
        return {"status": "IDLE", "score": None, "message": "Warming up: no whale data yet", "flagged": []}
    bull = [r for r in rows if r[2] > 0]
    bear = [r for r in rows if r[2] < 0]
    score = round((len(bull) - len(bear)) / len(rows) * 100)
    flagged = sorted((r for r in rows if r[2]), key=lambda r: -abs(r[3]))[:3]
    parts = [f"{len(rows)} markets: {len(bull)} accumulating · {len(bear)} distributing · {len(rows) - len(bull) - len(bear)} flat"]
    if flagged:
        parts.append("top " + ", ".join(
            f"{i} {'long' if d > 0 else 'short'} (whales {getattr(r, 'top_long_account_pct', 50):.0f}% long, taker {getattr(r, 'taker_buy_sell_ratio', 1):.2f})"
            for i, r, d, _ in flagged))
    walls = [(i, r) for i, r, _, _ in rows if abs(float(getattr(r, "order_book_imbalance_pct", 0.0) or 0.0)) >= 25]
    if walls:
        i, r = max(walls, key=lambda x: abs(x[1].order_book_imbalance_pct))
        parts.append(f"{i} book {'bid' if r.order_book_imbalance_pct > 0 else 'ask'}-heavy {r.order_book_imbalance_pct:+.0f}%")
    tx = sum(int(getattr(r, "mempool_whale_transfers_count", 0) or 0) for _, r, _, _ in rows)
    if tx:
        parts.append(f"{tx} large BTC transfers in mempool")
    return {"status": "DONE", "score": float(score), "message": " · ".join(parts), "flagged": [f[0] for f in flagged]}
