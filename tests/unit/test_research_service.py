"""Tests for the continuous strategy-research service: diff/apply logic, anti-thrash guard,
run lifecycle and history, and that a failed validator run never corrupts state.

The real scripts/validate_setups.py takes minutes and needs network access, so these tests
point the service at a tiny fake "validator script" (a short Python file written per-test)
that just writes a canned setup_validation.json and exits -- exercising the exact same
subprocess + diff + apply + persist path without the real backtest.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest

from trading_platform.learning.research_service import MIN_HOURS_BETWEEN_FLIPS, ResearchService


def _service(tmp_path: Path, report: dict[str, Any], exit_code: int = 0) -> ResearchService:
    validation_json = tmp_path / "setup_validation.json"
    # The service invokes the validator script with no extra argv, so the fake script bakes
    # its output path in directly rather than reading it from sys.argv.
    script = tmp_path / "fake_validator.py"
    script.write_text(
        "import json\n"
        f"report = {report!r}\n"
        f"with open(r'{validation_json}', 'w', encoding='utf-8') as fh:\n"
        "    json.dump(report, fh)\n"
        f"raise SystemExit({exit_code})\n",
        encoding="utf-8",
    )
    return ResearchService(
        interval_hours=6.0,
        runs_dir=tmp_path / "runs",
        state_path=tmp_path / "state.json",
        policy_path=tmp_path / "policy.json",
        validation_json=validation_json,
        validator_script=script,
        python_exe=Path(sys.executable),
    )


def _setup_block(trades: int, win_rate: float, avg_r: float, pf: float | None, flag: str) -> dict[str, Any]:
    stats = {"trades": trades, "win_rate": win_rate, "avg_r": avg_r, "expectancy_r": avg_r,
              "expectancy_usd": round(avg_r * 5.0, 2), "profit_factor": pf, "max_consec_losses": 3}
    return {"overall": stats, "first_half": stats, "second_half": stats, "flag": flag}


@pytest.mark.asyncio
async def test_run_once_disables_a_newly_losing_setup(tmp_path: Path) -> None:
    report = {
        "runtime_seconds": 1.0, "eval_step": 1, "total_trades": 50,
        "by_setup": {"NewLoserSetup": _setup_block(50, 0.2, -0.3, 0.2, "DISABLE")},
    }
    svc = _service(tmp_path, report)
    result = await svc.run_once(trigger="manual")
    assert result["status"] == "ok"
    assert result["run"]["status"] == "completed"
    policy = json.loads((tmp_path / "policy.json").read_text())
    assert policy["setups"]["NewLoserSetup"]["status"] == "DISABLE"
    assert "trades=50" in policy["setups"]["NewLoserSetup"]["evidence"]
    status = svc.status()
    assert status["status"] == "idle"
    assert len(status["history"]) == 1
    assert status["history"][0]["changes"][0]["setup"] == "NewLoserSetup"


@pytest.mark.asyncio
async def test_run_once_restores_a_setup_that_now_meets_the_keep_bar(tmp_path: Path) -> None:
    report = {
        "runtime_seconds": 1.0, "eval_step": 1, "total_trades": 40,
        "by_setup": {"RecoveredSetup": _setup_block(40, 0.6, 0.3, 1.5, "KEEP")},
    }
    svc = _service(tmp_path, report)
    # Pre-seed the policy as already disabled, long enough ago to clear the anti-thrash window.
    from datetime import UTC, datetime, timedelta
    old = (datetime.now(UTC) - timedelta(hours=MIN_HOURS_BETWEEN_FLIPS + 1)).isoformat()
    (tmp_path / "policy.json").write_text(json.dumps({
        "setups": {"RecoveredSetup": {"status": "DISABLE", "evidence": "old", "last_changed_at": old}}
    }))
    result = await svc.run_once()
    assert result["run"]["changes"][0]["from"] == "DISABLE"
    assert result["run"]["changes"][0]["to"] == "ENABLE"
    policy = json.loads((tmp_path / "policy.json").read_text())
    assert policy["setups"]["RecoveredSetup"]["status"] == "ENABLE"


@pytest.mark.asyncio
async def test_insufficient_and_watch_flags_never_change_policy(tmp_path: Path) -> None:
    report = {
        "runtime_seconds": 1.0, "eval_step": 1, "total_trades": 5,
        "by_setup": {
            "TooFewTrades": _setup_block(5, 0.5, 0.1, 1.5, "INSUFFICIENT"),
            "Marginal": _setup_block(40, 0.4, 0.05, 1.1, "WATCH"),
        },
    }
    svc = _service(tmp_path, report)
    result = await svc.run_once()
    assert result["run"]["changes"] == []
    assert not (tmp_path / "policy.json").exists()  # never written: nothing to change


@pytest.mark.asyncio
async def test_anti_thrash_guard_blocks_a_too_recent_flip(tmp_path: Path) -> None:
    report = {
        "runtime_seconds": 1.0, "eval_step": 1, "total_trades": 40,
        "by_setup": {"JustChanged": _setup_block(40, 0.6, 0.3, 1.5, "KEEP")},
    }
    svc = _service(tmp_path, report)
    from datetime import UTC, datetime
    recent = datetime.now(UTC).isoformat()
    (tmp_path / "policy.json").write_text(json.dumps({
        "setups": {"JustChanged": {"status": "DISABLE", "evidence": "old", "last_changed_at": recent}}
    }))
    result = await svc.run_once()
    assert result["run"]["changes"] == []
    policy = json.loads((tmp_path / "policy.json").read_text())
    assert policy["setups"]["JustChanged"]["status"] == "DISABLE"  # unchanged: too soon


@pytest.mark.asyncio
async def test_failed_validator_run_is_recorded_and_never_crashes(tmp_path: Path) -> None:
    svc = _service(tmp_path, report={}, exit_code=1)
    result = await svc.run_once()
    assert result["run"]["status"] == "failed"
    assert result["run"]["error"]
    status = svc.status()
    assert status["last_run"]["status"] == "failed"
    assert status["status"] == "idle"  # never left stuck in "running"


@pytest.mark.asyncio
async def test_state_and_runs_persist_and_reload(tmp_path: Path) -> None:
    report = {
        "runtime_seconds": 2.5, "eval_step": 1, "total_trades": 50,
        "by_setup": {"X": _setup_block(50, 0.2, -0.3, 0.2, "DISABLE")},
    }
    svc = _service(tmp_path, report)
    result = await svc.run_once()
    run_id = result["run"]["run_id"]

    svc2 = ResearchService(
        runs_dir=svc.runs_dir, state_path=svc.state_path, policy_path=svc.policy_path,
        validation_json=svc.validation_json, validator_script=svc.validator_script, python_exe=svc.python_exe,
    )
    status = svc2.status()
    assert status["last_run"]["run_id"] == run_id
    assert len(status["history"]) == 1
    detail = svc2.get_run(run_id)
    assert detail is not None and detail["summary"]["run_id"] == run_id
    assert svc2.get_run("../../etc/passwd") is None  # path traversal guard
    assert svc2.get_run("nonexistent-run") is None


@pytest.mark.asyncio
async def test_as_live_pass_disables_a_setup_the_main_pass_never_sees(tmp_path: Path) -> None:
    """The main replay only reports the first candidate per bar; the second (policy-applied) pass
    reports what would really trade, and its losers are disabled by the same rule."""
    main_report = {"runtime_seconds": 1.0, "eval_step": 1, "total_trades": 40,
                   "by_setup": {"FirstInLine": _setup_block(40, 0.2, -0.3, 0.2, "DISABLE")}}
    svc = _service(tmp_path, main_report)
    live_json = tmp_path / "live_mix.json"
    live_report = {"by_setup": {"ShadowedSetup": _setup_block(419, 0.17, -0.31, 0.11, "DISABLE"),
                                "ThinSetup": _setup_block(9, 0.3, -0.4, 0.1, "INSUFFICIENT")}}
    script = tmp_path / "fake_live_mix.py"
    script.write_text(f"import json\njson.dump({live_report!r}, open(r'{live_json}', 'w', encoding='utf-8'))\n", encoding="utf-8")
    svc.live_mix_script, svc.live_mix_json = script, live_json

    result = await svc.run_once(trigger="manual")
    assert result["run"]["status"] == "completed"
    changed = {c["setup"]: c for c in result["run"]["changes"]}
    assert set(changed) == {"FirstInLine", "ShadowedSetup"}
    assert changed["ShadowedSetup"]["pass"] == "as_live" and "pass" not in changed["FirstInLine"]
    policy = json.loads((tmp_path / "policy.json").read_text(encoding="utf-8"))
    assert policy["setups"]["ShadowedSetup"]["status"] == "DISABLE" and "ThinSetup" not in policy["setups"]


@pytest.mark.asyncio
async def test_as_live_pass_failure_does_not_fail_the_run(tmp_path: Path) -> None:
    svc = _service(tmp_path, {"runtime_seconds": 1.0, "eval_step": 1, "total_trades": 0, "by_setup": {}})
    script = tmp_path / "boom.py"
    script.write_text("raise SystemExit(3)\n", encoding="utf-8")
    svc.live_mix_script = script
    result = await svc.run_once(trigger="manual")
    assert result["run"]["status"] == "completed" and result["run"]["changes"] == []


@pytest.mark.asyncio
async def test_operator_sourced_policy_is_protected_from_offline_replays(tmp_path: Path) -> None:
    report = {
        "runtime_seconds": 1.0,
        "primary_timeframe": "15m",
        "eval_step": 1,
        "total_trades": 40,
        "by_setup": {
            "OperatorLockedSetup": _setup_block(40, 0.2, -0.3, 0.2, "DISABLE"),
            "ReplayManagedSetup": _setup_block(40, 0.2, -0.3, 0.2, "DISABLE"),
        },
    }
    svc = _service(tmp_path, report)
    (tmp_path / "policy.json").write_text(
        json.dumps(
            {
                "setups": {
                    "OperatorLockedSetup": {"status": "ENABLE", "evidence": "operator override", "source": "operator"},
                }
            }
        ),
        encoding="utf-8",
    )
    result = await svc.run_once(trigger="manual")
    assert result["run"]["status"] == "completed"
    changed = [c["setup"] for c in result["run"]["changes"]]
    assert changed == ["ReplayManagedSetup"]
    policy = json.loads((tmp_path / "policy.json").read_text(encoding="utf-8"))
    assert policy["setups"]["OperatorLockedSetup"]["status"] == "ENABLE"
    assert "15m replay" in policy["setups"]["ReplayManagedSetup"]["evidence"]
