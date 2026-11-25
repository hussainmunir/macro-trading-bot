from datetime import datetime, timezone

from trading_platform.data.news_intel import build_news_intel
from trading_platform.data.news_sentiment import score_text


def test_direction_and_negation():
    assert score_text("Bitcoin surges to record high as ETF inflows jump") > 0.5
    assert score_text("Exchange hacked, $50M stolen") < -0.5
    assert score_text("SEC did not approve the ETF") < 0
    assert score_text("Samsung unveils new phone") == 0.0


def test_hedge_dampens():
    assert abs(score_text("Gold could rally")) < abs(score_text("Gold rally"))


def test_intel_dedupes_and_weights():
    now = datetime(2026, 11, 19, 12, tzinfo=timezone.utc)
    arts = [
        {"title": "Bitcoin surges on ETF inflows", "published_at": "2026-11-19T11:30:00Z", "source_name": "CoinDesk"},
        {"title": "ETF inflows: Bitcoin surges on", "published_at": "2026-11-19T11:31:00Z", "source_name": "CoinTelegraph"},
        {"title": "Ethereum crashes after hack", "published_at": "2026-11-19T11:00:00Z", "source_name": "CoinDesk"},
    ]
    d = build_news_intel(arts, now=now)
    assert d["duplicates_removed"] == 1
    assert d["bullish"] == 1 and d["bearish"] == 1
    assert d["per_instrument"]["BTC-USDT"]["mood"] > 0 > d["per_instrument"]["ETH-USDT"]["mood"]
