import pytest

from trading_platform.agents import claude_budget as cb


def test_budget_caps_calls_and_tracks_purpose(tmp_path, monkeypatch):
    monkeypatch.setattr(cb, "_PATH", tmp_path / "u.json")
    monkeypatch.setattr(cb, "_state", None)
    monkeypatch.setenv("CLAUDE_DAILY_CALL_LIMIT", "2")
    sent = []

    @cb.metered
    def fake(prompt):
        sent.append(prompt)
        cb.note_usage(cb.current_purpose(), {"input_tokens": 100, "output_tokens": 20})
        return "ok"

    assert fake("a", purpose="high_conviction_confirm") == "ok"
    assert fake("b") == "ok"
    with pytest.raises(cb.ClaudeBudgetExceeded):
        fake("c")
    assert sent == ["a", "b"]  # third request never left the machine
    s = cb.summary()
    assert s["remaining"] == 0 and s["today"]["denied"] == 1
    assert s["today"]["by_purpose"]["high_conviction_confirm"]["input_tokens"] == 100


def test_zero_limit_disables_claude(tmp_path, monkeypatch):
    monkeypatch.setattr(cb, "_PATH", tmp_path / "u.json")
    monkeypatch.setattr(cb, "_state", None)
    monkeypatch.setenv("CLAUDE_DAILY_CALL_LIMIT", "0")
    with pytest.raises(cb.ClaudeBudgetExceeded):
        cb.acquire("x")
