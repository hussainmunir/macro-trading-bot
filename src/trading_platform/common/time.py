"""UTC Clock abstraction for deterministic time-travel and replay."""

from abc import ABC, abstractmethod
from datetime import UTC, datetime


class Clock(ABC):
    """Abstract clock interface."""

    @abstractmethod
    def now(self) -> datetime:
        """Return the current time in UTC."""
        ...


class SystemClock(Clock):
    """Real system clock returning current UTC time."""

    def now(self) -> datetime:
        return datetime.now(UTC)


class SimulatedClock(Clock):
    """Controllable clock for historical replay, backtesting, and testing."""

    def __init__(self, initial_time: datetime | None = None) -> None:
        if initial_time is not None and initial_time.tzinfo is None:
            initial_time = initial_time.replace(tzinfo=UTC)
        self._current_time: datetime = initial_time or datetime.now(UTC)

    def now(self) -> datetime:
        return self._current_time

    def set_time(self, new_time: datetime) -> None:
        if new_time.tzinfo is None:
            new_time = new_time.replace(tzinfo=UTC)
        self._current_time = new_time

    def advance_seconds(self, seconds: float) -> None:
        from datetime import timedelta

        self._current_time += timedelta(seconds=seconds)
