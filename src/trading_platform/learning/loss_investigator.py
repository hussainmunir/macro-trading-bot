"""Loss investigator: a continuous service that finds the real cause of every losing trade and fixes it (Dec 2026).

For each losing trade it rebuilds the evidence from real Binance candles:
  * the chart read at entry (features/chart_read.py, 1h bars that had closed before the entry), and
  * the price path after the exit (5m bars, 24h).

ROOT CAUSES (one primary per loss, evidence-based, checked in this order)
  STOP_TOO_TIGHT    the target was reached within 24h after the stop-out: the idea was right, the stop sat inside noise
  GAVE_BACK         the trade reached +1R and still closed at a loss: management failure
  COST_DOMINATED    fees were more than half of the loss
  WRONG_SIDE        the trade never reached +0.3R and price kept going against it for another 1R: the read was wrong
  TIME_DECAY        closed by the time stop with no progress
  NOISE             none of the above (a normal loss)

For WRONG_SIDE / NOISE losses it also records which entry CONDITIONS argued against the trade (counter 1d / 4h structure,
chasing an extended move, FVGs against, EMA stack against, counter regime, crowded side).

FIXES (re-derived from the whole ledger every cycle, so a fix disappears when the evidence stops supporting it)
  * condition fix: a (setup, condition) or (ALL, condition) whose trades lose in BOTH halves of the history and do
    worse than the same setup without the condition:
        HALF_SIZE  n >= 8, mean <= -0.15R, at least 0.2R worse than without
        SKIP       n >= 12, both halves <= -0.25R   (the entry failed analysis: it is skipped, the bot keeps trading)
  * stop fix: a setup where >= 40% of >= 6 losses were STOP_TOO_TIGHT -> stop widened 1.5x (only when a 1.5x stop would have survived to the target) (risk in $ stays the same,
    because size follows the stop distance).
"""
from __future__ import annotations

import asyncio
import json
import logging
import math
import ssl
import statistics
import time
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from trading_platform.features.chart_read import chart_read_series

logger = logging.getLogger(__name__)
_ROOT = Path(__file__).resolve().parents[3]
LEDGER_PATH = _ROOT / "data" / "trades_ledger.json"
STATE_PATH = _ROOT / "data" / "loss_investigations.json"
CYCLE_SECONDS = 600
_CTX = ssl.create_default_context()

CONDITIONS = ("counter_1d_structure", "counter_4h_structure", "counter_mtf", "chasing", "fvg_against",
              "ema_against", "counter_regime", "crowded_side")
HALF_MIN_N, HALF_MAX_MEAN, HALF_MIN_GAP = 8, -0.15, 0.20
SKIP_MIN_N, SKIP_MAX_HALF = 12, -0.25
STOP_MIN_LOSSES, STOP_SHARE, STOP_WIDEN = 6, 0.40, 1.5
SKIP_SETUPS = ("MANUAL", "ManualOrExecution")


# ----------------------------------------------------------------------------- helpers
def _f(x: Any) -> float:
    try:
        v = float(x)
        return v if math.isfinite(v) else 0.0
    except (TypeError, ValueError):
        return 0.0


def _ts_ms(s: Any) -> int | None:
    if not s:
        return None
    try:
        d = datetime.fromisoformat(str(s).replace("Z", "+00:00"))
    except ValueError:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=UTC)
    return int(d.timestamp() * 1000)


def direction_of(t: dict[str, Any]) -> int:
    a = str(t.get("action") or t.get("direction") or "").upper()
    return -1 if "SHORT" in a else 1


def r_multiple(t: dict[str, Any]) -> float | None:
    risk = _f(t.get("initial_risk_usd"))
    if risk <= 0:
        e, s, q = _f(t.get("entry_price")), _f(t.get("stop_loss")), abs(_f(t.get("quantity")))
        risk = abs(e - s) * q
    return _f(t.get("realized_pnl")) / risk if risk > 0 else None


def binance_symbol(inst_id: str) -> str | None:
    i = inst_id.upper()
    if i in ("XAU-USD", "PAXG-USDT"):
        return "PAXGUSDT"
    return i.replace("-", "") if i.endswith("-USDT") else None


_kcache: dict[str, tuple[float, list]] = {}


def klines(symbol: str, interval: str, start_ms: int, end_ms: int) -> list[tuple]:
    """Closed bars (ts, o, h, l, c) in [start, end], paged, cached 1h."""
    key = f"{symbol}:{interval}:{start_ms // 3_600_000}:{end_ms // 3_600_000}"
    hit = _kcache.get(key)
    if hit and time.time() - hit[0] < 3600:
        return hit[1]
    out: list[tuple] = []
    cur = start_ms
    while cur < end_ms:
        url = (f"https://api.binance.com/api/v3/klines?symbol={symbol}&interval={interval}"
               f"&startTime={cur}&endTime={end_ms}&limit=1000")
        req = urllib.request.Request(url, headers={"User-Agent": "trading-research/1.0"})
        with urllib.request.urlopen(req, timeout=20, context=_CTX) as r:
            rows = json.loads(r.read().decode())
        if not rows:
            break
        out += [(int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4])) for k in rows if int(k[6]) < time.time() * 1000]
        cur = int(rows[-1][0]) + 1
        if len(rows) < 1000:
            break
    _kcache[key] = (time.time(), out)
    if len(_kcache) > 400:
        for k in sorted(_kcache, key=lambda k: _kcache[k][0])[:200]:
            _kcache.pop(k, None)
    return out


# ----------------------------------------------------------------------------- evidence
def entry_conditions(t: dict[str, Any], read: dict[str, float] | None,
                     funding_tilt: float | None = None, flow_tilt: float | None = None) -> dict[str, bool]:
    """Which entry conditions argued against the trade. ``read`` = chart_read features at entry."""
    d = direction_of(t)
    regime = str(t.get("regime") or "").upper()
    c: dict[str, bool] = {
        "counter_regime": (d == 1 and "BEAR" in regime) or (d == -1 and "BULL" in regime),
    }
    if read:
        c.update({
            "counter_1d_structure": d * read["struct_1d"] < 0,
            "counter_4h_structure": d * read["struct_4h"] < 0,
            "counter_mtf": d * read["mtf_align"] <= -1 / 3,
            "chasing": d * read["ret_24h"] > 0.3 or d * read["extension"] > 0.5,  # >3% in 24h or >5 ATR past EMA200
            "fvg_against": d * read["fvg_balance"] < 0,
            "ema_against": d * read["ema_stack"] < 0,
        })
    if funding_tilt is not None:
        c["crowded_side"] = d * funding_tilt < -0.25
    if flow_tilt is not None:
        c["against_order_flow"] = d * flow_tilt < -0.25
    return c


def classify(t: dict[str, Any], after: list[tuple]) -> dict[str, Any]:
    """Primary root cause of a losing trade, with the measured evidence."""
    d = direction_of(t)
    entry, stop, tp = _f(t.get("entry_price")), _f(t.get("stop_loss")), _f(t.get("take_profit"))
    risk_px = abs(entry - stop) if stop else 0.0
    pnl, fees = _f(t.get("realized_pnl")), _f(t.get("fees_usd"))
    trig = str(t.get("trigger") or "").upper()
    ev: dict[str, Any] = {}
    peak_r = None
    if risk_px > 0 and _f(t.get("peak_price")):
        peak_r = d * (_f(t["peak_price"]) - entry) / risk_px
        ev["peak_r"] = round(peak_r, 2)
    if after and risk_px > 0:
        # counterfactual: would a STOP_WIDEN-times wider stop have survived until the target was reached?
        wide = entry - d * risk_px * STOP_WIDEN
        hit_tp = False
        for b in after:
            if (b[3] <= wide) if d == 1 else (b[2] >= wide):
                break
            if tp > 0 and ((b[2] >= tp) if d == 1 else (b[3] <= tp)):
                hit_tp = True
                break
        worst = min(d * ((b[3] if d == 1 else b[2]) - entry) for b in after) / risk_px
        ev.update({"target_hit_after_exit": hit_tp, "adverse_after_exit_r": round(worst, 2)})
    else:
        hit_tp, worst = False, 0.0
    stop_exit = "STOP" in trig
    if stop_exit and hit_tp:
        cause, why = "STOP_TOO_TIGHT", f"a {STOP_WIDEN}x wider stop would have survived and the target was then hit"
    elif peak_r is not None and peak_r >= 1.0:
        cause, why = "GAVE_BACK", f"reached +{peak_r:.1f}R and still closed at a loss"
    elif pnl < 0 and fees > 0.5 * abs(pnl):
        cause, why = "COST_DOMINATED", f"fees ${fees:.2f} were more than half of the ${abs(pnl):.2f} loss"
    elif (peak_r is None or peak_r < 0.3) and after and worst <= -2.0:
        cause, why = "WRONG_SIDE", f"never went +0.3R in favour, then ran {abs(worst):.1f}R against: the read was wrong"
    elif "TIME_STOP" in trig:
        cause, why = "TIME_DECAY", "closed by the time stop with no progress"
    else:
        cause, why = "NOISE", "ordinary loss: stop hit without a clear structural mistake"
    return {"cause": cause, "why": why, "evidence": ev}


# ----------------------------------------------------------------------------- fixes
def _halves(rows: list[tuple[int, float]]) -> tuple[float, float] | None:
    rows = sorted(rows)
    if len(rows) < 4:
        return None
    h = len(rows) // 2
    return statistics.fmean(r for _, r in rows[:h]), statistics.fmean(r for _, r in rows[h:])


def derive_fixes(records: list[dict[str, Any]]) -> dict[str, Any]:
    """records: every closed trade (wins too) with setup, ts, r, conditions, cause (losses)."""
    fixes: dict[str, dict[str, Any]] = {}
    groups: dict[str, list[dict[str, Any]]] = {}
    for rec in records:
        groups.setdefault(rec["setup"], []).append(rec)
        groups.setdefault("ALL", []).append(rec)
    for setup, recs in groups.items():
        for cond in CONDITIONS:
            known = [x for x in recs if cond in x["conditions"]]
            yes = [(x["ts"], x["r"]) for x in known if x["conditions"][cond]]
            no = [x["r"] for x in known if not x["conditions"][cond]]
            if len(yes) < HALF_MIN_N or len(no) < 4:
                continue
            mean_y, mean_n = statistics.fmean(r for _, r in yes), statistics.fmean(no)
            hv = _halves(yes)
            if not hv or max(hv) >= 0 or mean_y > HALF_MAX_MEAN or mean_y > mean_n - HALF_MIN_GAP:
                continue
            action = "SKIP" if len(yes) >= SKIP_MIN_N and max(hv) <= SKIP_MAX_HALF else "HALF_SIZE"
            fixes[f"{setup}|{cond}"] = {
                "setup": setup, "condition": cond, "action": action, "n": len(yes),
                "mean_r": round(mean_y, 3), "halves_r": [round(v, 3) for v in hv],
                "without_condition_mean_r": round(mean_n, 3),
                "why": f"{setup if setup != 'ALL' else 'All setups'} with {cond.replace('_', ' ')}: {len(yes)} trades, "
                       f"{mean_y:+.2f}R avg (both halves negative) vs {mean_n:+.2f}R without it"}
        losses = [x for x in recs if x["r"] < 0 and x.get("cause")]
        tight = sum(1 for x in losses if x["cause"] == "STOP_TOO_TIGHT")
        if setup != "ALL" and len(losses) >= STOP_MIN_LOSSES and tight / len(losses) >= STOP_SHARE:
            fixes[f"{setup}|stop"] = {
                "setup": setup, "condition": "stop_too_tight", "action": "WIDEN_STOP", "stop_mult": STOP_WIDEN,
                "n": len(losses), "share": round(tight / len(losses), 2),
                "why": f"{tight}/{len(losses)} losses of {setup} were stopped out before price reached the target"}
    return fixes


def fix_for_entry(fixes: dict[str, Any], setup: str, conditions: dict[str, bool]) -> dict[str, Any]:
    """Combined fix for a candidate entry: {'action': SKIP|HALF_SIZE|None, 'size_mult', 'stop_mult', 'reasons'}."""
    size, stop, skip, reasons = 1.0, 1.0, False, []
    for key in (f"{setup}|stop",):
        if key in fixes:
            stop = float(fixes[key]["stop_mult"])
            reasons.append(fixes[key]["why"])
    for cond, on in conditions.items():
        if not on:
            continue
        for key in (f"{setup}|{cond}", f"ALL|{cond}"):
            fx = fixes.get(key)
            if not fx:
                continue
            reasons.append(fx["why"])
            if fx["action"] == "SKIP":
                skip = True
            else:
                size = min(size, 0.5)
            break
    return {"action": "SKIP" if skip else ("HALF_SIZE" if size < 1 else None), "size_mult": size,
            "stop_mult": stop, "reasons": reasons}


# ----------------------------------------------------------------------------- service
class LossInvestigator:
    def __init__(self, ledger_path: Path = LEDGER_PATH, state_path: Path = STATE_PATH) -> None:
        self.ledger_path, self.state_path = ledger_path, state_path
        self.state: dict[str, Any] = {"investigated": {}, "fixes": {}, "updated_at": None}
        try:
            self.state.update(json.loads(state_path.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        self.funding_tilt_fn = None  # optional callable(inst_id, ts_ms) -> float | None

    def _save(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1, default=str), encoding="utf-8")
        tmp.replace(self.state_path)

    def _ledger(self) -> list[dict[str, Any]]:
        try:
            d = json.loads(self.ledger_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        return d if isinstance(d, list) else d.get("trades", [])

    def investigate(self, t: dict[str, Any]) -> dict[str, Any]:
        sym = binance_symbol(str(t.get("instrument_id") or ""))
        o, c = _ts_ms(t.get("open_time")), _ts_ms(t.get("close_time"))
        read, after = None, []
        if sym and o and c:
            try:
                h1 = klines(sym, "1h", o - 260 * 3_600_000, o)
                h1 = [b for b in h1 if b[0] + 3_600_000 <= o]
                series = chart_read_series(h1)
                read = series[-1] if series else None
                if c + 24 * 3_600_000 < time.time() * 1000:
                    after = klines(sym, "5m", c, c + 24 * 3_600_000)
            except Exception as exc:  # noqa: BLE001
                logger.debug("loss investigator fetch failed for %s: %s", sym, exc)
        if read is None:
            snap = (t.get("prediction") or {}).get("features") or {}
            if "cr_struct_1d" in snap:  # stored entry snapshot is signed in favour of the trade: undo the sign
                d = direction_of(t)
                read = {k[3:]: d * _f(v) for k, v in snap.items() if k.startswith("cr_")}
        tilt = (t.get("prediction") or {}).get("features", {}).get("fr_crowding_tilt")
        flow = (t.get("prediction") or {}).get("features", {}).get("fr_flow_tilt")
        conds = entry_conditions(t, read, (direction_of(t) * _f(tilt)) if tilt is not None else None,
                                 (direction_of(t) * _f(flow)) if flow is not None else None)
        res = {"trade_id": t.get("trade_id"), "instrument_id": t.get("instrument_id"), "setup": t.get("setup"),
               "direction": "LONG" if direction_of(t) == 1 else "SHORT", "close_time": t.get("close_time"),
               "pnl_usd": round(_f(t.get("realized_pnl")), 4), "r": r_multiple(t), "conditions": conds,
               "price_path_ok": bool(after), "investigated_at": datetime.now(UTC).isoformat()}
        if _f(t.get("realized_pnl")) < 0:
            res.update(classify(t, after))
            against = [k for k, v in conds.items() if v]
            res["against_at_entry"] = against
            res["lesson"] = self._lesson(res, against)
        return res

    @staticmethod
    def _lesson(res: dict[str, Any], against: list[str]) -> str:
        base = {"STOP_TOO_TIGHT": "Stop was inside normal noise; the idea worked after we were stopped.",
                "GAVE_BACK": "Profit was not protected after +1R.",
                "COST_DOMINATED": "Position too small for its costs.",
                "WRONG_SIDE": "The directional read was wrong.",
                "TIME_DECAY": "No momentum after entry.",
                "NOISE": "Normal loss."}[res["cause"]]
        if against:
            base += " At entry these argued against it: " + ", ".join(a.replace("_", " ") for a in against) + "."
        return base

    def run_cycle(self, max_new: int = 40) -> dict[str, Any]:
        ledger = [t for t in self._ledger() if str(t.get("setup")) not in SKIP_SETUPS and t.get("trade_id")]
        inv = self.state["investigated"]
        new = 0
        # newest first so live losses are explained quickly; history is backfilled over later cycles
        for t in sorted(ledger, key=lambda t: str(t.get("close_time")), reverse=True):
            if t["trade_id"] in inv or new >= max_new:
                continue
            ct = _ts_ms(t.get("close_time")) or 0
            if _f(t.get("realized_pnl")) < 0 and ct + 24 * 3_600_000 > time.time() * 1000:
                continue  # wait for the 24h after-exit path before judging a loss
            inv[t["trade_id"]] = self.investigate(t)
            new += 1
        records = [{"setup": v["setup"], "ts": _ts_ms(v["close_time"]) or 0, "r": v["r"], "conditions": v["conditions"],
                    "cause": v.get("cause")} for v in inv.values() if v.get("r") is not None]
        self.state["fixes"] = derive_fixes(records)
        self.state["updated_at"] = datetime.now(UTC).isoformat()
        self._save()
        return {"new": new, "more": new >= max_new, "investigated": len(inv), "fixes": len(self.state["fixes"])}

    def fix_for_entry(self, setup: str, conditions: dict[str, bool]) -> dict[str, Any]:
        return fix_for_entry(self.state.get("fixes") or {}, setup, conditions)

    def report(self) -> dict[str, Any]:
        inv = list(self.state["investigated"].values())
        losses = [v for v in inv if v.get("cause")]
        causes: dict[str, dict[str, Any]] = {}
        for v in losses:
            c = causes.setdefault(v["cause"], {"count": 0, "pnl_usd": 0.0})
            c["count"] += 1
            c["pnl_usd"] = round(c["pnl_usd"] + v["pnl_usd"], 2)
        against: dict[str, int] = {}
        for v in losses:
            for a in v.get("against_at_entry", []):
                against[a] = against.get(a, 0) + 1
        recent = sorted(losses, key=lambda v: str(v.get("close_time")), reverse=True)[:15]
        return {"updated_at": self.state.get("updated_at"), "investigated": len(inv), "losses": len(losses),
                "causes": dict(sorted(causes.items(), key=lambda kv: kv[1]["pnl_usd"])),
                "conditions_against_at_entry": dict(sorted(against.items(), key=lambda kv: -kv[1])),
                "active_fixes": list((self.state.get("fixes") or {}).values()),
                "recent": [{k: v.get(k) for k in ("instrument_id", "setup", "direction", "close_time", "pnl_usd", "r",
                                                  "cause", "why", "lesson", "evidence")} for v in recent]}

    async def background_loop(self, beat=None) -> None:
        while True:
            more = False
            try:
                res = await asyncio.to_thread(self.run_cycle)
                more = res["more"]
                if res["new"]:
                    logger.info("[LossInvestigator] %s", res)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[LossInvestigator] cycle error: %s", exc)
            if beat:
                beat()
            await asyncio.sleep(30 if more else CYCLE_SECONDS)


loss_investigator = LossInvestigator()
