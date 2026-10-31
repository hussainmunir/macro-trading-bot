# Autonomous Multi-Agent Trading System

A modular research and trading platform built with deterministic risk controls, time-correct historical replay, structured LLM agents, and paper execution before live deployment.

## Key Principles
1. **Safety before intelligence**: Deterministic risk service is the final authority.
2. **Fail closed**: Incomplete, stale, or anomalous data blocks trade execution.
3. **Reproducibility**: Every decision references immutable event IDs, model versions, and feature snapshots.
4. **No LLM in the critical order path**: Agents propose; deterministic code validates and executes.
5. **Human-gated promotion**: Live trading remains disabled by default until verified through rigorous paper gates.

## Developer Setup

### 1. Prerequisites
- Python 3.12+ (tested on Python 3.13)
- `uv` package manager (`python -m uv` or `uv`)

### 2. Install Dependencies
```bash
python -m uv sync --all-groups
```

### 3. Run Quality Gates
```bash
python -m uv run ruff check .
python -m uv run ruff format --check .
python -m uv run mypy src
python -m uv run pytest
```

### 4. Run Fixture Replay CLI
```bash
python -m uv run trading-platform data replay --fixture tests/fixtures/sample_market.jsonl
```
