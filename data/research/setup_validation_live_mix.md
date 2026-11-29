# Setup Validation Report

Runtime: 2.4 min. Total trades: 2052. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| TrendPullbackShort | 608 | 0.3306 | -0.3982 | -0.3982 | -1.99 | 0.158 | 25 | -264.51 | 264.337 | -0.4422 | 0/4 | DISABLE |
| OrderBlockRetestShort | 554 | 0.3195 | -0.4047 | -0.4047 | -2.02 | 0.188 | 13 | -247.788 | 247.359 | -0.4615 | 0/4 | DISABLE |
| ICT_OTE_DiscountLong | 311 | 0.3055 | -0.488 | -0.488 | -2.44 | 0.141 | 10 | -168.218 | 168.221 | -0.5346 | 0/4 | DISABLE |
| ICT_OTE_PremiumShort | 196 | 0.4082 | -0.338 | -0.338 | -1.69 | 0.269 | 7 | -81.27 | 81.08 | -0.3831 | 0/4 | DISABLE |
| RangeBoundarySnapbackLong | 144 | 0.3194 | -0.4181 | -0.4181 | -2.09 | 0.146 | 10 | -71.763 | 71.379 | -0.4612 | 0/4 | DISABLE |
| LiquiditySweepReversalLong | 64 | 0.3125 | -0.285 | -0.285 | -1.42 | 0.309 | 7 | -27.356 | 27.671 | -0.3443 | 1/4 | DISABLE |
| ValueAreaLowRejection | 50 | 0.26 | -0.4466 | -0.4466 | -2.23 | 0.106 | 8 | -28.626 | 28.169 | -0.4923 | 0/4 | DISABLE |
| LiquiditySweepReversalShort | 48 | 0.375 | -0.3004 | -0.3004 | -1.5 | 0.204 | 5 | -21.261 | 21.072 | -0.3398 | 0/4 | DISABLE |
| RangeBoundarySnapbackShort | 37 | 0.4865 | -0.1663 | -0.1663 | -0.83 | 0.45 | 4 | -11.714 | 12.051 | -0.2143 | 0/4 | DISABLE |
| ICT_SweepMSS_FVGLong | 28 | 0.25 | -0.3882 | -0.3882 | -1.94 | 0.261 | 11 | -16.566 | 16.507 | -0.4596 | 1/4 | INSUFFICIENT |
| ICT_SweepMSS_FVGShort | 9 | 0.6667 | -0.0377 | -0.0377 | -0.19 | 0.824 | 3 | None | None | None | n/a | INSUFFICIENT |
| ValueAreaHighRejection | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | 1 | None | None | None | n/a | INSUFFICIENT |
| VWAPMeanReversionSnapbackLong | 1 | 0.0 | -1.1849 | -1.1849 | -5.92 | 0.0 | 1 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| TrendPullbackShort::BEARISH_TREND | 571 | 0.3363 | -0.4027 | -0.4027 | -2.01 | 0.161 | DISABLE |
| OrderBlockRetestShort::BEARISH_TREND | 535 | 0.3121 | -0.4124 | -0.4124 | -2.06 | 0.182 | DISABLE |
| ICT_OTE_DiscountLong::BULLISH_TREND | 288 | 0.2986 | -0.4924 | -0.4924 | -2.46 | 0.144 | DISABLE |
| ICT_OTE_PremiumShort::BEARISH_TREND | 182 | 0.4121 | -0.3164 | -0.3164 | -1.58 | 0.289 | DISABLE |
| RangeBoundarySnapbackLong::MEAN_REVERSION_RANGE | 144 | 0.3194 | -0.4181 | -0.4181 | -2.09 | 0.146 | DISABLE |
| LiquiditySweepReversalLong::MEAN_REVERSION_RANGE | 64 | 0.3125 | -0.285 | -0.285 | -1.42 | 0.309 | DISABLE |
| ValueAreaLowRejection::MEAN_REVERSION_RANGE | 50 | 0.26 | -0.4466 | -0.4466 | -2.23 | 0.106 | DISABLE |
| LiquiditySweepReversalShort::MEAN_REVERSION_RANGE | 48 | 0.375 | -0.3004 | -0.3004 | -1.5 | 0.204 | DISABLE |
| RangeBoundarySnapbackShort::MEAN_REVERSION_RANGE | 37 | 0.4865 | -0.1663 | -0.1663 | -0.83 | 0.45 | DISABLE |
| TrendPullbackShort::DAY_TRADE_MOMENTUM | 37 | 0.2432 | -0.3288 | -0.3288 | -1.64 | 0.094 | DISABLE |
| ICT_SweepMSS_FVGLong::MEAN_REVERSION_RANGE | 28 | 0.25 | -0.3882 | -0.3882 | -1.94 | 0.261 | INSUFFICIENT |
| ICT_OTE_DiscountLong::DAY_TRADE_MOMENTUM | 23 | 0.3913 | -0.4331 | -0.4331 | -2.17 | 0.087 | INSUFFICIENT |
| OrderBlockRetestShort::DAY_TRADE_MOMENTUM | 19 | 0.5263 | -0.1879 | -0.1879 | -0.94 | 0.425 | INSUFFICIENT |
| ICT_OTE_PremiumShort::DAY_TRADE_MOMENTUM | 14 | 0.3571 | -0.6182 | -0.6182 | -3.09 | 0.103 | INSUFFICIENT |
| ICT_SweepMSS_FVGShort::MEAN_REVERSION_RANGE | 9 | 0.6667 | -0.0377 | -0.0377 | -0.19 | 0.824 | INSUFFICIENT |
| ValueAreaHighRejection::MEAN_REVERSION_RANGE | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | INSUFFICIENT |
| VWAPMeanReversionSnapbackLong::MEAN_REVERSION_RANGE | 1 | 0.0 | -1.1849 | -1.1849 | -5.92 | 0.0 | INSUFFICIENT |

## By Symbol

| Symbol | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| DOGEUSDT | 296 | 0.2872 | -0.4136 | -0.4136 | -2.07 | 0.166 | DISABLE |
| NEARUSDT | 286 | 0.3462 | -0.4137 | -0.4137 | -2.07 | 0.186 | DISABLE |
| AVAXUSDT | 241 | 0.3278 | -0.4384 | -0.4384 | -2.19 | 0.156 | DISABLE |
| ADAUSDT | 235 | 0.3787 | -0.3681 | -0.3681 | -1.84 | 0.258 | DISABLE |
| LINKUSDT | 228 | 0.3202 | -0.4324 | -0.4324 | -2.16 | 0.19 | DISABLE |
| XRPUSDT | 191 | 0.4188 | -0.3641 | -0.3641 | -1.82 | 0.182 | DISABLE |
| SOLUSDT | 171 | 0.3567 | -0.4116 | -0.4116 | -2.06 | 0.159 | DISABLE |
| ETHUSDT | 148 | 0.2703 | -0.4035 | -0.4035 | -2.02 | 0.149 | DISABLE |
| BNBUSDT | 144 | 0.3056 | -0.3366 | -0.3366 | -1.68 | 0.192 | DISABLE |
| BTCUSDT | 112 | 0.2857 | -0.3533 | -0.3533 | -1.77 | 0.149 | DISABLE |