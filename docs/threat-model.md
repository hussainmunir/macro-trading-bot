# Threat Model & Safety Blueprint

## 1. Trust Boundaries
- **Untrusted Inputs:**
  - News headlines, social sentiment, external scraped text.
  - Market data feeds (subject to network latency, bad ticks, flash crashes, exchange outages).
  - Open-source skills / vendor prompts.
  - LLM outputs (must always be parsed into strict schemas with validation; unparseable or out-of-bound responses fail closed to `NO_TRADE`).
- **Semi-Trusted Components:**
  - Specialist research agents. They generate structured candidate trade proposals but have NO API credentials, NO live network write access, and NO authority to send orders.
- **Trusted Core:**
  - Deterministic Risk Engine.
  - Order Execution State Machine.
  - Persistence & Reconciliation Layer.

## 2. Identified Threats & Mitigations

| Threat | Risk | Mitigation |
|---|---|---|
| Prompt Injection via News/Text | Agent tricked into recommending extreme leverage or unsafe trades | LLM outputs are purely advisory `TradeProposal` candidates. Sizing, limits, and admissibility are strictly enforced by the deterministic risk gate. |
| Stale Data / Clock Drift | Trading on outdated prices or out-of-order candles | DataQualityValidator enforces `max_age_ms`, monotonically increasing timestamps, and freshness before proposal generation. |
| Duplicate Order Execution | Network timeout during order submission causes double buy | Every order intent has an immutable client idempotency key. On timeout, state enters `UNKNOWN` and triggers venue reconciliation query rather than retrying blindly. |
| Rogue / Buggy Strategy | Rapid loss spiral due to repeated bad trades | Hard-coded risk policies: per-trade loss cap, max daily loss stop, consecutive loss cooldown, global kill switch. |
| Credential Leakage | API keys committed in git or printed in logs | Environment-based credential loading only; secrets sanitized from structured log formatters; live mode disabled by default in all configurations. |
