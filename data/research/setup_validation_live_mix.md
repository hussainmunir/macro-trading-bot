# Setup Validation Report

Runtime: 1.6 min. Total trades: 2135. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| TrendPullbackShort | 629 | 0.2703 | -0.4195 | -0.4195 | -2.1 | 0.098 | 24 | -286.424 | 286.175 | -0.452 | 0/4 | DISABLE |
| OrderBlockRetestShort | 581 | 0.2633 | -0.437 | -0.437 | -2.18 | 0.107 | 28 | -275.861 | 275.475 | -0.476 | 0/4 | DISABLE |
| ICT_OTE_DiscountLong | 323 | 0.2477 | -0.5275 | -0.5275 | -2.64 | 0.064 | 15 | -186.281 | 185.664 | -0.5579 | 0/4 | DISABLE |
| ICT_OTE_PremiumShort | 207 | 0.3285 | -0.4116 | -0.4116 | -2.06 | 0.093 | 12 | -98.27 | 98.021 | -0.4313 | 0/4 | DISABLE |
| RangeBoundarySnapbackLong | 148 | 0.3108 | -0.4166 | -0.4166 | -2.08 | 0.126 | 10 | -72.722 | 72.3 | -0.4543 | 0/4 | DISABLE |
| LiquiditySweepReversalLong | 64 | 0.3125 | -0.2659 | -0.2659 | -1.33 | 0.316 | 6 | -25.855 | 25.975 | -0.3246 | 1/4 | DISABLE |
| ValueAreaLowRejection | 50 | 0.16 | -0.4752 | -0.4752 | -2.38 | 0.037 | 9 | -29.396 | 28.925 | -0.5026 | 0/4 | DISABLE |
| LiquiditySweepReversalShort | 48 | 0.3333 | -0.3475 | -0.3475 | -1.74 | 0.095 | 6 | -22.803 | 22.428 | -0.359 | 0/4 | DISABLE |
| RangeBoundarySnapbackShort | 38 | 0.4474 | -0.2525 | -0.2525 | -1.26 | 0.18 | 4 | -14.544 | 14.348 | -0.2686 | 0/4 | DISABLE |
| ICT_SweepMSS_FVGLong | 33 | 0.1212 | -0.5155 | -0.5155 | -2.58 | 0.104 | 15 | -22.007 | 21.457 | -0.5797 | 0/4 | DISABLE |
| ICT_SweepMSS_FVGShort | 11 | 0.5455 | -0.133 | -0.133 | -0.67 | 0.413 | 2 | -4.021 | 4.159 | -0.1682 | n/a | INSUFFICIENT |
| ValueAreaHighRejection | 2 | 0.0 | -0.6336 | -0.6336 | -3.17 | 0.0 | 2 | None | None | None | n/a | INSUFFICIENT |
| VWAPMeanReversionSnapbackLong | 1 | 0.0 | -1.1849 | -1.1849 | -5.92 | 0.0 | 1 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| TrendPullbackShort::BEARISH_TREND | 593 | 0.2698 | -0.4286 | -0.4286 | -2.14 | 0.092 | DISABLE |
| OrderBlockRetestShort::BEARISH_TREND | 561 | 0.2585 | -0.4417 | -0.4417 | -2.21 | 0.106 | DISABLE |
| ICT_OTE_DiscountLong::BULLISH_TREND | 300 | 0.24 | -0.5377 | -0.5377 | -2.69 | 0.062 | DISABLE |
| ICT_OTE_PremiumShort::BEARISH_TREND | 192 | 0.3385 | -0.3875 | -0.3875 | -1.94 | 0.099 | DISABLE |
| RangeBoundarySnapbackLong::MEAN_REVERSION_RANGE | 148 | 0.3108 | -0.4166 | -0.4166 | -2.08 | 0.126 | DISABLE |
| LiquiditySweepReversalLong::MEAN_REVERSION_RANGE | 64 | 0.3125 | -0.2659 | -0.2659 | -1.33 | 0.316 | DISABLE |
| ValueAreaLowRejection::MEAN_REVERSION_RANGE | 50 | 0.16 | -0.4752 | -0.4752 | -2.38 | 0.037 | DISABLE |
| LiquiditySweepReversalShort::MEAN_REVERSION_RANGE | 48 | 0.3333 | -0.3475 | -0.3475 | -1.74 | 0.095 | DISABLE |
| RangeBoundarySnapbackShort::MEAN_REVERSION_RANGE | 38 | 0.4474 | -0.2525 | -0.2525 | -1.26 | 0.18 | DISABLE |
| TrendPullbackShort::DAY_TRADE_MOMENTUM | 36 | 0.2778 | -0.2701 | -0.2701 | -1.35 | 0.23 | DISABLE |
| ICT_SweepMSS_FVGLong::MEAN_REVERSION_RANGE | 33 | 0.1212 | -0.5155 | -0.5155 | -2.58 | 0.104 | DISABLE |
| ICT_OTE_DiscountLong::DAY_TRADE_MOMENTUM | 23 | 0.3478 | -0.3948 | -0.3948 | -1.97 | 0.088 | INSUFFICIENT |
| OrderBlockRetestShort::DAY_TRADE_MOMENTUM | 20 | 0.4 | -0.3051 | -0.3051 | -1.53 | 0.133 | INSUFFICIENT |
| ICT_OTE_PremiumShort::DAY_TRADE_MOMENTUM | 15 | 0.2 | -0.7202 | -0.7202 | -3.6 | 0.046 | INSUFFICIENT |
| ICT_SweepMSS_FVGShort::MEAN_REVERSION_RANGE | 11 | 0.5455 | -0.133 | -0.133 | -0.67 | 0.413 | INSUFFICIENT |
| ValueAreaHighRejection::MEAN_REVERSION_RANGE | 2 | 0.0 | -0.6336 | -0.6336 | -3.17 | 0.0 | INSUFFICIENT |
| VWAPMeanReversionSnapbackLong::MEAN_REVERSION_RANGE | 1 | 0.0 | -1.1849 | -1.1849 | -5.92 | 0.0 | INSUFFICIENT |

## By Symbol

| Symbol | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| DOGEUSDT | 304 | 0.2105 | -0.4606 | -0.4606 | -2.3 | 0.074 | DISABLE |
| NEARUSDT | 302 | 0.255 | -0.4563 | -0.4563 | -2.28 | 0.094 | DISABLE |
| AVAXUSDT | 253 | 0.3083 | -0.4469 | -0.4469 | -2.23 | 0.108 | DISABLE |
| ADAUSDT | 248 | 0.3145 | -0.4175 | -0.4175 | -2.09 | 0.137 | DISABLE |
| LINKUSDT | 235 | 0.2383 | -0.4822 | -0.4822 | -2.41 | 0.092 | DISABLE |
| XRPUSDT | 200 | 0.345 | -0.3859 | -0.3859 | -1.93 | 0.108 | DISABLE |
| SOLUSDT | 178 | 0.309 | -0.4357 | -0.4357 | -2.18 | 0.093 | DISABLE |
| ETHUSDT | 154 | 0.2532 | -0.4249 | -0.4249 | -2.12 | 0.097 | DISABLE |
| BNBUSDT | 148 | 0.2635 | -0.3717 | -0.3717 | -1.86 | 0.106 | DISABLE |
| BTCUSDT | 113 | 0.292 | -0.3545 | -0.3545 | -1.77 | 0.124 | DISABLE |