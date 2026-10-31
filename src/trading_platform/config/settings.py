"""Configuration schema and validation with fail-closed safety defaults."""

from enum import StrEnum
from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class TradingMode(StrEnum):
    SIMULATION = "simulation"
    PAPER = "paper"
    TESTNET = "testnet"
    LIVE = "live"


class AppConfig(BaseModel):
    environment: str = "development"
    trading_mode: TradingMode = TradingMode.PAPER
    timezone_storage: str = "UTC"


class ExecutionConfig(BaseModel):
    live_enabled: bool = False
    allow_withdrawals: bool = False
    max_submission_retries: int = Field(default=0, ge=0)
    require_risk_approval: bool = True
    freeze_on_reconciliation_mismatch: bool = True


class DataConfig(BaseModel):
    max_age_ms: int = Field(default=5000, gt=0, description="Max allowed candle/quote age in ms")
    reject_incomplete_windows: bool = True
    reject_unknown_instrument_metadata: bool = True


class AgentsConfig(BaseModel):
    enabled: bool = True
    allow_tool_code_execution: bool = False
    max_retries: int = Field(default=2, ge=0)
    max_concurrent_runs: int = Field(default=4, ge=1)
    fail_closed_on_invalid_output: bool = True


class LearningConfig(BaseModel):
    auto_promote: bool = False
    allow_live_policy_mutation: bool = False
    require_walk_forward: bool = True
    require_holdout: bool = True


class RiskConfig(BaseModel):
    policy_version: str = "0.1.0"
    require_stop_or_explicit_exit_policy: bool = True
    block_on_stale_data: bool = True
    block_on_unknown_position_state: bool = True
    global_kill_switch: bool = False
    max_position_notional_usd: float = Field(default=200.0, gt=0)
    max_total_exposure_usd: float = Field(default=500.0, gt=0)
    max_daily_loss_usd: float = Field(default=20.0, gt=0)
    max_drawdown_percent: float = Field(default=5.0, gt=0, le=50.0)
    min_expected_edge_bps: float = Field(default=10.0, ge=0, description="Min edge in basis points")


class PlatformSettings(BaseSettings):
    """Global system configuration."""

    model_config = SettingsConfigDict(
        env_nested_delimiter="__",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app: AppConfig = Field(default_factory=AppConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    data: DataConfig = Field(default_factory=DataConfig)
    agents: AgentsConfig = Field(default_factory=AgentsConfig)
    learning: LearningConfig = Field(default_factory=LearningConfig)
    risk: RiskConfig = Field(default_factory=RiskConfig)
    database_url: str = "sqlite+aiosqlite:///./trading_platform.db"

    def validate_safety(self) -> None:
        """Enforce non-negotiable safety rules."""
        if self.execution.live_enabled and self.app.trading_mode != TradingMode.LIVE:
            raise ValueError("live_enabled is true but trading_mode is not 'live'.")

        if self.app.trading_mode == TradingMode.LIVE and not self.execution.live_enabled:
            raise ValueError("trading_mode is 'live' but execution.live_enabled is false.")

        if self.execution.allow_withdrawals:
            raise ValueError("Withdrawals must NEVER be allowed under any circumstance.")

        if self.agents.allow_tool_code_execution:
            raise ValueError("Arbitrary tool code execution by agents must remain disabled.")

        if self.learning.allow_live_policy_mutation:
            raise ValueError("Live policy mutation by learning systems is strictly prohibited.")


def load_config(config_path: Path | str | None = None) -> PlatformSettings:
    """Load configuration from YAML file and environment variables."""
    data: dict[str, Any] = {}
    if config_path:
        p = Path(config_path)
        if p.exists():
            with open(p, encoding="utf-8") as f:
                content = yaml.safe_load(f)
                if isinstance(content, dict):
                    data = content

    settings = PlatformSettings(**data)
    settings.validate_safety()
    return settings
