"""Common domain exceptions."""


class TradingPlatformError(Exception):
    """Base exception for all trading platform errors."""


class ConfigurationError(TradingPlatformError):
    """Raised when configuration is invalid or missing required parameters."""


class DataQualityError(TradingPlatformError):
    """Raised when market data fails validation gates (stale, gap, duplicates, invalid values)."""


class RiskViolationError(TradingPlatformError):
    """Raised when a proposed trade fails deterministic risk rules."""


class ExecutionError(TradingPlatformError):
    """Raised when an order transition or execution fails."""


class ReconciliationError(TradingPlatformError):
    """Raised when internal state mismatches venue state."""
