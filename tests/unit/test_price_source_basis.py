"""One instrument, one price basis: a provider switch must not look like a price move."""
from __future__ import annotations

import trading_platform.api.server as srv


def _reset(monkeypatch):
    monkeypatch.setattr(srv, "_price_anchor", {})
    monkeypatch.setattr(srv, "_price_basis", {})


def test_provider_switch_is_rebased_not_read_as_a_move(monkeypatch):
    """The 2026-11-16 copper case: spot 6.11 (gold-api), then one Yahoo futures tick at 5.99."""
    _reset(monkeypatch)
    assert srv._rebase_to_anchor("HG-COPPER", 6.110, "gold_api") == 6.110
    assert srv._rebase_to_anchor("HG-COPPER", 6.112, "gold_api_cached") == 6.112
    switched = srv._rebase_to_anchor("HG-COPPER", 5.990, "yahoo_delayed")
    assert abs(switched - 6.112) < 1e-9          # no phantom 2% move (the take-profit was at 6.016)
    moved = srv._rebase_to_anchor("HG-COPPER", 5.990 * 1.01, "yahoo")
    assert abs(moved - 6.112 * 1.01) < 1e-9      # a real +1% move on the stand-in provider is followed
    assert srv._rebase_to_anchor("HG-COPPER", 6.150, "gold_api") == 6.150  # anchor provider is back
    assert srv._price_basis == {}                # basis is re-measured on the next switch


def test_far_off_provider_is_rejected_and_crypto_is_untouched(monkeypatch):
    _reset(monkeypatch)
    assert srv._rebase_to_anchor("XAU-USD", 4000.0, "binance_fapi") == 4000.0
    assert srv._rebase_to_anchor("XAU-USD", 3000.0, "yahoo") is None   # 33% away: a bad feed, not a basis
    assert srv._rebase_to_anchor("BTC-USDT", 65000.0, "binance_rest") == 65000.0
    assert srv._rebase_to_anchor("BTC-USDT", 65100.0, "binance_vision") == 65100.0
    assert "BTC-USDT" not in srv._price_anchor
