"""SQLAlchemy ORM models for database persistence."""

from datetime import datetime
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class InstrumentModel(Base):
    """Registered venue instruments."""

    __tablename__ = "instruments"

    instrument_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    venue: Mapped[str] = mapped_column(String(64), nullable=False)
    market_type: Mapped[str] = mapped_column(String(32), nullable=False)
    base_asset: Mapped[str] = mapped_column(String(32), nullable=False)
    quote_asset: Mapped[str] = mapped_column(String(32), nullable=False)
    tick_size: Mapped[float] = mapped_column(Float, nullable=False)
    lot_size: Mapped[float] = mapped_column(Float, nullable=False)
    min_notional: Mapped[float] = mapped_column(Float, default=10.0)
    maker_fee_rate: Mapped[float] = mapped_column(Float, default=0.001)
    taker_fee_rate: Mapped[float] = mapped_column(Float, default=0.001)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class MarketEventModel(Base):
    """Persisted market events (candles, quotes, trades)."""

    __tablename__ = "market_events"

    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    venue: Mapped[str] = mapped_column(String(64), nullable=False)
    market_type: Mapped[str] = mapped_column(String(32), nullable=False)
    instrument_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False)
    event_time: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    sequence: Mapped[int | None] = mapped_column(Integer, nullable=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    source_version: Mapped[str] = mapped_column(String(32), default="1.0.0")
    quality_status: Mapped[str] = mapped_column(String(32), default="valid")

    __table_args__ = (Index("idx_market_events_inst_time", "instrument_id", "event_time"),)


class AgentRunModel(Base):
    """Agent research execution logs."""

    __tablename__ = "agent_runs"

    run_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    trigger_type: Mapped[str] = mapped_column(String(64), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(32), default="running")
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class TradeProposalModel(Base):
    """Advisory trade proposals submitted for risk evaluation."""

    __tablename__ = "trade_proposals"

    proposal_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    strategy_id: Mapped[str] = mapped_column(String(64), nullable=False)
    strategy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    instrument_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(16), nullable=False)
    order_type_candidate: Mapped[str] = mapped_column(String(16), nullable=False)
    suggested_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    suggested_quantity: Mapped[float] = mapped_column(Float, nullable=False)
    entry_condition: Mapped[str] = mapped_column(Text, nullable=False)
    invalidation_condition: Mapped[str] = mapped_column(Text, nullable=False)
    stop_policy: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    exit_policy: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False)
    max_holding_time_seconds: Mapped[int] = mapped_column(Integer, default=3600)
    expected_edge_after_costs: Mapped[float] = mapped_column(Float, nullable=False)
    evidence_refs: Mapped[list[str]] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    agent_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)


class RiskDecisionModel(Base):
    """Risk gate verdicts."""

    __tablename__ = "risk_decisions"

    risk_decision_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    proposal_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    decision: Mapped[str] = mapped_column(String(32), nullable=False)
    reason_codes: Mapped[list[str]] = mapped_column(JSON, default=list)
    risk_policy_version: Mapped[str] = mapped_column(String(32), nullable=False)
    sizing_inputs: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    approved_quantity: Mapped[float] = mapped_column(Float, default=0.0)
    max_notional: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )


class OrderModel(Base):
    """Managed orders and lifecycle states."""

    __tablename__ = "orders"

    order_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    client_order_id: Mapped[str] = mapped_column(
        String(128), unique=True, nullable=False, index=True
    )
    venue_order_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    venue: Mapped[str] = mapped_column(String(64), nullable=False)
    instrument_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    side: Mapped[str] = mapped_column(String(16), nullable=False)
    order_type: Mapped[str] = mapped_column(String(16), nullable=False)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    filled_quantity: Mapped[float] = mapped_column(Float, default=0.0)
    remaining_quantity: Mapped[float] = mapped_column(Float, default=0.0)
    average_fill_price: Mapped[float | None] = mapped_column(Float, nullable=True)
    state: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    proposal_id: Mapped[str] = mapped_column(String(64), nullable=False)
    risk_decision_id: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)


class FillModel(Base):
    """Trade fills."""

    __tablename__ = "fills"

    fill_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    order_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    client_order_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    venue_order_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    venue: Mapped[str] = mapped_column(String(64), nullable=False)
    instrument_id: Mapped[str] = mapped_column(String(64), nullable=False)
    side: Mapped[str] = mapped_column(String(16), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    fee_amount: Mapped[float] = mapped_column(Float, default=0.0)
    fee_currency: Mapped[str] = mapped_column(String(16), default="USDT")
    liquidity_role: Mapped[str] = mapped_column(String(16), default="taker")
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
