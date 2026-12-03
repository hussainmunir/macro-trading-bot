"""HTTP routes + bot tools for the Jarvis assistant (agents/jarvis_assistant.py).

Read tools run straight away. Trade / pause tools only create a pending action that the user confirms with
POST /api/v1/jarvis/confirm, and opened trades are tagged MANUAL so they never pollute strategy statistics.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from trading_platform.agents.jarvis_assistant import JarvisAssistant, Tool

router = APIRouter()
SCAN_UNIVERSE = ("BTC-USDT", "ETH-USDT", "SOL-USDT", "XRP-USDT", "BNB-USDT", "DOGE-USDT",
                 "XAU-USD", "XAG-SILVER", "HG-COPPER", "WTI-CRUDE")
_assistant: JarvisAssistant | None = None
_loop: asyncio.AbstractEventLoop | None = None


def _S() -> Any:
    from trading_platform.api import server
    return server


def _await(coro: Any, timeout: float = 60.0) -> Any:
    """Run a server coroutine from the Jarvis worker thread on the server's event loop."""
    assert _loop is not None
    return asyncio.run_coroutine_threadsafe(coro, _loop).result(timeout)


def _inst(args: dict[str, Any]) -> str:
    raw = str(args.get("instrument_id") or args.get("symbol") or "").upper().strip()
    S = _S()
    if raw in S.AVAILABLE_INSTRUMENTS:
        return raw
    aliases = {"GOLD": "XAU-USD", "SILVER": "XAG-SILVER", "COPPER": "HG-COPPER", "OIL": "WTI-CRUDE",
               "CRUDE": "WTI-CRUDE", "BITCOIN": "BTC-USDT", "ETHEREUM": "ETH-USDT"}
    for cand in (aliases.get(raw, ""), f"{raw}-USDT", raw.replace("USDT", "-USDT"), raw.replace("/", "-")):
        if cand in S.AVAILABLE_INSTRUMENTS:
            return cand
    raise ValueError(f"unknown instrument '{raw}'")


def _daily(inst: str) -> str | None:
    return ((_S()._daily_trend_state.get("signals") or {}).get(inst) or {}).get("direction")


# --- read tools ---------------------------------------------------------------------
def t_account(_: dict[str, Any]) -> dict[str, Any]:
    p = _await(_S().get_positions())
    keep = ("instrument_id", "side", "entry_price", "current_price", "unrealized_pnl", "unrealized_r", "stop_loss",
            "take_profit", "setup", "lane", "opened_at")
    return {"equity_usd": p.get("total_equity_usd"), "cash_usd": p.get("cash_usdt"),
            "open_pnl_usd": p.get("total_unrealized_pnl"), "realized_total_usd": p.get("total_realized_profit_usd"),
            "positions": [{k: x.get(k) for k in keep} for x in p.get("positions", [])]}


def _summarize_analysis(a: dict[str, Any], inst: str) -> dict[str, Any]:
    c = a.get("multi_agent_consensus") or {}
    k = a.get("kronos_prediction") or {}
    ind = a.get("indicators") or {}
    tm = a.get("time_machine") or {}
    return {
        "instrument_id": inst, "price": a.get("current_price"),
        "consensus": {x: c.get(x) for x in ("consensus_action", "direction", "conviction", "conviction_score",
                                            "composite_score", "bullish_votes", "bearish_votes")},
        "reasons": [str(r).encode("ascii", "ignore").decode()[:160] for r in (c.get("reasons") or [])[:10]],
        "regime": (a.get("market_regime") or {}).get("regime") or (a.get("market_regime") or {}).get("label"),
        "daily_trend_sma10_50": _daily(inst),
        "kronos": {x: k.get(x) for x in ("signal", "expected_move_pct", "confidence")},
        "historical_analogs": {x: tm.get(x) for x in ("win_rate", "profit_factor", "ev_r", "summary") if x in tm},
        "indicators": {x: ind.get(x) for x in ("rsi_14", "adx_14", "atr_14", "bb_percent_b", "ema_20", "ema_50")
                       if x in ind},
        "entry_signal": a.get("entry"), "exit_plan": a.get("exit_plan"),
        "repeat_loss_guard": {"LONG": _S().mistake_memory.entry_block(inst, "LONG"),
                              "SHORT": _S().mistake_memory.entry_block(inst, "SHORT")},
    }


def t_analyze(args: dict[str, Any]) -> dict[str, Any]:
    inst = _inst(args)
    return _summarize_analysis(_S().analyze_skills_for_market(inst), inst)


def t_scan(args: dict[str, Any]) -> dict[str, Any]:
    names = [n for n in (args.get("instruments") or SCAN_UNIVERSE)][:12]
    insts = []
    for n in names:
        try:
            insts.append(_inst({"instrument_id": n}))
        except ValueError:
            continue

    def one(i: str) -> dict[str, Any]:
        try:
            s = _summarize_analysis(_S().analyze_skills_for_market(i), i)
            c = s["consensus"]
            return {"instrument_id": i, "price": s["price"], "action": c.get("consensus_action"),
                    "direction": c.get("direction"), "conviction_score": c.get("conviction_score"),
                    "composite": c.get("composite_score"), "daily_trend": s["daily_trend_sma10_50"],
                    "kronos": s["kronos"].get("signal"), "top_reasons": s["reasons"][:3]}
        except Exception as exc:  # noqa: BLE001
            return {"instrument_id": i, "error": type(exc).__name__}

    with ThreadPoolExecutor(max_workers=4) as ex:
        rows = list(ex.map(one, insts))
    rows.sort(key=lambda r: -abs(float(r.get("composite") or 0.0)))
    return {"scanned_at": datetime.now(UTC).isoformat(timespec="seconds"), "markets": rows}


def t_trades(args: dict[str, Any]) -> dict[str, Any]:
    n = max(1, min(30, int(args.get("limit") or 10)))
    keep = ("instrument_id", "action", "setup", "realized_pnl", "trigger", "open_time", "close_time")
    rows = sorted(_S().trade_pnl_history, key=lambda t: str(t.get("close_time") or ""), reverse=True)[:n]
    out = [{k: (str(t.get(k))[:80] if k == "trigger" else t.get(k)) for k in keep} for t in rows]
    return {"trades": out, "net_usd": round(sum(float(t.get("realized_pnl") or 0) for t in rows), 2)}


def t_mistakes(_: dict[str, Any]) -> dict[str, Any]:
    snap = _S().mistake_memory.snapshot()
    return {"repeating_mistakes_by_setup": snap["repeating_mistakes"], "recent_losses": snap["recent_losses"][-10:]}


def t_status(_: dict[str, Any]) -> dict[str, Any]:
    S = _S()
    pol = S.get_setup_policy()
    setups = (pol.get("policy") or pol).get("setups", {}) if isinstance(pol, dict) else {}
    return {"autonomous_trading": bool(getattr(S, "autonomous_trading_enabled", False)),
            "kill_switch": S.kill_switch.is_active(),
            "health": {k: v for k, v in (S.health_service.live() or {}).items() if k in ("status", "ok", "problems")},
            "enabled_setups": sorted(n for n, v in setups.items() if isinstance(v, dict) and v.get("status") == "ENABLE"),
            "daily_trend": {i: d.get("direction") for i, d in (S._daily_trend_state.get("signals") or {}).items()}}


def t_news(_: dict[str, Any]) -> Any:
    news = _S().get_desk_news()
    items = news.get("items") or news.get("headlines") or news
    return items[:12] if isinstance(items, list) else items


# --- action tools (run only after the user confirms) ---------------------------------
def _trade_summary(a: dict[str, Any]) -> str:
    return (f"Open paper {str(a.get('direction', '')).upper()} {a.get('instrument_id')} ~${float(a.get('amount_usd') or 0) or 'slot'}"
            f" | stop {a.get('stop_loss')} | target {a.get('take_profit')}")


def t_open_trade(args: dict[str, Any]) -> dict[str, Any]:
    S = _S()
    inst = _inst(args)
    d = str(args.get("direction") or "").upper()
    if d not in ("LONG", "SHORT"):
        raise ValueError("direction must be LONG or SHORT")
    stop, tp = float(args["stop_loss"]), float(args["take_profit"])
    px = float(S.venue_adapter.current_market_prices.get(inst) or 0.0)
    if px <= 0:
        raise ValueError("no live price")
    if (d == "LONG" and not stop < px < tp) or (d == "SHORT" and not tp < px < stop):
        raise ValueError(f"stop/target on the wrong side of price {px:g}")
    if abs(float(S.venue_adapter.positions.get(inst, 0.0))) > 1e-12:
        raise ValueError(f"a position is already open on {inst}")
    amount = float(args.get("amount_usd") or getattr(S.active_trading_config, "trading_slot_size_usd", 40.0))
    out = _await(S.place_order(S.OrderRequest(instrument_id=inst, side="buy" if d == "LONG" else "sell",
                                              amount_usd=amount)))
    if out.get("status") != "executed":
        return {"executed": False, "status": out.get("status"), "detail": out.get("message")}
    fill, qty = float(out["order"]["price"]), float(out["order"]["quantity"])
    inst_meta = S.AVAILABLE_INSTRUMENTS[inst]
    usd_base = inst_meta.base_asset == "USD" and fill > 10.0
    risk = abs(fill - stop)
    S.active_position_targets[inst] = {
        "entry_price": fill, "direction": d, "stop_loss": stop, "take_profit": tp, "initial_risk": risk,
        "initial_risk_usd": (risk / fill) * qty if usd_base else risk * qty,
        "opened_at": datetime.now(UTC).isoformat(), "allocated_usd": qty if usd_base else qty * fill,
        "setup": S._trade_rules.MANUAL_SETUP, "lane": "manual", "highest_price": fill, "lowest_price": fill,
        "decision_context": {"source": "jarvis", "rationale": str(args.get("rationale") or "")[:400]},
    }
    S.save_persistent_positions()
    return {"executed": True, "instrument_id": inst, "direction": d, "fill": fill, "quantity": qty,
            "stop_loss": stop, "take_profit": tp}


def t_close(args: dict[str, Any]) -> dict[str, Any]:
    S = _S()
    inst = _inst(args)
    res = _await(S.close_position(S.ClosePositionRequest(instrument_id=inst, exit_trigger="JARVIS_CLOSE")))
    return {"status": res.get("status"), "message": res.get("message")}


def t_pause(_: dict[str, Any]) -> Any:
    return _S().pause_bot_services()


def t_resume(_: dict[str, Any]) -> Any:
    return _S().resume_bot_services()


def build_tools() -> list[Tool]:
    return [
        Tool("account_overview", "Equity, cash, open P&L and every open position with stop/target.", "{}", t_account),
        Tool("analyze_market", "Full analysis of one market: agent consensus, regime, daily trend, Kronos forecast, "
             "historical analogs, indicators, the bot's entry signal and the repeat-loss guard.",
             '{"instrument_id": str e.g. "BTC-USDT", "XAU-USD", "gold"}', t_analyze),
        Tool("scan_markets", f"Quick ranked scan of several markets (default {', '.join(SCAN_UNIVERSE)}). Slow: ~30s.",
             '{"instruments": [str] optional}', t_scan),
        Tool("recent_trades", "The latest closed trades with P&L and exit reason.", '{"limit": int}', t_trades),
        Tool("mistake_review", "Post-mortem memory: which setups repeat which mistakes, recent losses.", "{}", t_mistakes),
        Tool("loss_investigation", "Root cause of every losing trade (stop too tight, wrong side, chasing, costs...), "
             "what argued against each entry, and the fixes the bot applies automatically.", "{}",
             lambda a: __import__("trading_platform.learning.loss_investigator", fromlist=["x"]).loss_investigator.report()),
        Tool("bot_status", "Autonomous on/off, kill switch, health, enabled setups, daily trend per market.", "{}", t_status),
        Tool("market_news", "Latest market headlines and sentiment the bot sees.", "{}", t_news),
        Tool("open_trade", "Open a paper trade (tagged MANUAL).",
             '{"instrument_id": str, "direction": "LONG"|"SHORT", "stop_loss": float, "take_profit": float, '
             '"amount_usd": float optional, "rationale": str}', t_open_trade, True, _trade_summary),
        Tool("close_position", "Close an open position at market.", '{"instrument_id": str}', t_close, True,
             lambda a: f"Close the {a.get('instrument_id')} position at market"),
        Tool("pause_bot", "Stop the bot from opening new trades (open positions stay managed).", "{}", t_pause, True,
             lambda a: "Pause autonomous trading"),
        Tool("resume_bot", "Resume autonomous trading.", "{}", t_resume, True, lambda a: "Resume autonomous trading"),
    ]


def assistant() -> JarvisAssistant:
    global _assistant
    if _assistant is None:
        _assistant = JarvisAssistant(build_tools())
    return _assistant


class ChatRequest(BaseModel):
    message: str
    session_id: str = "default"


class ActionRequest(BaseModel):
    action_id: str


@router.post("/api/v1/jarvis/chat")
async def jarvis_chat(req: ChatRequest) -> dict[str, Any]:
    global _loop
    _loop = asyncio.get_running_loop()
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="empty message")
    try:
        return await asyncio.to_thread(assistant().chat, req.message, req.session_id)
    except RuntimeError as exc:
        return {"reply": f"I can't reach any AI model right now ({exc}).", "speak": "I can't reach any AI model right now.",
                "steps": [], "pending_actions": [], "model": ""}


@router.post("/api/v1/jarvis/confirm")
async def jarvis_confirm(req: ActionRequest) -> dict[str, Any]:
    global _loop
    _loop = asyncio.get_running_loop()
    return await asyncio.to_thread(assistant().confirm, req.action_id)


@router.post("/api/v1/jarvis/cancel")
def jarvis_cancel(req: ActionRequest) -> dict[str, Any]:
    return {"ok": assistant().cancel(req.action_id)}


@router.post("/api/v1/jarvis/reset")
def jarvis_reset(session_id: str = "default") -> dict[str, Any]:
    assistant().reset(session_id)
    return {"ok": True}
