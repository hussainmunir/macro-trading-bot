"""Dashboard endpoints: watchlist, why-no-trades, performance, trade markers/replay, drawings,
setup health, alerts and a live SSE stream.  Server state is imported lazily to avoid a cycle."""
from __future__ import annotations

import asyncio
import json
import urllib.request
from collections import deque
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from trading_platform.api import alerts as alerts_mod
from trading_platform.api import dashboard_logic as dl
from trading_platform.simulation.fill_model import estimate_round_trip_cost_pct

router = APIRouter()

DRAWINGS_PATH = Path("data/chart_drawings.json")
_STATIC = Path(__file__).parent.parent / "ui" / "static"
_SEEN_SUP_TS: set[str] = set()


def _S() -> Any:
    from trading_platform.api import server

    return server


# ---------------------------------------------------------------- scan-status plumbing
def note_scan(status: dict[str, dict[str, Any]], inst_id: str, code: str, reason: str) -> None:
    """Record why an instrument was (not) traded this tick.  Called from the autonomous cycle."""
    status[inst_id] = {"code": code, "reason": reason, "time": datetime.now(UTC).isoformat()}
    try:
        swarm_emit_scan(inst_id, code, reason)
    except Exception:  # visualisation must never affect trading
        pass


# ---------------------------------------------------------------- agent swarm (visual feed)
# Every message is a REAL bot event (a scan decision, a gate verdict, a fill, a heal) routed between
# the agent that produced it and the agent that received it.  Purely informational.
_SWARM: deque[dict[str, Any]] = deque(maxlen=300)
_SWARM_SEQ = 0
# code -> (from, to, tone).  tone: dim = routine, ok = passed, warn = rejected by a gate, bad = failure
_SCAN_ROUTES: dict[str, tuple[str, str, str]] = {
    "NO_PRICE": ("feeds", "scanner", "bad"), "NO_CANDLES": ("feeds", "scanner", "bad"),
    "SCAN_ERROR": ("scanner", "health", "bad"),
    "NO_SETUP": ("scanner", "setups", "dim"),
    "LOW_CONVICTION": ("setups", "scanner", "warn"), "RR_TOO_LOW": ("setups", "scanner", "warn"),
    "TP_BELOW_COST": ("setups", "scanner", "warn"),
    "SETUP_BLOCK": ("policy", "scanner", "warn"),
    "PORTFOLIO_BLOCK": ("risk", "scanner", "warn"), "SIZE_TOO_SMALL": ("risk", "scanner", "warn"),
    "VETO": ("risk", "scanner", "warn"),
    "AI_VETO": ("aigate", "scanner", "warn"),
    "ORDER_REFUSED": ("venue", "scanner", "bad"),
    "SIGNAL_TAKEN": ("scanner", "venue", "ok"),
}


def swarm_emit(src: str, dst: str, tone: str, text: str, inst: str | None = None, kind: str = "msg") -> None:
    global _SWARM_SEQ
    _SWARM_SEQ += 1
    _SWARM.append({"id": f"s{_SWARM_SEQ}", "time": datetime.now(UTC).isoformat(), "from": src, "to": dst,
                   "tone": tone, "text": text[:160], "inst": inst, "kind": kind})


_SWARM_DEDUP: dict[tuple[str, str], float] = {}


def swarm_emit_scan(inst_id: str, code: str, reason: str) -> None:
    route = _SCAN_ROUTES.get(code)
    if route:
        if code in ("NO_PRICE", "NO_CANDLES"):
            now_ts = datetime.now(UTC).timestamp()
            key = (inst_id, code)
            if now_ts - _SWARM_DEDUP.get(key, 0.0) < 60.0:
                return
            _SWARM_DEDUP[key] = now_ts
        swarm_emit(route[0], route[1], route[2], f"{inst_id}: {reason}", inst_id, code)


_HEALTH_NODE = {"autonomous_daemon": "scanner", "trade_guardian": "guardian", "research_service": "research"}


@router.get("/api/v1/dashboard/swarm")
def swarm(since: str = "") -> dict[str, Any]:
    """Agent states + recent inter-agent messages.  `since` is the last message id the client has seen."""
    S = _S()
    now = datetime.now(UTC)
    agents: dict[str, dict[str, Any]] = {}
    try:
        h = S.health_service.snapshot()
        for c in h.get("components", []):
            node = _HEALTH_NODE.get(c["name"]) or ("feeds" if c["name"].startswith("feed") else None)
            if node:
                prev = agents.get(node)
                if prev is None or c["state"] != "ok":
                    agents[node] = {"state": c["state"], "age_s": c.get("heartbeat_age_s"),
                                    "cycle_s": c.get("cycle_s"), "beats": c.get("beats")}
        agents["health"] = {"state": h.get("status", "ok"), "restarts": h.get("restarts_total"), "heals": h.get("heals_total")}
        health_events = list(h.get("events", []))[:15]
    except Exception:
        health_events = []
    agents["venue"] = {"state": "ok", "positions": len(S._open_positions_summary()), "equity": round(S.compute_equity(), 2)}
    agents["risk"] = {"state": "halted" if S.kill_switch.is_active() else "ok"}
    agents["scanner"] = {**agents.get("scanner", {"state": "ok"}), "paused": not S.autonomous_trading_enabled}

    msgs = list(_SWARM)
    # health events and alerts do not pass through note_scan, so route them here (ids derived from time)
    for ev in health_events:
        dst = _HEALTH_NODE.get(ev.get("component"), "feeds" if str(ev.get("component", "")).startswith("feed") else "scanner")
        tone = "bad" if ev.get("severity") in ("critical", "warning") else "ok"
        msgs.append({"id": f"h{ev['time']}{ev.get('component')}", "time": ev["time"], "from": "health", "to": dst,
                     "tone": tone, "text": f"{ev.get('kind')} {ev.get('component')}: {ev.get('detail', '')}"[:160],
                     "inst": None, "kind": "heal"})
    for a in alerts_mod.alert_center.list(25):
        title = str(a.get("title", ""))
        if a.get("kind") == "trade":
            src, dst = ("guardian", "venue") if title.lower().startswith("closed") else ("venue", "operator")
        else:
            src, dst = "health", "operator"
        msgs.append({"id": f"a{a['seq']}", "time": a["time"], "from": src, "to": dst,
                     "tone": "bad" if a.get("severity") in ("critical", "warning") else "ok",
                     "text": f"{title} {a.get('detail', '')}".strip()[:160], "inst": None, "kind": "alert"})
    msgs.sort(key=lambda m: m["time"])
    if since:
        ids = [m["id"] for m in msgs]
        msgs = msgs[ids.index(since) + 1:] if since in ids else msgs[-30:]
    else:
        msgs = msgs[-40:]
    try:
        from trading_platform.agents.domain_agents import get_domain_agents_status
        domain_agents = get_domain_agents_status()
    except Exception:
        domain_agents = {}
    return {"time": now.isoformat(), "agents": agents, "domain_agents": domain_agents, "messages": msgs[-120:]}


# ---------------------------------------------------------------- alerts bridge
def sync_alerts() -> None:
    """Turn supervisor events and research-service outcomes into alerts (idempotent)."""
    S = _S()
    try:
        for ev in S.supervisor.recent_events(60):
            name = ev.get("event")
            ts = str(ev.get("ts"))
            if name in ("portfolio_paused", "setup_cooldown", "setup_disabled") and ts not in _SEEN_SUP_TS:
                _SEEN_SUP_TS.add(ts)
                when = dl.parse_dt(ts)
                if when is None or (datetime.now(UTC) - when).total_seconds() > 1800:
                    continue  # history from before this session is not a fresh alert
                alerts_mod.raise_alert(
                    "supervisor", "warning", f"Supervisor: {name.replace('_', ' ')}",
                    f"{ev.get('key', '')} {ev.get('reason', '')}".strip(), key=f"sup:{ts}:{name}")
    except Exception:
        pass
    try:
        last = (S.research_service.status() or {}).get("last_run") or {}
        rid = last.get("run_id")
        if rid and last.get("status") == "failed":
            alerts_mod.raise_alert("research", "critical", "Research run failed",
                                   str(last.get("error") or "")[:300], key=f"research-fail:{rid}")
        for c in last.get("changes") or []:
            alerts_mod.raise_alert("research", "warning", f"Setup {c.get('to', '?')}: {c.get('setup')}",
                                   str(c.get("evidence", ""))[:300], key=f"research-change:{rid}:{c.get('setup')}")
    except Exception:
        pass


@router.get("/api/v1/alerts")
def list_alerts(limit: int = 100) -> dict[str, Any]:
    sync_alerts()
    return {"unread": alerts_mod.alert_center.unread_count(), "alerts": alerts_mod.alert_center.list(max(1, min(limit, 300)))}


@router.post("/api/v1/alerts/read")
def mark_alerts_read() -> dict[str, Any]:
    alerts_mod.alert_center.mark_all_read()
    return {"unread": 0}


# ---------------------------------------------------------------- watchlist
@router.get("/api/v1/dashboard/watchlist")
def watchlist() -> dict[str, Any]:
    S = _S()
    items = []
    for inst_id, inst in S.AVAILABLE_INSTRUMENTS.items():
        price, change = S._ticker_cache.get(inst_id, (None, None))
        hist = S._market_candle_history.get(inst_id, [])
        closes = []
        for e in hist[-90:]:
            try:
                closes.append(float(e.payload["close"]))
            except (KeyError, TypeError, ValueError):
                pass
        if price is None and closes:
            price = closes[-1]
        # Real 24h change when the ticker has one; otherwise the change across the candles we hold
        # (labelled as such so it is never passed off as a 24h figure).
        basis = "24h"
        if not change and len(closes) >= 2 and closes[0] > 0:
            change = round((closes[-1] / closes[0] - 1.0) * 100.0, 2)
            basis = f"~{len(closes)}m window"
        qty = S.venue_adapter.positions.get(inst_id, 0.0)
        scan = S.scan_status.get(inst_id)
        items.append({
            "instrument_id": inst_id, "price": price, "change_24h_pct": change, "change_basis": basis,
            "spark": dl.sparkline(closes, 30),
            "position": None if abs(qty) < 1e-12 else ("LONG" if qty > 0 else "SHORT"),
            "signal": scan["code"] if scan and scan["code"] in ("SIGNAL_TAKEN",) else None,
            "category": inst.market_type.value if hasattr(inst.market_type, "value") else str(inst.market_type),
            "market_open": S.is_instrument_market_open(inst_id),
            "enabled": not S._category_disabled(inst),
        })
    return {"items": items}


# ---------------------------------------------------------------- why no trades
@router.get("/api/v1/dashboard/why-no-trades")
def why_no_trades() -> dict[str, Any]:
    S = _S()
    now = datetime.now(UTC)
    global_block = None
    if not S.autonomous_trading_enabled:
        global_block = "Autopilot is paused."
    elif S.kill_switch.is_active():
        global_block = "Kill switch is active."
    elif getattr(S.active_trading_config, "max_concurrent_positions", 6) > 0 and len(S._open_positions_summary()) >= getattr(S.active_trading_config, "max_concurrent_positions", 6):
        global_block = "Maximum concurrent positions reached."
    rows: list[dict[str, Any]] = []
    for inst_id, inst in S.AVAILABLE_INSTRUMENTS.items():
        if S._category_disabled(inst):
            if inst_id in ("XAU-USD", "XAG-SILVER"):
                code, reason = "CATEGORY_OFF", "Gold & Silver trading is switched off in settings."
            else:
                code, reason = "CATEGORY_OFF", "This asset class is switched off in settings."
        elif abs(S.venue_adapter.positions.get(inst_id, 0.0)) > 1e-12:
            code, reason = "POSITION_OPEN", "A position is already open."
        elif not S.is_instrument_market_open(inst_id):
            code, reason = "MARKET_CLOSED", "Market is closed (no fresh price, so it will not trade)."
        elif (cd := S._reentry_cooldown_until.get(inst_id)) and now < cd:
            code, reason = "COOLDOWN", f"Re-entry cooldown until {cd.strftime('%H:%M:%S')} UTC."
        elif inst_id in S.scan_status:
            s = S.scan_status[inst_id]
            code, reason = s["code"], s["reason"]
        else:
            code, reason = "NOT_SCANNED", "Not scanned yet this session."
        st = S.scan_status.get(inst_id, {})
        age = None
        if st.get("time"):
            age = int((now - datetime.fromisoformat(st["time"])).total_seconds())
        rows.append({"instrument_id": inst_id, "code": code, "reason": reason, "age_seconds": age})
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["code"]] = counts.get(r["code"], 0) + 1
    return {"global_block": global_block, "counts": counts, "rows": rows}


# ---------------------------------------------------------------- performance
@router.get("/api/v1/dashboard/performance")
def performance() -> dict[str, Any]:
    S = _S()
    out = dl.performance(list(S.trade_pnl_history), start_equity=1000.0)
    out["live_equity"] = round(S.compute_equity(), 4)
    return out


# ---------------------------------------------------------------- trade markers / replay
@router.get("/api/v1/dashboard/trade-markers")
def trade_markers(instrument_id: str) -> dict[str, Any]:
    S = _S()
    markers = dl.trade_markers(list(S.trade_pnl_history), instrument_id)
    # include the currently open position's entry so it is visible before it closes
    t = S.active_position_targets.get(instrument_id)
    if t and abs(S.venue_adapter.positions.get(instrument_id, 0.0)) > 1e-12:
        opened = dl.parse_dt(t.get("opened_at"))
        if opened:
            markers.append({"kind": "entry", "time": int(opened.timestamp()), "price": t.get("entry_price"),
                            "setup": t.get("setup"), "direction": t.get("direction"), "open": True,
                            "pnl": None, "r": None, "trade_id": None})
    return {"instrument_id": instrument_id, "markers": markers}


_BINANCE_TF = {"1m": "1m", "5m": "5m", "15m": "15m", "1h": "1h"}


def _binance_window(instrument_id: str, tf: str, start: int, end: int) -> list[dict[str, Any]]:
    sym = instrument_id.replace("-", "")
    url = f"https://api.binance.com/api/v3/klines?symbol={sym}&interval={_BINANCE_TF[tf]}&startTime={start * 1000}&endTime={end * 1000}&limit=500"
    with urllib.request.urlopen(url, timeout=15) as r:
        rows = json.loads(r.read())
    return [{"time": int(x[0] / 1000), "open": float(x[1]), "high": float(x[2]), "low": float(x[3]),
             "close": float(x[4]), "volume": float(x[5])} for x in rows]


@router.get("/api/v1/dashboard/trade-replay/{trade_id}")
async def trade_replay(trade_id: str, tf: str = "5m") -> dict[str, Any]:
    """A closed trade with its chart window and the bot's entry-time drawings.

    Trades closed after this feature shipped carry the snapshot the bot saved at entry.  Older trades
    get a *reconstructed* analysis from the candles before the entry (marked as such).
    """
    from trading_platform.agents.chart_analysis import analyze_chart

    S = _S()
    trade = next((t for t in S.trade_pnl_history if t.get("trade_id") == trade_id), None)
    if trade is None:
        raise HTTPException(status_code=404, detail="Trade not found")
    opened = dl.parse_dt(trade.get("open_time"))
    closed = dl.parse_dt(trade.get("close_time"))
    if not (opened and closed):
        raise HTTPException(status_code=422, detail="Trade has no usable timestamps")
    tf = tf if tf in _BINANCE_TF else "5m"
    step = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600}[tf]
    start = int(opened.timestamp()) - 120 * step
    end = int(closed.timestamp()) + 30 * step
    candles: list[dict[str, Any]] = []
    try:
        candles = await asyncio.to_thread(_binance_window, trade["instrument_id"], tf, start, end)
    except Exception:
        candles = []
    snap = trade.get("entry_analysis")
    source = "saved at entry"
    if not snap and candles:
        before = [c for c in candles if c["time"] <= int(opened.timestamp())]
        snap = analyze_chart(before, trade.get("entry_price"), trade["instrument_id"]) if len(before) >= 30 else None
        source = "reconstructed from candles before entry"
    out_trade = {k: v for k, v in trade.items() if k != "entry_analysis"}
    out_trade["r_multiple"] = dl.trade_r(trade)
    return {"trade": out_trade, "candles": candles, "timeframe": tf, "analysis": snap, "analysis_source": source if snap else None,
            "entry_time": int(opened.timestamp()), "exit_time": int(closed.timestamp())}


# ---------------------------------------------------------------- server-side drawings
class DrawingsPayload(BaseModel):
    drawings: list[dict[str, Any]]


def _read_drawings() -> dict[str, Any]:
    try:
        data: dict[str, Any] = json.loads(DRAWINGS_PATH.read_text(encoding="utf-8"))
        return data
    except (OSError, ValueError):
        return {}


@router.get("/api/v1/dashboard/drawings/{instrument_id}")
def get_drawings(instrument_id: str) -> dict[str, Any]:
    return {"instrument_id": instrument_id, "drawings": _read_drawings().get(instrument_id, [])}


@router.put("/api/v1/dashboard/drawings/{instrument_id}")
def put_drawings(instrument_id: str, payload: DrawingsPayload) -> dict[str, Any]:
    if len(payload.drawings) > 200:
        raise HTTPException(status_code=422, detail="Too many drawings (max 200 per instrument)")
    data = _read_drawings()
    data[instrument_id] = payload.drawings
    DRAWINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = DRAWINGS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(DRAWINGS_PATH)
    return {"saved": len(payload.drawings)}


# ---------------------------------------------------------------- setup health
@router.get("/api/v1/dashboard/setup-health")
def setup_health() -> dict[str, Any]:
    S = _S()
    policy = S.get_setup_policy().get("setups", {})
    validation = S.get_setup_validation_summary()
    by_setup = validation.get("by_setup", {}) if validation.get("available") else {}
    rows: list[dict[str, Any]] = []
    for name, g in by_setup.items():
        o = g.get("overall", {})
        status = str(policy.get(name, {}).get("status", "ENABLE")).upper()
        rows.append({"setup": name, "status": status, "flag": g.get("flag"), "trades": o.get("trades"),
                     "win_rate": o.get("win_rate"), "profit_factor": o.get("profit_factor"), "avg_r": o.get("avg_r")})
    rows.sort(key=lambda r: (r["status"] != "ENABLE", -(r["profit_factor"] or 0)))
    rs = S.research_service.status()
    last = rs.get("last_run") or {}
    return {
        "rows": rows,
        "enabled": sum(1 for r in rows if r["status"] == "ENABLE"),
        "disabled": sum(1 for r in rows if r["status"] == "DISABLE"),
        "research": {"status": rs.get("status"), "next_run_at": rs.get("next_run_at"),
                     "last_run": {k: last.get(k) for k in ("run_id", "finished_at", "status", "total_trades", "changes")}},
        "validation_generated_at": validation.get("generated_at"),
    }


# ---------------------------------------------------------------- live stream (SSE)
def _snapshot() -> dict[str, Any]:
    S = _S()
    prices: dict[str, Any] = {}
    for inst_id in S.AVAILABLE_INSTRUMENTS:
        p, ch = S._ticker_cache.get(inst_id, (None, None))
        if p:
            prices[inst_id] = {"p": p, "c": ch}
    pos = []
    for inst_id, q in S.venue_adapter.positions.items():
        if abs(q) < 1e-12:
            continue
        t = S.active_position_targets.get(inst_id, {})
        px = S.venue_adapter.current_market_prices.get(inst_id) or (prices.get(inst_id) or {}).get("p") or 0.0
        entry = float(t.get("entry_price") or 0.0)
        long_ = q > 0
        pnl_pct = ((px - entry) / entry * 100.0 * (1 if long_ else -1)) if entry and px else 0.0
        pos.append({"instrument_id": inst_id, "direction": "LONG" if long_ else "SHORT", "entry": entry or None,
                    "price": px, "pnl_pct": round(pnl_pct, 3), "stop_loss": t.get("stop_loss"),
                    "take_profit": t.get("take_profit"), "setup": t.get("setup")})
    return {
        "time": datetime.now(UTC).isoformat(), "equity": round(S.compute_equity(), 2),
        "cash": round(float(S.venue_adapter.cash), 2), "autopilot": bool(S.autonomous_trading_enabled),
        "kill_switch": bool(S.kill_switch.is_active()), "positions": pos, "prices": prices,
        "unread_alerts": alerts_mod.alert_center.unread_count(),
    }


@router.get("/api/v1/stream")
async def stream() -> StreamingResponse:
    async def gen() -> Any:
        n = 0
        while True:
            n += 1
            if n % 5 == 1:
                sync_alerts()
            try:
                yield f"data: {json.dumps(_snapshot())}\n\n"
            except Exception as exc:  # keep the stream alive through a bad tick
                yield f"event: error\ndata: {json.dumps(str(exc))}\n\n"
            await asyncio.sleep(2.0)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.get("/api/v1/dashboard/snapshot")
def snapshot() -> dict[str, Any]:
    """Same payload as one SSE tick, for pages that prefer plain polling (mobile fallback)."""
    return _snapshot()


@router.get("/mobile", include_in_schema=False)
def mobile_page() -> FileResponse:
    return FileResponse(_STATIC / "mobile.html")


# ---------------------------------------------------------------- historical replay (bar replay)
_REPLAY_SRC = Path("data/research/btc_5m_5y.csv")
_REPLAY_TFS = {5: "5m", 15: "15m", 60: "1h", 240: "4h", 1440: "1d"}
_replay_cache: dict[int, Any] = {}


def _replay_frame(tf: int) -> Any:
    import pandas as pd

    if tf in _replay_cache:
        return _replay_cache[tf]
    if tf not in _REPLAY_TFS:
        raise HTTPException(400, f"tf must be one of {sorted(_REPLAY_TFS)}")
    if not _REPLAY_SRC.exists():
        raise HTTPException(404, "No history file. Run scripts/fetch_btc_history.py first.")
    df = pd.read_csv(_REPLAY_SRC).drop_duplicates("t").sort_values("t")
    if tf != 5:
        df["g"] = (df["t"] // (tf * 60_000)) * (tf * 60_000)
        df = df.groupby("g").agg(o=("o", "first"), h=("h", "max"), l=("l", "min"), c=("c", "last"), v=("v", "sum")).reset_index().rename(columns={"g": "t"})
    arr = df[["t", "o", "h", "l", "c", "v"]].to_numpy(dtype="float64")
    _replay_cache[tf] = arr
    return arr


@router.get("/api/v1/replay/meta")
def replay_meta() -> dict[str, Any]:
    a = _replay_frame(5)
    return {"symbol": "BTCUSDT", "first_ms": int(a[0, 0]), "last_ms": int(a[-1, 0]), "bars_5m": int(len(a)),
            "timeframes": {str(k): v for k, v in _REPLAY_TFS.items()}}


@router.get("/api/v1/replay/bars")
def replay_bars(tf: int = 60, start_ms: int = 0, count: int = 2000, direction: str = "fwd") -> dict[str, Any]:
    """Bars with t >= start_ms (direction=fwd) or the `count` bars strictly before start_ms (direction=back)."""
    import numpy as np

    a = _replay_frame(tf)
    count = max(1, min(count, 20000))
    i = int(np.searchsorted(a[:, 0], start_ms, side="left"))
    rows = a[max(0, i - count):i] if direction == "back" else a[i:i + count]
    return {"tf": tf, "bars": [[int(r[0] // 1000), r[1], r[2], r[3], r[4], r[5]] for r in rows],
            "end": bool(direction != "back" and i + count >= len(a))}


@router.get("/replay", include_in_schema=False)
def replay_page() -> FileResponse:
    return FileResponse(_STATIC / "replay.html")


# ---------------------------------------------------------------- prediction model audit
@router.get("/api/v1/dashboard/prediction-audit")
def prediction_audit_report() -> dict[str, Any]:
    """How well the stated win probability and its input features predicted real outcomes."""
    from trading_platform.learning import prediction_audit

    S = _S()
    report = prediction_audit.audit(list(S.trade_pnl_history))
    usable, note = prediction_audit.model_is_usable()
    return {**report, "ml_vote_enabled": usable, "note": note}


# ---------------------------------------------------------------- daily trend (swing) lane
@router.get("/api/v1/dashboard/swing")
def swing_lane() -> dict[str, Any]:
    """Daily SMA10/50 signals per coin, which ones the lane holds, and the evidence behind the rule."""
    S = _S()
    from trading_platform.agents import setup_policy

    st = S._daily_trend_state
    disabled, why = setup_policy.is_disabled(S.DAILY_TREND_SETUP)
    prices = S.venue_adapter.current_market_prices
    rows = []
    for inst_id, sig in sorted(st.get("signals", {}).items(), key=lambda kv: -float(kv[1].get("strength", 0.0))):
        tg = S.active_position_targets.get(inst_id) or {}
        qty = S.venue_adapter.positions.get(inst_id, 0.0)
        held = abs(qty) > 1e-12
        px = float(prices.get(inst_id) or 0.0)
        entry = float(tg.get("entry_price") or 0.0)
        pnl = ((px - entry) / entry * 100.0 * (1 if qty > 0 else -1)) if held and entry and px else None
        rows.append({"instrument_id": inst_id, "signal": sig["direction"], "strength_pct": round(float(sig["strength"]) * 100.0, 2),
                     "last_close": sig.get("close"), "held": held, "lane": tg.get("lane") if held else None,
                     "position": ("LONG" if qty > 0 else "SHORT") if held else None, "setup": tg.get("setup") if held else None,
                     "entry": entry or None, "price": px or None, "pnl_pct": round(pnl, 2) if pnl is not None else None,
                     "opened_at": tg.get("opened_at") if held else None, "stop_loss": tg.get("stop_loss") if held else None,
                     "wait_for_cross": (st.get("wait_for_cross") or {}).get(inst_id) == sig["direction"]})
    return {"setup": S.DAILY_TREND_SETUP, "rule": "SMA10 vs SMA50 on completed daily closes, long and short; exit on the opposite cross",
            "max_positions": S.MAX_SWING_POSITIONS, "disaster_stop_pct": S.SWING_DISASTER_STOP_PCT * 100.0,
            "disabled": disabled, "disabled_reason": why, "ran_at": st.get("ran_at"), "last_run_date": st.get("last_run_date"),
            "evidence": "10 coins, 2018-2026 daily, 0.26% round-trip cost, walk-forward: PF 3.95 (2018-22, n=319) / 1.77 (2023-24, n=197) / 1.54 (2025-26, n=169); 9/10 coins profitable in the unseen final year",
            "rows": rows}


# ---------------------------------------------------------------- AI Vision Multi-Chart Matrix
VISION_TICKERS = "BTC-USDT,ETH-USDT,SOL-USDT,BNB-USDT,XRP-USDT,DOGE-USDT,XAU-USD,EUR-USD"
_VISION_TF = ("5m", "15m")


async def _vision_candles(S: Any, inst_id: str, timeframe: str) -> list[dict[str, Any]]:
    """Real candles of the requested timeframe only (never 1m candles labelled as 5m/15m).
    Instruments the scanner does not cover are fetched through the normal candle endpoint."""
    raw = S._timeframe_candle_cache.get(f"{inst_id}:{timeframe}") or []
    if len(raw) < 60:
        try:
            await S.get_market_candles(instrument_id=inst_id, timeframe=timeframe, limit=150)
        except Exception:
            pass
        raw = S._timeframe_candle_cache.get(f"{inst_id}:{timeframe}") or raw
    out: list[dict[str, Any]] = []
    for c in raw:
        if hasattr(c, "payload"):
            d = dict(c.payload)
            et = getattr(c, "event_time", None)
            if et is not None and "ts" not in d:
                d["ts"] = et.timestamp() if hasattr(et, "timestamp") else et
            out.append(d)
        else:
            out.append(dict(c))
    return out


@router.get("/api/v1/vision/matrix")
async def get_vision_chart_matrix(timeframe: str = "15m", tickers: str = VISION_TICKERS) -> dict[str, Any]:
    """Fresh chart for every ticker plus its latest AI vision verdict (with age and live-price drift)."""
    from trading_platform.learning import ai_vision_service
    from trading_platform.ui.chart_renderer import render_candlestick_chart_base64

    if timeframe not in _VISION_TF:
        raise HTTPException(status_code=400, detail=f"timeframe must be one of {_VISION_TF}")
    S = _S()
    cache = ai_vision_service.get_latest_vision_cache()
    now = datetime.now(UTC)
    cards: list[dict[str, Any]] = []
    for inst_id in [t.strip() for t in tickers.split(",") if t.strip()]:
        candles = await _vision_candles(S, inst_id, timeframe)
        cur_p = float(S.venue_adapter.current_market_prices.get(inst_id) or 0.0) or (float(candles[-1]["close"]) if candles else 0.0)
        ev = cache.get(f"{inst_id}:{timeframe}")
        if ev:
            ev = {k: v for k, v in ev.items() if k != "chart_image_url"}
            try:
                age = (now - datetime.fromisoformat(ev["evaluated_at"])).total_seconds()
            except Exception:
                age = None
            ev["age_s"] = round(age) if age is not None else None
            ev["stale"] = age is None or age > {"5m": 900, "15m": 2700}[timeframe]
            p0 = float(ev.get("price_at_analysis") or 0.0)
            ev["drift_pct"] = round((cur_p - p0) / p0 * 100.0, 3) if p0 > 0 and cur_p > 0 else None
        chart_b64 = ""
        if candles:
            try:
                chart_b64 = await asyncio.to_thread(render_candlestick_chart_base64, candles=candles, ticker=inst_id, timeframe=timeframe, width=640, height=360)
            except Exception:
                chart_b64 = ""
        pos_qty = float(S.venue_adapter.positions.get(inst_id, 0.0))
        cards.append({
            "instrument_id": inst_id, "timeframe": timeframe, "current_price": cur_p,
            "position": "LONG" if pos_qty > 1e-12 else ("SHORT" if pos_qty < -1e-12 else "NONE"),
            "candles": len(candles), "chart_b64": chart_b64, "evaluation": ev,
            "market_open": bool(S.is_instrument_market_open(inst_id)) if hasattr(S, "is_instrument_market_open") else True,
        })
    return {"timeframe": timeframe, "count": len(cards), "cards": cards, "updated_at": now.isoformat(),
            "min_confidence": 65.0, "min_rr": 1.5}


class VisionTriggerRequest(BaseModel):
    instrument_id: str
    timeframe: str = "15m"
    min_confidence: float = 65.0
    execute_trade: bool = False


async def _open_vision_trade(S: Any, inst_id: str, result: Any) -> tuple[bool, str]:
    """Open a vision trade through the normal order path: kill switch, live price, risk engine, risk-based size."""
    if S.kill_switch.is_active():
        return False, "Kill switch is active"
    if abs(float(S.venue_adapter.positions.get(inst_id, 0.0))) > 1e-12:
        return False, f"Position already open on {inst_id}"
    inst = S.AVAILABLE_INSTRUMENTS.get(inst_id)
    if not inst:
        return False, f"Unknown instrument {inst_id}"
    cfg = S.active_trading_config
    is_long = result.signal == "BUY"
    px = float(S.venue_adapter.current_market_prices.get(inst_id) or 0.0)
    analysed_px = float(result.extra.get("price_at_analysis") or px)
    if px <= 0:
        return False, "No live price"
    # Price must not have run away from the analysed level (> 0.5 ATR) before we enter.
    atr = float(result.extra.get("atr") or 0.0)
    if atr > 0 and abs(px - analysed_px) > 0.5 * atr:
        return False, f"Price moved {abs(px - analysed_px) / atr:.2f} ATR since analysis; re-analyse"
    stop = float(result.key_levels["stop"])
    target = float(result.key_levels["target"])
    stop_dist = abs(px - stop)
    if stop_dist <= 0 or (is_long and stop >= px) or (not is_long and stop <= px):
        return False, "Stop is on the wrong side of the live price"
    equity = float(S.compute_equity())
    rt_cost = estimate_round_trip_cost_pct(inst, max(100.0, equity * 0.25))
    min_stop_dist = px * max(0.0025 if not inst_id.endswith("-USDT") else 0.0080, 3.5 * rt_cost)
    if stop_dist < min_stop_dist:
        stop_dist = min_stop_dist
        stop = px - stop_dist if is_long else px + stop_dist
    target_dist = abs(target - analysed_px)
    if target_dist < 1.8 * stop_dist:
        target_dist = 1.8 * stop_dist
        target = (analysed_px + target_dist) if is_long else (analysed_px - target_dist)
    risk_usd = equity * cfg.risk_per_trade_pct / 100.0 * cfg.position_size_multiplier
    usd_base = inst.base_asset == "USD" and px > 10.0
    qty = risk_usd * px / stop_dist if usd_base else risk_usd / stop_dist
    exposure = sum(abs(q) * S.venue_adapter.current_market_prices.get(i, 0.0) for i, q in S.venue_adapter.positions.items())
    short_liability = 0.0
    for s_id, s_qty in S.venue_adapter.positions.items():
        if s_qty >= -1e-12:
            continue
        s_meta = S.AVAILABLE_INSTRUMENTS.get(s_id)
        s_px = S.venue_adapter.current_market_prices.get(s_id, 0.0)
        short_liability += abs(s_qty) if (s_meta and s_meta.base_asset == "USD" and s_px > 10.0) else abs(s_qty) * s_px
    cash = float(await S.venue_adapter.get_balance("USDT"))
    spendable_cash = max(0.0, cash - short_liability)
    slot_cap = max(float(cfg.trading_slot_size_usd) * 2.5, equity * 0.35)
    cash_cap = spendable_cash * 0.90 if is_long else max(0.0, equity) * 0.90
    max_notional = min(cfg.max_position_notional_usd, slot_cap, cfg.max_total_exposure_usd - exposure, cash_cap)
    notional = qty if usd_base else qty * px
    if notional > max_notional:
        qty = max_notional if usd_base else max_notional / px
    qty = S._floor_to_step(qty, inst.lot_size)
    notional = qty if usd_base else qty * px
    if qty <= 0 or notional < float(getattr(inst, "min_notional", 10.0)):
        return False, f"Size too small after risk caps (notional ${notional:.2f})"
    try:
        out = await S.place_order(S.OrderRequest(instrument_id=inst_id, side="buy" if is_long else "sell", quantity=qty, order_type="market"))
    except HTTPException as he:
        return False, f"Order refused: {he.detail}"
    if out.get("status") != "executed":
        return False, f"Order not executed: {out.get('status')}"
    fill = float(out["order"]["price"])
    fqty = float(out["order"]["quantity"])
    sl = fill - stop_dist if is_long else fill + stop_dist
    tp = fill + target_dist if is_long else fill - target_dist
    S.active_position_targets[inst_id] = {
        "entry_price": fill, "direction": "LONG" if is_long else "SHORT", "stop_loss": sl, "take_profit": tp,
        "initial_risk": stop_dist, "initial_risk_usd": (stop_dist / fill) * fqty if usd_base else stop_dist * fqty,
        "opened_at": datetime.now(UTC).isoformat(), "allocated_usd": fqty if usd_base else fqty * fill,
        "setup": f"AI_Vision_{result.timeframe}", "lane": "ai_vision", "timeframe": result.timeframe,
        "highest_price": fill, "lowest_price": fill,
    }
    S._log_engine({"event": "AI_VISION_TRADE", "instrument_id": inst_id,
                   "detail": f"{result.signal} {fqty:g} @ {fill:g} SL {sl:g} TP {tp:g} R:R {result.extra.get('rr')} "
                             f"[{result.model_used} {result.confidence_pct:.0f}%] {result.reason}"[:240]})
    return True, f"Opened {result.signal} {fqty:g} {inst_id} @ {fill:g} (risk ${risk_usd:.2f}, SL {sl:g}, TP {tp:g})"


@router.post("/api/v1/vision/analyze")
async def trigger_vision_analysis(req: VisionTriggerRequest) -> dict[str, Any]:
    """Analyse one chart with the vision model + Kronos; optionally open the trade if every rule passes."""
    from trading_platform.learning import ai_vision_service

    if req.timeframe not in _VISION_TF:
        raise HTTPException(status_code=400, detail=f"timeframe must be one of {_VISION_TF}")
    S = _S()
    inst_id = req.instrument_id
    candles = await _vision_candles(S, inst_id, req.timeframe)
    cur_p = float(S.venue_adapter.current_market_prices.get(inst_id) or 0.0)
    result = await asyncio.to_thread(
        ai_vision_service.analyze_ticker_chart,
        instrument_id=inst_id, timeframe=req.timeframe, candles=candles, current_price=cur_p,
        min_confidence=max(50.0, req.min_confidence),
    )
    opened, detail = False, "Analysis only (no order requested)"
    if req.execute_trade:
        if result.meets_threshold:
            opened, detail = await _open_vision_trade(S, inst_id, result)
        else:
            detail = "No trade: " + "; ".join(result.extra.get("blockers") or ["no edge"])
    return {
        "result": {**{k: getattr(result, k) for k in result.__dataclass_fields__ if k != "chart_image_url"}, **result.extra},
        "trade_action": {"attempted": req.execute_trade, "opened": opened, "detail": detail},
    }


# ---------------------------------------------------------------- AI Vision auto-trader
_VISION_AUTO_PATH = Path("data/vision_auto.json")
_vision_auto: dict[str, Any] = {
    "enabled": True, "timeframes": ["15m"], "tickers": VISION_TICKERS,
    "last_scan": {}, "next_scan": {}, "running": False, "log": [], "trades_today": 0, "day": "",
}
_vision_done_bars: set[tuple[str, str, int]] = set()
_TF_SEC = {"5m": 300, "15m": 900}


def _vision_auto_load() -> None:
    try:
        saved = json.loads(_VISION_AUTO_PATH.read_text(encoding="utf-8"))
        for k in ("enabled", "timeframes", "tickers"):
            if k in saved:
                _vision_auto[k] = saved[k]
    except Exception:
        pass


def _vision_auto_save() -> None:
    try:
        _VISION_AUTO_PATH.write_text(json.dumps({k: _vision_auto[k] for k in ("enabled", "timeframes", "tickers")}), encoding="utf-8")
    except Exception:
        pass


def _vision_log(entry: dict[str, Any]) -> None:
    _vision_auto["log"].insert(0, {"at": datetime.now(UTC).isoformat(), **entry})
    del _vision_auto["log"][40:]


async def _vision_auto_scan(tf: str) -> None:
    """Analyse every eligible ticker on the just-closed bar of `tf`, and trade the ones that pass every rule."""
    from trading_platform.learning import ai_vision_service

    S = _S()
    tickers = [t.strip() for t in str(_vision_auto["tickers"]).split(",") if t.strip()]
    cfg = S.active_trading_config
    cap = int(getattr(cfg, "max_concurrent_positions", 6) or 0)
    sem = asyncio.Semaphore(3)  # the vision model takes ~20-30s per chart

    async def one(inst_id: str) -> None:
        inst = S.AVAILABLE_INSTRUMENTS.get(inst_id)
        if not inst or S._category_disabled(inst) or not S.is_instrument_market_open(inst_id):
            return
        if abs(float(S.venue_adapter.positions.get(inst_id, 0.0))) > 1e-12:
            return
        cd = S._reentry_cooldown_until.get(inst_id)
        if cd and cd > S.utc_now():
            return
        candles = await _vision_candles(S, inst_id, tf)
        # closed bars only: drop the bar that is still forming
        now_s = datetime.now(UTC).timestamp()
        def _ts(c: dict[str, Any]) -> float:
            t = c.get("ts") or c.get("time") or c.get("open_time") or 0
            t = float(t) if isinstance(t, (int, float)) else 0.0
            return t / 1000.0 if t > 1e11 else t
        if candles and _ts(candles[-1]) and now_s - _ts(candles[-1]) < _TF_SEC[tf]:
            candles = candles[:-1]
        if len(candles) < 30:
            return
        bar_key = (inst_id, tf, int(_ts(candles[-1]) or now_s // _TF_SEC[tf]))
        if bar_key in _vision_done_bars:
            return
        _vision_done_bars.add(bar_key)
        if len(_vision_done_bars) > 3000:
            _vision_done_bars.clear()
        async with sem:
            cur_p = float(S.venue_adapter.current_market_prices.get(inst_id) or 0.0)
            # Auto scans never spend Claude credits: if the free vision models are down the scan just waits.
            res = await asyncio.to_thread(ai_vision_service.analyze_ticker_chart, instrument_id=inst_id, timeframe=tf,
                                          candles=candles, current_price=cur_p, min_confidence=65.0, allow_claude=False)
        entry: dict[str, Any] = {"instrument_id": inst_id, "timeframe": tf, "signal": res.signal,
                                 "confidence_pct": res.confidence_pct, "model": res.model_used}
        if not res.meets_threshold:
            entry["result"] = "no trade: " + "; ".join(res.extra.get("blockers") or [])
        else:
            from trading_platform.agents import setup_policy as _sp
            disabled, why = _sp.is_disabled(f"AI_Vision_{tf}")
            open_n = len(S._open_positions_summary())
            if disabled:
                entry["result"] = f"no trade: setup disabled ({why})"
            elif not S.autonomous_trading_enabled:
                entry["result"] = "no trade: autopilot is paused"
            elif cap > 0 and open_n >= cap:
                entry["result"] = f"no trade: {open_n}/{cap} positions open"
            else:
                ok, detail = await _open_vision_trade(S, inst_id, res)
                entry["result"] = detail
                if ok:
                    _vision_auto["trades_today"] += 1
        _vision_log(entry)

    await asyncio.gather(*(one(t) for t in tickers), return_exceptions=True)


async def run_vision_auto_daemon() -> None:
    """Runs a vision scan ~25s after each 5m/15m bar closes (enabled timeframes only)."""
    _vision_auto_load()
    S = _S()
    while True:
        S.health_service.beat("vision_auto")
        try:
            now = datetime.now(UTC)
            day = now.strftime("%Y-%m-%d")
            if _vision_auto["day"] != day:
                _vision_auto["day"], _vision_auto["trades_today"] = day, 0
            for tf in _VISION_TF:
                sec = _TF_SEC[tf]
                bar_open = int(now.timestamp()) // sec * sec
                _vision_auto["next_scan"][tf] = datetime.fromtimestamp(bar_open + sec + 25, UTC).isoformat()
                due = now.timestamp() - bar_open >= 25 and _vision_auto["last_scan"].get(tf, 0) < bar_open
                if (_vision_auto["enabled"] and tf in _vision_auto["timeframes"] and due
                        and S.autonomous_trading_enabled and not S.kill_switch.is_active()):
                    _vision_auto["last_scan"][tf] = bar_open
                    _vision_auto["running"] = True
                    try:
                        await asyncio.wait_for(_vision_auto_scan(tf), timeout=sec * 0.8)
                    finally:
                        _vision_auto["running"] = False
        except asyncio.CancelledError:
            break
        except Exception as e:  # noqa: BLE001
            _vision_log({"result": f"scan error: {type(e).__name__}: {e}"[:200]})
        await asyncio.sleep(10.0)


class VisionAutoRequest(BaseModel):
    enabled: bool | None = None
    timeframes: list[str] | None = None


@router.get("/api/v1/vision/auto")
def vision_auto_status() -> dict[str, Any]:
    S = _S()
    return {**{k: v for k, v in _vision_auto.items() if k != "last_scan"},
            "last_scan": {k: datetime.fromtimestamp(v, UTC).isoformat() for k, v in _vision_auto["last_scan"].items()},
            "autopilot_on": bool(S.autonomous_trading_enabled), "kill_switch": bool(S.kill_switch.is_active())}


@router.post("/api/v1/vision/auto")
def vision_auto_update(req: VisionAutoRequest) -> dict[str, Any]:
    if req.enabled is not None:
        _vision_auto["enabled"] = req.enabled
    if req.timeframes is not None:
        tfs = [t for t in req.timeframes if t in _VISION_TF]
        if not tfs:
            raise HTTPException(status_code=400, detail=f"timeframes must be from {_VISION_TF}")
        _vision_auto["timeframes"] = tfs
    _vision_auto_save()
    return vision_auto_status()



# ---------------------------------------------------------------- 5-Year Pattern Discovery & Historical Analogs
_pattern_discovery_running = False
_pattern_discovery_last_error: str | None = None


@router.get("/api/v1/patterns-5y/status")
def patterns_5y_status() -> dict[str, Any]:
    """Return walk-forward auto-promoted 5Y strategies and their live setup_policy status."""
    from trading_platform.agents import setup_policy
    from trading_platform.learning.historical_pattern_engine import load_promoted_5y_document

    doc = load_promoted_5y_document()
    rows = []
    for s in doc.get("strategies", []):
        name = s.get("setup_name", "")
        disabled, why = setup_policy.is_disabled(name)
        rows.append({
            **s,
            "enabled": not disabled,
            "policy_reason": why,
        })
    xau_count = sum(1 for r in rows if (r.get("asset_scope") == "XAU-USD" or str(r.get("setup_name", "")).startswith("Hist5Y_XAU_")))
    crypto_count = len(rows) - xau_count
    return {
        "running": _pattern_discovery_running,
        "last_error": _pattern_discovery_last_error,
        "generated_at": doc.get("generated_at"),
        "runtime_seconds": doc.get("runtime_seconds"),
        "total_raw_bars_scanned": doc.get("total_raw_bars_scanned", 0),
        "candidates_tested": doc.get("candidates_tested", 0),
        "passing_before_dedup": doc.get("passing_before_dedup", 0),
        "promoted_count": len(rows),
        "xau_promoted_count": xau_count,
        "crypto_promoted_count": crypto_count,
        "periods": doc.get("periods", {}),
        "xau_periods": doc.get("xau_periods", {}),
        "cost_round_trip_pct": doc.get("cost_round_trip_pct", 0.26),
        "xau_cost_round_trip_pct": doc.get("xau_cost_round_trip_pct", 0.08),
        "strategies": rows,
    }


@router.post("/api/v1/patterns-5y/discover")
async def patterns_5y_discover_now() -> dict[str, Any]:
    """Run the 5-to-8 year walk-forward strategy discovery subprocess on demand."""
    global _pattern_discovery_running, _pattern_discovery_last_error
    if _pattern_discovery_running:
        return {"status": "already_running", "running": True}

    import sys
    _pattern_discovery_running = True
    _pattern_discovery_last_error = None
    script_path = Path(__file__).resolve().parents[3] / "scripts" / "discover_5y_strategies.py"
    try:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            str(script_path),
            cwd=str(script_path.parents[1]),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        out_bytes, _ = await asyncio.wait_for(proc.communicate(), timeout=240.0)
        if proc.returncode != 0:
            _pattern_discovery_last_error = (out_bytes or b"").decode("utf-8", errors="ignore")[-300:]
        from trading_platform.learning.historical_pattern_engine import reset_promoted_strategies_cache
        reset_promoted_strategies_cache()
    except Exception as exc:
        _pattern_discovery_last_error = str(exc)
    finally:
        _pattern_discovery_running = False
    return patterns_5y_status()


class Pattern5YToggleRequest(BaseModel):
    setup_name: str
    enabled: bool


@router.post("/api/v1/patterns-5y/toggle")
def patterns_5y_toggle(req: Pattern5YToggleRequest) -> dict[str, Any]:
    """Enable or disable a specific auto-promoted Hist5Y_* setup in setup_policy."""
    from trading_platform.agents import setup_policy
    from trading_platform.learning.research_service import DEFAULT_POLICY_PATH

    if not req.setup_name.startswith("Hist5Y_"):
        raise HTTPException(status_code=400, detail="setup_name must start with Hist5Y_")

    try:
        policy = json.loads(DEFAULT_POLICY_PATH.read_text(encoding="utf-8"))
    except Exception:
        policy = {"validator_version": None, "setups": {}}

    setups = policy.setdefault("setups", {})
    if req.enabled:
        setups[req.setup_name] = {
            "status": "ENABLE",
            "evidence": "enabled manually from 5Y Pattern Lab",
            "date": datetime.now(UTC).date().isoformat(),
            "last_changed_at": datetime.now(UTC).isoformat(),
        }
    else:
        setups[req.setup_name] = {
            "status": "DISABLE",
            "evidence": "disabled manually from 5Y Pattern Lab",
            "date": datetime.now(UTC).date().isoformat(),
            "last_changed_at": datetime.now(UTC).isoformat(),
        }
    tmp = DEFAULT_POLICY_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(policy, indent=2), encoding="utf-8")
    tmp.replace(DEFAULT_POLICY_PATH)
    setup_policy.reset_cache()
    return {"setup_name": req.setup_name, "enabled": req.enabled, "status": "ok"}


@router.get("/api/v1/patterns-5y/analogs")
async def patterns_5y_analogs(
    instrument_id: str = "BTC-USDT",
    timeframe: str = "1h",
    direction: str = "LONG",
) -> dict[str, Any]:
    """Query Top-50 closest 5-to-15 year historical chart twins (Crypto & XAU-USD Gold)."""
    from trading_platform.learning.historical_pattern_engine import query_historical_analogs

    S = _S()
    is_xau = instrument_id == "XAU-USD"
    if is_xau:
        tf = timeframe if timeframe in ("15m", "1h", "4h", "1d") else "1h"
    else:
        tf = "4h" if timeframe == "4h" else "1h"

    if tf == "4h":
        candles = S._timeframe_candle_cache.get(f"{instrument_id}:4h_trend") or S._timeframe_candle_cache.get(f"{instrument_id}:4h")
    else:
        candles = S._timeframe_candle_cache.get(f"{instrument_id}:{tf}")
    if not candles or len(candles) < 30:
        candles = await asyncio.to_thread(S.fetch_candles_for_instrument, instrument_id, 120, tf)
    if (not candles or len(candles) < 30) and is_xau and tf == "15m":
        candles = S._timeframe_candle_cache.get(f"{instrument_id}:1h")
    payloads = [c.payload if hasattr(c, "payload") else c for c in (candles or [])]
    result = await asyncio.to_thread(
        query_historical_analogs,
        candles=payloads,
        direction=direction.upper() if direction.upper() in ("LONG", "SHORT") else "LONG",
        stop_dist_atr=1.5,
        tp_dist_atr=2.5,
        timeframe=tf,
        top_k=50,
        horizon=16,
        instrument_id=instrument_id,
    )
    return {"instrument_id": instrument_id, "timeframe": tf, "direction": direction.upper(), **result}
