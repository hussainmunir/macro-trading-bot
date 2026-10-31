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

## 2. Day-Trading Skills (Phase 5 Review Targets)
- `Jakeschincariol/day-trader-skill`: Scanner, entry/exit planning, risk/budget calculations.
- `SKE-Labs/agent-trading-skills`: Technical patterns, day-trading taxonomy.
- *Status:* Slated for isolated review in Phase 5. No unreviewed code will be imported into core modules.
