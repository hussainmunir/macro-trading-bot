"""Provider-agnostic LLM interface with deterministic mock support and a free-tier fallback chain.

All supported providers expose an OpenAI-compatible ``/chat/completions`` endpoint, so one
request path serves them all. Providers are tried in order (``LLM_PROVIDER_ORDER``); any
provider without an API key is skipped, a provider that rate-limits (HTTP 429) is put on a
short cooldown, and if every provider fails the client fails closed to the deterministic mock.

Free-tier rosters and model IDs change often - every model is overridable via env vars
(``<PROVIDER>_MODEL`` and ``<PROVIDER>_FALLBACK_MODEL``).
"""

import json
import logging
import os
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import httpx

from trading_platform.common.http_client import get_shared_ssl_context
from dotenv import load_dotenv
from pydantic import BaseModel

load_dotenv()
logger = logging.getLogger(__name__)


class LLMResponse(BaseModel):
    """Raw or structured response from an LLM call."""

    content: str
    structured_data: dict[str, Any]
    latency_ms: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    model: str = "mock-llm"
    provider: str = "mock"


class BaseLLMClient(ABC):
    """Abstract LLM provider client."""

    @abstractmethod
    async def generate_structured(
        self,
        prompt: str,
        system_instruction: str,
        temperature: float = 0.1,
    ) -> LLMResponse:
        """Generate structured completion from prompt."""
        ...


@dataclass(frozen=True)
class ProviderSpec:
    """Static description of one OpenAI-compatible LLM provider."""

    name: str
    label: str
    base_url: str
    api_key_env: str
    default_models: tuple[str, ...]
    supports_json_mode: bool = True
    extra_headers: dict[str, str] = field(default_factory=dict)

    @property
    def env_prefix(self) -> str:
        return self.name.upper()


# Free / free-tier providers (researched Nov 2026). Order matters only as the default chain.
PROVIDER_REGISTRY: dict[str, ProviderSpec] = {
    "groq": ProviderSpec(
        name="groq",
        label="Groq Cloud LPU",
        base_url="https://api.groq.com/openai/v1",
        api_key_env="GROQ_API_KEY",
        default_models=("qwen/qwen3.8-27b", "openai/gpt-oss-20b"),
    ),
    "gemini": ProviderSpec(
        name="gemini",
        label="Google Gemini (AI Studio)",
        base_url="https://generativelanguage.googleapis.com/v1beta/openai",
        api_key_env="GEMINI_API_KEY",
        default_models=("gemini-3.6-flash", "gemini-3.5-flash-lite"),
    ),
    "openrouter": ProviderSpec(
        name="openrouter",
        label="OpenRouter (free models)",
        base_url="https://openrouter.ai/api/v1",
        api_key_env="OPENROUTER_API_KEY",
        # "openrouter/free" routes to whichever :free model is currently available.
        default_models=("openrouter/free", "openai/gpt-oss-20b:free"),
        supports_json_mode=False,
        extra_headers={"X-Title": "MacroTradingBot"},
    ),
    "cerebras": ProviderSpec(
        name="cerebras",
        label="Cerebras Inference",
        base_url="https://api.cerebras.ai/v1",
        api_key_env="CEREBRAS_API_KEY",
        default_models=("gpt-oss-120b", "qwen-3-235b-a22b-instruct-2507"),
    ),
    "mistral": ProviderSpec(
        name="mistral",
        label="Mistral La Plateforme",
        base_url="https://api.mistral.ai/v1",
        api_key_env="MISTRAL_API_KEY",
        default_models=("mistral-small-latest",),
    ),
    "nvidia": ProviderSpec(
        name="nvidia",
        label="NVIDIA NIM (build.nvidia.com)",
        base_url="https://integrate.api.nvidia.com/v1",
        api_key_env="NVIDIA_API_KEY",
        default_models=("openai/gpt-oss-120b",),
        supports_json_mode=False,
    ),
    "github": ProviderSpec(
        name="github",
        label="GitHub Models",
        base_url="https://models.github.ai/inference",
        api_key_env="GITHUB_MODELS_TOKEN",
        default_models=("openai/gpt-4.1-mini",),
    ),
}

DEFAULT_PROVIDER_ORDER = "groq,gemini,openrouter,cerebras,mistral,nvidia,github"

_THINK_BLOCK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_CODE_FENCE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_json_object(raw: str) -> dict[str, Any]:
    """Best-effort JSON extraction tolerant of reasoning tags, code fences and chatter."""
    text = _THINK_BLOCK.sub("", raw or "").strip()
    fence = _CODE_FENCE.search(text)
    if fence:
        text = fence.group(1).strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except (json.JSONDecodeError, ValueError):
        pass
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        try:
            parsed = json.loads(text[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except (json.JSONDecodeError, ValueError):
            pass
    return {"raw": raw}


@dataclass
class ConfiguredProvider:
    """A provider with resolved credentials and model list."""

    spec: ProviderSpec
    api_key: str
    models: list[str]
    cooldown_until: float = 0.0


class MultiProviderLLMClient(BaseLLMClient):
    """Fallback chain over free OpenAI-compatible providers (Groq -> Gemini -> OpenRouter ...)."""

    def __init__(
        self,
        provider_order: str | None = None,
        timeout: float = 8.0,
        max_tokens: int = 400,
        rate_limit_cooldown_s: float = 30.0,
    ) -> None:
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.rate_limit_cooldown_s = rate_limit_cooldown_s
        order = provider_order or os.getenv("LLM_PROVIDER_ORDER") or DEFAULT_PROVIDER_ORDER
        self.providers: list[ConfiguredProvider] = []
        for name in (n.strip().lower() for n in order.split(",")):
            spec = PROVIDER_REGISTRY.get(name)
            if spec is None:
                if name:
                    logger.warning(f"[LLM] Unknown provider '{name}' in LLM_PROVIDER_ORDER")
                continue
            key = os.getenv(spec.api_key_env, "")
            if not key:
                continue
            primary = os.getenv(f"{spec.env_prefix}_MODEL") or spec.default_models[0]
            fallback = os.getenv(f"{spec.env_prefix}_FALLBACK_MODEL") or (
                spec.default_models[1] if len(spec.default_models) > 1 else ""
            )
            models = [m for m in dict.fromkeys((primary, fallback)) if m]
            self.providers.append(ConfiguredProvider(spec=spec, api_key=key, models=models))
        self.last_provider: str | None = None
        self.last_model: str | None = None

    # Backward-compatible attributes used by the API status endpoint.
    @property
    def api_key(self) -> str:
        return self.providers[0].api_key if self.providers else ""

    @property
    def model(self) -> str:
        if self.last_model:
            return self.last_model
        return self.providers[0].models[0] if self.providers else "offline-mock"

    @property
    def provider_label(self) -> str:
        active = self.last_provider or (self.providers[0].spec.name if self.providers else None)
        spec = PROVIDER_REGISTRY.get(active or "")
        return spec.label if spec else "Offline deterministic mock"

    def status(self) -> dict[str, Any]:
        """Describe the configured provider chain (never includes secrets)."""
        now = time.monotonic()
        return {
            "active": bool(self.providers),
            "provider": self.provider_label,
            "model": self.model,
            "chain": [
                {
                    "provider": p.spec.name,
                    "models": p.models,
                    "cooling_down": p.cooldown_until > now,
                }
                for p in self.providers
            ],
        }

    async def generate_structured(
        self,
        prompt: str,
        system_instruction: str,
        temperature: float = 0.1,
    ) -> LLMResponse:
        messages = [
            {
                "role": "system",
                "content": (
                    f"{system_instruction}\nStrict requirement: respond ONLY with a valid JSON "
                    "object matching the required schema. No prose, no markdown."
                ),
            },
            {"role": "user", "content": prompt},
        ]

        async with httpx.AsyncClient(timeout=self.timeout, verify=get_shared_ssl_context()) as client:
            for provider in self.providers:
                if provider.cooldown_until > time.monotonic():
                    continue
                for model in provider.models:
                    result = await self._call(client, provider, model, messages, temperature)
                    if result is not None:
                        return result
                    if provider.cooldown_until > time.monotonic():
                        break  # rate-limited: skip remaining models on this provider

        # Final fail-closed fallback to deterministic mock
        return await MockLLMClient().generate_structured(prompt, system_instruction, temperature)

    async def _call(
        self,
        client: httpx.AsyncClient,
        provider: ConfiguredProvider,
        model: str,
        messages: list[dict[str, str]],
        temperature: float,
    ) -> LLMResponse | None:
        spec = provider.spec
        headers = {
            "Authorization": f"Bearer {provider.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "MacroTradingBot/2.0",
            **spec.extra_headers,
        }
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": self.max_tokens,
        }
        if spec.supports_json_mode:
            payload["response_format"] = {"type": "json_object"}

        url = f"{spec.base_url}/chat/completions"
        t0 = time.perf_counter()
        try:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code == 400 and "response_format" in payload:
                # Some models reject JSON mode - retry once relying on prompt + parser.
                payload.pop("response_format")
                resp = await client.post(url, headers=headers, json=payload)
        except Exception as e:  # noqa: BLE001 - network errors fall through to next provider
            logger.warning(f"[LLM:{spec.name}] {model} request failed: {e}")
            return None

        latency = (time.perf_counter() - t0) * 1000.0
        if resp.status_code == 429:
            retry_after = resp.headers.get("retry-after", "")
            wait = float(retry_after) if retry_after.replace(".", "", 1).isdigit() else 0.0
            provider.cooldown_until = time.monotonic() + max(wait, self.rate_limit_cooldown_s)
            logger.warning(f"[LLM:{spec.name}] rate-limited; cooling down")
            return None
        if resp.status_code != 200:
            logger.warning(
                f"[LLM:{spec.name}] {model} returned {resp.status_code}: {resp.text[:300]}"
            )
            return None

        try:
            data = resp.json()
            raw_content = data.get("choices", [{}])[0].get("message", {}).get("content") or "{}"
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[LLM:{spec.name}] malformed response: {e}")
            return None

        structured = extract_json_object(raw_content)
        if set(structured) == {"raw"}:
            logger.warning(f"[LLM:{spec.name}] {model} returned non-JSON content")
            return None

        usage = data.get("usage") or {}
        self.last_provider = spec.name
        self.last_model = data.get("model") or model
        return LLMResponse(
            content=raw_content,
            structured_data=structured,
            latency_ms=round(latency, 1),
            prompt_tokens=usage.get("prompt_tokens", 0),
            completion_tokens=usage.get("completion_tokens", 0),
            model=self.last_model,
            provider=spec.name,
        )


class GroqLLMClient(MultiProviderLLMClient):
    """Backward-compatible Groq-only client (same env vars: GROQ_API_KEY / GROQ_MODEL)."""

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "qwen/qwen3.8-27b",
        fallback_model: str = "openai/gpt-oss-20b",
        timeout: float = 8.0,
    ) -> None:
        super().__init__(provider_order="groq", timeout=timeout)
        key = api_key or os.getenv("GROQ_API_KEY", "")
        models = [
            m
            for m in dict.fromkeys(
                (os.getenv("GROQ_MODEL", model), os.getenv("GROQ_FALLBACK_MODEL", fallback_model))
            )
            if m
        ]
        self.providers = (
            [ConfiguredProvider(spec=PROVIDER_REGISTRY["groq"], api_key=key, models=models)]
            if key
            else []
        )


class MockLLMClient(BaseLLMClient):
    """Deterministic offline LLM client for testing and zero-cost simulation."""

    def __init__(self, predefined_responses: dict[str, dict[str, Any]] | None = None) -> None:
        self.predefined_responses = predefined_responses or {}

    async def generate_structured(
        self,
        prompt: str,
        system_instruction: str,
        temperature: float = 0.1,
    ) -> LLMResponse:
        # Match response by prompt keyword or return default structured response
        matched_data: dict[str, Any] = {
            "regime": "trending_bullish",
            "confidence": 0.85,
            "rationale": "Prices above moving averages with healthy momentum.",
            "verdict": "support",
            "objections": [],
        }

        for key, resp in self.predefined_responses.items():
            if key in prompt:
                matched_data = resp
                break

        return LLMResponse(
            content=str(matched_data),
            structured_data=matched_data,
            latency_ms=15.0,
            prompt_tokens=150,
            completion_tokens=45,
            model="mock-deterministic",
            provider="mock",
        )
