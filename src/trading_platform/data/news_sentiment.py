"""Finance-aware headline sentiment for the desk's SOCIAL agent.

Replaces the 8-word keyword check with a weighted lexicon (about 200 terms and phrases), plus negation
("not approved"), intensifiers ("sharply lower"), and a "hedge" dampener ("could", "may"). Pure Python,
no network, deterministic. It is used by the desk only; the trading signal engine keeps its own scorer.
"""

from __future__ import annotations

import html
import re
from typing import Any

# weight: -3 (very bearish) .. +3 (very bullish). Phrases are matched first, then single words.
PHRASES: dict[str, float] = {
    "month low": -2, "week low": -1.8, "year low": -2.2, "multi-year low": -2.5, "lowest since": -1.8, "capitulation": -1.5,
    "all-time high": 2.5, "record high": 2.5, "new high": 2, "rate cut": 1.5, "rate cuts": 1.5, "cuts rates": 1.5,
    "rate hike": -1.5, "rate hikes": -1.5, "hikes rates": -1.5, "aggressive rate hike": -2, "higher for longer": -1.5,
    "beats expectations": 2, "beat expectations": 2, "tops estimates": 2, "misses expectations": -2, "miss expectations": -2,
    "falls short": -1.5, "better than expected": 1.5, "worse than expected": -1.5, "cooler than expected": 1.2,
    "hotter than expected": -1.2, "short squeeze": 1.5, "long squeeze": -1.5, "death cross": -2, "golden cross": 2,
    "sell-off": -2, "selloff": -2, "sell off": -2, "buy the dip": 1, "risk-off": -1.5, "risk-on": 1.5, "safe haven": 0.5,
    "growing unease": -1.5, "unease about": -1.2, "price target raised": 1.5, "price target cut": -1.5, "debt offering": -0.8,
    "bitcoin sale": -1.2, "etf approval": 2.5, "etf approved": 2.5, "etf inflows": 1.8, "etf outflows": -1.8,
    "spot etf": 0.5, "rug pull": -3, "bank run": -3, "default risk": -2, "credit downgrade": -2, "rating upgrade": 1.5,
    "rating downgrade": -1.5, "job cuts": -1.2, "mass layoffs": -1.5, "strong demand": 1.5, "weak demand": -1.5,
    "supply glut": -1.5, "supply cut": 1.2, "production cut": 1.2, "ceasefire": 0.8, "trade war": -1.8, "tariff hike": -1.5,
    "tariffs": -0.8, "sanctions": -1, "government shutdown": -1.5, "debt ceiling": -1, "stress test": -0.3,
}
WORDS: dict[str, float] = {
    # bullish
    "surge": 2, "surges": 2, "surged": 2, "soar": 2.2, "soars": 2.2, "soared": 2.2, "skyrocket": 2.5, "rally": 1.8, "rallies": 1.8,
    "rallied": 1.8, "jump": 1.5, "jumps": 1.5, "jumped": 1.5, "climb": 1.2, "climbs": 1.2, "climbed": 1.2, "rise": 1, "rises": 1,
    "rose": 1, "gain": 1.2, "gains": 1.2, "gained": 1.2, "advance": 0.8, "advances": 0.8, "rebound": 1.4, "rebounds": 1.4,
    "recover": 1.2, "recovers": 1.2, "recovery": 1.2, "breakout": 1.8, "bullish": 2, "bull": 1.2, "upgrade": 1.5, "upgrades": 1.5,
    "upgraded": 1.5, "approval": 1.5, "approve": 1.5, "approved": 1.5, "approves": 1.5, "inflows": 1.3, "inflow": 1.3, "accumulate": 1.2,
    "accumulation": 1.2, "adoption": 1.3, "partnership": 0.8, "launch": 0.6, "launches": 0.6, "record": 1.2, "boost": 1.3,
    "boosts": 1.3, "optimism": 1.5, "optimistic": 1.5, "strong": 1, "stronger": 1.2, "strength": 1, "robust": 1.2, "resilient": 1,
    "beat": 1.2, "beats": 1.2, "outperform": 1.3, "outperforms": 1.3, "profit": 0.8, "profits": 0.8, "growth": 1, "expands": 0.8,
    "easing": 1, "eases": 0.8, "dovish": 1.5, "stimulus": 1.3, "bailout": 0.3, "buyback": 1, "dividend": 0.5, "milestone": 1,
    "wins": 1, "win": 0.8, "winning": 0.8, "positive": 1, "upbeat": 1.2, "bounce": 1, "bounces": 1, "soaring": 2, "booming": 1.8,
    # bearish
    "crash": -2.8, "crashes": -2.8, "crashed": -2.8, "plunge": -2.5, "plunges": -2.5, "plunged": -2.5, "tumble": -2, "tumbles": -2,
    "tumbled": -2, "slump": -2, "slumps": -2, "slumped": -2, "sink": -1.8, "sinks": -1.8, "sank": -1.8, "slide": -1.4, "slides": -1.4,
    "fall": -1.2, "falls": -1.2, "fell": -1.2, "drop": -1.3, "drops": -1.3, "dropped": -1.3, "decline": -1.2, "declines": -1.2,
    "declined": -1.2, "dip": -0.8, "dips": -0.8, "slip": -0.8, "slips": -0.8, "retreat": -1, "retreats": -1, "loss": -1.2, "losses": -1.2,
    "lose": -1, "loses": -1, "bearish": -2, "bear": -1.2, "downgrade": -1.5, "downgrades": -1.5, "downgraded": -1.5, "hack": -2.5,
    "hacked": -2.5, "exploit": -2, "exploited": -2, "breach": -2, "stolen": -2.2, "theft": -2.2, "scam": -2.5, "fraud": -2.8,
    "ban": -2, "bans": -2, "banned": -2, "crackdown": -2, "lawsuit": -1.8, "sues": -1.5, "sued": -1.5, "investigation": -1.5,
    "probe": -1.2, "subpoena": -1.5, "charges": -1.2, "charged": -1.5, "indicted": -2.2, "bankruptcy": -3, "bankrupt": -3,
    "insolvent": -3, "insolvency": -3, "collapse": -3, "collapses": -3, "collapsed": -3, "liquidation": -1.8, "liquidations": -1.8,
    "liquidated": -1.8, "outflows": -1.3, "outflow": -1.3, "dump": -2, "dumps": -2, "dumped": -2, "recession": -2.2, "slowdown": -1.5,
    "contraction": -1.5, "stagflation": -2, "inflation": -0.7, "inflationary": -0.8, "hawkish": -1.5, "unease": -1.2, "fear": -1.5,
    "fears": -1.5, "worry": -1.2, "worries": -1.2, "concern": -1, "concerns": -1, "uncertainty": -1.2, "volatile": -0.6, "volatility": -0.4,
    "turmoil": -1.8, "crisis": -2.2, "panic": -2.2, "warning": -1.2, "warns": -1.2, "warn": -1.2, "threat": -1.2, "threatens": -1.2,
    "weak": -1.2, "weaker": -1.3, "weakness": -1.2, "struggles": -1.3, "struggle": -1.3, "disappoint": -1.5, "disappoints": -1.5,
    "disappointing": -1.5, "miss": -1.2, "misses": -1.2, "cut": -0.6, "cuts": -0.6, "layoffs": -1.3, "sell": -0.6, "sells": -0.6,
    "sold": -0.5, "selling": -0.8, "delist": -2, "delisting": -2, "halt": -1.5, "halts": -1.5, "halted": -1.5, "suspend": -1.3,
    "suspends": -1.3, "suspended": -1.3, "outage": -1.2, "shutdown": -1.2, "default": -2, "defaults": -2, "negative": -1, "bleak": -1.5,
    "wobble": -1, "wobbles": -1, "tank": -2, "tanks": -2, "tanked": -2, "rout": -2, "meltdown": -2.8, "wipeout": -2.5, "wiped": -1.8, "debt": -0.5, "deficit": -0.8,
}
NEGATORS = {"not", "no", "never", "without", "fails", "fail", "failed", "denies", "denied", "rejects", "rejected", "refuses", "refuse", "refused", "blocks", "blocked", "halts"}
INTENSIFIERS = {"sharply": 1.4, "steeply": 1.4, "massive": 1.4, "huge": 1.3, "record": 1.0, "major": 1.2, "significantly": 1.3, "heavily": 1.3, "deeply": 1.3, "slightly": 0.6, "modestly": 0.6, "marginally": 0.5, "barely": 0.5}
HEDGES = {"could", "may", "might", "possible", "possibly", "potential", "potentially", "rumor", "rumors", "rumour", "reportedly", "speculation", "if", "would"}

_TAG = re.compile(r"<[^>]+>")
_TOKEN = re.compile(r"[a-z][a-z'\-]*")


def clean(text: str) -> str:
    return html.unescape(_TAG.sub(" ", text or "")).strip()


def score_text(text: str) -> float:
    """Return -1..+1 for one headline/summary. 0 means no sentiment words were found."""
    low = f" {clean(text).lower()} "
    total = 0.0
    hits = 0
    for phrase, w in PHRASES.items():
        if phrase in low:
            total += w
            hits += 1
            low = low.replace(phrase, " ")  # do not double count the words inside a phrase
    tokens = _TOKEN.findall(low)
    hedged = any(t in HEDGES for t in tokens)
    for i, tok in enumerate(tokens):
        w = WORDS.get(tok)
        if w is None:
            continue
        window = tokens[max(0, i - 3):i]
        if any(n in NEGATORS for n in window):
            w = -w * 0.7
        for t in window:
            if t in INTENSIFIERS:
                w *= INTENSIFIERS[t]
        total += w
        hits += 1
    if hits == 0:
        return 0.0
    if hedged:
        total *= 0.6
    # squash: one strong word ~ +/-0.5, three agreeing words approach +/-1
    return round(max(-1.0, min(1.0, total / (abs(total) + 2.5))), 3)


def parse_news_sentiment_v2(headlines: list[str]) -> dict[str, Any]:
    """Drop-in shape of `skills_adapter.parse_news_sentiment`, with the stronger scorer."""
    scores = [score_text(h) for h in headlines]
    avg = sum(scores) / len(scores) if scores else 0.0
    return {
        "score": round(avg, 2),
        "sentiment": "BULLISH" if avg > 0.12 else "BEARISH" if avg < -0.12 else "NEUTRAL",
        "flagged_events": [h for h, s in zip(headlines, scores) if s <= -0.5],
    }
