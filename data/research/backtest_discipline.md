# Backtest discipline - DailyTrend_MA10x50

Generated 2026-11-28T17:58:32.890497+00:00 | spec hash `99ac2ef754000c2d` | cost 0.13%/side (2x run: 0.26%) | holdout from 2025-01-01

## Verdict
- Beats buy-and-hold on both return and drawdown - re-check costs and look-ahead before trusting it.

## Build period

| | cagr_pct | max_drawdown_pct | worst_year | worst_year_pct | time_in_market_pct | trades | win_rate_pct | avg_trade_pct | profit_factor | sharpe |
|---|---|---|---|---|---|---|---|---|---|---|
| strategy_1x_cost | 82.48 | -64.3 | 2018 | -17.6 | 79.0 | 522 | 34.1 | 19.8 | 3.29 | 1.22 |
| strategy_2x_cost | 78.53 | -65.0 | 2018 | -19.42 | 79.0 | 522 | 33.9 | 19.54 | 3.22 | 1.19 |
| buy_hold_equal_weight | 108.65 | -85.84 | 2022 | -75.19 | 100.0 |  |  |  |  | 1.29 |
| buy_hold_btc | 51.93 | -83.19 | 2018 | -73.0 | 100.0 |  |  |  |  | 0.95 |

## Holdout period

| | cagr_pct | max_drawdown_pct | worst_year | worst_year_pct | time_in_market_pct | trades | win_rate_pct | avg_trade_pct | profit_factor | sharpe |
|---|---|---|---|---|---|---|---|---|---|---|
| strategy_1x_cost | 34.54 | -30.17 | 2025 | 22.6 | 100.0 | 179 | 40.8 | 3.27 | 1.56 | 0.81 |
| strategy_2x_cost | 31.41 | -30.73 | 2025 | 19.92 | 100.0 | 179 | 40.2 | 3.01 | 1.51 | 0.77 |
| buy_hold_equal_weight | -35.28 | -66.47 | 2025 | -35.12 | 100.0 |  |  |  |  | -0.31 |
| buy_hold_btc | -18.78 | -52.97 | 2026 | -27.59 | 100.0 |  |  |  |  | -0.26 |

## Kill-switch suggestion
Worst 5% of months: -14.79% (worst month -29.59%) -> monthly loss limit **14.8%**.

## Data quality

| coin | first | last | days | missing | dups | zero | bad OHLC | big moves | status |
|---|---|---|---|---|---|---|---|---|---|
| ADAUSDT | 2018-04-17 | 2026-11-14 | 3134 | 0 | 0 | 0 | 0 | 2 | WARN |
| AVAXUSDT | 2020-09-22 | 2026-11-14 | 2245 | 0 | 0 | 0 | 0 | 1 | WARN |
| BNBUSDT | 2017-11-06 | 2026-11-14 | 3296 | 0 | 0 | 0 | 0 | 5 | WARN |
| BTCUSDT | 2017-08-17 | 2026-11-14 | 3377 | 0 | 0 | 0 | 0 | 0 | PASS |
| DOGEUSDT | 2019-07-05 | 2026-11-14 | 2690 | 0 | 0 | 0 | 0 | 7 | WARN |
| ETHUSDT | 2017-08-17 | 2026-11-14 | 3377 | 0 | 0 | 0 | 0 | 1 | WARN |
| LINKUSDT | 2019-01-16 | 2026-11-14 | 2860 | 0 | 0 | 0 | 0 | 2 | WARN |
| NEARUSDT | 2020-10-14 | 2026-11-14 | 2223 | 0 | 0 | 0 | 0 | 2 | WARN |
| SOLUSDT | 2020-08-11 | 2026-11-14 | 2287 | 0 | 0 | 0 | 0 | 2 | WARN |
| XRPUSDT | 2018-05-04 | 2026-11-14 | 3117 | 0 | 0 | 0 | 0 | 5 | WARN |

Holdout first viewed 2026-11-28T17:58:27.003638+00:00, views 2, contaminated: False.
