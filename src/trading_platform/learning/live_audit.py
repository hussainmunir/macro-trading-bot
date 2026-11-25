"""Live-ledger setup audit: disable setups whose REAL (paper) trade record is clearly negative.

The offline validator (research service) only sees strategies it can replay on history. Some entry
paths are only observable live -- the sub-1m scalp fallback, chart-pattern geometry, manual-ish
executions -- and the supervisor keys its stats by setup::regime, so a setup that loses in four
regimes at once never trips a per-key threshold. This audit looks at the pooled live record instead.

Rule: over the last WINDOW_DAYS of closed trades, a setup with >= MIN_N trades, negative net P&L and
profit factor < MAX_PF is written to data/setup_policy.json as DISABLE (source = live_ledger).
Early stop: a setup does not have to burn 30 trades when the loss is already beyond doubt. With
>= EARLY_MIN_N trades, profit factor < EARLY_MAX_PF and a one-sided t-statistic of the per-trade net
return (% of notional, so position-size changes do not distort it) <= EARLY_MAX_T, it is disabled
too. (2026-11-17: TrendContinuation was at 13 trades, 2 wins, PF 0.04, t = -4.8 and still trading;
every intraday setup measured so far has been negative, so the benefit of the doubt is small.) Live
entries are re-checked every run: once the condemning trades have aged out of the window the entry
flips back to ENABLE, so the supervisor's small exploration sizing can gather fresh evidence again.
The research service never overrides a live_ledger entry (real trades outrank a replay).
"""
from __future__ import annotations

import json
import logging
import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_LEDGER_PATH = _REPO_ROOT / "data" / "trades_ledger.json"
DEFAULT_POLICY_PATH = _REPO_ROOT / "data" / "setup_policy.json"

MIN_N = 30
MAX_PF = 0.75
EARLY_MIN_N = 10
EARLY_MAX_PF = 0.5
EARLY_MAX_T = -3.0  # one-sided p < 0.01 at n = 10
WINDOW_DAYS = 30
SOURCE = "live_ledger"


def _parse_time(value: Any) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _f(x: Any) -> float:
    try:
        return float(x or 0.0)
    except (TypeError, ValueError):
        return 0.0


def summarize(trades: list[dict[str, Any]], now: datetime, window_days: int = WINDOW_DAYS) -> dict[str, dict[str, float]]:
    """Pooled per-setup record of trades closed inside the window: n, wins, net, fees, profit factor."""
    cutoff = now - timedelta(days=window_days)
    out: dict[str, dict[str, float]] = {}
    for t in trades:
        closed = _parse_time(t.get("close_time")) or _parse_time(t.get("open_time"))
        if closed is None or closed < cutoff:
            continue
        name = str(t.get("setup") or "?")
        s = out.setdefault(name, {"n": 0, "wins": 0, "gross_win": 0.0, "gross_loss": 0.0, "net": 0.0, "fees": 0.0,
                                  "sum_ret": 0.0, "sum_ret2": 0.0})
        pnl = _f(t.get("realized_pnl"))
        ret = _net_return_pct(t, pnl)
        s["sum_ret"] += ret
        s["sum_ret2"] += ret * ret
        s["n"] += 1
        s["net"] += pnl
        s["fees"] += _f(t.get("fees_usd"))
        if pnl > 0:
            s["wins"] += 1
            s["gross_win"] += pnl
        else:
            s["gross_loss"] += -pnl
    for s in out.values():
        s["pf"] = (s["gross_win"] / s["gross_loss"]) if s["gross_loss"] > 0 else 99.0
        s["win_rate"] = s["wins"] / s["n"] if s["n"] else 0.0
        s["t_stat"] = _t_stat(s)
    return out


def _net_return_pct(t: dict[str, Any], pnl: float) -> float:
    """Net result of one trade as % of its notional (the ledger's pnl_pct; rebuilt when missing)."""
    if t.get("pnl_pct") is not None:
        return _f(t.get("pnl_pct"))
    notional = abs(_f(t.get("entry_price")) * _f(t.get("quantity")))
    return pnl / notional * 100.0 if notional > 0 else 0.0


def _t_stat(s: dict[str, float]) -> float:
    """t-statistic of the mean per-trade net return against zero (0.0 when it cannot be computed)."""
    n = int(s["n"])
    if n < 2:
        return 0.0
    mean = s["sum_ret"] / n
    var = max(0.0, (s["sum_ret2"] - n * mean * mean) / (n - 1))
    if var <= 1e-12:
        return 0.0
    return mean / math.sqrt(var / n)


def condemned_early(s: dict[str, float]) -> bool:
    return (s["n"] >= EARLY_MIN_N and s["net"] < 0 and s["pf"] < EARLY_MAX_PF
            and s.get("t_stat", 0.0) <= EARLY_MAX_T)


def condemned(s: dict[str, float]) -> bool:
    return (s["n"] >= MIN_N and s["net"] < 0 and s["pf"] < MAX_PF) or condemned_early(s)


def evidence_str(s: dict[str, float], date: str) -> str:
    early = f" t={s.get('t_stat', 0.0):+.1f} early-stop" if s["n"] < MIN_N else ""
    return (f"live paper ledger: trades={int(s['n'])} winrate={s['win_rate'] * 100:.1f}% PF={s['pf']:.2f} "
            f"net=${s['net']:+.2f} fees=${s['fees']:.2f}{early} (last {WINDOW_DAYS}d, {date})")


def _load_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return default


def audit(ledger_path: Path = DEFAULT_LEDGER_PATH, policy_path: Path = DEFAULT_POLICY_PATH,
          now: datetime | None = None) -> list[dict[str, Any]]:
    """Apply the live-evidence rule to the policy file. Returns the list of changes made (may be empty)."""
    now = now or datetime.now(UTC)
    trades = _load_json(ledger_path, [])
    if not isinstance(trades, list):
        trades = trades.get("trades", []) if isinstance(trades, dict) else []
    policy = _load_json(policy_path, {"validator_version": None, "setups": {}})
    setups: dict[str, Any] = policy.setdefault("setups", {})
    summary = summarize(trades, now)
    changes: list[dict[str, Any]] = []
    today = now.date().isoformat()

    for name, s in summary.items():
        entry = setups.get(name) or {}
        if condemned(s) and str(entry.get("status", "")).upper() != "DISABLE":
            ev = evidence_str(s, today)
            setups[name] = {"status": "DISABLE", "evidence": ev, "date": today, "last_changed_at": now.isoformat(),
                            "source": SOURCE}
            changes.append({"setup": name, "from": entry.get("status", "ENABLE"), "to": "DISABLE", "evidence": ev})

    # live entries whose evidence has aged out -> give the setup another (small, supervised) chance
    for name, entry in list(setups.items()):
        if entry.get("source") != SOURCE or str(entry.get("status", "")).upper() != "DISABLE":
            continue
        s = summary.get(name)
        if s is None or not condemned(s):
            setups[name] = {"status": "ENABLE", "evidence": "live window no longer negative (or no recent trades)",
                            "date": today, "last_changed_at": now.isoformat(), "source": SOURCE,
                            "note": "restored by live audit; supervisor exploration sizing applies"}
            changes.append({"setup": name, "from": "DISABLE", "to": "ENABLE", "evidence": setups[name]["evidence"]})

    if changes:
        policy_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = policy_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(policy, indent=2), encoding="utf-8")
        tmp.replace(policy_path)
        try:
            from trading_platform.agents import setup_policy as setup_policy_module

            setup_policy_module.reset_cache()
        except ImportError:
            pass
        for c in changes:
            logger.warning("[LiveAudit] %s: %s -> %s (%s)", c["setup"], c["from"], c["to"], c["evidence"])
    return changes
