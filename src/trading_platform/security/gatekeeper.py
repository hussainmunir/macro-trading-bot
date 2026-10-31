"""Gated release checklist and validation protocol for Phase 8 testnet/pilot readiness."""

from pydantic import BaseModel

from trading_platform.config.settings import PlatformSettings
from trading_platform.risk.kill_switch import KillSwitch


class ReleaseGateCheck(BaseModel):
    name: str
    passed: bool
    details: str


class ReleaseGatekeeper:
    """Enforces strict pre-flight requirements before testnet/live release."""

    def __init__(self, settings: PlatformSettings, kill_switch: KillSwitch) -> None:
        self.settings = settings
        self.kill_switch = kill_switch

    def evaluate_gates(self, has_operator_signature: bool = False) -> list[ReleaseGateCheck]:
        checks: list[ReleaseGateCheck] = [
            ReleaseGateCheck(
                name="Kill Switch Functional",
                passed=not self.kill_switch.is_active(),
                details="Kill switch must be unengaged and verified operational.",
            ),
            ReleaseGateCheck(
                name="Paper Mode Default Enforced",
                passed=(self.settings.app.trading_mode.value != "live"),
                details="System must run in paper mode by default.",
            ),
            ReleaseGateCheck(
                name="Withdrawals Prohibited",
                passed=(not self.settings.execution.allow_withdrawals),
                details="Withdrawal capability must be permanently disabled.",
            ),
            ReleaseGateCheck(
                name="Operator Human Authorization",
                passed=has_operator_signature,
                details="Explicit operator go/no-go sign-off required.",
            ),
        ]
        return checks
