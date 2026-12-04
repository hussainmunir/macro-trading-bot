from trading_platform.learning import loss_investigator as li


def _t(**kw):
    base = {"trade_id": "t", "action": "CLOSED_LONG", "entry_price": 100.0, "stop_loss": 99.0, "take_profit": 102.0,
            "realized_pnl": -1.0, "fees_usd": 0.05, "initial_risk_usd": 1.0, "trigger": "STOP_LOSS_HIT"}
    base.update(kw)
    return base


def test_stop_too_tight_needs_wider_stop_to_survive():
    # dips to 98.8 (inside a 1.5x stop at 98.5) then reaches the 102 target
    after = [(0, 99, 99.2, 98.8, 99), (1, 99, 102.1, 99, 102)]
    assert li.classify(_t(), after)["cause"] == "STOP_TOO_TIGHT"
    # breaks the 1.5x stop first: not a tight stop, the read was wrong
    after = [(0, 99, 99.2, 97.9, 98), (1, 98, 102.1, 98, 102)]
    assert li.classify(_t(), after)["cause"] == "WRONG_SIDE"


def test_gave_back_and_costs():
    assert li.classify(_t(peak_price=101.5), [])["cause"] == "GAVE_BACK"
    assert li.classify(_t(realized_pnl=-0.1, fees_usd=0.08), [])["cause"] == "COST_DOMINATED"


def test_conditions_are_signed_to_direction():
    read = {"struct_1d": -1, "struct_4h": 1, "mtf_align": -1, "ret_24h": 0.5, "extension": 0.1,
            "fvg_balance": 0, "ema_stack": -1}
    c = li.entry_conditions({"action": "LONG", "regime": "BEARISH_TREND"}, read)
    assert c["counter_1d_structure"] and not c["counter_4h_structure"] and c["chasing"] and c["counter_regime"]
    c = li.entry_conditions({"action": "SHORT", "regime": "BEARISH_TREND"}, read)
    assert not c["counter_1d_structure"] and c["counter_4h_structure"] and not c["chasing"]


def test_fixes_need_consistent_evidence_and_apply_per_entry():
    recs = [{"setup": "S", "ts": i, "r": -0.8, "conditions": {"chasing": True}, "cause": "WRONG_SIDE"} for i in range(14)]
    recs += [{"setup": "S", "ts": 100 + i, "r": 0.4, "conditions": {"chasing": False}, "cause": None} for i in range(10)]
    fixes = li.derive_fixes(recs)
    assert fixes["S|chasing"]["action"] == "SKIP"
    assert li.fix_for_entry(fixes, "S", {"chasing": True})["action"] == "SKIP"
    assert li.fix_for_entry(fixes, "S", {"chasing": False})["action"] is None
    # mixed halves (losing early, winning late) -> no fix
    recs2 = [dict(r, r=(-0.8 if r["ts"] < 7 else 0.5)) for r in recs[:14]] + recs[14:]
    assert "S|chasing" not in li.derive_fixes(recs2)


def test_gate_applies_loss_fix_to_vision_and_swing(monkeypatch):
    import trading_platform.api.server as srv
    monkeypatch.setattr(srv._trade_rules, "session_and_daily_loss_block", lambda now, trades: None)
    monkeypatch.setattr(srv, "_loss_fix_for", lambda *a: {"action": "SKIP", "size_mult": 1.0, "stop_mult": 1.0,
                                                        "reasons": ["proven losing condition"]})
    for lane in ("ai_vision", "swing"):
        ok, reason, _m, meta = srv.validate_unified_entry_confluence(
            inst_id="BTC-USDT", direction="LONG", setup_name="AI_Vision_5m_Trend", cur_price=58000.0,
            conviction_pct=70.0, regime="NEUTRAL", lane=lane)
        assert meta.get("code") in ("LOSS_FIX", "DAILY_TREND_COUNTER", "REPEAT_LOSS_GUARD", "PORTFOLIO_BLOCK"), reason
    monkeypatch.setattr(srv, "_loss_fix_for", lambda *a: {"action": "HALF_SIZE", "size_mult": 0.5, "stop_mult": 1.5,
                                                        "reasons": ["x"]})
    ok, reason, m, meta = srv.validate_unified_entry_confluence(
        inst_id="BTC-USDT", direction="LONG", setup_name="AI_Vision_5m_Trend", cur_price=58000.0,
        conviction_pct=70.0, regime="NEUTRAL", lane="ai_vision")
    if ok:
        assert meta["loss_fix"]["stop_mult"] == 1.5 and m <= 0.5


def test_4h_setups_only_trade_validated_markets():
    import trading_platform.api.server as srv
    assert srv._unvalidated_market("Pattern_InsideBarBreakdownShort4h", "HG-COPPER")
    assert not srv._unvalidated_market("Pattern_InsideBarBreakdownShort4h", "BTC-USDT")
    assert not srv._unvalidated_market("SniperScalp_OBICVD_Short", "HG-COPPER")


def test_taker_imbalance_and_flow_condition():
    from trading_platform.features.fundamental_read import taker_imbalance
    rows = [[0, 0, 0, 0, 0, 0, 0, 100.0, 0, 0, 50.0]] * 800
    assert taker_imbalance(rows) == 0.0
    rows = rows[:-24] + [[0, 0, 0, 0, 0, 0, 0, 100.0, 0, 0, 80.0]] * 24 + [[0, 0, 0, 0, 0, 0, 0, 100.0, 0, 0, 49.0]]
    assert taker_imbalance(rows[:-1]) > 1          # buyers dominated the last 24h
    assert taker_imbalance(rows[:10]) is None
    c = li.entry_conditions({"action": "SHORT"}, None, None, 0.8)
    assert c["against_order_flow"]
    assert not li.entry_conditions({"action": "LONG"}, None, None, 0.8)["against_order_flow"]
