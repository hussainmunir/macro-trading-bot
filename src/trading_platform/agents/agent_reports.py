"""Per-agent run reports for the desk.

The trading loop is one coroutine, so "agents" are stages. Each stage files a small report whenever it
acts (status, optional score, one-line message, how long since its previous report). The engine log is the
single choke point: `ingest_engine_event` translates events into reports, so no trading logic is touched.
"""

from __future__ import annotations

import threading
import time
from typing import Any

AGENTS = ("chief", "scan", "vet", "social", "size", "fills", "risk", "crawler", "whale")

EVENT_AGENT = {
    "SWARM_SCAN_COMPLETE": ("scan", "DONE"),
    "AI_TRADE_VETO": ("vet", "VETO"),
    "AI_TRADE_APPROVED": ("vet", "YES"),
    "AI_GATE_FALLBACK": ("vet", "FALLBACK"),
    "AUTO_ORDER_EXECUTED": ("fills", "FILLED"),
    "SWING_ENTRY": ("fills", "FILLED"),
    "AUTO_EXIT_TRIGGERED": ("fills", "EXIT"),
    "AUTO_ORDER_REFUSED": ("risk", "REFUSED"),
    "SUPERVISOR_SETUP_BLOCK": ("risk", "BLOCKED"),
    "SUPERVISOR_PORTFOLIO_BLOCK": ("risk", "BLOCKED"),
}

_lock = threading.Lock()
_reports: dict[str, dict[str, Any]] = {}


def report(agent: str, status: str, message: str = "", score: float | None = None, **extra: Any) -> None:
    now = time.time()
    with _lock:
        prev = _reports.get(agent)
        _reports[agent] = {
            "agent": agent, "status": status, "message": message[:400], "score": score,
            "updated_at": now, "interval_s": round(now - prev["updated_at"], 1) if prev else None,
            "count": (prev["count"] + 1) if prev else 1, **extra,
        }


def _chief_verdict(agent: str, status: str, event: dict[str, Any]) -> tuple[str, str, float | None] | None:
    inst = event.get("instrument_id") or ""
    if event.get("event") == "AUTO_ORDER_EXECUTED":
        return ("TRADE", f"Took {event.get('direction', '')} {inst} ({event.get('setup', '')}) conviction {event.get('conviction')}, RR {event.get('rr')}", event.get("conviction"))
    if event.get("event") == "AI_TRADE_VETO":
        return ("PASS", f"Passed on {inst}: AI said no. {str(event.get('detail', ''))[:160]}", None)
    if event.get("event") in ("SUPERVISOR_SETUP_BLOCK", "SUPERVISOR_PORTFOLIO_BLOCK", "AUTO_ORDER_REFUSED"):
        return ("PASS", f"Passed on {inst}: risk said no. {str(event.get('detail', ''))[:160]}", None)
    if event.get("event") == "SWARM_SCAN_COMPLETE":
        return ("WATCH", str(event.get("detail", ""))[:200], None)
    return None


def ingest_engine_event(event: dict[str, Any]) -> None:
    """Translate one engine-log event into agent reports. Never raises."""
    try:
        name = str(event.get("event") or "")
        mapped = EVENT_AGENT.get(name)
        if mapped:
            agent, status = mapped
            report(agent, status, f"{event.get('instrument_id', '')} {event.get('detail') or name}".strip(), event.get("conviction"))
        if name == "AUTO_ORDER_EXECUTED":
            report("size", "SIZED", f"{event.get('instrument_id', '')} allocated ${event.get('allocated_usd')} risking ${event.get('risk_usd')}", event.get("risk_usd"))
        verdict = _chief_verdict(*(mapped or ("", "")), event)
        if verdict:
            report("chief", verdict[0], verdict[1], verdict[2])
    except Exception:  # reporting must never break the trading loop
        pass


def snapshot() -> dict[str, Any]:
    now = time.time()
    with _lock:
        return {a: ({**_reports[a], "age_s": round(now - _reports[a]["updated_at"], 1)} if a in _reports else None) for a in AGENTS}
