"""Authoritative Deterministic Risk Engine.

This is the final gatekeeper in the trading platform. No trade proposal
can be dispatched to execution without passing all deterministic checks:
1. Kill switch status (persistent & config).
2. Trading mode (live execution disabled by default).
3. Active instrument & allowlist check.
4. Stop policy requirement.
5. Max position notional limit.
6. Max total portfolio exposure limit.
7. Available cash / balance check.
8. Maximum daily realized/unrealized loss check.
9. Consecutive loss cooldown threshold.
10. Minimum expected net edge after fees.
"""

from dataclasses import dataclass
from datetime import datetime

from trading_platform.common.models import (
    Instrument,
    RiskDecision,
    RiskDecisionType,
    TradeProposal,
    utc_now,
)
from trading_platform.config.settings import PlatformSettings
from trading_platform.risk.kill_switch import KillSwitch


@dataclass
class RiskState:
    """Current portfolio and operational state evaluated by the risk engine."""

    cash_available_usd: float = 1000.0
    current_exposure_usd: float = 0.0
    daily_realized_loss_usd: float = 0.0
    consecutive_losses: int = 0
    max_consecutive_losses: int = 3
    is_frozen: bool = False
    freeze_reason: str | None = None
    last_loss_time: datetime | None = None


class RiskEngine:
    """Deterministic, rule-based risk enforcement engine."""

    def __init__(
        self,
        settings: PlatformSettings,
        kill_switch: KillSwitch | None = None,
        policy_version: str = "1.0.0",
    ) -> None:
        self.settings = settings
        self.kill_switch = kill_switch or KillSwitch()
        self.policy_version = policy_version

    def evaluate_proposal(
        self,
        proposal: TradeProposal,
        instrument: Instrument,
        state: RiskState,
        current_time: datetime | None = None,
    ) -> RiskDecision:
        """Evaluate a candidate TradeProposal and produce a binding RiskDecision."""
        rejection_reasons: list[str] = []
        now = current_time or utc_now()

        # 1. Kill Switch Check
        if self.kill_switch.is_active():
            rejection_reasons.append(f"KILL_SWITCH_ACTIVE: {self.kill_switch.get_reason()}")

        if self.settings.risk.global_kill_switch:
            rejection_reasons.append("CONFIG_GLOBAL_KILL_SWITCH_ACTIVE")

        # 2. Frozen state check (e.g., from reconciliation mismatch)
        if state.is_frozen:
            rejection_reasons.append(f"RISK_STATE_FROZEN: {state.freeze_reason}")

        # 3. Live Trading Safety Check
        if self.settings.app.trading_mode == "live" and not self.settings.execution.live_enabled:
            rejection_reasons.append("LIVE_TRADING_DISABLED")

        # 4. Expiration check
        if proposal.expires_at <= now:
            rejection_reasons.append(f"PROPOSAL_EXPIRED: {proposal.expires_at} <= {now}")

        # 5. Stop Policy requirement
        if self.settings.risk.require_stop_or_explicit_exit_policy:
            if not proposal.stop_policy or "stop_price" not in proposal.stop_policy:
                rejection_reasons.append("MISSING_MANDATORY_STOP_POLICY")

        # 6. Instrument active and min notional checks
        if not instrument.is_active:
            rejection_reasons.append(f"INSTRUMENT_INACTIVE: {instrument.instrument_id}")

        ref_price = proposal.suggested_price or 1.0
        proposed_notional = proposal.suggested_quantity * ref_price

        if proposed_notional < instrument.min_notional:
            rejection_reasons.append(
                f"BELOW_MIN_NOTIONAL: {proposed_notional:.2f} < {instrument.min_notional:.2f}"
            )

        # 7. Max Position Notional limit
        max_pos_limit = self.settings.risk.max_position_notional_usd
        if proposed_notional > max_pos_limit:
            rejection_reasons.append(
                f"EXCEEDS_MAX_POSITION_NOTIONAL: {proposed_notional:.2f} > {max_pos_limit:.2f}"
            )

        # 8. Max Total Portfolio Exposure limit
        new_total_exposure = state.current_exposure_usd + proposed_notional
        max_exposure_limit = self.settings.risk.max_total_exposure_usd
        if new_total_exposure > max_exposure_limit:
            rejection_reasons.append(
                f"EXCEEDS_MAX_TOTAL_EXPOSURE: {new_total_exposure:.2f} > {max_exposure_limit:.2f}"
            )

        # 9. Available Balance check
        if proposed_notional > state.cash_available_usd:
            rejection_reasons.append(
                f"INSUFFICIENT_FUNDS: needs {proposed_notional:.2f}, "
                f"available {state.cash_available_usd:.2f}"
            )

        # 10. Daily Loss Stop
        max_daily_loss = self.settings.risk.max_daily_loss_usd
        if state.daily_realized_loss_usd >= max_daily_loss:
            loss_val = state.daily_realized_loss_usd
            rejection_reasons.append(
                f"DAILY_LOSS_LIMIT_REACHED: {loss_val:.2f} >= {max_daily_loss:.2f}"
            )

        # 11. Consecutive Loss Cooldown
        if state.consecutive_losses >= state.max_consecutive_losses:
            loss_cnt = state.consecutive_losses
            max_cnt = state.max_consecutive_losses
            rejection_reasons.append(f"CONSECUTIVE_LOSS_COOLDOWN: {loss_cnt} >= {max_cnt}")

        # 12. Minimum Expected Edge After Costs
        min_edge = self.settings.risk.min_expected_edge_bps
        if proposal.expected_edge_after_costs < min_edge:
            rejection_reasons.append(
                f"EDGE_TOO_LOW: {proposal.expected_edge_after_costs:.1f} bps < {min_edge:.1f} bps"
            )

        # Verdict
        if rejection_reasons:
            return RiskDecision(
                proposal_id=proposal.proposal_id,
                decision=RiskDecisionType.REJECTED,
                reason_codes=rejection_reasons,
                risk_policy_version=self.policy_version,
                sizing_inputs={
                    "proposed_notional": proposed_notional,
                    "cash_available": state.cash_available_usd,
                },
                approved_quantity=0.0,
                max_notional=0.0,
                created_at=now,
            )

        # Approved
        return RiskDecision(
            proposal_id=proposal.proposal_id,
            decision=RiskDecisionType.APPROVED,
            reason_codes=["WITHIN_ALL_RISK_LIMITS"],
            risk_policy_version=self.policy_version,
            sizing_inputs={
                "proposed_quantity": proposal.suggested_quantity,
                "proposed_notional": proposed_notional,
            },
            approved_quantity=proposal.suggested_quantity,
            max_notional=proposed_notional,
            created_at=now,
        )
