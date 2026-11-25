from datetime import UTC, datetime

from trading_platform.common.models import MarketType
from trading_platform.risk.session_calendar import is_market_open, is_us_dst, session_status


def dt(*a: int) -> datetime:
    return datetime(*a, tzinfo=UTC)


def test_crypto_always_open() -> None:
    assert is_market_open(MarketType.CRYPTO_SPOT, "BTC-USD", dt(2026, 12, 26, 3))
    assert is_market_open(MarketType.FUTURES, "BTCUSDT-PERP", dt(2026, 11, 14, 12))


def test_equity_rth_dst_and_standard() -> None:
    # Wed 2026-07-15 (DST): 13:30-20:00 UTC, 5 min opening buffer
    assert not is_market_open(MarketType.EQUITY, "AAPL", dt(2026, 7, 15, 13, 32))
    assert session_status(MarketType.EQUITY, "AAPL", dt(2026, 7, 15, 13, 32))["reason"] == "equity_opening_buffer"
    assert is_market_open(MarketType.EQUITY, "AAPL", dt(2026, 7, 15, 13, 36))
    assert not is_market_open(MarketType.EQUITY, "AAPL", dt(2026, 7, 15, 20, 0))
    # Wed 2026-12-16 (standard): 14:30-21:00
    assert not is_market_open(MarketType.EQUITY, "SPY", dt(2026, 12, 16, 14, 0))
    assert is_market_open(MarketType.EQUITY, "SPY", dt(2026, 12, 16, 20, 30))


def test_equity_weekend_and_holiday() -> None:
    assert not is_market_open(MarketType.EQUITY, "NVDA", dt(2026, 11, 14, 16))  # Saturday
    status = session_status(MarketType.EQUITY, "NVDA", dt(2026, 11, 26, 16))  # Thanksgiving
    assert status == {"open": False, "reason": "nyse_holiday"}


def test_dst_boundaries() -> None:
    assert not is_us_dst(dt(2026, 3, 8, 6, 59))
    assert is_us_dst(dt(2026, 3, 8, 7, 0))
    assert is_us_dst(dt(2026, 11, 1, 5, 59))
    assert not is_us_dst(dt(2026, 11, 1, 6, 0))
    # Mon 2026-03-09 is DST -> 13:40 open
    assert is_market_open(MarketType.EQUITY, "AAPL", dt(2026, 3, 9, 13, 40))
    # Fri 2026-03-06 is standard -> 13:40 closed
    assert not is_market_open(MarketType.EQUITY, "AAPL", dt(2026, 3, 6, 13, 40))


def test_fx_week() -> None:
    assert is_market_open(MarketType.FX, "EURUSD", dt(2026, 11, 13, 20, 59))
    assert not is_market_open(MarketType.FX, "EURUSD", dt(2026, 11, 13, 21, 0))
    assert not is_market_open(MarketType.FX, "EURUSD", dt(2026, 11, 14, 12))
    assert not is_market_open(MarketType.FX, "EURUSD", dt(2026, 11, 15, 21, 30))  # standard: opens 22:00
    assert is_market_open(MarketType.FX, "EURUSD", dt(2026, 11, 15, 22, 0))
    assert is_market_open(MarketType.FX, "EURUSD", dt(2026, 7, 12, 21, 0))  # DST: opens 21:00


def test_cme_break_weekend_holiday() -> None:
    # DST: break 21:00-22:00
    assert not is_market_open(MarketType.FUTURES, "XAU", dt(2026, 7, 15, 21, 30))
    assert is_market_open(MarketType.FUTURES, "XAU", dt(2026, 7, 15, 22, 0))
    # Standard: break 22:00-23:00
    s = session_status(MarketType.FUTURES, "WTI", dt(2026, 12, 16, 22, 15))
    assert s["reason"] == "cme_maintenance_break"
    assert is_market_open(MarketType.FUTURES, "WTI", dt(2026, 12, 16, 21, 30))
    # weekend: Sun open 23:00 in standard time
    assert not is_market_open(MarketType.FUTURES, "HG", dt(2026, 11, 15, 22, 30))
    assert is_market_open(MarketType.FUTURES, "HG", dt(2026, 11, 15, 23, 0))
    assert not is_market_open(MarketType.FUTURES, "XAG", dt(2026, 11, 13, 22, 0))
    assert not is_market_open(MarketType.FUTURES, "XAU", dt(2026, 12, 25, 15))
