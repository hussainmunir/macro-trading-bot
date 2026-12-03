"""Jarvis assistant loop: tool calls, pending-confirm actions, notes, JSON parsing."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from trading_platform.agents.jarvis_assistant import JarvisAssistant, Tool, parse_json_object


def _scripted(replies: list[str]):
    seen: list[list[dict[str, str]]] = []

    def llm(messages: list[dict[str, str]]) -> tuple[str, str]:
        seen.append(messages)
        return replies[len(seen) - 1], "fake"
    return llm, seen


def test_tool_then_answer(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    tools = [Tool("analyze_market", "x", "{}", lambda a: calls.append(a) or {"price": 100, "consensus": "LONG"})]
    llm, seen = _scripted(['Sure. {"tool": "analyze_market", "args": {"instrument_id": "BTC-USDT"}}',
                           '```json\n{"reply": "**BTC** looks long at 100.", "speak": "Bitcoin looks long."}\n```'])
    j = JarvisAssistant(tools, notes_path=tmp_path / "n.json", llm=llm)
    out = j.chat("analyse btc")
    assert calls == [{"instrument_id": "BTC-USDT"}]
    assert out["reply"].startswith("**BTC**") and out["speak"] == "Bitcoin looks long."
    assert "TOOL RESULT analyze_market" in seen[1][-1]["content"]


def test_action_needs_confirmation(tmp_path: Path) -> None:
    done: list[dict[str, Any]] = []
    tools = [Tool("open_trade", "x", "{}", lambda a: done.append(a) or {"executed": True}, True, lambda a: "Open BTC")]
    llm, _ = _scripted(['{"tool": "open_trade", "args": {"instrument_id": "BTC-USDT"}}',
                        '{"reply": "Press Confirm.", "speak": "Press confirm."}'])
    j = JarvisAssistant(tools, notes_path=tmp_path / "n.json", llm=llm)
    out = j.chat("buy btc")
    assert done == [] and len(out["pending_actions"]) == 1
    aid = out["pending_actions"][0]["id"]
    assert j.confirm(aid)["ok"] and done == [{"instrument_id": "BTC-USDT"}]
    assert not j.confirm(aid)["ok"]  # single use


def test_remember_goes_into_prompt(tmp_path: Path) -> None:
    llm, _ = _scripted(['{"tool": "remember", "args": {"note": "I prefer gold trades"}}', '{"reply": "Noted."}'])
    j = JarvisAssistant([], notes_path=tmp_path / "n.json", llm=llm)
    j.chat("remember I prefer gold trades")
    assert "I prefer gold trades" in j.system_prompt()


def test_parse_json_object_handles_braces_in_strings() -> None:
    assert parse_json_object('x {"reply": "a {b} c"} y') == {"reply": "a {b} c"}
    assert parse_json_object("no json here") is None


def test_truncated_reply_is_salvaged(tmp_path: Path) -> None:
    llm, _ = _scripted(['{"reply":"**Open positions:** fine.\n| A | B |\n|---|---|\n| x | y', ])
    j = JarvisAssistant([], notes_path=tmp_path / "n.json", llm=llm)
    out = j.chat("status")
    assert out["reply"].startswith("**Open positions:** fine.\n| A | B |") and "{" not in out["speak"]
