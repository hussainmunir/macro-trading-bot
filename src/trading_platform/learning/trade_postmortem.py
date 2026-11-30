"""Post-mortem of every closed trade + a mistake memory that the entry gate enforces.

Each closed trade gets mechanical diagnosis tags computed from what actually happened (peak excursion, exit
trigger, previous trades on the same market, fees). The tags are:
  * written to data/trade_postmortems.jsonl (one line per trade, the evidence for later reviews)
  * given to the free-model lesson writer so its lesson is grounded in facts, not guessed
  * turned into hard entry blocks for the mistakes that repeat (see entry_block)

Rules enforced by entry_block (same instrument AND same direction):
  * after a stopped-out loss: no re-entry for REPEAT_STOP_COOLDOWN_H hours
  * after 2 losses in 24h: no re-entry for 24h from the last loss
A setup that keeps producing the same mistake tag is reported (setup_mistakes) for the review/alerts; disabling a
setup stays with the live audit and the research service, which use larger samples.
"""
from __future__ import annotations

import json
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[3]
POSTMORTEM_PATH = REPO_ROOT / "data" / "trade_postmortems.jsonl"
MEMORY_PATH = REPO_ROOT / "data" / "mistake_memory.json"

REPEAT_STOP_COOLDOWN_H = 4.0
DOUBLE_LOSS_WINDOW_H = 24.0
DOUBLE_LOSS_BLOCK_H = 24.0
SKIP_SETUPS = ("MANUAL", "ManualOrExecution")

_lock = threading.Lock()


def _f(x: Any) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def _ts(value: Any) -> datetime | None:
    if not value:
        return None
    s = str(value)
    for parse in (datetime.fromisoformat, lambda v: datetime.strptime(v, "%Y-%m-%d %H:%M:%S")):
        try:
            dt = parse(s)
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            continue
    return None


def _direction(trade: dict[str, Any]) -> str:
    a = str(trade.get("action") or trade.get("direction") or "").upper()
    return "SHORT" if "SHORT" in a else "LONG"


def diagnose(trade: dict[str, Any], prior_trades: list[dict[str, Any]] | None = None,
             daily_direction: str | None = None) -> dict[str, Any]:
    """Mechanical diagnosis of one closed trade. prior_trades = earlier closed trades (any order)."""
    pnl = _f(trade.get("realized_pnl"))
    risk = _f(trade.get("initial_risk_usd"))
    peak = _f(trade.get("peak_gross_pnl"))
    fees = _f(trade.get("fees_usd"))
    trig = str(trade.get("trigger") or "")
    d = _direction(trade)
    inst = str(trade.get("instrument_id") or "")
    closed = _ts(trade.get("close_time"))
    opened = _ts(trade.get("open_time"))
    r = pnl / risk if risk > 0 else None
    peak_r = peak / risk if risk > 0 else None
    tags: list[dict[str, str]] = []

    def tag(code: str, why: str) -> None:
        tags.append({"code": code, "why": why})

    if pnl < 0:
        if peak_r is not None and peak_r >= 0.7:
            tag("GAVE_BACK_WINNER", f"was +{peak_r:.2f}R before reversing to {r:+.2f}R; nothing banked below +1R")
        elif peak_r is not None and peak_r <= 0.15:
            tag("NEVER_WORKED", f"best point only +{max(peak_r, 0):.2f}R: entry timing/direction was wrong from the start")
        if "MAX_HOLD" in trig.upper():
            tag("TIME_STOP", "closed by the max-hold timer before stop or target: target unreachable in the hold window")
        if "STOP" in trig.upper() and _f(trade.get("stop_overshoot_r")) > 0.25:
            tag("STOP_OVERSHOOT", f"filled {_f(trade.get('stop_overshoot_r')):.2f}R past the stop")
        if fees > 0 and fees >= 0.3 * abs(pnl):
            tag("FEE_DOMINATED", f"fees ${fees:.2f} were {fees / abs(pnl):.0%} of the loss")
        if daily_direction and daily_direction.upper() != d:
            tag("COUNTER_DAILY_TREND", f"{d} against the daily SMA10/50 trend ({daily_direction})")
        if opened and prior_trades:
            for p in prior_trades:
                pc = _ts(p.get("close_time"))
                if (p.get("instrument_id") == inst and _direction(p) == d and _f(p.get("realized_pnl")) < 0
                        and pc and pc <= opened and opened - pc <= timedelta(hours=DOUBLE_LOSS_WINDOW_H)):
                    tag("REPEATED_LOSING_IDEA", f"re-entered {inst} {d} {(opened - pc).total_seconds() / 60:.0f}m "
                                                f"after a losing {d} on the same market")
                    break
    elif pnl > 0 and peak > 0 and pnl < 0.3 * peak:
        tag("SMALL_KEEP", f"kept only {pnl / peak:.0%} of the peak profit")
    return {
        "trade_id": trade.get("trade_id"), "instrument_id": inst, "direction": d, "setup": trade.get("setup"),
        "lane": trade.get("lane"), "open_time": str(trade.get("open_time") or ""),
        "close_time": str(trade.get("close_time") or ""), "pnl_usd": round(pnl, 4),
        "r_multiple": None if r is None else round(r, 3), "peak_r": None if peak_r is None else round(peak_r, 3),
        "trigger": trig[:120], "tags": tags,
    }


def lesson_context(pm: dict[str, Any]) -> str:
    """One line of facts for the AI lesson writer."""
    if not pm["tags"]:
        return "no mechanical mistake found"
    return "; ".join(f"{t['code']}: {t['why']}" for t in pm["tags"])


class MistakeMemory:
    def __init__(self, path: Path = MEMORY_PATH, log_path: Path = POSTMORTEM_PATH) -> None:
        self.path, self.log_path = path, log_path
        self.losses: list[dict[str, Any]] = []      # recent losses: inst, direction, setup, at, stopped
        self.tag_counts: dict[str, dict[str, int]] = {}  # setup -> tag -> count
        self.trades_seen: dict[str, int] = {}       # setup -> trades post-mortemed
        self._load()

    def _load(self) -> None:
        try:
            d = json.loads(self.path.read_text(encoding="utf-8"))
            self.losses = list(d.get("losses", []))
            self.tag_counts = dict(d.get("tag_counts", {}))
            self.trades_seen = dict(d.get("trades_seen", {}))
        except (OSError, ValueError):
            pass

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"losses": self.losses[-200:], "tag_counts": self.tag_counts,
                                   "trades_seen": self.trades_seen}, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def record(self, trade: dict[str, Any], prior_trades: list[dict[str, Any]] | None = None,
               daily_direction: str | None = None) -> dict[str, Any] | None:
        if str(trade.get("setup")) in SKIP_SETUPS:
            return None
        pm = diagnose(trade, prior_trades, daily_direction)
        with _lock:
            setup = str(pm["setup"])
            self.trades_seen[setup] = self.trades_seen.get(setup, 0) + 1
            counts = self.tag_counts.setdefault(setup, {})
            for t in pm["tags"]:
                counts[t["code"]] = counts.get(t["code"], 0) + 1
            if pm["pnl_usd"] < 0:
                at = _ts(trade.get("close_time")) or datetime.now(UTC)
                self.losses.append({"instrument_id": pm["instrument_id"], "direction": pm["direction"],
                                    "setup": setup, "at": at.isoformat(),
                                    "stopped": "STOP" in pm["trigger"].upper()})
            self._save()
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(pm) + "\n")
        return pm

    def entry_block(self, instrument_id: str, direction: str, now: datetime | None = None) -> str | None:
        """Reason to refuse this entry because it repeats a recent losing idea, else None."""
        now = now or datetime.now(UTC)
        d = direction.upper()
        mine = [(_ts(x["at"]), x) for x in self.losses if x["instrument_id"] == instrument_id and x["direction"] == d]
        mine = [(t, x) for t, x in mine if t and now - t <= timedelta(hours=max(DOUBLE_LOSS_WINDOW_H, DOUBLE_LOSS_BLOCK_H) * 2)]
        if not mine:
            return None
        mine.sort(key=lambda p: p[0])
        last_t, last = mine[-1]
        in_window = [t for t, _ in mine if last_t - t <= timedelta(hours=DOUBLE_LOSS_WINDOW_H)]
        if len(in_window) >= 2 and now - last_t < timedelta(hours=DOUBLE_LOSS_BLOCK_H):
            left = DOUBLE_LOSS_BLOCK_H - (now - last_t).total_seconds() / 3600
            return f"{len(in_window)} losing {d}s on {instrument_id} in 24h; blocked {left:.1f}h more"
        if last.get("stopped") and now - last_t < timedelta(hours=REPEAT_STOP_COOLDOWN_H):
            left = REPEAT_STOP_COOLDOWN_H - (now - last_t).total_seconds() / 3600
            return f"last {d} on {instrument_id} was stopped out ({last['setup']}); blocked {left:.1f}h more"
        return None

    def setup_mistakes(self, min_trades: int = 5, share: float = 0.5) -> dict[str, list[str]]:
        """Setups where one mistake tag shows up in at least `share` of their post-mortemed trades."""
        out: dict[str, list[str]] = {}
        for setup, counts in self.tag_counts.items():
            n = self.trades_seen.get(setup, 0)
            if n < min_trades:
                continue
            bad = [f"{c} {k}/{n}" for c, k in sorted(counts.items(), key=lambda kv: -kv[1]) if k / n >= share]
            if bad:
                out[setup] = bad
        return out

    def snapshot(self) -> dict[str, Any]:
        return {"recent_losses": self.losses[-20:], "tag_counts": self.tag_counts,
                "trades_seen": self.trades_seen, "repeating_mistakes": self.setup_mistakes()}


def backfill(ledger: list[dict[str, Any]], memory: MistakeMemory) -> int:
    """Post-mortem every ledger trade not yet in the log (chronological), so the memory starts with history."""
    done: set[str] = set()
    if memory.log_path.exists():
        for line in memory.log_path.read_text(encoding="utf-8").splitlines():
            try:
                done.add(str(json.loads(line).get("trade_id")))
            except ValueError:
                continue
    rows = sorted((t for t in ledger if t.get("close_time")), key=lambda t: str(_ts(t["close_time"]) or ""))
    n = 0
    for i, t in enumerate(rows):
        if str(t.get("trade_id")) in done:
            continue
        if memory.record(t, rows[max(0, i - 50):i]) is not None:
            n += 1
    return n
