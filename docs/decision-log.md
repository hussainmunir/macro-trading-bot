# Architecture Decision Log (ADR)

## ADR-0001: Technology Stack and Package Manager
- **Date:** 2026-11-01
- **Status:** Accepted
- **Context:** Project requires fast, reproducible builds, strict typing, and reliable dependency resolution.
- **Decision:**
  - Python 3.12+ runtime (using local Python 3.13.7).
  - Use `uv` as the package and environment manager for speed and deterministic lockfiles.
  - Use `Pydantic v2` for domain contracts and boundary validation.
  - Use `SQLAlchemy 2.0` (async) with support for SQLite (unit tests) and PostgreSQL (integration/production).
  - Use `FastAPI` for control plane and operator endpoints.
  - Use `Typer` and `Rich` for developer CLI workflows.
- **Consequences:** Low-latency validation, zero runtime dependencies on live brokers, clean separation of concerns.

## ADR-0002: Modular Monolith Architecture
- **Date:** 2026-11-01
- **Status:** Accepted
- **Context:** Microservice architecture introduces unnecessary latency, deployment complexity, and distributed state risks for an early-stage trading bot with starting capital < $1,000.
- **Decision:** Adopt a modular monolith structure inside `src/trading_platform/`. Subsystems (`data`, `features`, `regimes`, `agents`, `risk`, `execution`, `simulation`, `storage`) have strict one-way import hierarchies.
- **Consequences:** Easier in-process testing, atomic transactions, no network hops between risk engine and order manager.

## ADR-0003: Risk Engine Authority & Zero-Live Default
- **Date:** 2026-11-01
- **Status:** Accepted
- **Context:** LLMs and agent models can hallucinate, experience prompt injection, or drift.
- **Decision:**
  - The deterministic risk engine is the single point of truth and final gate.
  - No LLM can submit orders or modify risk configurations.
  - Default execution mode is strictly `paper`, with `live_enabled=false`.
- **Consequences:** Eliminates accidental financial loss during development and agent experimentation.
