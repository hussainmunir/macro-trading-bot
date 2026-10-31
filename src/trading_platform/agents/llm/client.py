"""Provider-agnostic LLM interface with deterministic mock support and structured output parsing."""

from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel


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
