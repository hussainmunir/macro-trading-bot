# Setup Validation Report

Runtime: 4.1 min. Total trades: 3545. Eval step: every 2 closed 1m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| TrendPullbackShort | 834 | 0.3297 | -0.2308 | -0.2308 | -1.15 | 0.327 | 17 | -216.784 | 217.025 | -0.2822 | 0/4 | DISABLE |
| RangeBoundarySnapbackLong | 698 | 0.202 | -0.2863 | -0.2863 | -1.43 | 0.163 | 32 | -217.614 | 217.943 | -0.3292 | 0/4 | DISABLE |
| OrderBlockRetestShort | 661 | 0.3177 | -0.2301 | -0.2301 | -1.15 | 0.4 | 14 | -178.078 | 178.389 | -0.2857 | 0/4 | DISABLE |
| OrderBlockRetestLong | 618 | 0.1748 | -0.3423 | -0.3423 | -1.71 | 0.139 | 31 | -229.253 | 229.553 | -0.3891 | 0/4 | DISABLE |
| LiquiditySweepReversalShort | 263 | 0.2814 | -0.2312 | -0.2312 | -1.16 | 0.273 | 18 | -73.49 | 73.582 | -0.2805 | 0/4 | DISABLE |
| LiquiditySweepReversalLong | 230 | 0.1783 | -0.2808 | -0.2808 | -1.4 | 0.168 | 22 | -74.94 | 74.791 | -0.3246 | 0/4 | DISABLE |
| ValueAreaLowRejection | 187 | 0.1872 | -0.2729 | -0.2729 | -1.36 | 0.172 | 19 | -59.99 | 59.754 | -0.3198 | 0/4 | DISABLE |
| RangeBoundarySnapbackShort | 26 | 0.0385 | -0.4173 | -0.4173 | -2.09 | 0.077 | 25 | -14.13 | 13.677 | -0.4701 | 0/4 | INSUFFICIENT |
| ChartPattern_BearFlag | 18 | 0.3333 | -0.3312 | -0.3312 | -1.66 | 0.289 | 5 | -10.32 | 9.992 | -0.4437 | n/a | INSUFFICIENT |
| ChartPattern_BullFlag | 8 | 0.375 | -0.3761 | -0.3761 | -1.88 | 0.172 | 4 | None | None | None | n/a | INSUFFICIENT |
| VWAPMeanReversionSnapbackLong | 2 | 0.0 | -0.4509 | -0.4509 | -2.25 | 0.0 | 2 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| RangeBoundarySnapbackLong::MEAN_REVERSION_RANGE | 698 | 0.202 | -0.2863 | -0.2863 | -1.43 | 0.163 | DISABLE |
| TrendPullbackShort::BEARISH_TREND | 540 | 0.3574 | -0.239 | -0.239 | -1.2 | 0.342 | DISABLE |
| OrderBlockRetestShort::BEARISH_TREND | 509 | 0.3399 | -0.2229 | -0.2229 | -1.11 | 0.43 | DISABLE |
| OrderBlockRetestLong::BULLISH_TREND | 377 | 0.191 | -0.3698 | -0.3698 | -1.85 | 0.163 | DISABLE |
| TrendPullbackShort::DAY_TRADE_MOMENTUM | 294 | 0.2789 | -0.2157 | -0.2157 | -1.08 | 0.296 | DISABLE |
| LiquiditySweepReversalShort::MEAN_REVERSION_RANGE | 263 | 0.2814 | -0.2312 | -0.2312 | -1.16 | 0.273 | DISABLE |
| OrderBlockRetestLong::DAY_TRADE_MOMENTUM | 241 | 0.1494 | -0.2994 | -0.2994 | -1.5 | 0.089 | DISABLE |
| LiquiditySweepReversalLong::MEAN_REVERSION_RANGE | 230 | 0.1783 | -0.2808 | -0.2808 | -1.4 | 0.168 | DISABLE |
| ValueAreaLowRejection::MEAN_REVERSION_RANGE | 187 | 0.1872 | -0.2729 | -0.2729 | -1.36 | 0.172 | DISABLE |
| OrderBlockRetestShort::DAY_TRADE_MOMENTUM | 152 | 0.2434 | -0.254 | -0.254 | -1.27 | 0.293 | DISABLE |
| RangeBoundarySnapbackShort::MEAN_REVERSION_RANGE | 26 | 0.0385 | -0.4173 | -0.4173 | -2.09 | 0.077 | INSUFFICIENT |
| ChartPattern_BearFlag::BEARISH_TREND | 8 | 0.5 | -0.2205 | -0.2205 | -1.1 | 0.541 | INSUFFICIENT |
| ChartPattern_BullFlag::BULLISH_TREND | 5 | 0.4 | -0.3066 | -0.3066 | -1.53 | 0.241 | INSUFFICIENT |
| ChartPattern_BearFlag::BULLISH_TREND | 4 | 0.25 | -0.4146 | -0.4146 | -2.07 | 0.129 | INSUFFICIENT |
| ChartPattern_BearFlag::MEAN_REVERSION_RANGE | 4 | 0.25 | -0.4697 | -0.4697 | -2.35 | 0.052 | INSUFFICIENT |
| VWAPMeanReversionSnapbackLong::MEAN_REVERSION_RANGE | 2 | 0.0 | -0.4509 | -0.4509 | -2.25 | 0.0 | INSUFFICIENT |
| ChartPattern_BearFlag::DAY_TRADE_MOMENTUM | 2 | 0.0 | -0.3306 | -0.3306 | -1.65 | 0.0 | INSUFFICIENT |
| ChartPattern_BullFlag::DAY_TRADE_MOMENTUM | 2 | 0.5 | -0.3243 | -0.3243 | -1.62 | 0.174 | INSUFFICIENT |
| ChartPattern_BullFlag::BEARISH_TREND | 1 | 0.0 | -0.8278 | -0.8278 | -4.14 | 0.0 | INSUFFICIENT |

## By Symbol

| Symbol | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| DOGEUSDT | 479 | 0.215 | -0.2761 | -0.2761 | -1.38 | 0.198 | DISABLE |
| NEARUSDT | 421 | 0.3587 | -0.2634 | -0.2634 | -1.32 | 0.375 | DISABLE |
| LINKUSDT | 373 | 0.2574 | -0.2833 | -0.2833 | -1.42 | 0.235 | DISABLE |
| XRPUSDT | 362 | 0.268 | -0.2622 | -0.2622 | -1.31 | 0.223 | DISABLE |
| AVAXUSDT | 357 | 0.2941 | -0.2431 | -0.2431 | -1.22 | 0.332 | DISABLE |
| ADAUSDT | 348 | 0.2299 | -0.3155 | -0.3155 | -1.58 | 0.204 | DISABLE |
| BNBUSDT | 309 | 0.1715 | -0.2455 | -0.2455 | -1.23 | 0.202 | DISABLE |
| SOLUSDT | 303 | 0.2574 | -0.2807 | -0.2807 | -1.4 | 0.242 | DISABLE |
| ETHUSDT | 302 | 0.2351 | -0.2468 | -0.2468 | -1.23 | 0.251 | DISABLE |
| BTCUSDT | 291 | 0.2062 | -0.2659 | -0.2659 | -1.33 | 0.185 | DISABLE |