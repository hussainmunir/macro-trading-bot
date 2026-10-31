# Implementation Plan

Based on the [Autonomous Multi-Agent Trading System Specification](../autonomous_multi_agent_trading_implementation_plan.md).

## Phase Progress Tracking

- [x] **Phase 0: Workspace, Decisions & Threat Model**
  - [x] Environment inspection and tooling confirmation (`Python 3.13`, `uv`, `git`, `docker`).
  - [x] Base repository structure, `.gitignore`, `pyproject.toml`, `.env.example`, `docker-compose.yml`, `README.md`.
  - [x] Architecture documentation (`docs/implementation-plan.md`, `docs/decision-log.md`, `docs/threat-model.md`, `docs/third-party-components.md`).
  - [x] Common domain contracts: `Instrument`, `MarketEvent`, `FeatureSnapshot`, `TradeProposal`, `RiskDecision`, `OrderIntent`, `Order`, `Fill`.
  - [x] Config schema and validation with strict `trading_mode=paper` and `live_enabled=false` defaults.

- [ ] **Phase 1: Data Foundation**
  - [ ] Synthetic market data generator & versioned fixtures (`sample_market.jsonl`).
  - [ ] Data quality validator (gaps, duplicate timestamps, out-of-order, non-finite numbers, freshness limits).
  - [ ] Storage layer (SQLAlchemy async models & migrations for SQLite/PostgreSQL).
  - [ ] Replay CLI runner (`trading-platform data replay`).
  - [ ] Unit & property tests for contracts, validation, and replay.

- [x] **Phase 2: Baseline Quant Engine & Simulator**
  - [x] Deterministic indicators (SMA, EMA, RSI, ATR, VWAP) with warm-up checks.
  - [x] Baseline test strategy (SMA 9/21 cross + RSI momentum filter).
  - [x] Event-driven replay simulator with fee, spread, slippage, and stop gap modeling.
  - [x] Backtest reporting engine net of all costs.

- [x] **Phase 3: Risk Engine & Order State Machine**
  - [x] Deterministic risk engine with limits (exposure, max drawdown, cooldown, min edge).
  - [x] Persistent kill switch across restarts.
  - [x] Idempotent order execution state machine.
  - [x] Paper trading venue adapter with reconciliation.

- [x] **Phase 4: Agent Research Workflow**
  - [x] Provider-agnostic LLM adapter with structured JSON outputs.
  - [x] Specialist agents (market context, technical, critic, portfolio decider).
  - [x] Deterministic mock/offline agent testing mode.
  - [x] Adversarial critic veto fails closed to NO_TRADE.

- [x] **Phase 5: Day-Trading Skill Review & Integration**
  - [x] Isolated calculation tools (breakout scanner, volatility/ATR position sizer).
  - [x] Safe isolation ensuring vendored tools cannot alter risk settings or execute orders.

- [x] **Phase 6: Continuous Paper Trading & Operational Dashboard**
  - [x] FastAPI operational REST endpoints (`/health`, `/ready`, `/system/status`, `/positions`, `/balances`).
  - [x] Remote kill switch triggering and status probes.

- [x] **Phase 7: Offline Learning & Experiment Registry**
  - [x] Immutable experiment metadata registry (`ExperimentRecord`, `ExperimentRegistry`).
  - [x] Walk-forward train/test validation with strict out-of-sample holdout protection.

- [x] **Phase 8: Gated Pilot / Testnet**
  - [x] `ReleaseGatekeeper` pre-flight checklist enforcing kill-switch readiness, paper mode default, withdrawal lockout, and operator human sign-off.
