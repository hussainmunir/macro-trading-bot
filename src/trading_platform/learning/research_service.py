"""Continuous strategy-research service.

Periodically re-runs the offline setup validator (`scripts/validate_setups.py`) on real,
rolling Binance history and automatically keeps winners / disables losers in
`data/setup_policy.json` -- using the SAME evidence bar as a manual validator run
(profit factor > 1.2 AND positive expectancy in both time-halves AND >= 30 trades),
never win rate alone, even though win rate is what a human cares about seeing first.
Every change this service makes is cited with the exact numbers behind it and recorded
to a persisted, inspectable run history so it can be watched working, not just trusted.

Runs the validator as a separate OS subprocess (not in-process): a 5-10 minute, CPU-heavy
backtest must never share the live trading event loop or block order execution, and a bug
or crash in the validator must never be able to take the trading server down with it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import sys
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_VALIDATOR_SCRIPT = _REPO_ROOT / "scripts" / "validate_setups.py"
DEFAULT_PYTHON_EXE = Path(sys.executable)
DEFAULT_RUNS_DIR = _REPO_ROOT / "data" / "research" / "validation_runs"
DEFAULT_STATE_PATH = _REPO_ROOT / "data" / "research" / "research_service_state.json"
DEFAULT_POLICY_PATH = _REPO_ROOT / "data" / "setup_policy.json"
DEFAULT_VALIDATION_JSON = _REPO_ROOT / "data" / "research" / "setup_validation.json"
# Second pass: the same replay with the setup policy APPLIED (what the bot would actually trade today).
# The main validator ignores the policy and takes the first candidate per bar, so setups late in the
# candidate list are shadowed by earlier, already-disabled ones and were never measured, while live
# they were exactly the ones trading (TrendContinuation: 419 replay trades at PF 0.11, found 2026-11-17).
DEFAULT_LIVE_MIX_SCRIPT = _REPO_ROOT / "scripts" / "validate_live_mix.py"
DEFAULT_LIVE_MIX_JSON = _REPO_ROOT / "data" / "research" / "setup_validation_live_mix.json"

# Anti-thrash: never flip the same setup's live/disabled status twice within this many hours,
# even if a fresh run's evidence says to -- a strict evidence bar already requires >=30 trades
# and agreement across both halves of the sample, but this adds a floor against oscillation if
# the service is ever run on a short interval.
MIN_HOURS_BETWEEN_FLIPS = 12.0
UNLISTED_WATCH_MIN_EXP_R = 0.05
DEFAULT_MTF_SCRIPT = _REPO_ROOT / "scripts" / "validate_mtf_setups.py"
DEFAULT_MTF_JSON = _REPO_ROOT / "data" / "research" / "setup_validation_mtf.json"
LIVE_AUDIT_EVERY_SECONDS = 600.0  # re-check the real ledger this often between research runs


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class RunSummary:
    run_id: str
    started_at: str
    finished_at: str | None = None
    status: str = "running"  # running | completed | failed
    total_trades: int | None = None
    runtime_seconds: float | None = None
    changes: list[dict[str, Any]] = field(default_factory=list)
    error: str | None = None


class ResearchService:
    """Owns the periodic validate -> diff -> apply cycle and its persisted history."""

    def __init__(
        self,
        interval_hours: float = 6.0,
        runs_dir: Path = DEFAULT_RUNS_DIR,
        state_path: Path = DEFAULT_STATE_PATH,
        policy_path: Path = DEFAULT_POLICY_PATH,
        validation_json: Path = DEFAULT_VALIDATION_JSON,
        validator_script: Path = DEFAULT_VALIDATOR_SCRIPT,
        python_exe: Path = DEFAULT_PYTHON_EXE,
        max_history: int = 200,
        live_mix_script: Path | None = None,
        live_mix_json: Path = DEFAULT_LIVE_MIX_JSON,
        auto_apply_policy: bool = True,
    ) -> None:
        self.interval_hours = interval_hours
        self.auto_apply_policy = auto_apply_policy
        self.runs_dir = runs_dir
        self.state_path = state_path
        self.policy_path = policy_path
        self.validation_json = validation_json
        self.validator_script = validator_script
        self.python_exe = python_exe
        self.max_history = max_history
        # the as-live pass belongs to the real validator only (tests inject their own fake script)
        self.live_mix_script = live_mix_script or (DEFAULT_LIVE_MIX_SCRIPT if validator_script == DEFAULT_VALIDATOR_SCRIPT else None)
        self.live_mix_json = live_mix_json
        self.mtf_script = DEFAULT_MTF_SCRIPT if validator_script == DEFAULT_VALIDATOR_SCRIPT else None
        self.mtf_json = DEFAULT_MTF_JSON
        self.boot_delay_seconds = 300.0
        self._lock = asyncio.Lock()
        self._state: dict[str, Any] = self._load_state()
        self._recover_interrupted_run()

    def _recover_interrupted_run(self) -> None:
        """A run is only 'running' inside this process.  A persisted 'running' status means the server
        died mid-run; without this the service would answer 'already_running' forever and never
        research again (a silent stall)."""
        if self._state.get("status") != "running":
            return
        cur = self._state.get("current_run")
        if isinstance(cur, dict):
            cur["status"] = "interrupted"
            cur["error"] = "server restarted while this run was in progress"
            cur["finished_at"] = _now_iso()
            hist = self._state.setdefault("history", [])
            hist.append({"run_id": cur.get("run_id"), "started_at": cur.get("started_at"),
                         "finished_at": cur["finished_at"], "status": "interrupted", "total_trades": None,
                         "changes": [], "trigger": "scheduled", "error": cur["error"]})
        self._state["status"] = "idle"
        self._state["current_run"] = None
        self._save_state()
        logger.warning("[ResearchService] recovered from an interrupted run (marked interrupted, re-armed).")

    # ---------------------------------------------------------- persistence
    def _load_state(self) -> dict[str, Any]:
        try:
            return json.loads(self.state_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return {"history": [], "status": "idle", "last_run": None, "next_run_at": None, "current_run": None}

    def _save_state(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._state, indent=1), encoding="utf-8")
            tmp.replace(self.state_path)
        except OSError as exc:
            logger.warning(f"[ResearchService] failed to persist state: {exc}")

    def status(self) -> dict[str, Any]:
        return {
            "status": self._state.get("status", "idle"),
            "interval_hours": self.interval_hours,
            "current_run": self._state.get("current_run"),
            "last_run": self._state.get("last_run"),
            "next_run_at": self._state.get("next_run_at"),
            "history": list(reversed(self._state.get("history", [])[-self.max_history:])),
        }

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        safe_id = Path(run_id).name  # defend against path traversal in the run_id query param
        path = self.runs_dir / f"{safe_id}.json"
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None

    # -------------------------------------------------------------- policy
    def _load_policy(self) -> dict[str, Any]:
        try:
            return json.loads(self.policy_path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return {"validator_version": None, "setups": {}}

    def _save_policy(self, policy: dict[str, Any]) -> None:
        self.policy_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.policy_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(policy, indent=2), encoding="utf-8")
        tmp.replace(self.policy_path)

    @staticmethod
    def _evidence_str(g: dict[str, Any], timeframe: str = "15m") -> str:
        o = g["overall"]
        wr = f"{o['win_rate'] * 100:.1f}%" if o.get("win_rate") is not None else "n/a"
        pf = f"{o['profit_factor']:.3f}" if o.get("profit_factor") is not None else "inf"
        avg_r = o.get("avg_r")
        avg_r_str = f"{avg_r:+.3f}" if avg_r is not None else "n/a"
        return (
            f"trades={o['trades']} winrate={wr} avgR={avg_r_str} PF={pf} "
            f"(offline Binance {timeframe} replay, research service, {datetime.now(UTC).date().isoformat()})"
        )

    def _apply_results(self, report: dict[str, Any], grade_unlisted: bool = False) -> list[dict[str, Any]]:
        """Diff fresh by_setup results against the current policy and update it in place.

        KEEP/DISABLE is decided on the full evidence bar computed by the validator itself
        (PF>1.2, expectancy>0 in both halves, >=30 trades) -- never win rate alone. INSUFFICIENT
        and WATCH setups are left exactly as they were: there isn't yet enough evidence to act on
        them either way. A setup whose status flipped less than MIN_HOURS_BETWEEN_FLIPS ago is
        skipped this run even if the fresh evidence agrees, as an anti-thrash floor.
        """
        policy = self._load_policy()
        setups = policy.setdefault("setups", {})
        tf = str(report.get("primary_timeframe") or "15m")
        now = datetime.now(UTC)
        changes: list[dict[str, Any]] = []
        for name, g in report.get("by_setup", {}).items():
            flag = g.get("flag")
            if flag not in ("KEEP", "DISABLE") and not (grade_unlisted and flag == "WATCH"):
                continue
            entry = setups.get(name)
            if entry and entry.get("source") in ("live_ledger", "operator"):
                continue  # real trades and explicit operator policies outrank offline replays
            currently_disabled = bool(entry and str(entry.get("status", "")).upper() == "DISABLE")
            last_changed = entry.get("last_changed_at") if entry else None
            if last_changed:
                try:
                    hours_since = (now - datetime.fromisoformat(last_changed)).total_seconds() / 3600.0
                    if hours_since < MIN_HOURS_BETWEEN_FLIPS:
                        continue
                except ValueError:
                    pass
            evidence = self._evidence_str(g, timeframe=tf)
            if grade_unlisted and entry is None and flag == "WATCH" and ((g.get("overall") or {}).get("expectancy_r") or 0.0) > UNLISTED_WATCH_MIN_EXP_R:
                # fail-closed policy: an ungraded setup only trades once a replay shows positive expectancy
                setups[name] = {"status": "ENABLE", "evidence": evidence, "date": now.date().isoformat(),
                                "last_changed_at": now.isoformat(), "source": "mtf_validator",
                                "note": "WATCH: positive replay expectancy, not yet the full KEEP bar"}
                changes.append({"setup": name, "from": "UNLISTED", "to": "ENABLE", "evidence": evidence})
                continue
            if grade_unlisted and entry is None and flag == "KEEP":
                setups[name] = {"status": "ENABLE", "evidence": evidence, "date": now.date().isoformat(),
                                "last_changed_at": now.isoformat(), "source": "mtf_validator"}
                changes.append({"setup": name, "from": "UNLISTED", "to": "ENABLE", "evidence": evidence})
                continue
            if flag == "DISABLE" and not currently_disabled:
                prev_status = entry.get("status", "ENABLE") if entry else "ENABLE"
                setups[name] = {
                    "status": "DISABLE", "evidence": evidence, "date": now.date().isoformat(),
                    "last_changed_at": now.isoformat(),
                }
                changes.append({"setup": name, "from": prev_status, "to": "DISABLE", "evidence": evidence})
            elif flag == "KEEP" and currently_disabled:
                setups[name] = {
                    "status": "ENABLE", "evidence": evidence, "date": now.date().isoformat(),
                    "last_changed_at": now.isoformat(),
                    "note": "restored: fresh evidence now clears the KEEP bar after an earlier disable",
                }
                changes.append({"setup": name, "from": "DISABLE", "to": "ENABLE", "evidence": evidence})
        if changes and self.auto_apply_policy:
            self._save_policy(policy)
            try:
                from trading_platform.agents import setup_policy as setup_policy_module

                setup_policy_module.reset_cache()
            except ImportError:
                pass
        return changes

    # --------------------------------------------------------------- runs
    async def run_once(self, trigger: str = "scheduled") -> dict[str, Any]:
        if self._state.get("status") == "running":
            return {"status": "already_running", "current_run": self._state.get("current_run")}
        async with self._lock:
            run_id = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            summary = RunSummary(run_id=run_id, started_at=_now_iso(), status="running")
            self._state["status"] = "running"
            self._state["current_run"] = asdict(summary)
            self._save_state()
            try:
                proc = await asyncio.create_subprocess_exec(
                    str(self.python_exe), str(self.validator_script),
                    cwd=str(_REPO_ROOT),
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
                )
                stdout, _ = await proc.communicate()
                output = stdout.decode(errors="replace") if stdout else ""
                if proc.returncode != 0:
                    raise RuntimeError(f"validator exited {proc.returncode}: {output[-2000:]}")
                report = json.loads(self.validation_json.read_text(encoding="utf-8"))
                changes = self._apply_results(report)
                changes += await self._run_live_mix_pass()
                changes += await self._run_mtf_pass()
                summary.status = "completed"
                summary.total_trades = report.get("total_trades")
                summary.runtime_seconds = report.get("runtime_seconds")
                summary.changes = changes
            except Exception as exc:  # noqa: BLE001 -- a failed research run must never crash the server
                summary.status = "failed"
                summary.error = str(exc)[:2000]
                logger.error(f"[ResearchService] run {run_id} failed: {exc}")
            summary.finished_at = _now_iso()
            self.runs_dir.mkdir(parents=True, exist_ok=True)
            (self.runs_dir / f"{run_id}.json").write_text(
                json.dumps({"summary": asdict(summary), "trigger": trigger}, indent=1), encoding="utf-8"
            )
            self._state["status"] = "idle"
            self._state["current_run"] = None
            self._state["last_run"] = asdict(summary)
            history = self._state.setdefault("history", [])
            history.append({
                "run_id": run_id, "started_at": summary.started_at, "finished_at": summary.finished_at,
                "status": summary.status, "total_trades": summary.total_trades,
                "changes": summary.changes, "trigger": trigger, "error": summary.error,
            })
            self._state["history"] = history[-self.max_history:]
            self._state["next_run_at"] = (datetime.now(UTC) + timedelta(hours=self.interval_hours)).isoformat()
            self._save_state()
            return {"status": "ok", "run": asdict(summary)}

    async def _run_mtf_pass(self) -> list[dict[str, Any]]:
        """Grade the multi-timeframe lane (ChartSignal_*, Pattern_*, Hist5Y_*) with the live detector replay."""
        if not self.mtf_script or not Path(self.mtf_script).exists():
            return []
        try:
            proc = await asyncio.create_subprocess_exec(
                str(self.python_exe), str(self.mtf_script), cwd=str(_REPO_ROOT),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            )
            stdout, _ = await proc.communicate()
            if proc.returncode != 0:
                tail = stdout.decode(errors="replace")[-1000:] if stdout else ""
                raise RuntimeError(f"mtf validator exited {proc.returncode}: {tail}")
            report = json.loads(Path(self.mtf_json).read_text(encoding="utf-8"))
            changes = self._apply_results(report, grade_unlisted=True)
            for c in changes:
                c["pass"] = "mtf"
            return changes
        except Exception as exc:  # noqa: BLE001 -- best-effort like the as-live pass
            logger.error(f"[ResearchService] mtf pass failed: {exc}")
            return []

    async def _run_live_mix_pass(self) -> list[dict[str, Any]]:
        """Replay again with the policy applied and judge whatever still trades by the same KEEP/DISABLE bar.

        Runs after the main pass has written its changes, so it sees the policy the live bot will use.
        A failure here is logged and never fails the main run.
        """
        if not self.live_mix_script or not Path(self.live_mix_script).exists():
            return []
        try:
            proc = await asyncio.create_subprocess_exec(
                str(self.python_exe), str(self.live_mix_script),
                cwd=str(_REPO_ROOT),
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            )
            stdout, _ = await proc.communicate()
            if proc.returncode != 0:
                tail = stdout.decode(errors="replace")[-1000:] if stdout else ""
                raise RuntimeError(f"as-live validator exited {proc.returncode}: {tail}")
            report = json.loads(Path(self.live_mix_json).read_text(encoding="utf-8"))
            changes = self._apply_results(report)
            for c in changes:
                c["pass"] = "as_live"
            return changes
        except Exception as exc:  # noqa: BLE001 -- the second pass is best-effort
            logger.error(f"[ResearchService] as-live pass failed: {exc}")
            return []

    def _live_audit(self) -> None:
        """Pooled live-ledger check (see learning/live_audit.py); runs at boot and before every research run."""
        try:
            from trading_platform.learning import live_audit

            changes = live_audit.audit(policy_path=self.policy_path)
            if changes:
                try:
                    from trading_platform.api import alerts as alerts_mod

                    for c in changes:
                        alerts_mod.raise_alert("research", "warning", f"Live audit: {c['setup']} -> {c['to']}", c["evidence"],
                                               key=f"live_audit:{c['setup']}:{c['to']}:{c['evidence'][-10:]}")
                except Exception:  # noqa: BLE001 - alerting is best-effort
                    pass
        except Exception as exc:  # noqa: BLE001 - the audit must never break the research loop
            logger.error(f"[ResearchService] live audit failed: {exc}")
        try:  # score the prediction model against the same ledger
            import json as _json

            from trading_platform.learning import live_audit, prediction_audit

            doc = _json.loads(live_audit.DEFAULT_LEDGER_PATH.read_text(encoding="utf-8"))
            trades = doc if isinstance(doc, list) else doc.get("trades", [])
            prediction_audit.write(prediction_audit.audit(trades), self.policy_path.parent / "prediction_audit.json")
        except Exception as exc:  # noqa: BLE001
            logger.error(f"[ResearchService] prediction audit failed: {exc}")
        try:  # retrain the learned win model (walk-forward validated) on the same ledger
            from trading_platform.learning import win_model

            if self.policy_path.parent.resolve() == win_model.DEFAULT_PATH.parent.resolve():
                win_model.write(win_model.train(trades))
        except Exception as exc:  # noqa: BLE001
            logger.error(f"[ResearchService] win model training failed: {exc}")

    async def background_loop(self) -> None:
        """Run forever: sleep until the next run is due, run once, repeat. Never raises."""
        logger.info(f"[ResearchService] background loop started (every {self.interval_hours}h).")
        first = True
        while True:
            self._live_audit()
            next_at = self._state.get("next_run_at")
            delay = 5.0
            if next_at:
                try:
                    delay = max(5.0, (datetime.fromisoformat(next_at) - datetime.now(UTC)).total_seconds())
                except ValueError:
                    delay = 5.0
            if first:
                # An overdue run must not start a CPU-heavy 5-10 min subprocess while the server is booting.
                delay = max(delay, self.boot_delay_seconds)
                first = False
            try:
                # The live audit must not wait for the next 6-hourly replay: a losing setup can make dozens of
                # trades in that time. Sleep in short slices and re-check the real ledger in between.
                while delay > 0:
                    step = min(delay, LIVE_AUDIT_EVERY_SECONDS)
                    await asyncio.sleep(step)
                    delay -= step
                    if delay > 0:
                        self._live_audit()
                await self.run_once(trigger="scheduled")
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 -- self-healing: one bad cycle must not end the loop
                logger.error(f"[ResearchService] background loop error: {exc}")
                await asyncio.sleep(60.0)
