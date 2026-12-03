"""Shadow logger for ebook setups: records what a setup WOULD have traded, scores it on real prices, never orders.

Every 15 minutes (after the 15m bar closes) it pulls closed Binance 15m candles, runs each setup in
strategies/book_setups.SHADOW_SETUPS whose "shadow" flag is not False, opens a virtual trade for every new
signal, and resolves open virtual trades against later candles: stop first if stop and target share a bar,
time exit at max_bars, costs charged exactly like the research harness (0.16% round trip + 0.01%/8h funding).

Promotion rule (docs/ebook_strategy_research.md, roadmap step 3): >= 100 resolved trades AND expectancy
>= +0.05R after costs -> status PROMOTION_CANDIDATE. Promotion itself is a manual owner decision; this module
never enables a setup or places an order.
"""
from __future__ import annotations

import asyncio
import json
import logging
import ssl
import time
import urllib.request
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trading_platform.strategies import book_setups as bs

logger = logging.getLogger(__name__)

_ROOT = Path(__file__).resolve().parents[3]
STATE_PATH = _ROOT / "data" / "shadow_setups_state.json"
TRADES_PATH = _ROOT / "data" / "shadow_trades.jsonl"
ROUND_TRIP_COST = 0.0016
FUNDING_PER_8H = 0.0001
BAR_MS = 900_000
PROMOTE_MIN_TRADES = 100
PROMOTE_MIN_EXP_R = 0.05
NEW_SIGNAL_LOOKBACK_BARS = 4
CYCLE_SECONDS = 900

Fetcher = Callable[[str, int], list[tuple]]


def fetch_closed_15m(symbol: str, limit: int = 500) -> list[tuple]:
    """Closed 15m Binance spot bars as (ts_ms, o, h, l, c); the still-forming bar is dropped."""
    url = f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval=15m&limit={limit}"
    with urllib.request.urlopen(url, timeout=20, context=ssl.create_default_context()) as r:
        rows = json.load(r)
    now_ms = int(time.time() * 1000)
    return [(int(x[0]), float(x[1]), float(x[2]), float(x[3]), float(x[4])) for x in rows if int(x[6]) < now_ms]


def active_setups() -> dict[str, dict[str, Any]]:
    return {k: v for k, v in bs.SHADOW_SETUPS.items() if v.get("shadow", True)}


class ShadowSetupLogger:
    def __init__(self, state_path: Path = STATE_PATH, trades_path: Path = TRADES_PATH,
                 fetcher: Fetcher = fetch_closed_15m) -> None:
        self.state_path = state_path
        self.trades_path = trades_path
        self.fetcher = fetcher
        self.last_error: str | None = None

    # ------------------------------------------------------------------ persistence
    def _load(self) -> dict[str, Any]:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"open": [], "seen": [], "last_run": None}

    def _save(self, st: dict[str, Any]) -> None:
        st["seen"] = st.get("seen", [])[-2000:]
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(st, indent=1), encoding="utf-8")
        tmp.replace(self.state_path)

    def closed_trades(self) -> list[dict[str, Any]]:
        out = []
        try:
            for line in self.trades_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    out.append(json.loads(line))
        except (OSError, ValueError):
            pass
        return out

    # ------------------------------------------------------------------ core
    @staticmethod
    def resolve(trade: dict[str, Any], bars: list[tuple]) -> dict[str, Any] | None:
        """Close a virtual trade if later bars hit stop / target / time limit. None while still open."""
        d, entry, stop, tgt = trade["direction"], trade["entry"], trade["stop"], trade["target"]
        risk = abs(entry - stop)
        later = [b for b in bars if b[0] > trade["signal_ts"]]
        exit_px, reason, held = None, None, 0
        for b in later[: trade["max_bars"]]:
            held += 1
            if (d == 1 and b[3] <= stop) or (d == -1 and b[2] >= stop):
                exit_px, reason = stop, "STOP"
                break
            if (d == 1 and b[2] >= tgt) or (d == -1 and b[3] <= tgt):
                exit_px, reason = tgt, "TARGET"
                break
        if exit_px is None:
            if len(later) < trade["max_bars"]:
                return None
            exit_px, reason = later[trade["max_bars"] - 1][4], "TIME"
        cost_r = (ROUND_TRIP_COST + FUNDING_PER_8H * held * 0.25 / 8.0) * entry / risk
        r = d * (exit_px - entry) / risk - cost_r
        return {**trade, "exit": exit_px, "exit_reason": reason, "bars_held": held, "r": round(r, 4),
                "closed_at": datetime.now(UTC).isoformat()}

    def run_cycle(self) -> dict[str, Any]:
        st = self._load()
        seen = set(st.get("seen", []))
        bars_cache: dict[str, list[tuple]] = {}

        def bars_for(sym: str) -> list[tuple]:
            if sym not in bars_cache:
                bars_cache[sym] = self.fetcher(sym, 500)
            return bars_cache[sym]

        opened = closed = 0
        for name, spec in active_setups().items():
            for sym in spec["symbols"]:
                try:
                    bars = bars_for(sym)
                    ref = bars_for(spec["ref"][sym]) if spec.get("ref") else None
                except Exception as exc:                      # network: skip this symbol this cycle
                    self.last_error = f"{sym}: {exc}"
                    continue
                if len(bars) < 250:
                    continue
                for i, d, entry, stop, tgt, max_bars in bs.run_setup(name, bars, ref):
                    if i < len(bars) - NEW_SIGNAL_LOOKBACK_BARS:
                        continue
                    key = f"{name}|{sym}|{bars[i][0]}"
                    if key in seen:
                        continue
                    seen.add(key)
                    st.setdefault("seen", []).append(key)
                    st.setdefault("open", []).append({
                        "setup": name, "symbol": sym, "direction": d, "signal_ts": bars[i][0],
                        "signal_time": datetime.fromtimestamp(bars[i][0] / 1000, UTC).isoformat(),
                        "entry": entry, "stop": stop, "target": tgt, "max_bars": max_bars,
                        "risk_pct": round(abs(entry - stop) / entry * 100, 3)})
                    opened += 1
        still_open = []
        for t in st.get("open", []):
            try:
                res = self.resolve(t, bars_for(t["symbol"]))
            except Exception as exc:
                self.last_error = f"{t['symbol']}: {exc}"
                res = None
            if res is None:
                still_open.append(t)
                continue
            self.trades_path.parent.mkdir(parents=True, exist_ok=True)
            with self.trades_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(res) + "\n")
            closed += 1
        st["open"] = still_open
        st["last_run"] = datetime.now(UTC).isoformat()
        self._save(st)
        return {"opened": opened, "closed": closed, "open": len(still_open)}

    # ------------------------------------------------------------------ reporting
    def report(self) -> dict[str, Any]:
        st = self._load()
        by: dict[str, list[dict[str, Any]]] = {}
        for t in self.closed_trades():
            by.setdefault(t["setup"], []).append(t)
        setups = {}
        for name in bs.SHADOW_SETUPS:
            rows = by.get(name, [])
            rs = [float(t["r"]) for t in rows]
            n = len(rs)
            gw = sum(r for r in rs if r > 0)
            gl = -sum(r for r in rs if r <= 0)
            exp = sum(rs) / n if n else None
            if not bs.SHADOW_SETUPS[name].get("shadow", True):
                status = "REJECTED_IN_BACKTEST"
            elif n < PROMOTE_MIN_TRADES:
                status = "COLLECTING"
            elif exp is not None and exp >= PROMOTE_MIN_EXP_R:
                status = "PROMOTION_CANDIDATE"
            else:
                status = "FAILED_SHADOW"
            per_sym: dict[str, list[float]] = {}
            for t in rows:
                per_sym.setdefault(t["symbol"], []).append(float(t["r"]))
            setups[name] = {
                "status": status, "trades": n, "open": sum(1 for t in st.get("open", []) if t["setup"] == name),
                "win_rate": round(sum(r > 0 for r in rs) / n, 3) if n else None,
                "expectancy_r": round(exp, 4) if exp is not None else None,
                "profit_factor": round(gw / gl, 2) if gl else None, "total_r": round(sum(rs), 2),
                "by_symbol": {s: {"n": len(v), "expectancy_r": round(sum(v) / len(v), 4)} for s, v in per_sym.items()},
                "symbols": bs.SHADOW_SETUPS[name]["symbols"],
            }
        return {"rule": f">= {PROMOTE_MIN_TRADES} trades and expectancy >= +{PROMOTE_MIN_EXP_R}R after costs; "
                        "promotion is a manual decision, shadow setups never place orders",
                "last_run": st.get("last_run"), "last_error": self.last_error,
                "open_trades": st.get("open", []), "setups": setups,
                "recent": self.closed_trades()[-20:]}

    async def background_loop(self, beat: Callable[[], None] | None = None) -> None:
        while True:
            try:
                res = await asyncio.to_thread(self.run_cycle)
                if res["opened"] or res["closed"]:
                    logger.info(f"Shadow setups: {res}")
            except Exception as exc:
                self.last_error = str(exc)
                logger.warning(f"Shadow setup cycle failed: {exc}")
            if beat:
                beat()
            # wake 20 s after the next 15m close
            now = time.time()
            await asyncio.sleep(CYCLE_SECONDS - (now % CYCLE_SECONDS) + 20)


shadow_logger = ShadowSetupLogger()
