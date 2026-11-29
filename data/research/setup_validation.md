# Setup Validation Report

Runtime: 2.1 min. Total trades: 4085. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| TSMomentumVolScaledLong | 311 | 0.2412 | -0.4338 | -0.4338 | -2.17 | 0.116 | 14 | -149.619 | 149.21 | -0.4766 | 0/4 | DISABLE |
| OrderBlockRetestShort | 296 | 0.3345 | -0.3904 | -0.3904 | -1.95 | 0.213 | 15 | -133.631 | 133.525 | -0.4465 | 0/4 | DISABLE |
| ChartPattern_DoubleTop | 293 | 0.256 | -0.466 | -0.466 | -2.33 | 0.124 | 20 | -152.218 | 152.112 | -0.514 | 0/4 | DISABLE |
| BreakOfStructureShort | 249 | 0.2771 | -0.4823 | -0.4823 | -2.41 | 0.132 | 13 | -137.175 | 136.805 | -0.5272 | 0/4 | DISABLE |
| TSMomentumVolScaledShort | 247 | 0.4656 | -0.224 | -0.224 | -1.12 | 0.342 | 15 | -70.186 | 70.577 | -0.2669 | 0/4 | DISABLE |
| OrderBlockRetestLong | 238 | 0.2521 | -0.5005 | -0.5005 | -2.5 | 0.105 | 18 | -132.964 | 132.463 | -0.5444 | 0/4 | DISABLE |
| ChartPattern_DoubleBottom | 218 | 0.2248 | -0.4806 | -0.4806 | -2.4 | 0.113 | 16 | -119.187 | 118.557 | -0.5311 | 0/4 | DISABLE |
| MACDMomentumAccelerationShort | 201 | 0.2388 | -0.4614 | -0.4614 | -2.31 | 0.16 | 15 | -107.693 | 107.534 | -0.5228 | 0/4 | DISABLE |
| DonchianATRBreakoutShort | 163 | 0.2331 | -0.512 | -0.512 | -2.56 | 0.164 | 13 | -97.998 | 97.969 | -0.5773 | 0/4 | DISABLE |
| ICT_OTE_PremiumShort | 162 | 0.358 | -0.3823 | -0.3823 | -1.91 | 0.225 | 9 | -75.459 | 75.4 | -0.4322 | 0/4 | DISABLE |
| ICT_OTE_DiscountLong | 157 | 0.3121 | -0.4478 | -0.4478 | -2.24 | 0.155 | 8 | -83.981 | 83.568 | -0.4988 | 0/4 | DISABLE |
| TTMSqueezeShort | 157 | 0.3248 | -0.4306 | -0.4306 | -2.15 | 0.159 | 12 | -80.58 | 80.573 | -0.485 | 0/4 | DISABLE |
| MACDMomentumAccelerationLong | 154 | 0.2532 | -0.4384 | -0.4384 | -2.19 | 0.156 | 20 | -80.275 | 79.858 | -0.4951 | 0/4 | DISABLE |
| ChartPattern_InverseHeadAndShoulders | 143 | 0.2378 | -0.4296 | -0.4296 | -2.15 | 0.129 | 13 | -72.229 | 71.996 | -0.474 | 0/4 | DISABLE |
| BreakOfStructureLong | 135 | 0.2074 | -0.5495 | -0.5495 | -2.75 | 0.067 | 22 | -84.713 | 84.467 | -0.5818 | 0/4 | DISABLE |
| ChartPattern_HeadAndShoulders | 134 | 0.2537 | -0.486 | -0.486 | -2.43 | 0.131 | 12 | -76.772 | 76.423 | -0.54 | 0/4 | DISABLE |
| TrendPullbackLong | 115 | 0.3304 | -0.4581 | -0.4581 | -2.29 | 0.16 | 6 | -63.901 | 63.436 | -0.5097 | 0/4 | DISABLE |
| DonchianATRBreakoutLong | 101 | 0.1782 | -0.5757 | -0.5757 | -2.88 | 0.138 | 20 | -69.574 | 69.443 | -0.6419 | 0/4 | DISABLE |
| TrendPullbackShort | 101 | 0.3465 | -0.4065 | -0.4065 | -2.03 | 0.158 | 6 | -51.578 | 51.057 | -0.4484 | 0/4 | DISABLE |
| RangeBoundarySnapbackLong | 93 | 0.3441 | -0.3938 | -0.3938 | -1.97 | 0.117 | 7 | -45.251 | 44.932 | -0.4205 | 0/4 | DISABLE |
| BollingerMeanReversionShort | 68 | 0.3235 | -0.3592 | -0.3592 | -1.8 | 0.205 | 10 | -32.554 | 32.724 | -0.4173 | 0/4 | DISABLE |
| TTMSqueezeLong | 50 | 0.26 | -0.529 | -0.529 | -2.64 | 0.055 | 22 | -33.002 | 32.664 | -0.5583 | 0/4 | DISABLE |
| ChartPattern_AscendingTriangle | 41 | 0.2439 | -0.5105 | -0.5105 | -2.55 | 0.06 | 7 | -26.493 | 26.05 | -0.5291 | 0/4 | DISABLE |
| ChartPattern_DescendingTriangle | 41 | 0.3415 | -0.3527 | -0.3527 | -1.76 | 0.344 | 6 | -22.658 | 22.807 | -0.4012 | 0/4 | DISABLE |
| LiquiditySweepReversalLong | 36 | 0.3056 | -0.3421 | -0.3421 | -1.71 | 0.25 | 11 | -18.714 | 18.868 | -0.3961 | 1/4 | DISABLE |
| LiquiditySweepReversalShort | 34 | 0.4118 | -0.2437 | -0.2437 | -1.22 | 0.31 | 7 | -13.858 | 13.899 | -0.2981 | 0/4 | DISABLE |
| ValueAreaLowRejection | 33 | 0.2121 | -0.5181 | -0.5181 | -2.59 | 0.066 | 8 | -22.198 | 21.809 | -0.5459 | 0/4 | DISABLE |
| FairValueGapFillLong | 24 | 0.25 | -0.2291 | -0.2291 | -1.15 | 0.341 | 8 | -10.139 | 10.006 | -0.3062 | 0/4 | INSUFFICIENT |
| BearishBreakdown | 22 | 0.5 | -0.1564 | -0.1564 | -0.78 | 0.532 | 3 | -8.86 | 9.149 | -0.2377 | 1/4 | INSUFFICIENT |
| RangeBoundarySnapbackShort | 20 | 0.5 | -0.2573 | -0.2573 | -1.29 | 0.254 | 4 | -9.551 | 9.36 | -0.2906 | 1/4 | INSUFFICIENT |
| FairValueGapFillShort | 13 | 0.6154 | -0.1475 | -0.1475 | -0.74 | 0.381 | 2 | -4.586 | 4.562 | -0.1747 | n/a | INSUFFICIENT |
| ICT_SweepMSS_FVGLong | 12 | 0.3333 | -0.179 | -0.179 | -0.9 | 0.672 | 6 | -7.948 | 7.992 | -0.3385 | n/a | INSUFFICIENT |
| BollingerSqueezeBreakoutLong | 9 | 0.2222 | -0.4348 | -0.4348 | -2.17 | 0.083 | 5 | None | None | None | n/a | INSUFFICIENT |
| OpeningRangeBreakout | 9 | 0.0 | -0.8642 | -0.8642 | -4.32 | 0.0 | 9 | None | None | None | n/a | INSUFFICIENT |
| ICT_SweepMSS_FVGShort | 3 | 0.3333 | -0.4467 | -0.4467 | -2.23 | 0.116 | 2 | None | None | None | n/a | INSUFFICIENT |
| ValueAreaHighRejection | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | 1 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| TSMomentumVolScaledLong::BULLISH_TREND | 293 | 0.2423 | -0.4395 | -0.4395 | -2.2 | 0.119 | DISABLE |
| OrderBlockRetestShort::BEARISH_TREND | 285 | 0.3298 | -0.3941 | -0.3941 | -1.97 | 0.214 | DISABLE |
| BreakOfStructureShort::BEARISH_TREND | 240 | 0.2625 | -0.5049 | -0.5049 | -2.52 | 0.104 | DISABLE |
| TSMomentumVolScaledShort::BEARISH_TREND | 238 | 0.4664 | -0.2278 | -0.2278 | -1.14 | 0.337 | DISABLE |
| OrderBlockRetestLong::BULLISH_TREND | 226 | 0.2434 | -0.5138 | -0.5138 | -2.57 | 0.093 | DISABLE |
| ChartPattern_DoubleTop::BEARISH_TREND | 217 | 0.2212 | -0.5005 | -0.5005 | -2.5 | 0.121 | DISABLE |
| MACDMomentumAccelerationShort::BEARISH_TREND | 188 | 0.234 | -0.4636 | -0.4636 | -2.32 | 0.162 | DISABLE |
| ChartPattern_DoubleBottom::BULLISH_TREND | 162 | 0.2222 | -0.4846 | -0.4846 | -2.42 | 0.126 | DISABLE |
| DonchianATRBreakoutShort::BEARISH_TREND | 160 | 0.2313 | -0.5291 | -0.5291 | -2.65 | 0.149 | DISABLE |
| TTMSqueezeShort::BEARISH_TREND | 155 | 0.329 | -0.4305 | -0.4305 | -2.15 | 0.161 | DISABLE |
| MACDMomentumAccelerationLong::BULLISH_TREND | 147 | 0.2449 | -0.4517 | -0.4517 | -2.26 | 0.152 | DISABLE |
| ICT_OTE_PremiumShort::BEARISH_TREND | 146 | 0.363 | -0.3574 | -0.3574 | -1.79 | 0.237 | DISABLE |
| ICT_OTE_DiscountLong::BULLISH_TREND | 137 | 0.2993 | -0.4534 | -0.4534 | -2.27 | 0.161 | DISABLE |
| BreakOfStructureLong::BULLISH_TREND | 132 | 0.2121 | -0.5431 | -0.5431 | -2.72 | 0.069 | DISABLE |
| TrendPullbackLong::BULLISH_TREND | 110 | 0.3091 | -0.4982 | -0.4982 | -2.49 | 0.109 | DISABLE |
| ChartPattern_HeadAndShoulders::BEARISH_TREND | 108 | 0.2593 | -0.5212 | -0.5212 | -2.61 | 0.105 | DISABLE |
| DonchianATRBreakoutLong::BULLISH_TREND | 100 | 0.18 | -0.5691 | -0.5691 | -2.85 | 0.141 | DISABLE |
| TrendPullbackShort::BEARISH_TREND | 99 | 0.3535 | -0.4017 | -0.4017 | -2.01 | 0.162 | DISABLE |
| RangeBoundarySnapbackLong::MEAN_REVERSION_RANGE | 93 | 0.3441 | -0.3938 | -0.3938 | -1.97 | 0.117 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::BULLISH_TREND | 83 | 0.2651 | -0.4277 | -0.4277 | -2.14 | 0.137 | DISABLE |
| BollingerMeanReversionShort::MEAN_REVERSION_RANGE | 68 | 0.3235 | -0.3592 | -0.3592 | -1.8 | 0.205 | DISABLE |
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
| FairValueGapFillLong::MEAN_REVERSION_RANGE | 24 | 0.25 | -0.2291 | -0.2291 | -1.15 | 0.341 | INSUFFICIENT |
| BearishBreakdown::BEARISH_TREND | 21 | 0.5238 | -0.1519 | -0.1519 | -0.76 | 0.55 | INSUFFICIENT |
| RangeBoundarySnapbackShort::MEAN_REVERSION_RANGE | 20 | 0.5 | -0.2573 | -0.2573 | -1.29 | 0.254 | INSUFFICIENT |
| ICT_OTE_DiscountLong::DAY_TRADE_MOMENTUM | 20 | 0.4 | -0.4091 | -0.4091 | -2.05 | 0.106 | INSUFFICIENT |
| TSMomentumVolScaledLong::DAY_TRADE_MOMENTUM | 18 | 0.2222 | -0.3411 | -0.3411 | -1.71 | 0.051 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::MEAN_REVERSION_RANGE | 16 | 0.1875 | -0.4114 | -0.4114 | -2.06 | 0.288 | INSUFFICIENT |
| ICT_OTE_PremiumShort::DAY_TRADE_MOMENTUM | 16 | 0.3125 | -0.6093 | -0.6093 | -3.05 | 0.157 | INSUFFICIENT |
| ChartPattern_InverseHeadAndShoulders::BEARISH_TREND | 16 | 0.1875 | -0.4926 | -0.4926 | -2.46 | 0.065 | INSUFFICIENT |
| FairValueGapFillShort::MEAN_REVERSION_RANGE | 13 | 0.6154 | -0.1475 | -0.1475 | -0.74 | 0.381 | INSUFFICIENT |
| MACDMomentumAccelerationShort::DAY_TRADE_MOMENTUM | 13 | 0.3077 | -0.4294 | -0.4294 | -2.15 | 0.139 | INSUFFICIENT |
| ICT_SweepMSS_FVGLong::MEAN_REVERSION_RANGE | 12 | 0.3333 | -0.179 | -0.179 | -0.9 | 0.672 | INSUFFICIENT |
| OrderBlockRetestLong::DAY_TRADE_MOMENTUM | 12 | 0.4167 | -0.2509 | -0.2509 | -1.25 | 0.417 | INSUFFICIENT |
| OrderBlockRetestShort::DAY_TRADE_MOMENTUM | 11 | 0.4545 | -0.2957 | -0.2957 | -1.48 | 0.188 | INSUFFICIENT |
| ChartPattern_DoubleBottom::BEARISH_TREND | 11 | 0.1818 | -0.5763 | -0.5763 | -2.88 | 0.039 | INSUFFICIENT |
| ChartPattern_InverseHeadAndShoulders::DAY_TRADE_MOMENTUM | 11 | 0.2727 | -0.4157 | -0.4157 | -2.08 | 0.108 | INSUFFICIENT |
| TSMomentumVolScaledShort::DAY_TRADE_MOMENTUM | 9 | 0.4444 | -0.1247 | -0.1247 | -0.62 | 0.509 | INSUFFICIENT |
| BreakOfStructureShort::DAY_TRADE_MOMENTUM | 9 | 0.6667 | 0.1209 | 0.1209 | 0.6 | 1.346 | INSUFFICIENT |
| BollingerSqueezeBreakoutLong::BULLISH_TREND | 9 | 0.2222 | -0.4348 | -0.4348 | -2.17 | 0.083 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::BULLISH_TREND | 9 | 0.3333 | -0.2361 | -0.2361 | -1.18 | 0.214 | INSUFFICIENT |
| OpeningRangeBreakout::BULLISH_TREND | 9 | 0.0 | -0.8642 | -0.8642 | -4.32 | 0.0 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::BEARISH_TREND | 8 | 0.25 | -0.5527 | -0.5527 | -2.76 | 0.087 | INSUFFICIENT |
| MACDMomentumAccelerationLong::DAY_TRADE_MOMENTUM | 7 | 0.4286 | -0.1595 | -0.1595 | -0.8 | 0.341 | INSUFFICIENT |
| TTMSqueezeLong::DAY_TRADE_MOMENTUM | 6 | 0.5 | -0.1187 | -0.1187 | -0.59 | 0.214 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::MEAN_REVERSION_RANGE | 6 | 0.1667 | -0.4062 | -0.4062 | -2.03 | 0.05 | INSUFFICIENT |
| TrendPullbackLong::DAY_TRADE_MOMENTUM | 5 | 0.8 | 0.4242 | 0.4242 | 2.12 | 2.698 | INSUFFICIENT |
| ChartPattern_DoubleTop::DAY_TRADE_MOMENTUM | 5 | 0.2 | -0.7161 | -0.7161 | -3.58 | 0.048 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::MEAN_REVERSION_RANGE | 4 | 0.25 | -0.4026 | -0.4026 | -2.01 | 0.014 | INSUFFICIENT |
| DonchianATRBreakoutShort::DAY_TRADE_MOMENTUM | 3 | 0.3333 | 0.4042 | 0.4042 | 2.02 | 4.584 | INSUFFICIENT |
| BreakOfStructureLong::DAY_TRADE_MOMENTUM | 3 | 0.0 | -0.8323 | -0.8323 | -4.16 | 0.0 | INSUFFICIENT |
| ICT_SweepMSS_FVGShort::MEAN_REVERSION_RANGE | 3 | 0.3333 | -0.4467 | -0.4467 | -2.23 | 0.116 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::BULLISH_TREND | 2 | 0.5 | 0.1649 | 0.1649 | 0.82 | 1.27 | INSUFFICIENT |
| ChartPattern_DoubleBottom::DAY_TRADE_MOMENTUM | 2 | 1.0 | 0.0913 | 0.0913 | 0.46 | None | INSUFFICIENT |
| ValueAreaHighRejection::MEAN_REVERSION_RANGE | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | INSUFFICIENT |
| TTMSqueezeShort::DAY_TRADE_MOMENTUM | 2 | 0.0 | -0.4376 | -0.4376 | -2.19 | 0.0 | INSUFFICIENT |
| TrendPullbackShort::DAY_TRADE_MOMENTUM | 2 | 0.0 | -0.6447 | -0.6447 | -3.22 | 0.0 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::DAY_TRADE_MOMENTUM | 1 | 0.0 | -0.1188 | -0.1188 | -0.59 | 0.0 | INSUFFICIENT |
| BearishBreakdown::DAY_TRADE_MOMENTUM | 1 | 0.0 | -0.251 | -0.251 | -1.26 | 0.0 | INSUFFICIENT |
| DonchianATRBreakoutLong::DAY_TRADE_MOMENTUM | 1 | 0.0 | -1.2408 | -1.2408 | -6.2 | 0.0 | INSUFFICIENT |

## By Symbol

| Symbol | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| NEARUSDT | 591 | 0.2927 | -0.4692 | -0.4692 | -2.35 | 0.169 | DISABLE |
| DOGEUSDT | 572 | 0.2955 | -0.4321 | -0.4321 | -2.16 | 0.154 | DISABLE |
| ADAUSDT | 527 | 0.3207 | -0.4266 | -0.4266 | -2.13 | 0.183 | DISABLE |
| AVAXUSDT | 437 | 0.2815 | -0.4684 | -0.4684 | -2.34 | 0.148 | DISABLE |
| LINKUSDT | 429 | 0.303 | -0.4738 | -0.4738 | -2.37 | 0.148 | DISABLE |
| SOLUSDT | 359 | 0.3092 | -0.4016 | -0.4016 | -2.01 | 0.167 | DISABLE |
| XRPUSDT | 357 | 0.3025 | -0.4054 | -0.4054 | -2.03 | 0.164 | DISABLE |
| ETHUSDT | 296 | 0.2095 | -0.4523 | -0.4523 | -2.26 | 0.1 | DISABLE |
| BNBUSDT | 275 | 0.2764 | -0.3574 | -0.3574 | -1.79 | 0.19 | DISABLE |
| BTCUSDT | 242 | 0.2355 | -0.4013 | -0.4013 | -2.01 | 0.105 | DISABLE |