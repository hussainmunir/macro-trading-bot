# Setup Validation Report

Runtime: 2.4 min. Total trades: 2077. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| TrendPullbackShort | 619 | 0.3279 | -0.4046 | -0.4046 | -2.02 | 0.155 | 26 | -275.027 | 275.652 | -0.4494 | 0/4 | DISABLE |
| OrderBlockRetestShort | 561 | 0.3209 | -0.4064 | -0.4064 | -2.03 | 0.187 | 13 | -251.228 | 251.084 | -0.4624 | 0/4 | DISABLE |
| ICT_OTE_DiscountLong | 311 | 0.3055 | -0.488 | -0.488 | -2.44 | 0.141 | 10 | -168.218 | 168.221 | -0.5346 | 0/4 | DISABLE |
| ICT_OTE_PremiumShort | 201 | 0.403 | -0.3378 | -0.3378 | -1.69 | 0.274 | 7 | -83.0 | 83.077 | -0.383 | 0/4 | DISABLE |
| RangeBoundarySnapbackLong | 144 | 0.3194 | -0.4189 | -0.4189 | -2.09 | 0.144 | 10 | -71.845 | 71.581 | -0.462 | 0/4 | DISABLE |
| LiquiditySweepReversalLong | 63 | 0.3175 | -0.2812 | -0.2812 | -1.41 | 0.315 | 7 | -26.497 | 26.754 | -0.3413 | 0/4 | DISABLE |
| ValueAreaLowRejection | 50 | 0.26 | -0.4466 | -0.4466 | -2.23 | 0.106 | 8 | -28.626 | 28.169 | -0.4923 | 0/4 | DISABLE |
| LiquiditySweepReversalShort | 49 | 0.3878 | -0.2936 | -0.2936 | -1.47 | 0.205 | 5 | -20.97 | 21.039 | -0.3321 | 0/4 | DISABLE |
| RangeBoundarySnapbackShort | 37 | 0.4865 | -0.1663 | -0.1663 | -0.83 | 0.45 | 4 | -11.714 | 12.051 | -0.2143 | 0/4 | DISABLE |
| ICT_SweepMSS_FVGLong | 29 | 0.2414 | -0.379 | -0.379 | -1.9 | 0.259 | 11 | -16.789 | 16.555 | -0.4476 | 1/4 | INSUFFICIENT |
| ICT_SweepMSS_FVGShort | 10 | 0.6 | -0.059 | -0.059 | -0.29 | 0.729 | 3 | -3.514 | 3.501 | -0.166 | n/a | INSUFFICIENT |
| ValueAreaHighRejection | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | 1 | None | None | None | n/a | INSUFFICIENT |
| VWAPMeanReversionSnapbackLong | 1 | 0.0 | -1.1849 | -1.1849 | -5.92 | 0.0 | 1 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| TrendPullbackShort::BEARISH_TREND | 582 | 0.3333 | -0.4095 | -0.4095 | -2.05 | 0.157 | DISABLE |
| OrderBlockRetestShort::BEARISH_TREND | 542 | 0.3137 | -0.414 | -0.414 | -2.07 | 0.181 | DISABLE |
| ICT_OTE_DiscountLong::BULLISH_TREND | 288 | 0.2986 | -0.4924 | -0.4924 | -2.46 | 0.144 | DISABLE |
| ICT_OTE_PremiumShort::BEARISH_TREND | 185 | 0.4108 | -0.313 | -0.313 | -1.57 | 0.299 | DISABLE |
| RangeBoundarySnapbackLong::MEAN_REVERSION_RANGE | 144 | 0.3194 | -0.4189 | -0.4189 | -2.09 | 0.144 | DISABLE |
| LiquiditySweepReversalLong::MEAN_REVERSION_RANGE | 63 | 0.3175 | -0.2812 | -0.2812 | -1.41 | 0.315 | DISABLE |
| ValueAreaLowRejection::MEAN_REVERSION_RANGE | 50 | 0.26 | -0.4466 | -0.4466 | -2.23 | 0.106 | DISABLE |
| LiquiditySweepReversalShort::MEAN_REVERSION_RANGE | 49 | 0.3878 | -0.2936 | -0.2936 | -1.47 | 0.205 | DISABLE |
| RangeBoundarySnapbackShort::MEAN_REVERSION_RANGE | 37 | 0.4865 | -0.1663 | -0.1663 | -0.83 | 0.45 | DISABLE |
| TrendPullbackShort::DAY_TRADE_MOMENTUM | 37 | 0.2432 | -0.3288 | -0.3288 | -1.64 | 0.094 | DISABLE |
| ICT_SweepMSS_FVGLong::MEAN_REVERSION_RANGE | 29 | 0.2414 | -0.379 | -0.379 | -1.9 | 0.259 | INSUFFICIENT |
| ICT_OTE_DiscountLong::DAY_TRADE_MOMENTUM | 23 | 0.3913 | -0.4331 | -0.4331 | -2.17 | 0.087 | INSUFFICIENT |
| OrderBlockRetestShort::DAY_TRADE_MOMENTUM | 19 | 0.5263 | -0.1879 | -0.1879 | -0.94 | 0.425 | INSUFFICIENT |
| ICT_OTE_PremiumShort::DAY_TRADE_MOMENTUM | 16 | 0.3125 | -0.6245 | -0.6245 | -3.12 | 0.09 | INSUFFICIENT |
| ICT_SweepMSS_FVGShort::MEAN_REVERSION_RANGE | 10 | 0.6 | -0.059 | -0.059 | -0.29 | 0.729 | INSUFFICIENT |
| ValueAreaHighRejection::MEAN_REVERSION_RANGE | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | INSUFFICIENT |
| VWAPMeanReversionSnapbackLong::MEAN_REVERSION_RANGE | 1 | 0.0 | -1.1849 | -1.1849 | -5.92 | 0.0 | INSUFFICIENT |

## By Symbol

| Symbol | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| DOGEUSDT | 298 | 0.2886 | -0.4137 | -0.4137 | -2.07 | 0.166 | DISABLE |
| NEARUSDT | 289 | 0.346 | -0.416 | -0.416 | -2.08 | 0.184 | DISABLE |
| AVAXUSDT | 244 | 0.3279 | -0.4377 | -0.4377 | -2.19 | 0.157 | DISABLE |
| ADAUSDT | 238 | 0.3824 | -0.3626 | -0.3626 | -1.81 | 0.268 | DISABLE |
| LINKUSDT | 230 | 0.3174 | -0.4347 | -0.4347 | -2.17 | 0.188 | DISABLE |
| XRPUSDT | 194 | 0.4175 | -0.3673 | -0.3673 | -1.84 | 0.181 | DISABLE |
| SOLUSDT | 173 | 0.3526 | -0.4162 | -0.4162 | -2.08 | 0.156 | DISABLE |
| ETHUSDT | 151 | 0.2715 | -0.4077 | -0.4077 | -2.04 | 0.145 | DISABLE |
| BNBUSDT | 146 | 0.3014 | -0.3456 | -0.3456 | -1.73 | 0.184 | DISABLE |
| BTCUSDT | 114 | 0.2807 | -0.3603 | -0.3603 | -1.8 | 0.144 | DISABLE |