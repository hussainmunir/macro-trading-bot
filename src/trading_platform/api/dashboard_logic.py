"""Pure helpers behind the dashboard endpoints (no server state, easy to test)."""
from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def parse_dt(value: Any) -> datetime | None:
    """Parse ISO strings (with or without tz) and 'YYYY-MM-DD HH:MM:SS' (assumed UTC)."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def trade_r(trade: dict[str, Any]) -> float | None:
    risk = trade.get("initial_risk_usd")
    try:
        return float(trade["realized_pnl"]) / float(risk) if risk and float(risk) > 0 else None
    except (KeyError, TypeError, ValueError):
        return None


def trade_markers(trades: list[dict[str, Any]], instrument_id: str) -> list[dict[str, Any]]:
    """Entry + exit chart markers (unix seconds) for one instrument, oldest first."""
    out: list[dict[str, Any]] = []
    for t in trades:
        if t.get("instrument_id") != instrument_id:
            continue
        long_ = t.get("action") == "CLOSED_LONG"
        opened, closed = parse_dt(t.get("open_time")), parse_dt(t.get("close_time"))
        r = trade_r(t)
        pnl = float(t.get("realized_pnl") or 0.0)
        base = {"trade_id": t.get("trade_id"), "setup": t.get("setup"), "pnl": round(pnl, 4),
                "r": None if r is None else round(r, 2), "direction": "LONG" if long_ else "SHORT"}
        if opened:
            out.append({**base, "kind": "entry", "time": int(opened.timestamp()),
                        "price": t.get("entry_price")})
        if closed:
            out.append({**base, "kind": "exit", "time": int(closed.timestamp()),
                        "price": t.get("exit_price"), "reason": str(t.get("trigger", ""))[:60]})
    return sorted(out, key=lambda m: m["time"])


def _stats(pnls: list[float]) -> dict[str, Any]:
    n = len(pnls)
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    gw, gl = sum(wins), -sum(losses)
    return {
        "trades": n,
        "win_rate": round(len(wins) / n * 100, 1) if n else 0.0,
        "net": round(sum(pnls), 4),
        "profit_factor": round(gw / gl, 3) if gl > 0 else (None if gw == 0 else 99.0),
        "avg_win": round(gw / len(wins), 4) if wins else 0.0,
        "avg_loss": round(-gl / len(losses), 4) if losses else 0.0,
        "expectancy": round(sum(pnls) / n, 4) if n else 0.0,
    }


WIN_RATE_WINDOWS: tuple[tuple[str, float | None], ...] = (
    ("1d", 1), ("3d", 3), ("1w", 7), ("2w", 14), ("1m", 30), ("all", None),
)


def win_rate_windows(trades: list[dict[str, Any]], now: datetime | None = None) -> dict[str, Any]:
    """Win rate / net P&L over rolling windows (by close time). 'all' is lifetime."""
    now = now or datetime.now(UTC)
    dated = [(parse_dt(t.get("close_time") or t.get("open_time") or t.get("time")), t) for t in trades]
    out: dict[str, Any] = {}
    for key, days in WIN_RATE_WINDOWS:
        pnls = [
            float(t.get("realized_pnl") or 0.0)
            for d, t in dated
            if days is None or (d is not None and (now - d).total_seconds() <= days * 86400)
        ]
        wins = sum(1 for p in pnls if p > 0)
        losses = sum(1 for p in pnls if p < 0)
        out[key] = {
            "trades": len(pnls), "wins": wins, "losses": losses,
            "win_rate_pct": round(wins / len(pnls) * 100, 1) if pnls else 0.0,
            "net": round(sum(pnls), 2),
        }
    return out


def performance(trades: list[dict[str, Any]], start_equity: float = 1000.0) -> dict[str, Any]:
    """Equity curve (closed-trade based), drawdown and per-setup / per-instrument breakdowns."""
    rows = [(parse_dt(t.get("close_time")) or parse_dt(t.get("open_time")), t) for t in trades]
    rows = sorted(((d, t) for d, t in rows if d), key=lambda x: x[0])
    equity = start_equity
    peak = start_equity
    max_dd = 0.0
    curve: list[dict[str, Any]] = []
    for d, t in rows:
        equity += float(t.get("realized_pnl") or 0.0)
        peak = max(peak, equity)
        dd = (peak - equity) / peak * 100.0 if peak > 0 else 0.0
        max_dd = max(max_dd, dd)
        curve.append({"time": int(d.timestamp()), "equity": round(equity, 4), "drawdown_pct": round(dd, 3),
                      "trade_id": t.get("trade_id")})
    by_setup: dict[str, list[float]] = {}
    by_inst: dict[str, list[float]] = {}
    for _, t in rows:
        p = float(t.get("realized_pnl") or 0.0)
        by_setup.setdefault(str(t.get("setup", "?")), []).append(p)
        by_inst.setdefault(str(t.get("instrument_id", "?")), []).append(p)
    return {
        "start_equity": start_equity, "equity": round(equity, 4),
        "max_drawdown_pct": round(max_dd, 3), "curve": curve,
        "totals": _stats([float(t.get("realized_pnl") or 0.0) for _, t in rows]),
        "by_setup": sorted(({"setup": k, **_stats(v)} for k, v in by_setup.items()), key=lambda r: r["net"]),
        "by_instrument": sorted(({"instrument_id": k, **_stats(v)} for k, v in by_inst.items()), key=lambda r: r["net"]),
    }


def sparkline(closes: list[float], points: int = 30) -> list[float]:
    """Down-sample closes to at most `points` values (keeps first and last)."""
    if len(closes) <= points:
        return [round(c, 8) for c in closes]
    step = (len(closes) - 1) / (points - 1)
    return [round(closes[round(i * step)], 8) for i in range(points)]


def diff_config(old: dict[str, Any], new: dict[str, Any]) -> dict[str, tuple[Any, Any]]:
    return {k: (old.get(k), new.get(k)) for k in new if old.get(k) != new.get(k)}
