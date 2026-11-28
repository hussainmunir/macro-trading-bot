from trading_platform.agents import ai_status


def test_tracked_records_success_and_failure():
    ai_status._models.clear()

    @ai_status.tracked("claude", 1, 3)
    def ok(prompt, model, key, base):
        return "x"

    @ai_status.tracked("groq", 1)
    def bad(prompt, model, key):
        raise TimeoutError("boom")

    ok("p", "m1", "k", "https://h.example/v1")
    for _ in range(3):
        try:
            bad("p", "g1", "sekret")
        except TimeoutError:
            pass
    snap = {m["key"]: m for m in ai_status.snapshot()}
    assert snap["claude:m1"]["state"] == "AVAILABLE" and snap["claude:m1"]["host"] == "h.example"
    assert snap["groq:g1"]["state"] == "DOWN" and snap["groq:g1"]["last_error"] == "TimeoutError"
    assert "sekret" not in str(snap)


def test_configured_never_exposes_keys(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "secret-value")
    assert "secret-value" not in str(ai_status.configured())


def test_is_model_healthy_for_routing_circuit_breaker():
    ai_status._models.clear()
    assert ai_status.is_model_healthy_for_routing("freemodel.in:m1") is True
    for _ in range(3):
        ai_status.record("freemodel.in", "m1", False, 1500.0, "HTTP 403", "freemodel.in")
    assert ai_status.is_model_healthy_for_routing("freemodel.in:m1", cooloff_sec=900.0) is False
    # After cooloff window expires, allow a recovery trial
    ai_status._models["freemodel.in:m1"]["last_fail_at"] -= 905.0
    assert ai_status.is_model_healthy_for_routing("freemodel.in:m1", cooloff_sec=900.0) is True
    # Recovery success resets consecutive_fail
    ai_status.record("freemodel.in", "m1", True, 220.0, None, "freemodel.in")
    assert ai_status.is_model_healthy_for_routing("freemodel.in:m1", cooloff_sec=900.0) is True
