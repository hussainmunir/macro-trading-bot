# Safety controls: start, stop, monitor

## Stop trading immediately
- Create a file named `KILL` in the repo root. From PowerShell: `New-Item KILL`.
- Or call `POST /risk/kill-switch`.
- Within 15 seconds the kill switch engages, a critical alert is raised, and every new order is refused.

## Resume
1. Delete `KILL`.
2. Call `POST /risk/kill-switch/deactivate`, or use the dashboard resume.
   A manual release also silences the 30-day loss trigger for 24 hours.

## Automatic trips
| Trigger | Default | Override (env var) |
|---|---|---|
| `KILL` file present | always on | - |
| Trailing 30-day realised loss | worst 5% of backtest months (from `scripts/backtest_discipline.py`), else 15% | `SAFETY_MAX_MONTHLY_LOSS_PCT` |
| Fill worse than the expected price | 0.5% | `SAFETY_MAX_SLIPPAGE_PCT` |

The loss window only counts trades closed after the monitor was first armed (`data/safety_state.json`).

## Duplicate-order protection
- An identical opening order (same instrument and side) within 15 seconds is refused.
- An order whose `idempotency_key` was already used in the last 24 hours is refused. Keys persist across restarts.

## Discord alerts
1. In Discord, go to Server Settings, then Integrations, then Webhooks, and create a webhook in a private channel.
2. Put its URL in the `DISCORD_WEBHOOK_URL` environment variable on the server. Never paste it into a chat or an AI.
3. Restart the server.

You then get alerts for every fill, every trade open and close, risk and safety events, and anything critical.

## Monitor
- `GET /api/v1/safety/status` shows limits, current readings, the kill switch state and Discord delivery stats.
- `GET /orders/history`: every fill carries `expected_price`, `fill_price`, `price_diff`, `slippage_pct` and `account_value`.

## Backtest discipline and independent rebuild
- `python scripts/backtest_discipline.py` runs data checks, costs at 1x and 2x, the locked holdout from 2025-01-01, the buy-and-hold benchmark, and the kill-switch limit suggestion.
  It writes `data/research/backtest_discipline.md`.
- `python scripts/export_rebuild_pack.py` writes `docs/rebuild/` (spec, last 250 days of positions, prompt for a second AI).
  To check a rebuild: `python scripts/export_rebuild_pack.py --compare their_positions.csv`.
