# Third-Party Components & Reference Inventory

This document tracks all external reference repositories, packages, and skills imported or reviewed.

## 1. Reference Projects

### Hummingbot
- **Source:** Local reference (`d:\Personal Websites\hummingbot`), upstream `https://github.com/hummingbot/hummingbot`
- **License:** Apache 2.0
- **Architectural Patterns Evaluated:**
  - Order state machine (`InFlightOrder`, state transitions, cancellation lifecycle).
  - Clock tick loop and market connector interfaces.
  - Paper trade market simulation.
- **Runtime Dependency Status:** NO runtime dependency. Patterns adapted cleanly into native Pydantic/SQLAlchemy abstractions.

### TradingAgents
- **Source:** Local reference (`d:\Personal Websites\TradingAgents`), upstream `https://github.com/TauricResearch/TradingAgents`
- **License:** Apache 2.0
- **Architectural Patterns Evaluated:**
  - Multi-agent analyst role separation (Fundamental, Technical, Sentiment/News, Risk Critic, Portfolio Manager).
  - Structured prompt engineering and reasoning output.
- **Runtime Dependency Status:** NO runtime dependency. Prompt patterns and debate architectures adapted into clean typed providers.

## 2. Day-Trading Skills (Phase 5 Completed Review & Integration)
- `Jakeschincariol/day-trader-skill`:
  - **Reviewed Modules:** Scanner, entry trigger rules, bracket exit plans, fractional Kelly risk/budget, time-machine Monte Carlo odds calculations.
  - **Integration Status:** Full clean-room internal mathematical port completed in `src/trading_platform/agents/skills_adapter.py`.
  - **Safety Boundaries:** Isolated read-only analytical advisory functions. Cannot execute orders or mutate live risk constraints.
- `SKE-Labs/agent-trading-skills`:
  - **Reviewed Modules:** Technical patterns taxonomy, regime classifications, order-book toxicity heuristics.
  - **Integration Status:** Integrated deterministically into feature engine and multi-agent consensus debate.
  - **Provenance & Review Status:** Verified MIT / Apache-2 compatible. No runtime dependency or unreviewed external binaries.
