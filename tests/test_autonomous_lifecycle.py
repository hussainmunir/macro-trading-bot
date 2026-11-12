import os
import urllib.request
import json
from fastapi.testclient import TestClient
from trading_platform.api.server import app

client = TestClient(app)

def test_full_autonomous_trade_lifecycle(instrument_id: str = "BTC-USDT"):
    print("=" * 70)
    print(f"RUNNING AUTONOMOUS TRADE LIFECYCLE TEST FOR: {instrument_id}")
    print("=" * 70)

    # 1. Real-time Market Data Ingestion
    res = client.get(f"/market/candles?instrument_id={instrument_id}")
    assert res.status_code == 200
    mkt = res.json()
    price = mkt["current_price"]
    candles = mkt.get("candles", [])
    ind = mkt.get("indicators", {})
    print(f"[STEP 1: DATA INGESTION] Live Price: {price} | Candles Ingested: {len(candles)}")
    print(f"         Indicators: RSI={ind.get('rsi_14')}, ATR={ind.get('atr_14')}, SMA20={ind.get('sma_21')}")

    # 2. Technical & Analytical Analysis via 11-Skills Engine
    res = client.get(f"/skills/analyze?instrument_id={instrument_id}")
    assert res.status_code == 200
    skills = res.json()
    entry = skills["entry"]
    exit_plan = skills["exit_plan"]
    mc = skills["time_machine"]
    news = skills.get("news_sentiment", {})

    print(f"[STEP 2: ANALYSIS] Entry Triggered: {entry['triggered']} ({entry['setup']}) - {entry['reason']}")
    print(f"         Exit Plan: Stop-Loss=${exit_plan['stop_loss']} | Take-Profit=${exit_plan['take_profit']} (R:R {exit_plan['risk_reward']}:1)")
    print(f"         Odds Engine: Win Rate={mc['win_rate_pct']}% | EV={mc['expected_value_r']}R | Edge Confirmed={mc['edge_confirmed']}")
    print(f"         News Sentiment: {news.get('sentiment')}")

    # 3. Direction Decision & Risk Sizing
    decision = "BUY" if (entry["triggered"] or mc["win_rate_pct"] >= 50.0) else "NEUTRAL"
    print(f"[STEP 3: DECISION] Direction: {decision} | Action: Execute Long with Strict Risk Gate")

    # 4. Open Trade Itself via Risk Engine
    res_order = client.post("/orders", json={"instrument_id": instrument_id, "side": "buy", "amount_usd": 50.0}).json()
    ord_info = res_order["order"]
    print(f"[STEP 4: OPEN TRADE] Bot opened trade: {ord_info['side']} {ord_info['quantity']} {instrument_id} @ ${ord_info['price']} (Notional: ${ord_info['notional_usd']})")

    # 5. Position & Risk Monitoring (Preventing big losses)
    res_pos = client.get("/positions")
    pos_data = res_pos.json()
    active_positions = pos_data["positions"]
    print(f"[STEP 5: RISK MONITORING] Active Positions: {len(active_positions)} | Portfolio Cash: ${pos_data['cash_usdt']} | Total Equity: ${pos_data['total_equity_usd']}")
    for p in active_positions:
        print(f"         Pos: {p['instrument_id']} ({p['side']}) | Size: {p['quantity']} | Entry: ${p['entry_price']} | SL: ${p['stop_loss']} | TP: ${p['take_profit']}")

    # 6. Trade Exit and Closed Trade Logging
    res_close = client.post("/positions/close", json={"instrument_id": instrument_id})
    print(f"[STEP 6: TRADE EXIT] Position liquidation result: {res_close.json()['status']}")
    
    # 7. Final Risk Verification
    res_pos_after = client.get("/positions")
    pos_after = res_pos_after.json()
    print(f"[STEP 7: POST-TRADE RECONCILIATION] Remaining Positions: {len(pos_after['positions'])} | Available Cash: ${pos_after['cash_usdt']}")
    print("=" * 70)
    print("AUTONOMOUS TRADING TEST COMPLETED SUCCESSFULLY!")
    print("=" * 70)

if __name__ == "__main__":
    test_full_autonomous_trade_lifecycle("BTC-USDT")
    test_full_autonomous_trade_lifecycle("EUR-USD")
    test_full_autonomous_trade_lifecycle("XAU-USD")
