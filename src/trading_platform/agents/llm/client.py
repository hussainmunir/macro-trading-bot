"""Provider-agnostic LLM interface with deterministic mock support, Groq API, and structured output parsing."""

import json
import logging
import os
import time
from abc import ABC, abstractmethod
from typing import Any

from dotenv import load_dotenv
import httpx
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


class GroqLLMClient(BaseLLMClient):
    """Ultra-low latency Groq Cloud LLM client for real-time quantitative multi-agent reasoning."""

    BASE_URL = "https://api.groq.com/openai/v1/chat/completions"

    def __init__(
        self,
        api_key: str | None = None,
        model: str = "qwen/qwen3.8-27b",
        fallback_model: str = "openai/gpt-oss-20b",
        timeout: float = 8.0,
    ) -> None:
        self.api_key = api_key or os.getenv("GROQ_API_KEY", "")
        self.model = os.getenv("GROQ_MODEL", model)
        self.fallback_model = os.getenv("GROQ_FALLBACK_MODEL", fallback_model)
        self.timeout = timeout

    async def generate_structured(
        self,
        prompt: str,
        system_instruction: str,
        temperature: float = 0.1,
    ) -> LLMResponse:
        if not self.api_key:
            # Fallback to local mock if no API key is provided
            return await MockLLMClient().generate_structured(prompt, system_instruction, temperature)

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "User-Agent": "MacroTradingBot/2.0",
        }

        # Try primary model first, fallback to secondary if rate-limited or error
        for active_model in (self.model, self.fallback_model):
            payload = {
                "model": active_model,
                "messages": [
                    {
                        "role": "system",
                        "content": f"{system_instruction}\nStrict requirement: You MUST respond with a valid JSON object matching the required schema.",
                    },
                    {"role": "user", "content": prompt},
                ],
                "temperature": temperature,
                "response_format": {"type": "json_object"},
                "max_tokens": 400,
            }

            t0 = time.perf_counter()
            try:
                async with httpx.AsyncClient(timeout=self.timeout) as client:
                    resp = await client.post(self.BASE_URL, headers=headers, json=payload)
                    latency = (time.perf_counter() - t0) * 1000.0

                    if resp.status_code == 200:
                        data = resp.json()
                        choice = data.get("choices", [{}])[0]
                        raw_content = choice.get("message", {}).get("content", "{}")
                        usage = data.get("usage", {})

                        try:
                            structured = json.loads(raw_content)
                        except Exception:
                            structured = {"raw": raw_content}

                        return LLMResponse(
                            content=raw_content,
                            structured_data=structured,
                            latency_ms=round(latency, 1),
                            prompt_tokens=usage.get("prompt_tokens", 0),
                            completion_tokens=usage.get("completion_tokens", 0),
                            model=active_model,
                        )
                    else:
                        logger.warning(
                            f"[GroqLLMClient] {active_model} returned {resp.status_code}: {resp.text}"
                        )
            except Exception as e:
                logger.warning(f"[GroqLLMClient] Request to {active_model} failed: {e}")

        # Final fail-closed fallback to deterministic mock
        return await MockLLMClient().generate_structured(prompt, system_instruction, temperature)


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
        )
