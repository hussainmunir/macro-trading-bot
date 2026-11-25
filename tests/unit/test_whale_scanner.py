from types import SimpleNamespace as NS

from trading_platform.agents import agent_reports, whale_scanner


def _rep(sent, boost=1.0, imb=0.0, tx=0):
    return NS(whale_sentiment=sent, whale_conviction_boost=boost, top_long_account_pct=60.0,
              taker_buy_sell_ratio=1.2, order_book_imbalance_pct=imb, mempool_whale_transfers_count=tx)


def test_summarize_empty_is_idle():
    assert whale_scanner.summarize({})["status"] == "IDLE"


def test_summarize_scores_and_flags():
    out = whale_scanner.summarize({
        "BTC-USDT": _rep("BULLISH_WHALE_ACCUMULATION", 3, 30, 4),
        "ETH-USDT": _rep("BULLISH_WHALE_ACCUMULATION", 1),
        "SOL-USDT": _rep("BEARISH_WHALE_DISTRIBUTION", 2),
        "NEAR-USDT": _rep("NEUTRAL", 0),
    })
    assert out["status"] == "DONE" and out["score"] == 25.0
    assert out["flagged"][0] == "BTC-USDT" and "mempool" in out["message"]


def test_whale_is_a_desk_agent():
    assert "whale" in agent_reports.AGENTS
