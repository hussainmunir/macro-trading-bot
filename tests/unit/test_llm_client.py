"""Tests for the multi-provider free-tier LLM fallback chain (no real network calls)."""

import json
from typing import Any

import httpx
import pytest

from trading_platform.agents.llm import client as llm
from trading_platform.agents.llm.client import (
    GroqLLMClient,
    MultiProviderLLMClient,
    extract_json_object,
)

ALL_KEY_ENVS = [spec.api_key_env for spec in llm.PROVIDER_REGISTRY.values()]


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for env in ALL_KEY_ENVS + ["LLM_PROVIDER_ORDER", "GROQ_MODEL", "GROQ_FALLBACK_MODEL"]:
        monkeypatch.delenv(env, raising=False)


def _install_transport(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[httpx.Request]:
    calls: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return handler(request)

    real = httpx.AsyncClient

    def factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs["transport"] = httpx.MockTransport(wrapped)
        return real(*args, **kwargs)

    monkeypatch.setattr(llm.httpx, "AsyncClient", factory)
    return calls


def _ok(content: str, model: str = "m") -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": model,
            "choices": [{"message": {"content": content}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        },
    )


def test_extract_json_handles_reasoning_and_fences() -> None:
    assert extract_json_object('<think>hmm</think>{"a": 1}') == {"a": 1}
    assert extract_json_object('```json\n{"verdict": "support"}\n```') == {"verdict": "support"}
    assert extract_json_object('Sure! {"x": 2} hope that helps') == {"x": 2}
    assert extract_json_object("no json") == {"raw": "no json"}


def test_skips_providers_without_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "secret-gemini-key")
    c = MultiProviderLLMClient()
    assert [p.spec.name for p in c.providers] == ["gemini"]
    assert c.status()["active"] is True
    assert "secret-gemini-key" not in json.dumps(c.status())  # never leak secrets


@pytest.mark.asyncio
async def test_falls_back_to_next_provider_on_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "k1")
    monkeypatch.setenv("OPENROUTER_API_KEY", "k2")

    def handler(req: httpx.Request) -> httpx.Response:
        if "groq" in str(req.url):
            return httpx.Response(429, headers={"retry-after": "5"})
        return _ok('{"verdict": "support", "confidence": 0.7}', model="free-model")

    calls = _install_transport(monkeypatch, handler)
    c = MultiProviderLLMClient(provider_order="groq,openrouter")
    resp = await c.generate_structured("p", "s")
    assert resp.provider == "openrouter"
    assert resp.structured_data["verdict"] == "support"
    # Rate-limited Groq is skipped entirely (no second-model retry), then cooled down.
    assert sum("groq" in str(r.url) for r in calls) == 1
    await c.generate_structured("p", "s")
    assert sum("groq" in str(r.url) for r in calls) == 1


@pytest.mark.asyncio
async def test_retries_without_json_mode_on_400(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "k")

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        if "response_format" in body:
            return httpx.Response(400, json={"error": "json mode unsupported"})
        return _ok('{"regime": "ranging"}')

    _install_transport(monkeypatch, handler)
    resp = await GroqLLMClient().generate_structured("p", "s")
    assert resp.structured_data == {"regime": "ranging"}


@pytest.mark.asyncio
async def test_fails_closed_to_mock_when_all_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GROQ_API_KEY", "k")
    _install_transport(monkeypatch, lambda req: httpx.Response(500, text="boom"))
    resp = await MultiProviderLLMClient(provider_order="groq").generate_structured("p", "s")
    assert resp.provider == "mock"


@pytest.mark.asyncio
async def test_no_keys_uses_mock_without_network(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _install_transport(monkeypatch, lambda req: _ok("{}"))
    resp = await MultiProviderLLMClient().generate_structured("p", "s")
    assert resp.model == "mock-deterministic"
    assert calls == []
