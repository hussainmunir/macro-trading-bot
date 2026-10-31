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

- [ ] **Phase 4: Agent Research Workflow**
  - [ ] Provider-agnostic LLM adapter with structured JSON outputs.
  - [ ] Specialist agents (market context, technical, critic, portfolio decider).
  - [ ] Deterministic mock/offline agent testing mode.

- [ ] **Phase 5: Day-Trading Skill Review & Integration**
  - [ ] Review patterns from `day-trader-skill` and `agent-trading-skills`.
  - [ ] Vendoring and adaptation with safety boundaries.

- [ ] **Phase 6: Continuous Paper Trading & Operational Dashboard**
  - [ ] FastAPI operational endpoints & monitoring.
  - [ ] Recovery and resilience tests.

- [ ] **Phase 7: Offline Learning & Experiment Registry**
  - [ ] Post-trade outcome attribution and walk-forward experiment registry.

- [ ] **Phase 8: Gated Pilot / Testnet**
  - [ ] Operator-controlled release gates.
