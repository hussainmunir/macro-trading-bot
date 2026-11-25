import asyncio
import random
from types import SimpleNamespace

from trading_platform.api import dashboard_api
from trading_platform.learning import ai_vision_service as av


def _candles(n=80, start=100.0, drift=0.001):
    random.seed(1)
    out, p = [], start
    for i in range(n):
        o = p
        p = p * (1 + drift + random.gauss(0, 0.002))
        out.append({"open": o, "close": p, "high": max(o, p) * 1.001, "low": min(o, p) * 0.999, "volume": 10, "ts": i})
    return out


def _run(monkeypatch, vlm, kronos="NEUTRAL"):
    monkeypatch.setattr(av, "evaluate_kronos_market_signal", lambda *a, **k: {"signal": kronos, "expected_move_pct": 0.1, "confidence": 0.6})
    monkeypatch.setattr(av, "call_vlm_chart_analysis", lambda *a, **k: {"available": True, "model_used": "m", "latency_ms": 1, **vlm})
    c = _candles()
    return av.analyze_ticker_chart("T-USDT", "15m", c, float(c[-1]["close"]))


def test_wrong_side_stop_is_replaced_and_trade_qualifies(monkeypatch):
    r = _run(monkeypatch, {"signal": "BUY", "confidence_pct": 80, "reason": "x", "stop_price": 999.0, "target_price": 1.0})
    px = r.extra["price_at_analysis"]
    assert r.key_levels["stop"] < px < r.key_levels["target"]
    assert r.extra["warnings"] and r.meets_threshold and r.extra["rr"] >= 1.5


def test_kronos_disagreement_and_low_rr_block(monkeypatch):
    r = _run(monkeypatch, {"signal": "BUY", "confidence_pct": 90, "reason": "x"}, kronos="BEARISH")
    assert not r.meets_threshold and any("Kronos" in b for b in r.extra["blockers"])
    c = _candles()
    px = float(c[-1]["close"])
    atr = av._atr([x["high"] for x in c], [x["low"] for x in c], [x["close"] for x in c])
    r = _run(monkeypatch, {"signal": "BUY", "confidence_pct": 90, "stop_price": px - atr, "target_price": px + atr * 1.1})
    assert not r.meets_threshold and any("R:R" in b for b in r.extra["blockers"])


def test_unavailable_model_never_trades(monkeypatch):
    monkeypatch.setattr(av, "evaluate_kronos_market_signal", lambda *a, **k: {})
    monkeypatch.setattr(av, "call_vlm_chart_analysis", lambda *a, **k: {"available": False, "signal": "HOLD", "confidence_pct": 0, "model_used": "unavailable"})
    c = _candles()
    r = av.analyze_ticker_chart("T-USDT", "15m", c, float(c[-1]["close"]))
    assert not r.meets_threshold and "vision model unavailable" in r.extra["blockers"]


def test_vision_trade_uses_order_path_and_risk_size(monkeypatch):
    placed = {}

    async def _bal(_asset):
        return 1000.0

    async def place_order(req):
        placed["req"] = req
        return {"status": "executed", "order": {"price": 100.0, "quantity": req.quantity}}

    S = SimpleNamespace(
        kill_switch=SimpleNamespace(is_active=lambda: False),
        venue_adapter=SimpleNamespace(positions={}, current_market_prices={"T-USDT": 100.0}, get_balance=_bal),
        AVAILABLE_INSTRUMENTS={"T-USDT": SimpleNamespace(base_asset="T", lot_size=0.001, min_notional=10.0)},
        active_trading_config=SimpleNamespace(risk_per_trade_pct=0.5, position_size_multiplier=1.0,
                                              max_position_notional_usd=1000.0, max_total_exposure_usd=1500.0),
        compute_equity=lambda: 1000.0, _floor_to_step=lambda q, s: int(q / s) * s,
        OrderRequest=lambda **k: SimpleNamespace(**k), place_order=place_order,
        active_position_targets={}, _log_engine=lambda e: None,
    )
    res = SimpleNamespace(signal="BUY", timeframe="15m", key_levels={"stop": 98.0, "target": 104.0},
                          extra={"price_at_analysis": 100.0, "atr": 1.0, "rr": 2.0}, model_used="m", confidence_pct=80, reason="r")
    ok, msg = asyncio.run(dashboard_api._open_vision_trade(S, "T-USDT", res))
    assert ok, msg
    # $5 risk / $2 stop = 2.5 units ($250 notional), not a fixed $20 risk
    assert abs(placed["req"].quantity - 2.5) < 1e-9
    t = S.active_position_targets["T-USDT"]
    assert t["stop_loss"] == 98.0 and t["take_profit"] == 104.0 and t["lane"] == "ai_vision"
    S.venue_adapter.current_market_prices["T-USDT"] = 101.0  # moved 1 ATR since analysis -> refuse
    S.active_position_targets.clear()
    ok, msg = asyncio.run(dashboard_api._open_vision_trade(S, "T-USDT", res))
    assert not ok and "re-analyse" in msg
