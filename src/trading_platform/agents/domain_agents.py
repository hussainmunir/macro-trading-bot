"""Domain-specialized market scanning agents.

Separates market scanning, strategy selection, conviction calibration, and
execution priority into two independent domain agents:
1. MetalsCommodityScoutAgent:
   - Domain: Gold (XAU-USD), Silver (XAG-SILVER), Copper (HG-COPPER), Crude (WTI-CRUDE),
     and any non-crypto macro/forex instruments.
   - Strategies: Mean-reversion range snapbacks, VWAP/Bollinger extensions,
     Value Area rejections, SMC liquidity sweeps & FVGs, MTF exhaustion/springs,
     dynamic trend pullbacks, and clean breakouts.
   - Focus: Prioritizes Gold & Silver on weekdays and applies calibrated metals
     thresholds so the bot captures high-probability commodity setups.

2. CryptoQuantScoutAgent:
   - Domain: Crypto spot pairs (*-USDT).
   - Strategies: Microstructure CVD absorption, liquidity sweep reversals,
     order-block retests, range boundary snapbacks, TTM/Bollinger volatility
     squeezes, and MTF exhaustion traps. Explicitly excludes noisy 1m/5m retail
     breakout/trend-chasing setups (OpeningRangeBreakout, TrendContinuation,
     MACDMomentumAcceleration) that historically suffer whipsaws in crypto.
   - Focus: Enforces stricter conviction hurdles (+4%) and lower capital priority
     than Gold/Silver.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

METALS_PRIORITY_SYMBOLS: frozenset[str] = frozenset({"XAU-USD", "XAG-SILVER"})
COMMODITY_SYMBOLS: frozenset[str] = frozenset({"XAU-USD", "XAG-SILVER", "HG-COPPER", "WTI-CRUDE"})


@dataclass
class DomainAgentStats:
    """Live telemetry counters for a domain scanning agent."""

    scans_total: int = 0
    signals_triggered: int = 0
    trades_opened: int = 0
    last_instrument: str | None = None
    last_setup: str | None = None
    last_signal_at: str | None = None
    active_symbols: list[str] = field(default_factory=list)


class BaseDomainAgent:
    """Base interface for a domain-specific market scanning agent."""

    agent_id: str = "base_scout"
    display_name: str = "Base Scout"
    domain_name: str = "GENERAL"
    description: str = ""
    strategy_summary: str = ""

    # If non-empty, only setups matching one of these prefixes are allowed.
    allowed_setup_prefixes: tuple[str, ...] = ()
    # Setups matching any of these prefixes are explicitly blocked in this domain.
    excluded_setup_prefixes: tuple[str, ...] = ()

    def __init__(self) -> None:
        self.stats = DomainAgentStats()

    def handles(self, instrument_id: str, market_type: str | None = None) -> bool:
        raise NotImplementedError

    def allows_setup(self, setup_name: str) -> bool:
        """Return True if this setup is permitted by this domain agent's strategy profile."""
        if not setup_name or setup_name == "None":
            return False
        if self.excluded_setup_prefixes and any(setup_name.startswith(p) for p in self.excluded_setup_prefixes):
            return False
        if self.allowed_setup_prefixes:
            return any(setup_name.startswith(p) for p in self.allowed_setup_prefixes)
        return True

    def filter_candidates(self, candidates: list[Any]) -> list[Any]:
        """Filter EntrySignal candidates to those suited for this domain."""
        return [c for c in candidates if self.allows_setup(getattr(c, "setup_name", ""))]

    def priority_tier(self, instrument_id: str, weekday_metals_focus: bool = True, is_weekday: bool = True) -> int:
        """Execution priority tier (higher runs first in autonomous cycle)."""
        return 0

    def conviction_hurdle_delta(self, instrument_id: str, weekday_metals_focus: bool = True, is_weekday: bool = True) -> float:
        """Adjustment (in percentage points) to required certainty_pct."""
        return 0.0

    def conviction_boost(self, instrument_id: str, regime: str) -> float:
        """Domain-specific conviction boost (on 0-5 scale) applied to consensus."""
        return 0.0

    def record_scan(self, instrument_id: str, triggered: bool, setup_name: str | None = None) -> None:
        self.stats.scans_total += 1
        self.stats.last_instrument = instrument_id
        if instrument_id not in self.stats.active_symbols:
            self.stats.active_symbols = (self.stats.active_symbols + [instrument_id])[-20:]
        if triggered and setup_name and setup_name != "None":
            self.stats.signals_triggered += 1
            self.stats.last_setup = setup_name
            self.stats.last_signal_at = datetime.now(UTC).isoformat()

    def record_trade_opened(self, instrument_id: str, setup_name: str) -> None:
        self.stats.trades_opened += 1
        self.stats.last_instrument = instrument_id
        self.stats.last_setup = setup_name
        self.stats.last_signal_at = datetime.now(UTC).isoformat()

    def to_status_dict(self) -> dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "display_name": self.display_name,
            "domain": self.domain_name,
            "description": self.description,
            "strategy_summary": self.strategy_summary,
            "excluded_setups": list(self.excluded_setup_prefixes),
            "scans_total": self.stats.scans_total,
            "signals_triggered": self.stats.signals_triggered,
            "trades_opened": self.stats.trades_opened,
            "last_instrument": self.stats.last_instrument,
            "last_setup": self.stats.last_setup,
            "last_signal_at": self.stats.last_signal_at,
            "active_symbols": list(self.stats.active_symbols),
        }


class MetalsCommodityScoutAgent(BaseDomainAgent):
    """Specialized agent for Gold, Silver, Commodities, and Macro/FX markets."""

    agent_id = "metals_commodity_scout"
    display_name = "Metals & Commodities Agent"
    domain_name = "METALS_COMMODITIES"
    description = (
        "Dedicated commodity & macro scanner prioritizing Gold (XAU-USD) and Silver (XAG-SILVER) "
        "with session mean-reversion, liquidity sweeps, and MTF exhaustion strategies."
    )
    strategy_summary = (
        "Range Snapback, Bollinger/VWAP Reversion, Value Area Rejection, Trend Pullback, "
        "MTF Exhaustion/Springs, SMC Sweeps & Breakouts"
    )
    # Metals/commodities respond well to all structural & mean-reversion setups
    allowed_setup_prefixes = ()
    excluded_setup_prefixes = ()

    def handles(self, instrument_id: str, market_type: str | None = None) -> bool:
        if instrument_id in COMMODITY_SYMBOLS:
            return True
        if market_type and "CRYPTO" not in str(market_type).upper():
            return True
        return not instrument_id.endswith("-USDT")

    def priority_tier(self, instrument_id: str, weekday_metals_focus: bool = True, is_weekday: bool = True) -> int:
        if instrument_id in METALS_PRIORITY_SYMBOLS:
            return 2 if (is_weekday and weekday_metals_focus) else 1
        if instrument_id in COMMODITY_SYMBOLS:
            return 1
        return 1

    def conviction_hurdle_delta(self, instrument_id: str, weekday_metals_focus: bool = True, is_weekday: bool = True) -> float:
        # Relax Gold/Silver hurdle slightly on weekdays to prioritize capturing clean commodity setups
        if instrument_id in METALS_PRIORITY_SYMBOLS and is_weekday and weekday_metals_focus:
            return -3.0
        return 0.0

    def conviction_boost(self, instrument_id: str, regime: str) -> float:
        if instrument_id in METALS_PRIORITY_SYMBOLS and regime != "HIGH_TURBULENCE":
            return 0.25
        return 0.10 if regime != "HIGH_TURBULENCE" else 0.0


class CryptoQuantScoutAgent(BaseDomainAgent):
    """Specialized agent for Crypto Spot pairs with stricter whipsaw filtering."""

    agent_id = "crypto_quant_scout"
    display_name = "Crypto Quant Agent"
    domain_name = "CRYPTO_SPOT"
    description = (
        "Dedicated crypto scanner focused on orderflow absorption (CVD), liquidity sweeps, "
        "volatility squeezes, and MTF traps while filtering out noisy retail breakouts."
    )
    strategy_summary = (
        "CVD Absorption, Liquidity Sweep Reversal, Order Block Retest, Range Snapback, "
        "TTM/Bollinger Squeeze, MTF Traps (+4% Conviction Hurdle)"
    )
    # Exclude noisy 1m/5m retail trend-chasing & breakout setups that whipsaw in crypto
    excluded_setup_prefixes = (
        "OpeningRangeBreakout",
        "BearishBreakdown",
        "TrendContinuation",
        "BearishTrendContinuation",
        "MACDMomentumAcceleration",
    )

    def handles(self, instrument_id: str, market_type: str | None = None) -> bool:
        if instrument_id in COMMODITY_SYMBOLS:
            return False
        if market_type and "CRYPTO" in str(market_type).upper():
            return True
        return instrument_id.endswith("-USDT")

    def priority_tier(self, instrument_id: str, weekday_metals_focus: bool = True, is_weekday: bool = True) -> int:
        return 0

    def conviction_hurdle_delta(self, instrument_id: str, weekday_metals_focus: bool = True, is_weekday: bool = True) -> float:
        # Require higher conviction (+4%) before deploying capital into crypto
        return 4.0

    def conviction_boost(self, instrument_id: str, regime: str) -> float:
        return 0.0


# Module-level singleton instances used by the autonomous scanner and UI telemetry
metals_commodity_agent = MetalsCommodityScoutAgent()
crypto_quant_agent = CryptoQuantScoutAgent()


def route_instrument_to_agent(instrument_id: str, market_type: str | None = None) -> BaseDomainAgent:
    """Route an instrument to its dedicated domain scanning agent."""
    if metals_commodity_agent.handles(instrument_id, market_type):
        return metals_commodity_agent
    return crypto_quant_agent


def get_domain_agents_status() -> dict[str, Any]:
    """Return live telemetry and strategy profiles for both domain agents."""
    return {
        "metals_agent": metals_commodity_agent.to_status_dict(),
        "crypto_agent": crypto_quant_agent.to_status_dict(),
    }
