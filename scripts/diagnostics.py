import httpx
import json

def run_diagnostics():
    client = httpx.Client(timeout=5.0)

    print("=" * 80)
    print("COMPREHENSIVE RUNTIME ANALYSIS & MONITORING REPORT")
    print("=" * 80)

    # 1. System Operating State
    sys_status = client.get("http://127.0.0.1:8000/system/status").json()
    auto_status = client.get("http://127.0.0.1:8000/autonomous/status").json()
    mode = sys_status.get("trading_mode")
    live_en = sys_status.get("live_enabled")
    ks_active = sys_status.get("kill_switch_active")
    auto_en = auto_status.get("enabled")
    print(f"1. ENGINE OPERATING STATUS:")
    print(f"   - Trading Mode: {mode.upper()} (Live Trading Enabled: {live_en})")
    print(f"   - Kill Switch: Active={ks_active}")
    print(f"   - Autonomous Auto-Pilot: Active={auto_en}")

    # 2. Portfolio, Exposure & Open Positions
    pos_data = client.get("http://127.0.0.1:8000/positions").json()
    cash = pos_data.get("cash_usdt", 0)
    equity = pos_data.get("total_equity_usd", 0)
    exp = pos_data.get("total_exposure_usd", 0)
    un_pnl = pos_data.get("total_unrealized_pnl", 0)
    un_pct = pos_data.get("total_unrealized_pnl_pct", 0)
    positions = pos_data.get("positions", [])
    print(f"\n2. PORTFOLIO & RISK LEDGER:")
    print(f"   - Cash: ${cash:,.2f} USDT")
    print(f"   - Total Portfolio Equity: ${equity:,.2f}")
    print(f"   - Active Market Exposure: ${exp:,.2f}")
    print(f"   - Live Unrealized PnL: ${un_pnl} ({un_pct}%)")
    print(f"   - Open Positions Count: {len(positions)}")
    for p in positions:
        print(f"     * {p.get('instrument_id')}: Qty={p.get('quantity')}, Entry=${p.get('entry_price')}, Current=${p.get('current_price')}, PnL=${p.get('unrealized_pnl')}")

    # 3. Realized Live Trade History
    trades_resp = client.get("http://127.0.0.1:8000/trades/history").json()
    trades_list = trades_resp.get("trades", [])
    total_trades_cnt = trades_resp.get("total_trades", len(trades_list))
    total_realized_pnl = trades_resp.get("total_realized_pnl", 0.0)
    win_rate = trades_resp.get("win_rate_pct", 0.0)
    print(f"\n3. REALIZED LIVE TRADE HISTORY (OPERATOR LEDGER):")
    print(f"   - Recorded Closed Trades: {total_trades_cnt} | Total Realized PnL: ${total_realized_pnl:.2f} | Win Rate: {win_rate}%")
    for t in trades_list[:5]:
        tm = t.get("time", "--")
        inst = t.get("instrument_id")
        act = t.get("action")
        ep = t.get("entry_price")
        xp = t.get("exit_price")
        rpnl = t.get("realized_pnl")
        rpct = t.get("pnl_pct")
        trig = t.get("trigger")
        print(f"     * [{tm}] {inst}: {act} | Entry=${ep} Exit=${xp} | Realized PnL=${rpnl} ({rpct}%) | Trigger: {trig}")

    # 4. Live Multi-Asset Feed Telemetry
    health_data = client.get("http://127.0.0.1:8000/api/v1/providers/health").json()
    print(f"\n4. LIVE STREAMING & FEED HEALTH (SECTION 25):")
    for name, prov in health_data.items():
        status = prov["status"]
        conn = "Connected" if prov["is_connected"] else "Disconnected"
        msgs = prov["message_count"]
        p50 = prov["latency"]["p50_ms"]
        print(f"   - {name:<23}: Status={status:<8} | {conn:<12} | Messages={msgs:>6} | Latency p50={p50}ms")

    # 5. Order Book Microstructure (BTC-USDT)
    ob_data = client.get("http://127.0.0.1:8000/api/v1/market/orderbook?instrument_id=BTC-USDT&depth=5").json()
    state = ob_data.get("state", {})
    mid = float(state.get("mid_price") or 0)
    spr = float(state.get("spread_bps") or 0)
    micro = float(state.get("micro_price") or 0)
    bids = ob_data.get("bids", [])
    asks = ob_data.get("asks", [])
    print(f"\n5. ORDER BOOK MICROSTRUCTURE (BTC-USDT):")
    print(f"   - Valid In-Memory Book: {ob_data.get('is_valid')} (Sequence Gap Detected: {ob_data.get('sequence_gap_detected')})")
    print(f"   - Mid-Price: ${mid:,.2f} | Spread: {spr:.2f} bps | Microprice: ${micro:,.2f}")
    if bids and asks:
        print(f"   - Top Bid: ${bids[0][0]:,.2f} (Qty: {bids[0][1]}) | Top Ask: ${asks[0][0]:,.2f} (Qty: {asks[0][1]})")

    # 6. Cross-Venue Dispersion & Derivatives
    cross_data = client.get("http://127.0.0.1:8000/api/v1/market/crosscheck?instrument_id=BTC-USDT").json()
    deriv_data = client.get("http://127.0.0.1:8000/api/v1/market/derivatives?instrument_id=BTC-USDT").json()
    b_mid = cross_data.get("binance_mid", 0)
    c_mid = cross_data.get("coinbase_mid", 0)
    disp = cross_data.get("dispersion_bps", 0)
    div_flag = cross_data.get("is_divergent", False)
    oi = deriv_data.get("open_interest", 0)
    oi_usd = deriv_data.get("open_interest_usd", 0)
    fr = deriv_data.get("funding_rate", 0)
    print(f"\n6. CROSS-VENUE DISPERSION & DERIVATIVES CONTEXT:")
    print(f"   - Binance Mid: ${b_mid:,.2f} vs Coinbase Mid: ${c_mid:,.2f}")
    print(f"   - Dispersion: {disp:.2f} bps | Divergence Alert Flag: {div_flag}")
    print(f"   - Futures Open Interest: {oi:,.2f} BTC (${oi_usd/1e6:,.1f}M USD) | Funding Rate: {fr*100:.4f}%")

    # 7. Isolated Backtest Runs History & Self-Improvement
    bt_history = client.get("http://127.0.0.1:8000/api/v1/backtest/history").json()
    print(f"\n7. ISOLATED ADAPTIVE BACKTEST HISTORY:")
    print(f"   - Backtest Runs Stored: {len(bt_history)}")
    for run in bt_history[:3]:
        bt_id = run.get("backtest_id")
        inst = run.get("instrument_id")
        tf = run.get("timeframe")
        init_c = run.get("initial_capital")
        fin_c = run.get("final_capital")
        ret_pct = run.get("total_return_pct")
        wr = run.get("win_rate_pct")
        gens = run.get("generations", [])
        trades_cnt = run.get("total_trades_count")
        last_rule = run.get("learned_optimizations", ["N/A"])[-1]
        print(f"   * [{bt_id}] Asset: {inst} ({tf})")
        print(f"     Capital: ${init_c} -> ${fin_c} ({ret_pct:+.2f}%) | Win Rate: {wr:.1f}% across {trades_cnt} trades")
        print(f"     Evolution: {len(gens)} epochs | Last Optimization: \"{last_rule}\"")
        if run.get("trades"):
            sample = run["trades"][0]
            print(f"     Sample Trade: {sample.get('trade_id')} | {sample.get('side')} Entry=${sample.get('entry_price')} Exit=${sample.get('exit_price')} | NetPnL=${sample.get('net_pnl'):+.2f} ({sample.get('exit_reason')})")

    print("=" * 80)

if __name__ == "__main__":
    run_diagnostics()
