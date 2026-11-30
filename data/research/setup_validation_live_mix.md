# Setup Validation Report

Runtime: 2.9 min. Total trades: 2088. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| TrendPullbackShort | 621 | 0.3269 | -0.4075 | -0.4075 | -2.04 | 0.153 | 26 | -275.646 | 275.724 | -0.4521 | 0/4 | DISABLE |
| OrderBlockRetestShort | 561 | 0.3209 | -0.4064 | -0.4064 | -2.03 | 0.187 | 13 | -251.228 | 251.084 | -0.4624 | 0/4 | DISABLE |
| ICT_OTE_DiscountLong | 318 | 0.3019 | -0.494 | -0.494 | -2.47 | 0.138 | 10 | -174.308 | 173.896 | -0.5445 | 0/4 | DISABLE |
| ICT_OTE_PremiumShort | 202 | 0.401 | -0.341 | -0.341 | -1.71 | 0.271 | 7 | -85.159 | 85.395 | -0.386 | 0/4 | DISABLE |
| RangeBoundarySnapbackLong | 144 | 0.3194 | -0.4189 | -0.4189 | -2.09 | 0.144 | 10 | -71.845 | 71.581 | -0.462 | 0/4 | DISABLE |
| LiquiditySweepReversalLong | 63 | 0.3175 | -0.2812 | -0.2812 | -1.41 | 0.315 | 7 | -26.497 | 26.754 | -0.3413 | 0/4 | DISABLE |
| ValueAreaLowRejection | 50 | 0.26 | -0.4466 | -0.4466 | -2.23 | 0.106 | 8 | -28.626 | 28.169 | -0.4923 | 0/4 | DISABLE |
| LiquiditySweepReversalShort | 49 | 0.3878 | -0.2936 | -0.2936 | -1.47 | 0.205 | 5 | -20.97 | 21.039 | -0.3321 | 0/4 | DISABLE |
| RangeBoundarySnapbackShort | 37 | 0.4865 | -0.1665 | -0.1665 | -0.83 | 0.45 | 4 | -11.721 | 12.064 | -0.2145 | 0/4 | DISABLE |
| ICT_SweepMSS_FVGLong | 30 | 0.2667 | -0.3646 | -0.3646 | -1.82 | 0.262 | 11 | -16.787 | 16.452 | -0.4303 | 1/4 | DISABLE |
| ICT_SweepMSS_FVGShort | 10 | 0.6 | -0.059 | -0.059 | -0.29 | 0.729 | 3 | -3.514 | 3.501 | -0.166 | n/a | INSUFFICIENT |
| ValueAreaHighRejection | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | 1 | None | None | None | n/a | INSUFFICIENT |
| VWAPMeanReversionSnapbackLong | 1 | 0.0 | -1.1849 | -1.1849 | -5.92 | 0.0 | 1 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| TrendPullbackShort::BEARISH_TREND | 584 | 0.3322 | -0.4124 | -0.4124 | -2.06 | 0.156 | DISABLE |
| OrderBlockRetestShort::BEARISH_TREND | 542 | 0.3137 | -0.414 | -0.414 | -2.07 | 0.181 | DISABLE |
| ICT_OTE_DiscountLong::BULLISH_TREND | 292 | 0.2945 | -0.4965 | -0.4965 | -2.48 | 0.141 | DISABLE |
| ICT_OTE_PremiumShort::BEARISH_TREND | 186 | 0.4086 | -0.3166 | -0.3166 | -1.58 | 0.295 | DISABLE |
| RangeBoundarySnapbackLong::MEAN_REVERSION_RANGE | 144 | 0.3194 | -0.4189 | -0.4189 | -2.09 | 0.144 | DISABLE |
| LiquiditySweepReversalLong::MEAN_REVERSION_RANGE | 63 | 0.3175 | -0.2812 | -0.2812 | -1.41 | 0.315 | DISABLE |
| ValueAreaLowRejection::MEAN_REVERSION_RANGE | 50 | 0.26 | -0.4466 | -0.4466 | -2.23 | 0.106 | DISABLE |
| LiquiditySweepReversalShort::MEAN_REVERSION_RANGE | 49 | 0.3878 | -0.2936 | -0.2936 | -1.47 | 0.205 | DISABLE |
| RangeBoundarySnapbackShort::MEAN_REVERSION_RANGE | 37 | 0.4865 | -0.1665 | -0.1665 | -0.83 | 0.45 | DISABLE |
| TrendPullbackShort::DAY_TRADE_MOMENTUM | 37 | 0.2432 | -0.3288 | -0.3288 | -1.64 | 0.094 | DISABLE |
| ICT_SweepMSS_FVGLong::MEAN_REVERSION_RANGE | 30 | 0.2667 | -0.3646 | -0.3646 | -1.82 | 0.262 | DISABLE |
| ICT_OTE_DiscountLong::DAY_TRADE_MOMENTUM | 26 | 0.3846 | -0.4658 | -0.4658 | -2.33 | 0.098 | INSUFFICIENT |
| OrderBlockRetestShort::DAY_TRADE_MOMENTUM | 19 | 0.5263 | -0.1879 | -0.1879 | -0.94 | 0.425 | INSUFFICIENT |
| ICT_OTE_PremiumShort::DAY_TRADE_MOMENTUM | 16 | 0.3125 | -0.6245 | -0.6245 | -3.12 | 0.09 | INSUFFICIENT |
| ICT_SweepMSS_FVGShort::MEAN_REVERSION_RANGE | 10 | 0.6 | -0.059 | -0.059 | -0.29 | 0.729 | INSUFFICIENT |
| ValueAreaHighRejection::MEAN_REVERSION_RANGE | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | INSUFFICIENT |
| VWAPMeanReversionSnapbackLong::MEAN_REVERSION_RANGE | 1 | 0.0 | -1.1849 | -1.1849 | -5.92 | 0.0 | INSUFFICIENT |

## By Symbol

| Symbol | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| DOGEUSDT | 299 | 0.2876 | -0.4135 | -0.4135 | -2.07 | 0.166 | DISABLE |
| NEARUSDT | 292 | 0.3459 | -0.4192 | -0.4192 | -2.1 | 0.182 | DISABLE |
| AVAXUSDT | 245 | 0.3265 | -0.441 | -0.441 | -2.2 | 0.155 | DISABLE |
| ADAUSDT | 239 | 0.3808 | -0.3666 | -0.3666 | -1.83 | 0.265 | DISABLE |
| LINKUSDT | 231 | 0.316 | -0.4382 | -0.4382 | -2.19 | 0.186 | DISABLE |
| XRPUSDT | 194 | 0.4175 | -0.3673 | -0.3673 | -1.84 | 0.181 | DISABLE |
| SOLUSDT | 174 | 0.3506 | -0.4155 | -0.4155 | -2.08 | 0.155 | DISABLE |
| ETHUSDT | 152 | 0.2697 | -0.4132 | -0.4132 | -2.07 | 0.143 | DISABLE |
| BNBUSDT | 147 | 0.3061 | -0.3407 | -0.3407 | -1.7 | 0.19 | DISABLE |
| BTCUSDT | 115 | 0.2783 | -0.368 | -0.368 | -1.84 | 0.14 | DISABLE |