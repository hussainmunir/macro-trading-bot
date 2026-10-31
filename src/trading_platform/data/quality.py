"""Market data quality validator enforcing deterministic safety rules."""

import math
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from trading_platform.common.models import MarketEvent, QualityStatus


class DataQualityReport(BaseModel):
    """Result of a data quality assessment over a stream or window of events."""

    status: QualityStatus
    total_events: int = 0
    valid_events: int = 0
    duplicate_count: int = 0
    out_of_order_count: int = 0
    gap_count: int = 0
    invalid_value_count: int = 0
    max_age_ms: float = 0.0
    issues: list[str] = Field(default_factory=list)


class DataQualityValidator:
    """Validates market data events against time, continuity, and value integrity."""

    def __init__(
        self,
        max_age_ms: int = 5000,
        expected_interval_seconds: float | None = 60.0,
    ) -> None:
        self.max_age_ms = max_age_ms
        self.expected_interval_seconds = expected_interval_seconds
        self._seen_event_ids: set[str] = set()
        self._last_event_time: datetime | None = None

    def reset(self) -> None:
        self._seen_event_ids.clear()
        self._last_event_time = None

    def validate_event(self, event: MarketEvent, current_time: datetime | None = None) -> list[str]:
        """Validate a single MarketEvent and return a list of issue descriptions."""
        issues: list[str] = []

        # 1. Duplicate check
        if event.event_id in self._seen_event_ids:
            issues.append(f"Duplicate event_id detected: {event.event_id}")
        else:
            self._seen_event_ids.add(event.event_id)

        # 2. Timestamp timezone check
        if event.event_time.tzinfo is None:
            issues.append(f"Event {event.event_id} missing timezone info in event_time.")

        # 3. Monotonic / out-of-order check
        if self._last_event_time is not None:
            if event.event_time < self._last_event_time:
                issues.append(
                    f"Out of order event: {event.event_time} < previous {self._last_event_time}"
                )
            elif self.expected_interval_seconds is not None:
                delta = (event.event_time - self._last_event_time).total_seconds()
                # Check for gap (e.g. missed more than 1 interval)
                if delta > (self.expected_interval_seconds * 1.5):
                    exp = self.expected_interval_seconds
                    issues.append(f"Data gap detected: {delta:.1f}s elapsed, expected {exp:.1f}s")

        self._last_event_time = event.event_time

        # 4. Freshness check against current clock
        if current_time is not None:
            if current_time.tzinfo is None:
                current_time = current_time.replace(tzinfo=UTC)
            age_ms = (current_time - event.event_time).total_seconds() * 1000.0
            if age_ms > self.max_age_ms:
                issues.append(f"Stale event: age {age_ms:.1f}ms exceeds max {self.max_age_ms}ms")

        # 5. Payload value integrity (check for NaN, Inf, non-positive prices)
        issues.extend(self._validate_payload(event.payload, event.event_id))

        return issues

    def _validate_payload(self, payload: dict[str, Any], event_id: str) -> list[str]:
        issues: list[str] = []
        for k, v in payload.items():
            if isinstance(v, (int, float)):
                if math.isnan(v) or math.isinf(v):
                    issues.append(f"Event {event_id} payload '{k}' is non-finite: {v}")
                elif k in ("open", "high", "low", "close", "price", "bid", "ask") and v <= 0:
                    issues.append(f"Event {event_id} price field '{k}' is non-positive: {v}")
                elif k in ("volume", "size", "quantity") and v < 0:
                    issues.append(f"Event {event_id} quantity field '{k}' is negative: {v}")
        return issues

    def validate_stream(
        self,
        events: list[MarketEvent],
        as_of_time: datetime | None = None,
    ) -> DataQualityReport:
        """Validate a collection/window of events and produce a summary report."""
        self.reset()
        report = DataQualityReport(
            status=QualityStatus.VALID,
            total_events=len(events),
        )

        for ev in events:
            ev_issues = self.validate_event(ev, current_time=as_of_time)
            if ev_issues:
                report.issues.extend(ev_issues)
                for issue in ev_issues:
                    if "Duplicate" in issue:
                        report.duplicate_count += 1
                    elif "Out of order" in issue:
                        report.out_of_order_count += 1
                    elif "Data gap" in issue:
                        report.gap_count += 1
                    elif "non-finite" in issue or "non-positive" in issue or "negative" in issue:
                        report.invalid_value_count += 1
            else:
                report.valid_events += 1

        if report.issues:
            # If critical errors (duplicate, out of order, invalid numbers), mark INVALID
            if (
                report.duplicate_count > 0
                or report.out_of_order_count > 0
                or report.invalid_value_count > 0
            ):
                report.status = QualityStatus.INVALID
            else:
                report.status = QualityStatus.WARNING

        return report
