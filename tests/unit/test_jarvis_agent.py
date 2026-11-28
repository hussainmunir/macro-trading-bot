"""Tests for the continuous Jarvis observer & self-improvement agent."""
from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from trading_platform.learning.jarvis_agent import JarvisAgent


@pytest.mark.asyncio
async def test_jarvis_tightens_conviction_on_loss_streak(tmp_path: Path) -> None:
    cfg_path = tmp_path / "trading_config.json"
    cfg_path.write_text(json.dumps({"min_conviction_percent": 55.0}), encoding="utf-8")
    ledger_path = tmp_path / "trades_ledger.json"
    ledger_path.write_text(
        json.dumps([{"realized_pnl": -0.7} for _ in range(4)]),
        encoding="utf-8",
    )
    agent = JarvisAgent(
        state_path=tmp_path / "jarvis_state.json",
        ledger_path=ledger_path,
        config_path=cfg_path,
    )
    st = await agent.observe_and_improve()
    assert st["cycles"] == 1
    assert json.loads(cfg_path.read_text())["min_conviction_percent"] == 57.0
    assert any(a["action"] == "TUNE_CONVICTION" for a in st["actions"])


@pytest.mark.asyncio
async def test_jarvis_loosens_conviction_on_trade_drought(tmp_path: Path) -> None:
    cfg_path = tmp_path / "trading_config.json"
    cfg_path.write_text(json.dumps({"min_conviction_percent": 58.0}), encoding="utf-8")
    old_ts = (datetime.now(UTC) - timedelta(minutes=45)).isoformat()
    ledger_path = tmp_path / "trades_ledger.json"
    ledger_path.write_text(
        json.dumps([{"realized_pnl": 0.45, "closed_at": old_ts}]),
        encoding="utf-8",
    )
    agent = JarvisAgent(
        state_path=tmp_path / "jarvis_state.json",
        ledger_path=ledger_path,
        config_path=cfg_path,
    )
    st = await agent.observe_and_improve()
    assert json.loads(cfg_path.read_text())["min_conviction_percent"] == 56.0
    assert any(o["kind"] == "TRADE_DROUGHT" for o in st["observations"])


@pytest.mark.asyncio
async def test_jarvis_disables_toxic_non_operator_setup(tmp_path: Path) -> None:
    cfg_path = tmp_path / "trading_config.json"
    cfg_path.write_text(json.dumps({"min_conviction_percent": 55.0}), encoding="utf-8")
    pol_path = tmp_path / "setup_policy.json"
    pol_path.write_text(json.dumps({"setups": {"BadSetup": {"status": "ENABLE"}}}), encoding="utf-8")
    ledger_path = tmp_path / "trades_ledger.json"
    ledger_path.write_text(
        json.dumps([{"setup": "BadSetup", "realized_pnl": -0.30} for _ in range(8)]),
        encoding="utf-8",
    )
    agent = JarvisAgent(
        state_path=tmp_path / "jarvis_state.json",
        ledger_path=ledger_path,
        config_path=cfg_path,
        policy_path=pol_path,
        lessons_path=tmp_path / "lessons.json",
    )
    st = await agent.observe_and_improve()
    pol = json.loads(pol_path.read_text())
    assert pol["setups"]["BadSetup"]["status"] == "DISABLE"
    assert any(a["action"] == "DISABLE_TOXIC_SETUP" for a in st["actions"])
