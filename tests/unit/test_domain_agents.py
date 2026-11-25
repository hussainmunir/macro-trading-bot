"""Unit tests for domain-specialized scanning agents (Metals vs. Crypto)."""

from trading_platform.agents.domain_agents import (
    CryptoQuantScoutAgent,
    MetalsCommodityScoutAgent,
    get_domain_agents_status,
    route_instrument_to_agent,
)
from trading_platform.agents.skills_adapter import EntrySignal, evaluate_entry_timing


def test_routing_metals_vs_crypto():
    xau_agent = route_instrument_to_agent("XAU-USD", "futures")
    xag_agent = route_instrument_to_agent("XAG-SILVER", "futures")
    btc_agent = route_instrument_to_agent("BTC-USDT", "crypto_spot")
    sol_agent = route_instrument_to_agent("SOL-USDT", "crypto_spot")

    assert isinstance(xau_agent, MetalsCommodityScoutAgent)
    assert isinstance(xag_agent, MetalsCommodityScoutAgent)
    assert isinstance(btc_agent, CryptoQuantScoutAgent)
    assert isinstance(sol_agent, CryptoQuantScoutAgent)


def test_priority_and_conviction_hurdle_calibration():
    metals = MetalsCommodityScoutAgent()
    crypto = CryptoQuantScoutAgent()

    # Weekday Gold/Silver priority tier > Crypto tier
    assert metals.priority_tier("XAU-USD", weekday_metals_focus=True, is_weekday=True) == 2
    assert metals.priority_tier("XAG-SILVER", weekday_metals_focus=True, is_weekday=True) == 2
    assert crypto.priority_tier("BTC-USDT", weekday_metals_focus=True, is_weekday=True) == 0

    # Hurdle deltas: Gold/Silver relaxed (-3%), Crypto stricter (+4%)
    assert metals.conviction_hurdle_delta("XAU-USD", weekday_metals_focus=True, is_weekday=True) == -3.0
    assert crypto.conviction_hurdle_delta("BTC-USDT", weekday_metals_focus=True, is_weekday=True) == 4.0

    # Gold/Silver gets +0.25 conviction boost in non-turbulent regime
    assert metals.conviction_boost("XAU-USD", "MEAN_REVERSION_RANGE") == 0.25
    assert metals.conviction_boost("XAU-USD", "HIGH_TURBULENCE") == 0.0
    assert crypto.conviction_boost("BTC-USDT", "MEAN_REVERSION_RANGE") == 0.0


def test_strategy_filtering_per_domain():
    metals = MetalsCommodityScoutAgent()
    crypto = CryptoQuantScoutAgent()

    # Crypto blocks noisy retail breakout/trend-chasing setups
    assert crypto.allows_setup("OpeningRangeBreakout") is False
    assert crypto.allows_setup("BearishBreakdown") is False
    assert crypto.allows_setup("TrendContinuation") is False
    assert crypto.allows_setup("MACDMomentumAccelerationLong") is False

    # Crypto allows orderflow & mean-reversion/squeeze setups
    assert crypto.allows_setup("CVDAbsorptionLong") is True
    assert crypto.allows_setup("RangeBoundarySnapbackLong") is True
    assert crypto.allows_setup("LiquiditySweepReversalLong") is True
    assert crypto.allows_setup("TTMSqueezeLong") is True
    assert crypto.allows_setup("Pattern_MorningStarReversalLong") is True

    # Metals allows all setups
    assert metals.allows_setup("OpeningRangeBreakout") is True
    assert metals.allows_setup("RangeBoundarySnapbackLong") is True
    assert metals.allows_setup("TrendPullbackLong") is True

    # filter_candidates preserves only domain-appropriate signals
    raw = [
        EntrySignal(True, "OpeningRangeBreakout", 100.0, "ORB", "LONG"),
        EntrySignal(True, "CVDAbsorptionLong", 100.0, "CVD", "LONG"),
    ]
    crypto_filtered = crypto.filter_candidates(raw)
    assert [s.setup_name for s in crypto_filtered] == ["CVDAbsorptionLong"]
    metals_filtered = metals.filter_candidates(raw)
    assert [s.setup_name for s in metals_filtered] == ["OpeningRangeBreakout", "CVDAbsorptionLong"]


def test_evaluate_entry_timing_respects_domain_agent():
    crypto = CryptoQuantScoutAgent()
    metals = MetalsCommodityScoutAgent()

    # Indicators that would trigger OpeningRangeBreakout in BULLISH_TREND
    ind = {
        "sma_9": 105.0,
        "sma_21": 100.0,
        "rsi_14": 58.0,
        "vwap": 102.0,
        "atr_14": 1.0,
        "macd_hist": 0.5,
        "adx_14": 30.0,
    }
    sig_metals = evaluate_entry_timing(
        instrument_id="XAU-USD",
        current_price=106.0,
        indicators=ind,
        opening_range_high=105.0,
        opening_range_low=101.0,
        regime="BULLISH_TREND",
        ignore_policy=True,
        domain_agent=metals,
    )
    assert sig_metals.triggered is True
    assert sig_metals.setup_name in (
        "MACDMomentumAccelerationLong",
        "OpeningRangeBreakout",
        "TrendContinuation",
    )

    sig_crypto = evaluate_entry_timing(
        instrument_id="BTC-USDT",
        current_price=106.0,
        indicators=ind,
        opening_range_high=105.0,
        opening_range_low=101.0,
        regime="BULLISH_TREND",
        ignore_policy=True,
        domain_agent=crypto,
    )
    # OpeningRangeBreakout / MACDMomentumAccelerationLong / TrendContinuation are all blocked in crypto
    assert sig_crypto.setup_name not in (
        "OpeningRangeBreakout",
        "MACDMomentumAccelerationLong",
        "TrendContinuation",
    )


def test_domain_agents_status_payload():
    status = get_domain_agents_status()
    assert "metals_agent" in status
    assert "crypto_agent" in status
    assert status["metals_agent"]["domain"] == "METALS_COMMODITIES"
    assert status["crypto_agent"]["domain"] == "CRYPTO_SPOT"
