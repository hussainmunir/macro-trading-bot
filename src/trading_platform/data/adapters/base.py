"""Base asynchronous market data provider with backoff and reconnection logic."""

import asyncio
import logging
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any

from trading_platform.data.contracts import ProviderStatus
from trading_platform.data.health import ProviderHealthMonitor

logger = logging.getLogger(__name__)


class BaseAsyncAdapter(ABC):
    """Abstract base adapter managing connection lifecycle, health reporting, and exponential backoff."""

    def __init__(
        self,
        provider_id: str,
        health_monitor: ProviderHealthMonitor | None = None,
        base_backoff_seconds: float = 1.0,
        max_backoff_seconds: float = 60.0,
    ) -> None:
        self.provider_id = provider_id
        self.health_monitor = health_monitor or ProviderHealthMonitor()
        self.health_monitor.register_provider(provider_id)
        self.base_backoff = base_backoff_seconds
        self.max_backoff = max_backoff_seconds
        self._current_backoff = base_backoff_seconds
        self._status = ProviderStatus.DISCONNECTED
        self._is_running = False
        self._connection_task: asyncio.Task[Any] | None = None

    @property
    def is_connected(self) -> bool:
        return self._status == ProviderStatus.HEALTHY

    def get_status(self) -> ProviderStatus:
        return self._status

    def _set_status(self, status: ProviderStatus) -> None:
        self._status = status
        self.health_monitor.set_status(self.provider_id, status)

    async def start(self) -> None:
        """Start the adapter background connection loop."""
        if self._is_running:
            return
        self._is_running = True
        self._connection_task = asyncio.create_task(self._run_loop())

    async def stop(self) -> None:
        """Gracefully stop adapter and cancel background tasks."""
        self._is_running = False
        if self._connection_task:
            self._connection_task.cancel()
            try:
                await self._connection_task
            except asyncio.CancelledError:
                pass
        self._set_status(ProviderStatus.DISCONNECTED)
        self.health_monitor.record_connection(self.provider_id, connected=False)

    async def _run_loop(self) -> None:
        """Loop that connects, listens, and reconnects with exponential backoff on failure."""
        while self._is_running:
            try:
                self._set_status(ProviderStatus.CONNECTING)
                await self._connect_and_listen()
                # If connection closes normally, reset backoff
                self._current_backoff = self.base_backoff
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.warning(f"[{self.provider_id}] Adapter error: {e}")
                self.health_monitor.record_error(self.provider_id, str(e))
                self.health_monitor.record_connection(self.provider_id, connected=False)
                self._set_status(ProviderStatus.DEGRADED)

                # Wait before reconnecting
                await asyncio.sleep(self._current_backoff)
                self._current_backoff = min(self._current_backoff * 2, self.max_backoff)

    @abstractmethod
    async def _connect_and_listen(self) -> None:
        """Connect to stream, subscribe to feeds, and consume messages until disconnect."""
        ...
