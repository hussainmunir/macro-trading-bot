"""Deterministic UTC trading-session calendar for paper trading gates."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

from trading_platform.common.models import MarketType

NYSE_HOLIDAYS: frozenset[date] = frozenset(
    date.fromisoformat(d)
    for d in (
        "2025-01-01", "2025-01-09", "2025-01-20", "2025-02-17", "2025-04-18", "2025-05-26",
        "2025-06-19", "2025-07-04", "2025-09-01", "2025-11-27", "2025-12-25",
        "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19",
        "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
        "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18",
        "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
    )
)

OPEN_BUFFER_MINUTES = 5
_CRYPTO_HINTS = ("BTC", "ETH", "SOL", "XRP", "DOGE", "USDT", "PERP", "CRYPTO")


def _nth_sunday(year: int, month: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(6 - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def is_us_dst(now: datetime) -> bool:
    """US DST approx in UTC: 2nd Sun Mar 07:00 UTC -> 1st Sun Nov 06:00 UTC."""
    start = datetime.combine(_nth_sunday(now.year, 3, 2), time(7), tzinfo=UTC)
    end = datetime.combine(_nth_sunday(now.year, 11, 1), time(6), tzinfo=UTC)
    return start <= now < end


def _norm(now: datetime | None) -> datetime:
    if now is None:
        return datetime.now(UTC)
    if now.tzinfo is None:
        return now.replace(tzinfo=UTC)
    return now.astimezone(UTC)


def _equity(now: datetime) -> dict[str, Any]:
    if now.weekday() >= 5:
        return {"open": False, "reason": "equity_weekend"}
    if now.date() in NYSE_HOLIDAYS:
        return {"open": False, "reason": "nyse_holiday"}
    open_h, close_h = (13, 20) if is_us_dst(now) else (14, 21)
    o = now.replace(hour=open_h, minute=30, second=0, microsecond=0)
    c = now.replace(hour=close_h, minute=0, second=0, microsecond=0)
    if now < o or now >= c:
        return {"open": False, "reason": "equity_outside_rth"}
    if now < o + timedelta(minutes=OPEN_BUFFER_MINUTES):
        return {"open": False, "reason": "equity_opening_buffer"}
    return {"open": True, "reason": "equity_rth"}


def _weekly(now: datetime, open_hour: int, close_hour: int, prefix: str) -> dict[str, Any] | None:
    """Closed Fri>=close_hour, Sat, Sun<open_hour. Returns None if inside weekly window."""
    wd, h = now.weekday(), now.hour
    if (wd == 4 and h >= close_hour) or wd == 5 or (wd == 6 and h < open_hour):
        return {"open": False, "reason": f"{prefix}_weekend"}
    return None


def _fx(now: datetime) -> dict[str, Any]:
    dst = is_us_dst(now)
    closed = _weekly(now, 21 if dst else 22, 21, "fx")
    return closed or {"open": True, "reason": "fx_open"}


def _futures(now: datetime) -> dict[str, Any]:
    dst = is_us_dst(now)
    brk = 21 if dst else 22
    if (now.month, now.day) in ((12, 25), (1, 1)):
        return {"open": False, "reason": "cme_holiday"}
    closed = _weekly(now, brk + 1, brk, "cme")
    if closed:
        return closed
    if now.hour == brk:
        return {"open": False, "reason": "cme_maintenance_break"}
    return {"open": True, "reason": "cme_globex_open"}


def session_status(
    market_type: MarketType, instrument_id: str, now: datetime | None = None
) -> dict[str, Any]:
    ts = _norm(now)
    mt = MarketType(market_type)
    if mt == MarketType.CRYPTO_SPOT or any(k in instrument_id.upper() for k in _CRYPTO_HINTS):
        return {"open": True, "reason": "crypto_24_7"}
    if mt == MarketType.EQUITY:
        return _equity(ts)
    if mt == MarketType.FX:
        return _fx(ts)
    if mt == MarketType.FUTURES:
        return _futures(ts)
    return {"open": False, "reason": "unknown_market"}


def is_market_open(market_type: MarketType, instrument_id: str, now: datetime | None = None) -> bool:
    return bool(session_status(market_type, instrument_id, now)["open"])
