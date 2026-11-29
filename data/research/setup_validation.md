# Setup Validation Report

Runtime: 2.4 min. Total trades: 4047. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| TSMomentumVolScaledLong | 309 | 0.2427 | -0.4342 | -0.4342 | -2.17 | 0.117 | 14 | -148.982 | 148.616 | -0.4773 | 0/4 | DISABLE |
| OrderBlockRetestShort | 291 | 0.3333 | -0.3893 | -0.3893 | -1.95 | 0.215 | 15 | -130.863 | 131.106 | -0.4463 | 0/4 | DISABLE |
| ChartPattern_DoubleTop | 287 | 0.2578 | -0.4573 | -0.4573 | -2.29 | 0.128 | 23 | -147.373 | 147.29 | -0.506 | 0/4 | DISABLE |
| BreakOfStructureShort | 246 | 0.2764 | -0.4855 | -0.4855 | -2.43 | 0.131 | 13 | -135.031 | 135.07 | -0.5311 | 0/4 | DISABLE |
| TSMomentumVolScaledShort | 242 | 0.4752 | -0.2198 | -0.2198 | -1.1 | 0.351 | 15 | -67.462 | 67.711 | -0.2635 | 0/4 | DISABLE |
| OrderBlockRetestLong | 240 | 0.25 | -0.4983 | -0.4983 | -2.49 | 0.105 | 17 | -133.848 | 133.399 | -0.5418 | 0/4 | DISABLE |
| ChartPattern_DoubleBottom | 219 | 0.2237 | -0.4823 | -0.4823 | -2.41 | 0.112 | 16 | -119.755 | 119.26 | -0.5326 | 0/4 | DISABLE |
| MACDMomentumAccelerationShort | 201 | 0.2388 | -0.4619 | -0.4619 | -2.31 | 0.16 | 14 | -107.125 | 106.929 | -0.5233 | 0/4 | DISABLE |
| DonchianATRBreakoutShort | 162 | 0.2284 | -0.5247 | -0.5247 | -2.62 | 0.148 | 13 | -98.671 | 98.591 | -0.5909 | 0/4 | DISABLE |
| ICT_OTE_DiscountLong | 157 | 0.3121 | -0.4478 | -0.4478 | -2.24 | 0.155 | 8 | -83.981 | 83.568 | -0.4988 | 0/4 | DISABLE |
| ICT_OTE_PremiumShort | 155 | 0.3613 | -0.3804 | -0.3804 | -1.9 | 0.221 | 9 | -72.565 | 72.545 | -0.4326 | 0/4 | DISABLE |
| MACDMomentumAccelerationLong | 153 | 0.2549 | -0.4331 | -0.4331 | -2.17 | 0.159 | 19 | -78.162 | 77.844 | -0.4899 | 0/4 | DISABLE |
| TTMSqueezeShort | 150 | 0.32 | -0.4251 | -0.4251 | -2.13 | 0.161 | 11 | -76.145 | 75.826 | -0.4724 | 0/4 | DISABLE |
| ChartPattern_InverseHeadAndShoulders | 143 | 0.2378 | -0.4296 | -0.4296 | -2.15 | 0.129 | 13 | -72.229 | 71.996 | -0.474 | 0/4 | DISABLE |
| BreakOfStructureLong | 135 | 0.2074 | -0.5495 | -0.5495 | -2.75 | 0.067 | 22 | -84.713 | 84.467 | -0.5818 | 0/4 | DISABLE |
| ChartPattern_HeadAndShoulders | 133 | 0.2556 | -0.4849 | -0.4849 | -2.42 | 0.133 | 12 | -76.441 | 76.143 | -0.5393 | 0/4 | DISABLE |
| TrendPullbackLong | 115 | 0.3304 | -0.4581 | -0.4581 | -2.29 | 0.16 | 6 | -63.901 | 63.436 | -0.5097 | 0/4 | DISABLE |
| DonchianATRBreakoutLong | 101 | 0.1782 | -0.5772 | -0.5772 | -2.89 | 0.138 | 20 | -69.699 | 69.611 | -0.6434 | 0/4 | DISABLE |
| TrendPullbackShort | 99 | 0.3535 | -0.3895 | -0.3895 | -1.95 | 0.166 | 6 | -48.237 | 48.172 | -0.4317 | 0/4 | DISABLE |
| RangeBoundarySnapbackLong | 92 | 0.3478 | -0.3965 | -0.3965 | -1.98 | 0.117 | 7 | -44.645 | 44.215 | -0.4236 | 0/4 | DISABLE |
| BollingerMeanReversionShort | 65 | 0.3385 | -0.3552 | -0.3552 | -1.78 | 0.214 | 9 | -31.3 | 31.102 | -0.416 | 0/4 | DISABLE |
| TTMSqueezeLong | 50 | 0.26 | -0.529 | -0.529 | -2.64 | 0.055 | 22 | -33.002 | 32.664 | -0.5583 | 0/4 | DISABLE |
| ChartPattern_AscendingTriangle | 42 | 0.2381 | -0.528 | -0.528 | -2.64 | 0.057 | 7 | -27.444 | 26.841 | -0.5467 | 0/4 | DISABLE |
| ChartPattern_DescendingTriangle | 41 | 0.3415 | -0.3527 | -0.3527 | -1.76 | 0.344 | 6 | -22.658 | 22.807 | -0.4012 | 0/4 | DISABLE |
| LiquiditySweepReversalLong | 36 | 0.3056 | -0.3421 | -0.3421 | -1.71 | 0.25 | 11 | -18.714 | 18.868 | -0.3961 | 1/4 | DISABLE |
| LiquiditySweepReversalShort | 34 | 0.4118 | -0.2437 | -0.2437 | -1.22 | 0.31 | 7 | -13.858 | 13.899 | -0.2981 | 0/4 | DISABLE |
| ValueAreaLowRejection | 33 | 0.2121 | -0.5181 | -0.5181 | -2.59 | 0.066 | 8 | -22.198 | 21.809 | -0.5459 | 0/4 | DISABLE |
| FairValueGapFillLong | 25 | 0.24 | -0.2703 | -0.2703 | -1.35 | 0.297 | 9 | -11.599 | 11.492 | -0.3458 | 0/4 | INSUFFICIENT |
| RangeBoundarySnapbackShort | 22 | 0.5 | -0.2831 | -0.2831 | -1.42 | 0.235 | 4 | -10.731 | 10.799 | -0.3145 | 0/4 | INSUFFICIENT |
| BearishBreakdown | 22 | 0.5 | -0.1564 | -0.1564 | -0.78 | 0.532 | 3 | -8.86 | 9.149 | -0.2377 | 1/4 | INSUFFICIENT |
| FairValueGapFillShort | 13 | 0.6154 | -0.1475 | -0.1475 | -0.74 | 0.381 | 2 | -4.586 | 4.562 | -0.1747 | n/a | INSUFFICIENT |
| ICT_SweepMSS_FVGLong | 12 | 0.3333 | -0.179 | -0.179 | -0.9 | 0.672 | 6 | -7.948 | 7.992 | -0.3385 | n/a | INSUFFICIENT |
| BollingerSqueezeBreakoutLong | 9 | 0.2222 | -0.4348 | -0.4348 | -2.17 | 0.083 | 5 | None | None | None | n/a | INSUFFICIENT |
| OpeningRangeBreakout | 9 | 0.0 | -0.8642 | -0.8642 | -4.32 | 0.0 | 9 | None | None | None | n/a | INSUFFICIENT |
| ValueAreaHighRejection | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | 1 | None | None | None | n/a | INSUFFICIENT |
| ICT_SweepMSS_FVGShort | 2 | 0.5 | -0.545 | -0.545 | -2.73 | 0.139 | 1 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| TSMomentumVolScaledLong::BULLISH_TREND | 292 | 0.2432 | -0.4389 | -0.4389 | -2.19 | 0.119 | DISABLE |
| OrderBlockRetestShort::BEARISH_TREND | 280 | 0.3286 | -0.393 | -0.393 | -1.96 | 0.216 | DISABLE |
| BreakOfStructureShort::BEARISH_TREND | 237 | 0.2616 | -0.5085 | -0.5085 | -2.54 | 0.102 | DISABLE |
| TSMomentumVolScaledShort::BEARISH_TREND | 233 | 0.4764 | -0.2235 | -0.2235 | -1.12 | 0.347 | DISABLE |
| OrderBlockRetestLong::BULLISH_TREND | 229 | 0.2402 | -0.5146 | -0.5146 | -2.57 | 0.091 | DISABLE |
| ChartPattern_DoubleTop::BEARISH_TREND | 211 | 0.2227 | -0.4897 | -0.4897 | -2.45 | 0.125 | DISABLE |
| MACDMomentumAccelerationShort::BEARISH_TREND | 188 | 0.234 | -0.4641 | -0.4641 | -2.32 | 0.161 | DISABLE |
| ChartPattern_DoubleBottom::BULLISH_TREND | 163 | 0.2209 | -0.4869 | -0.4869 | -2.43 | 0.125 | DISABLE |
| DonchianATRBreakoutShort::BEARISH_TREND | 159 | 0.2264 | -0.5422 | -0.5422 | -2.71 | 0.133 | DISABLE |
| TTMSqueezeShort::BEARISH_TREND | 148 | 0.3243 | -0.4249 | -0.4249 | -2.12 | 0.162 | DISABLE |
| MACDMomentumAccelerationLong::BULLISH_TREND | 146 | 0.2466 | -0.4462 | -0.4462 | -2.23 | 0.155 | DISABLE |
| ICT_OTE_PremiumShort::BEARISH_TREND | 142 | 0.3662 | -0.3486 | -0.3486 | -1.74 | 0.244 | DISABLE |
| ICT_OTE_DiscountLong::BULLISH_TREND | 137 | 0.2993 | -0.4534 | -0.4534 | -2.27 | 0.161 | DISABLE |
| BreakOfStructureLong::BULLISH_TREND | 132 | 0.2121 | -0.5431 | -0.5431 | -2.72 | 0.069 | DISABLE |
| TrendPullbackLong::BULLISH_TREND | 110 | 0.3091 | -0.4982 | -0.4982 | -2.49 | 0.109 | DISABLE |
| ChartPattern_HeadAndShoulders::BEARISH_TREND | 107 | 0.2617 | -0.5202 | -0.5202 | -2.6 | 0.106 | DISABLE |
| DonchianATRBreakoutLong::BULLISH_TREND | 100 | 0.18 | -0.5705 | -0.5705 | -2.85 | 0.141 | DISABLE |
| TrendPullbackShort::BEARISH_TREND | 97 | 0.3608 | -0.3842 | -0.3842 | -1.92 | 0.171 | DISABLE |
| RangeBoundarySnapbackLong::MEAN_REVERSION_RANGE | 92 | 0.3478 | -0.3965 | -0.3965 | -1.98 | 0.117 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::BULLISH_TREND | 83 | 0.2651 | -0.4277 | -0.4277 | -2.14 | 0.137 | DISABLE |
| BollingerMeanReversionShort::MEAN_REVERSION_RANGE | 65 | 0.3385 | -0.3552 | -0.3552 | -1.78 | 0.214 | DISABLE |
| TTMSqueezeLong::BULLISH_TREND | 44 | 0.2273 | -0.5849 | -0.5849 | -2.92 | 0.05 | DISABLE |
| ChartPattern_DoubleTop::MEAN_REVERSION_RANGE | 43 | 0.4651 | -0.2407 | -0.2407 | -1.2 | 0.244 | DISABLE |
| ChartPattern_DoubleBottom::MEAN_REVERSION_RANGE | 43 | 0.2093 | -0.4674 | -0.4674 | -2.34 | 0.07 | DISABLE |
| LiquiditySweepReversalLong::MEAN_REVERSION_RANGE | 36 | 0.3056 | -0.3421 | -0.3421 | -1.71 | 0.25 | DISABLE |
| ChartPattern_DescendingTriangle::BEARISH_TREND | 35 | 0.3429 | -0.3765 | -0.3765 | -1.88 | 0.313 | DISABLE |
| LiquiditySweepReversalShort::MEAN_REVERSION_RANGE | 34 | 0.4118 | -0.2437 | -0.2437 | -1.22 | 0.31 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::MEAN_REVERSION_RANGE | 33 | 0.1818 | -0.4083 | -0.4083 | -2.04 | 0.147 | DISABLE |
| ValueAreaLowRejection::MEAN_REVERSION_RANGE | 33 | 0.2121 | -0.5181 | -0.5181 | -2.59 | 0.066 | DISABLE |
| ChartPattern_DoubleTop::BULLISH_TREND | 28 | 0.2143 | -0.5 | -0.5 | -2.5 | 0.059 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::BULLISH_TREND | 27 | 0.2593 | -0.5211 | -0.5211 | -2.61 | 0.053 | INSUFFICIENT |
| FairValueGapFillLong::MEAN_REVERSION_RANGE | 25 | 0.24 | -0.2703 | -0.2703 | -1.35 | 0.297 | INSUFFICIENT |
| RangeBoundarySnapbackShort::MEAN_REVERSION_RANGE | 22 | 0.5 | -0.2831 | -0.2831 | -1.42 | 0.235 | INSUFFICIENT |
| BearishBreakdown::BEARISH_TREND | 21 | 0.5238 | -0.1519 | -0.1519 | -0.76 | 0.55 | INSUFFICIENT |
| ICT_OTE_DiscountLong::DAY_TRADE_MOMENTUM | 20 | 0.4 | -0.4091 | -0.4091 | -2.05 | 0.106 | INSUFFICIENT |
| TSMomentumVolScaledLong::DAY_TRADE_MOMENTUM | 17 | 0.2353 | -0.3535 | -0.3535 | -1.77 | 0.052 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::MEAN_REVERSION_RANGE | 16 | 0.1875 | -0.4114 | -0.4114 | -2.06 | 0.288 | INSUFFICIENT |
| ChartPattern_InverseHeadAndShoulders::BEARISH_TREND | 16 | 0.1875 | -0.4926 | -0.4926 | -2.46 | 0.065 | INSUFFICIENT |
| FairValueGapFillShort::MEAN_REVERSION_RANGE | 13 | 0.6154 | -0.1475 | -0.1475 | -0.74 | 0.381 | INSUFFICIENT |
| ICT_OTE_PremiumShort::DAY_TRADE_MOMENTUM | 13 | 0.3077 | -0.7285 | -0.7285 | -3.64 | 0.074 | INSUFFICIENT |
| MACDMomentumAccelerationShort::DAY_TRADE_MOMENTUM | 13 | 0.3077 | -0.4294 | -0.4294 | -2.15 | 0.139 | INSUFFICIENT |
| ICT_SweepMSS_FVGLong::MEAN_REVERSION_RANGE | 12 | 0.3333 | -0.179 | -0.179 | -0.9 | 0.672 | INSUFFICIENT |
| OrderBlockRetestShort::DAY_TRADE_MOMENTUM | 11 | 0.4545 | -0.2957 | -0.2957 | -1.48 | 0.188 | INSUFFICIENT |
| ChartPattern_DoubleBottom::BEARISH_TREND | 11 | 0.1818 | -0.5763 | -0.5763 | -2.88 | 0.039 | INSUFFICIENT |
| OrderBlockRetestLong::DAY_TRADE_MOMENTUM | 11 | 0.4545 | -0.1594 | -0.1594 | -0.8 | 0.551 | INSUFFICIENT |
| ChartPattern_InverseHeadAndShoulders::DAY_TRADE_MOMENTUM | 11 | 0.2727 | -0.4157 | -0.4157 | -2.08 | 0.108 | INSUFFICIENT |
| TSMomentumVolScaledShort::DAY_TRADE_MOMENTUM | 9 | 0.4444 | -0.1247 | -0.1247 | -0.62 | 0.509 | INSUFFICIENT |
| BreakOfStructureShort::DAY_TRADE_MOMENTUM | 9 | 0.6667 | 0.1209 | 0.1209 | 0.6 | 1.346 | INSUFFICIENT |
| BollingerSqueezeBreakoutLong::BULLISH_TREND | 9 | 0.2222 | -0.4348 | -0.4348 | -2.17 | 0.083 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::BULLISH_TREND | 9 | 0.3333 | -0.2361 | -0.2361 | -1.18 | 0.214 | INSUFFICIENT |
| OpeningRangeBreakout::BULLISH_TREND | 9 | 0.0 | -0.8642 | -0.8642 | -4.32 | 0.0 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::BEARISH_TREND | 9 | 0.2222 | -0.6301 | -0.6301 | -3.15 | 0.069 | INSUFFICIENT |
| MACDMomentumAccelerationLong::DAY_TRADE_MOMENTUM | 7 | 0.4286 | -0.1595 | -0.1595 | -0.8 | 0.341 | INSUFFICIENT |
| TTMSqueezeLong::DAY_TRADE_MOMENTUM | 6 | 0.5 | -0.1187 | -0.1187 | -0.59 | 0.214 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::MEAN_REVERSION_RANGE | 6 | 0.1667 | -0.4062 | -0.4062 | -2.03 | 0.05 | INSUFFICIENT |
| TrendPullbackLong::DAY_TRADE_MOMENTUM | 5 | 0.8 | 0.4242 | 0.4242 | 2.12 | 2.698 | INSUFFICIENT |
| ChartPattern_DoubleTop::DAY_TRADE_MOMENTUM | 5 | 0.2 | -0.7161 | -0.7161 | -3.58 | 0.048 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::MEAN_REVERSION_RANGE | 4 | 0.25 | -0.4026 | -0.4026 | -2.01 | 0.014 | INSUFFICIENT |
| DonchianATRBreakoutShort::DAY_TRADE_MOMENTUM | 3 | 0.3333 | 0.4042 | 0.4042 | 2.02 | 4.584 | INSUFFICIENT |
| BreakOfStructureLong::DAY_TRADE_MOMENTUM | 3 | 0.0 | -0.8323 | -0.8323 | -4.16 | 0.0 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::BULLISH_TREND | 2 | 0.5 | 0.1649 | 0.1649 | 0.82 | 1.27 | INSUFFICIENT |
| ChartPattern_DoubleBottom::DAY_TRADE_MOMENTUM | 2 | 1.0 | 0.0913 | 0.0913 | 0.46 | None | INSUFFICIENT |
| ValueAreaHighRejection::MEAN_REVERSION_RANGE | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | INSUFFICIENT |
| TTMSqueezeShort::DAY_TRADE_MOMENTUM | 2 | 0.0 | -0.4376 | -0.4376 | -2.19 | 0.0 | INSUFFICIENT |
| TrendPullbackShort::DAY_TRADE_MOMENTUM | 2 | 0.0 | -0.6447 | -0.6447 | -3.22 | 0.0 | INSUFFICIENT |
| ICT_SweepMSS_FVGShort::MEAN_REVERSION_RANGE | 2 | 0.5 | -0.545 | -0.545 | -2.73 | 0.139 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::DAY_TRADE_MOMENTUM | 1 | 0.0 | -0.1188 | -0.1188 | -0.59 | 0.0 | INSUFFICIENT |
| BearishBreakdown::DAY_TRADE_MOMENTUM | 1 | 0.0 | -0.251 | -0.251 | -1.26 | 0.0 | INSUFFICIENT |
| DonchianATRBreakoutLong::DAY_TRADE_MOMENTUM | 1 | 0.0 | -1.2408 | -1.2408 | -6.2 | 0.0 | INSUFFICIENT |

## By Symbol

| Symbol | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| NEARUSDT | 587 | 0.293 | -0.4665 | -0.4665 | -2.33 | 0.171 | DISABLE |
| DOGEUSDT | 570 | 0.2947 | -0.4336 | -0.4336 | -2.17 | 0.153 | DISABLE |
| ADAUSDT | 524 | 0.3206 | -0.4289 | -0.4289 | -2.14 | 0.183 | DISABLE |
| AVAXUSDT | 433 | 0.2818 | -0.469 | -0.469 | -2.35 | 0.148 | DISABLE |
| LINKUSDT | 426 | 0.3052 | -0.4686 | -0.4686 | -2.34 | 0.151 | DISABLE |
| SOLUSDT | 354 | 0.3107 | -0.3977 | -0.3977 | -1.99 | 0.17 | DISABLE |
| XRPUSDT | 353 | 0.3059 | -0.4053 | -0.4053 | -2.03 | 0.166 | DISABLE |
| ETHUSDT | 292 | 0.2089 | -0.4504 | -0.4504 | -2.25 | 0.1 | DISABLE |
| BNBUSDT | 270 | 0.2741 | -0.3648 | -0.3648 | -1.82 | 0.172 | DISABLE |
| BTCUSDT | 238 | 0.2353 | -0.4023 | -0.4023 | -2.01 | 0.105 | DISABLE |