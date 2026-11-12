"""Provider health monitoring, latency tracking, and status metrics."""

import time
from collections import deque
from datetime import UTC, datetime
from typing import Any
from pydantic import BaseModel, Field

from trading_platform.common.models import utc_now
from trading_platform.data.contracts import ProviderStatus


class LatencyMetrics(BaseModel):
    """Percentile latency metrics in milliseconds."""

    p50_ms: float = 0.0
    p95_ms: float = 0.0
    p99_ms: float = 0.0
    min_ms: float = 0.0
    max_ms: float = 0.0
    sample_count: int = 0


class ProviderHealthRecord(BaseModel):
    """Health and performance metrics snapshot for a specific provider."""

    provider_id: str
    status: ProviderStatus
    is_connected: bool
    last_heartbeat_at: datetime | None = None
    last_message_at: datetime | None = None
    message_count: int = 0
    disconnect_count: int = 0
    error_count: int = 0
    stale_count: int = 0
    latency: LatencyMetrics = Field(default_factory=LatencyMetrics)
    last_error: str | None = None
    last_updated_at: datetime = Field(default_factory=utc_now)


class ProviderHealthMonitor:
    """Tracks latency percentiles, error rates, message cadences, and health status."""

    def __init__(self, max_samples: int = 500) -> None:
        self.max_samples = max_samples
        self._providers: dict[str, ProviderHealthRecord] = {}
        self._latency_samples: dict[str, deque[float]] = {}

    def register_provider(self, provider_id: str) -> None:
        """Register a provider for health tracking."""
        if provider_id not in self._providers:
            self._providers[provider_id] = ProviderHealthRecord(
                provider_id=provider_id,
                status=ProviderStatus.DISCONNECTED,
                is_connected=False,
            )
            self._latency_samples[provider_id] = deque(maxlen=self.max_samples)

    def record_connection(self, provider_id: str, connected: bool) -> None:
        """Record connection state change."""
        self.register_provider(provider_id)
        record = self._providers[provider_id]
        record.is_connected = connected
        record.last_updated_at = utc_now()
        if connected:
            record.status = ProviderStatus.HEALTHY
            record.last_heartbeat_at = record.last_updated_at
        else:
            record.status = ProviderStatus.DISCONNECTED
            record.disconnect_count += 1

    def record_message(self, provider_id: str, latency_ms: float | None = None) -> None:
        """Record an incoming message and optional latency sample."""
        self.register_provider(provider_id)
        record = self._providers[provider_id]
        record.message_count += 1
        record.last_message_at = utc_now()
        record.last_heartbeat_at = record.last_message_at
        record.last_updated_at = record.last_message_at

        if record.status in (ProviderStatus.DISCONNECTED, ProviderStatus.CONNECTING):
            record.status = ProviderStatus.HEALTHY
            record.is_connected = True

        if latency_ms is not None and latency_ms >= 0:
            samples = self._latency_samples[provider_id]
            samples.append(latency_ms)
            self._recalculate_latency(provider_id)

    def record_error(self, provider_id: str, error_message: str) -> None:
        """Record an error event."""
        self.register_provider(provider_id)
        record = self._providers[provider_id]
        record.error_count += 1
        record.last_error = error_message
        record.last_updated_at = utc_now()
        record.status = ProviderStatus.DEGRADED

    def record_stale(self, provider_id: str) -> None:
        """Record that a feed was flagged as stale."""
        self.register_provider(provider_id)
        record = self._providers[provider_id]
        record.stale_count += 1
        record.status = ProviderStatus.DEGRADED
        record.last_updated_at = utc_now()

    def set_status(self, provider_id: str, status: ProviderStatus) -> None:
        """Explicitly set provider status."""
        self.register_provider(provider_id)
        self._providers[provider_id].status = status
        self._providers[provider_id].last_updated_at = utc_now()

    def get_health(self, provider_id: str) -> ProviderHealthRecord | None:
        """Return health record for a provider."""
        return self._providers.get(provider_id)

    def get_all_health(self) -> dict[str, ProviderHealthRecord]:
        """Return health records for all registered providers."""
        return self._providers.copy()

    def is_provider_healthy(self, provider_id: str, max_silence_seconds: float = 15.0) -> bool:
        """Verify if provider is connected and receiving recent messages without excessive silence."""
        record = self._providers.get(provider_id)
        if not record or not record.is_connected:
            return False
        if record.status in (ProviderStatus.FAILED, ProviderStatus.DISCONNECTED):
            return False
        if record.last_message_at is not None:
            silence = (utc_now() - record.last_message_at).total_seconds()
            if silence > max_silence_seconds:
                return False
        return True

    def _recalculate_latency(self, provider_id: str) -> None:
        samples = sorted(list(self._latency_samples[provider_id]))
        n = len(samples)
        if n == 0:
            return
        p50 = samples[int(n * 0.50)]
        p95 = samples[min(int(n * 0.95), n - 1)]
        p99 = samples[min(int(n * 0.99), n - 1)]

        self._providers[provider_id].latency = LatencyMetrics(
            p50_ms=round(p50, 2),
            p95_ms=round(p95, 2),
            p99_ms=round(p99, 2),
            min_ms=round(samples[0], 2),
            max_ms=round(samples[-1], 2),
            sample_count=n,
        )
