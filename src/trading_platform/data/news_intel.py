"""News intelligence for the desk: tag headlines to instruments, window them, and score them.

Scoring uses the finance lexicon in `news_sentiment` (negation, intensifiers, recency and source weights).
"""

from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Iterable

from trading_platform.data.news_sentiment import clean, score_text

# Keyword -> instrument ids. Matched case-insensitively against title + summary (word-ish match).
INSTRUMENT_KEYWORDS: dict[str, tuple[str, ...]] = {
    "BTC-USDT": ("bitcoin", "btc"),
    "ETH-USDT": ("ethereum", "ether ", "eth "),
    "SOL-USDT": ("solana", " sol "),
    "BNB-USDT": ("bnb", "binance coin"),
    "XRP-USDT": ("xrp", "ripple"),
    "ADA-USDT": ("cardano", " ada "),
    "DOGE-USDT": ("dogecoin", "doge"),
    "AVAX-USDT": ("avalanche", "avax"),
    "LINK-USDT": ("chainlink",),
    "NEAR-USDT": ("near protocol",),
    "EUR-USD": ("eur/usd", "euro ", "ecb", "eurozone"),
    "GBP-USD": ("gbp/usd", "sterling", "bank of england", "pound "),
    "USD-JPY": ("usd/jpy", "yen", "bank of japan", "boj"),
    "AUD-USD": ("aud/usd", "aussie", "rba"),
    "USD-CAD": ("usd/cad", "loonie", "bank of canada"),
    "USD-CHF": ("usd/chf", "swiss franc", "snb"),
    "NZD-USD": ("nzd/usd", "kiwi", "rbnz"),
    "EUR-GBP": ("eur/gbp",),
    "XAU-USD": ("gold", "xau", "bullion"),
    "XAG-SILVER": ("silver", "xag"),
    "HG-COPPER": ("copper",),
    "WTI-CRUDE": ("crude", "wti", "oil ", "opec"),
    "SPY-INDEX": ("s&p 500", "s&p500", "wall street", "spx", "stocks "),
    "QQQ-TECH": ("nasdaq", "tech stocks"),
    "AAPL-EQUITY": ("apple", "aapl", "iphone"),
    "NVDA-AI": ("nvidia", "nvda"),
    "TSLA-AUTO": ("tesla", "tsla"),
}
# Broad macro headlines (Fed, CPI, ...) move everything: count them as market-wide, not per-instrument.
MACRO_WORDS = ("fed ", "federal reserve", "fomc", "cpi", "inflation", "rate cut", "rate hike", "powell", "nfp", "payrolls", "treasury")


def _parse_ts(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def tag_instruments(text: str) -> list[str]:
    low = f" {text.lower()} "
    return [inst for inst, words in INSTRUMENT_KEYWORDS.items() if any(w in low for w in words)]


SOURCE_WEIGHT = {"MarketWatch": 1.0, "CoinDesk": 1.0, "CoinTelegraph": 0.9, "AlphaVantage": 0.9, "EODHD": 0.9, "Google News": 0.7}
BULL_AT, BEAR_AT = 0.12, -0.12


def _label(score: float) -> str:
    return "bullish" if score > BULL_AT else "bearish" if score < BEAR_AT else "neutral"


def _norm_title(title: str) -> str:
    return " ".join(sorted(set(re.findall(r"[a-z0-9]+", title.lower()))))[:200]


def _wmean(pairs: list[tuple[float, float]]) -> float:
    den = sum(w for _, w in pairs)
    return sum(s * w for s, w in pairs) / den if den else 0.0


def build_news_intel(
    articles: Iterable[dict[str, Any]],
    scorer: Callable[[list[str]], dict[str, Any]] | None = None,
    window_hours: float = 6.0,
    market_ids: Iterable[str] | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Window, dedupe, tag and score headlines.

    Each headline is scored on title (weight 1) and summary (0.4), then weighted by recency (half-life 3h)
    and source reliability. `market_ids` restricts "your markets"; None means every known instrument.
    `scorer` is accepted for backwards compatibility and ignored: the finance lexicon is always used.
    """
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(hours=window_hours)
    markets = set(market_ids) if market_ids is not None else set(INSTRUMENT_KEYWORDS)
    providers: Counter[str] = Counter()
    rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    total_in_window = 0
    duplicates = 0
    for a in articles:
        providers[str(a.get("provider") or a.get("source_name") or "?")] += 1
        ts = _parse_ts(a.get("published_at") or a.get("retrieved_at"))
        if ts is not None and ts < cutoff:
            continue
        title = clean(str(a.get("title") or ""))
        key = _norm_title(title)
        if key in seen:
            duplicates += 1
            continue
        seen.add(key)
        total_in_window += 1
        summary = clean(str(a.get("summary") or ""))
        text = f"{title} {summary}"
        tags = [t for t in tag_instruments(text) if t in markets]
        macro = any(w in f" {text.lower()} " for w in MACRO_WORDS)
        if not tags and not macro:
            continue
        t_score = score_text(title)
        s_score = score_text(summary) if summary else 0.0
        score = t_score if not summary or s_score == 0 else round(0.7 * t_score + 0.3 * s_score, 3)
        age_h = max(0.0, (now - ts).total_seconds() / 3600) if ts else window_hours / 2
        weight = (0.5 ** (age_h / 3.0)) * SOURCE_WEIGHT.get(str(a.get("source_name") or ""), 0.8)
        rows.append({"title": title[:160], "url": a.get("url"), "source": a.get("source_name"), "published_at": a.get("published_at"),
                     "instruments": tags, "macro": macro and not tags, "sentiment": _label(score), "score": score,
                     "weight": round(weight, 3), "age_h": round(age_h, 1)})

    counts = Counter(r["sentiment"] for r in rows)
    pairs = [(r["score"], r["weight"]) for r in rows]
    mood = round(_wmean(pairs) * 100)  # -100..+100, recency and source weighted
    recent = [(r["score"], r["weight"]) for r in rows if r["age_h"] <= 2]
    older = [(r["score"], r["weight"]) for r in rows if r["age_h"] > 2]
    trend = round((_wmean(recent) - _wmean(older)) * 100) if recent and older else 0
    per_inst: dict[str, dict[str, Any]] = {}
    inst_pairs: dict[str, list[tuple[float, float]]] = {}
    for r in rows:
        for inst in r["instruments"]:
            d = per_inst.setdefault(inst, {"headlines": 0, "bullish": 0, "bearish": 0, "neutral": 0})
            d["headlines"] += 1
            d[r["sentiment"]] += 1
            inst_pairs.setdefault(inst, []).append((r["score"], r["weight"]))
    for inst, d in per_inst.items():
        d["mood"] = round(_wmean(inst_pairs[inst]) * 100)
        d["confidence"] = min(100, round(100 * (1 - 0.7 ** d["headlines"])))  # more headlines, more trust
    top = max(per_inst.items(), key=lambda kv: kv[1]["headlines"], default=(None, None))[0]
    movers = sorted(((i, d) for i, d in per_inst.items() if d["headlines"] >= 1), key=lambda kv: -abs(kv[1]["mood"]))[:3]
    scored_rows = sorted(rows, key=lambda r: -abs(r["score"]) * r["weight"])
    return {
        "window_hours": window_hours,
        "feeds_total": len(providers),
        "feeds": dict(providers),
        "headlines_in_window": total_in_window,
        "headlines_on_markets": len(rows),
        "duplicates_removed": duplicates,
        "bullish": counts["bullish"], "bearish": counts["bearish"], "neutral": counts["neutral"],
        "scored": counts["bullish"] + counts["bearish"],
        "mood": mood,
        "trend": trend,  # last 2h minus older, in mood points: positive means improving
        "confidence": min(100, round(100 * (1 - 0.85 ** len(rows)))),
        "top_market": top,
        "movers": [{"instrument": i, "mood": d["mood"], "headlines": d["headlines"]} for i, d in movers],
        "per_instrument": per_inst,
        "headlines": scored_rows[:30],
    }
