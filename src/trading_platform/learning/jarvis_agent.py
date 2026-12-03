"""Jarvis: Continuous background observer & self-improvement agent.

Observes live bot telemetry (open positions, trade ledger, feed health, AI model
availability, and scan bottlenecks) on a regular cadence and applies safe,
bounded, reversible improvements to keep the bot healthy and trading effectively.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

JARVIS_INTERVAL_SEC = 120.0
MIN_CONVICTION_FLOOR = 50.0
MAX_CONVICTION_CEIL = 62.0



def _aware(dt: datetime) -> datetime:
    """Naive timestamps in the ledger are UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)

class JarvisAgent:
    """Autonomous background observer and parameter/health tuner."""

    def __init__(
        self,
        state_path: Path = Path("data/jarvis_state.json"),
        ledger_path: Path = Path("data/trades_ledger.json"),
        config_path: Path = Path("data/trading_config.json"),
        policy_path: Path = Path("data/setup_policy.json"),
        lessons_path: Path = Path("data/ai_trade_lessons.json"),
        interval_sec: float = JARVIS_INTERVAL_SEC,
    ) -> None:
        self.state_path = state_path
        self.ledger_path = ledger_path
        self.config_path = config_path
        self.policy_path = policy_path
        self.lessons_path = lessons_path
        self.interval_sec = interval_sec
        self._state: dict[str, Any] = self._load_state()

    def _load_state(self) -> dict[str, Any]:
        if self.state_path.exists():
            try:
                data = json.loads(self.state_path.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
            except (json.JSONDecodeError, OSError):
                pass
        return {
            "status": "idle",
            "cycles": 0,
            "last_run_at": None,
            "last_tune_at": None,
            "observations": [],
            "actions": [],
        }

    def _save_state(self) -> None:
        try:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.state_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._state, indent=2), encoding="utf-8")
            tmp.replace(self.state_path)
        except OSError as exc:
            logger.debug(f"[Jarvis] Failed to save state: {exc}")

    def status(self) -> dict[str, Any]:
        return dict(self._state)

    def _record_observation(self, kind: str, detail: str) -> None:
        obs = self._state.setdefault("observations", [])
        obs.insert(0, {"at": datetime.now(UTC).isoformat(), "kind": kind, "detail": detail[:240]})
        del obs[30:]

    def _record_action(self, action: str, detail: str) -> None:
        acts = self._state.setdefault("actions", [])
        acts.insert(0, {"at": datetime.now(UTC).isoformat(), "action": action, "detail": detail[:240]})
        del acts[30:]

    def _load_recent_trades(self, limit: int = 20) -> list[dict[str, Any]]:
        if not self.ledger_path.exists():
            return []
        try:
            doc = json.loads(self.ledger_path.read_text(encoding="utf-8"))
            trades = doc if isinstance(doc, list) else doc.get("trades", [])
            # The ledger file is NOT in close order (old trades sit at the end), so slicing the tail used to
            # judge weeks-old trades as "recent": a phantom 10-loss streak kept raising min conviction.
            rows = [t for t in trades if isinstance(t, dict)
                    and str(t.get("setup") or "") not in ("MANUAL", "ManualOrExecution")]
            rows.sort(key=lambda t: str(t.get("close_time") or t.get("closed_at") or t.get("time") or ""))
            return rows[-limit:]
        except (json.JSONDecodeError, OSError):
            return []

    def _nudge_min_conviction(self, delta: float, reason: str, cfg_obj: Any | None = None) -> bool:
        """Safely nudge min_conviction_percent within [MIN_CONVICTION_FLOOR, MAX_CONVICTION_CEIL]."""
        now = datetime.now(UTC)
        last_tune = self._state.get("last_tune_at")
        if last_tune:
            try:
                if (now - _aware(datetime.fromisoformat(str(last_tune).replace("Z", "+00:00")))).total_seconds() < 900.0:
                    return False
            except ValueError:
                pass
        if not self.config_path.exists():
            return False
        try:
            cfg = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return False
        cur = float(cfg.get("min_conviction_percent", 55.0))
        nxt = round(max(MIN_CONVICTION_FLOOR, min(MAX_CONVICTION_CEIL, cur + delta)), 1)
        if nxt == cur:
            return False
        cfg["min_conviction_percent"] = nxt
        try:
            self.config_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        except OSError:
            return False
        if cfg_obj is not None and hasattr(cfg_obj, "min_conviction_percent"):
            cfg_obj.min_conviction_percent = nxt
        self._state["last_tune_at"] = now.isoformat()
        self._record_action("TUNE_CONVICTION", f"min_conviction_percent {cur} -> {nxt} ({reason})")
        return True

    async def observe_and_improve(self, server_module: Any | None = None) -> dict[str, Any]:
        """Run one observation + self-improvement cycle."""
        now = datetime.now(UTC)
        self._state["status"] = "running"
        self._state["cycles"] = int(self._state.get("cycles", 0)) + 1

        open_count = 0
        autopilot_on = True
        cfg_obj = None
        if server_module is not None:
            autopilot_on = bool(getattr(server_module, "autonomous_trading_enabled", True))
            cfg_obj = getattr(server_module, "active_trading_config", None)
            venue = getattr(server_module, "venue_adapter", None)
            if venue is not None:
                open_count = sum(1 for q in venue.positions.values() if abs(float(q)) > 1e-12)

            # 1. Heal stale Binance quotes proactively
            fm = getattr(server_module, "feed_manager", None)
            bws = getattr(fm, "binance_ws", None) if fm is not None else None
            if bws is not None and hasattr(bws, "latest_quotes") and hasattr(bws, "refresh_quotes_via_rest"):
                quotes = list(bws.latest_quotes.values())
                newest_age = min(((now - q.received_at).total_seconds() for q in quotes), default=999.0)
                if newest_age > 15.0:
                    updated = await bws.refresh_quotes_via_rest()
                    if updated > 0:
                        self._record_action("FEED_HEAL", f"Refreshed {updated} Binance quotes via REST (age={newest_age:.1f}s)")

        # 2. Observe system health, AI models, Vision scanner, and lessons
        if server_module is not None and hasattr(server_module, "health_service"):
            try:
                hs = server_module.health_service.snapshot()
                bad_checks = [c["name"] for c in hs.get("checks", []) if c.get("problem")]
                if bad_checks:
                    self._record_observation("HEALTH_CHECK", f"Degraded checks: {', '.join(bad_checks)}")
            except Exception:
                pass

        try:
            from trading_platform.agents import ai_status
            models = [m for m in ai_status.snapshot() if m.get("provider") != "kronos"]
            avail = [m["key"] for m in models if m.get("state") == "AVAILABLE"]
            down = [m["key"] for m in models if m.get("state") == "DOWN"]
            self._state["ai_models"] = {"available": len(avail), "down": len(down), "total": len(models)}
            if down:
                self._record_observation("AI_MODELS_DOWN", f"{len(down)} AI models DOWN: {', '.join(down[:3])}")
        except Exception:
            pass

        try:
            from trading_platform.api import dashboard_api
            v_log = list(getattr(dashboard_api, "_vision_auto", {}).get("log", []))[:12]
            if v_log:
                holds = sum(1 for r in v_log if r.get("signal") == "HOLD")
                low_votes = sum(1 for r in v_log if "Agent voting too low" in str(r.get("result", "")))
                self._state["vision_summary"] = {"recent": len(v_log), "holds": holds, "low_vote_blocks": low_votes}
        except Exception:
            pass

        if self.lessons_path.exists():
            try:
                lessons = json.loads(self.lessons_path.read_text(encoding="utf-8"))
                if isinstance(lessons, list):
                    self._state["latest_lessons"] = [str(x.get("lesson", "")) for x in lessons[-3:] if isinstance(x, dict)]
            except (json.JSONDecodeError, OSError):
                pass

        # 3. Analyze recent closed trades for loss streaks, drought, and toxic setups
        trades = self._load_recent_trades(40)
        if trades:
            recent_10 = trades[-10:]
            net_10 = sum(float(t.get("realized_pnl", t.get("pnl_usd", 0.0)) or 0.0) for t in recent_10)
            wins_10 = sum(1 for t in recent_10 if float(t.get("realized_pnl", t.get("pnl_usd", 0.0)) or 0.0) > 0)
            self._state["ledger_summary"] = {"recent_10_wr_pct": round(wins_10 / len(recent_10) * 100.0, 1), "recent_10_net_usd": round(net_10, 2)}

            # Auto-disable chronically losing non-operator setups
            by_setup: dict[str, list[float]] = {}
            for t in trades:
                sname = str(t.get("setup") or t.get("setup_name") or "").strip()
                if sname:
                    by_setup.setdefault(sname, []).append(float(t.get("realized_pnl", t.get("pnl_usd", 0.0)) or 0.0))
            if by_setup and self.policy_path.exists():
                try:
                    pol = json.loads(self.policy_path.read_text(encoding="utf-8"))
                    setups = pol.setdefault("setups", {})
                    pol_changed = False
                    for sname, pnls in by_setup.items():
                        if len(pnls) >= 8:
                            wr = sum(1 for p in pnls if p > 0) / len(pnls)
                            net_s = sum(pnls)
                            cur_e = setups.get(sname) or {}
                            if cur_e.get("source") != "operator" and cur_e.get("status") != "DISABLE" and wr <= 0.20 and net_s <= -1.50:
                                setups[sname] = {
                                    "status": "DISABLE",
                                    "evidence": f"Jarvis auto-disable: trades={len(pnls)} wr={wr*100:.0f}% net=${net_s:+.2f}",
                                    "date": now.date().isoformat(),
                                    "last_changed_at": now.isoformat(),
                                    "source": "jarvis",
                                }
                                pol_changed = True
                                self._record_action("DISABLE_TOXIC_SETUP", f"Disabled {sname} (wr={wr*100:.0f}%, net=${net_s:+.2f})")
                    if pol_changed:
                        self.policy_path.write_text(json.dumps(pol, indent=2) + "\n", encoding="utf-8")
                        from trading_platform.agents import setup_policy as _sp
                        _sp.reset_cache()
                except Exception:
                    pass

            streak = 0
            for t in reversed(recent_10):
                pnl = float(t.get("realized_pnl", t.get("pnl_usd", 0.0)) or 0.0)
                if pnl < 0:
                    streak += 1
                else:
                    break
            if streak >= 4 or net_10 <= -2.50:
                self._record_observation("LOSS_STREAK", f"Detected {streak} consecutive losses (last10=${net_10:+.2f})")
                self._nudge_min_conviction(+2.0, f"loss streak={streak}, net10=${net_10:+.2f}", cfg_obj=cfg_obj)
            elif open_count == 0 and autopilot_on:
                last_exit = trades[-1].get("close_time") or trades[-1].get("closed_at") or trades[-1].get("exit_time")
                if last_exit:
                    try:
                        age_min = (now - _aware(datetime.fromisoformat(str(last_exit).replace("Z", "+00:00")))).total_seconds() / 60.0
                        if age_min >= 30.0:
                            self._record_observation("TRADE_DROUGHT", f"No open positions and {age_min:.0f}m since last trade")
                            self._nudge_min_conviction(-2.0, f"drought {age_min:.0f}m", cfg_obj=cfg_obj)
                    except ValueError:
                        pass
        elif open_count == 0 and autopilot_on:
            self._record_observation("IDLE_WATCH", "0 open positions, waiting for qualified setup")

        self._state["status"] = "idle"
        self._state["last_run_at"] = now.isoformat()
        self._save_state()
        return self.status()

    async def background_loop(self, server_module: Any | None = None) -> None:
        """Continuous supervised loop for Jarvis."""
        logger.info("[Jarvis] Continuous observer & self-improvement agent started.")
        await asyncio.sleep(15.0)
        while True:
            try:
                if server_module is not None and hasattr(server_module, "health_service"):
                    server_module.health_service.beat("jarvis_agent")
                await self.observe_and_improve(server_module=server_module)
            except asyncio.CancelledError:
                break
            except Exception as exc:  # noqa: BLE001
                logger.warning(f"[Jarvis] Cycle error: {exc}")
                self._state["status"] = "idle"
                self._save_state()
            await asyncio.sleep(self.interval_sec)


jarvis_agent = JarvisAgent()
