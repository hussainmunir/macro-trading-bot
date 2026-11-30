# Setup Validation Report

Runtime: 1.3 min. Total trades: 4158. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| TSMomentumVolScaledLong | 317 | 0.2429 | -0.4387 | -0.4387 | -2.19 | 0.115 | 14 | -154.021 | 153.713 | -0.4836 | 0/4 | DISABLE |
| ChartPattern_DoubleTop | 302 | 0.2616 | -0.463 | -0.463 | -2.32 | 0.125 | 21 | -156.985 | 156.759 | -0.5094 | 0/4 | DISABLE |
| OrderBlockRetestShort | 297 | 0.3333 | -0.3933 | -0.3933 | -1.97 | 0.211 | 16 | -134.744 | 134.805 | -0.4493 | 0/4 | DISABLE |
| BreakOfStructureShort | 249 | 0.2771 | -0.4823 | -0.4823 | -2.41 | 0.132 | 13 | -137.175 | 136.805 | -0.5272 | 0/4 | DISABLE |
| TSMomentumVolScaledShort | 247 | 0.4656 | -0.224 | -0.224 | -1.12 | 0.342 | 15 | -70.186 | 70.577 | -0.2669 | 0/4 | DISABLE |
| OrderBlockRetestLong | 246 | 0.2602 | -0.4961 | -0.4961 | -2.48 | 0.106 | 18 | -138.608 | 138.461 | -0.5384 | 0/4 | DISABLE |
| ChartPattern_DoubleBottom | 227 | 0.2159 | -0.4973 | -0.4973 | -2.49 | 0.105 | 18 | -126.787 | 126.626 | -0.5462 | 0/4 | DISABLE |
| MACDMomentumAccelerationShort | 202 | 0.2376 | -0.4653 | -0.4653 | -2.33 | 0.158 | 15 | -108.955 | 108.563 | -0.5266 | 0/4 | DISABLE |
| ICT_OTE_DiscountLong | 166 | 0.3072 | -0.4621 | -0.4621 | -2.31 | 0.149 | 10 | -90.989 | 90.706 | -0.5106 | 0/4 | DISABLE |
| DonchianATRBreakoutShort | 163 | 0.2331 | -0.512 | -0.512 | -2.56 | 0.164 | 13 | -97.998 | 97.969 | -0.5773 | 0/4 | DISABLE |
| ICT_OTE_PremiumShort | 163 | 0.3558 | -0.386 | -0.386 | -1.93 | 0.222 | 9 | -76.567 | 76.113 | -0.4357 | 0/4 | DISABLE |
| MACDMomentumAccelerationLong | 161 | 0.2484 | -0.4442 | -0.4442 | -2.22 | 0.151 | 22 | -83.544 | 83.193 | -0.4985 | 0/4 | DISABLE |
| TTMSqueezeShort | 158 | 0.3291 | -0.4273 | -0.4273 | -2.14 | 0.16 | 12 | -80.301 | 80.259 | -0.4812 | 0/4 | DISABLE |
| ChartPattern_InverseHeadAndShoulders | 147 | 0.2449 | -0.4287 | -0.4287 | -2.14 | 0.127 | 14 | -73.632 | 73.188 | -0.4718 | 0/4 | DISABLE |
| BreakOfStructureLong | 139 | 0.2014 | -0.5755 | -0.5755 | -2.88 | 0.063 | 23 | -90.956 | 90.391 | -0.6076 | 0/4 | DISABLE |
| ChartPattern_HeadAndShoulders | 136 | 0.25 | -0.4898 | -0.4898 | -2.45 | 0.129 | 12 | -78.839 | 78.154 | -0.5431 | 0/4 | DISABLE |
| TrendPullbackLong | 119 | 0.3361 | -0.4619 | -0.4619 | -2.31 | 0.157 | 7 | -65.814 | 65.97 | -0.5195 | 0/4 | DISABLE |
| TrendPullbackShort | 103 | 0.3398 | -0.4235 | -0.4235 | -2.12 | 0.15 | 6 | -53.833 | 53.508 | -0.4651 | 0/4 | DISABLE |
| DonchianATRBreakoutLong | 101 | 0.1782 | -0.5757 | -0.5757 | -2.88 | 0.138 | 20 | -69.574 | 69.443 | -0.6419 | 0/4 | DISABLE |
| RangeBoundarySnapbackLong | 94 | 0.3298 | -0.4025 | -0.4025 | -2.01 | 0.11 | 7 | -46.074 | 46.003 | -0.4291 | 0/4 | DISABLE |
| BollingerMeanReversionShort | 68 | 0.3235 | -0.3592 | -0.3592 | -1.8 | 0.205 | 10 | -32.554 | 32.724 | -0.4173 | 0/4 | DISABLE |
| TTMSqueezeLong | 50 | 0.26 | -0.529 | -0.529 | -2.64 | 0.055 | 22 | -33.002 | 32.664 | -0.5583 | 0/4 | DISABLE |
| ChartPattern_DescendingTriangle | 42 | 0.3333 | -0.3741 | -0.3741 | -1.87 | 0.325 | 6 | -24.113 | 24.214 | -0.422 | 0/4 | DISABLE |
| ChartPattern_AscendingTriangle | 41 | 0.2439 | -0.4819 | -0.4819 | -2.41 | 0.064 | 8 | -25.469 | 25.173 | -0.4998 | 0/4 | DISABLE |
| LiquiditySweepReversalLong | 36 | 0.3056 | -0.3421 | -0.3421 | -1.71 | 0.25 | 11 | -18.714 | 18.868 | -0.3961 | 1/4 | DISABLE |
| LiquiditySweepReversalShort | 35 | 0.4 | -0.2439 | -0.2439 | -1.22 | 0.303 | 7 | -13.827 | 13.906 | -0.2967 | 0/4 | DISABLE |
| ValueAreaLowRejection | 34 | 0.2353 | -0.4983 | -0.4983 | -2.49 | 0.075 | 7 | -22.322 | 21.763 | -0.5247 | 0/4 | DISABLE |
| FairValueGapFillLong | 24 | 0.25 | -0.2291 | -0.2291 | -1.15 | 0.341 | 8 | -10.139 | 10.006 | -0.3062 | 0/4 | INSUFFICIENT |
| BearishBreakdown | 22 | 0.5 | -0.1564 | -0.1564 | -0.78 | 0.532 | 3 | -8.86 | 9.149 | -0.2377 | 1/4 | INSUFFICIENT |
| RangeBoundarySnapbackShort | 20 | 0.5 | -0.2573 | -0.2573 | -1.29 | 0.254 | 4 | -9.551 | 9.36 | -0.2906 | 1/4 | INSUFFICIENT |
| FairValueGapFillShort | 13 | 0.6154 | -0.1475 | -0.1475 | -0.74 | 0.381 | 2 | -4.586 | 4.562 | -0.1747 | n/a | INSUFFICIENT |
| ICT_SweepMSS_FVGLong | 12 | 0.3333 | -0.179 | -0.179 | -0.9 | 0.672 | 6 | -7.948 | 7.992 | -0.3385 | n/a | INSUFFICIENT |
| BollingerSqueezeBreakoutLong | 10 | 0.2 | -0.4163 | -0.4163 | -2.08 | 0.079 | 6 | -7.131 | 6.505 | -0.4825 | n/a | INSUFFICIENT |
| OpeningRangeBreakout | 9 | 0.0 | -0.8642 | -0.8642 | -4.32 | 0.0 | 9 | None | None | None | n/a | INSUFFICIENT |
| ICT_SweepMSS_FVGShort | 3 | 0.3333 | -0.4467 | -0.4467 | -2.23 | 0.116 | 2 | None | None | None | n/a | INSUFFICIENT |
| ValueAreaHighRejection | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | 1 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| TSMomentumVolScaledLong::BULLISH_TREND | 299 | 0.2441 | -0.4446 | -0.4446 | -2.22 | 0.118 | DISABLE |
| OrderBlockRetestShort::BEARISH_TREND | 286 | 0.3287 | -0.3971 | -0.3971 | -1.99 | 0.212 | DISABLE |
| BreakOfStructureShort::BEARISH_TREND | 240 | 0.2625 | -0.5049 | -0.5049 | -2.52 | 0.104 | DISABLE |
| TSMomentumVolScaledShort::BEARISH_TREND | 238 | 0.4664 | -0.2278 | -0.2278 | -1.14 | 0.337 | DISABLE |
| OrderBlockRetestLong::BULLISH_TREND | 234 | 0.2521 | -0.5086 | -0.5086 | -2.54 | 0.094 | DISABLE |
| ChartPattern_DoubleTop::BEARISH_TREND | 218 | 0.2202 | -0.5002 | -0.5002 | -2.5 | 0.12 | DISABLE |
| MACDMomentumAccelerationShort::BEARISH_TREND | 189 | 0.2328 | -0.4678 | -0.4678 | -2.34 | 0.16 | DISABLE |
| ChartPattern_DoubleBottom::BULLISH_TREND | 170 | 0.2118 | -0.5024 | -0.5024 | -2.51 | 0.117 | DISABLE |
| DonchianATRBreakoutShort::BEARISH_TREND | 160 | 0.2313 | -0.5291 | -0.5291 | -2.65 | 0.149 | DISABLE |
| TTMSqueezeShort::BEARISH_TREND | 156 | 0.3333 | -0.4271 | -0.4271 | -2.14 | 0.162 | DISABLE |
| MACDMomentumAccelerationLong::BULLISH_TREND | 154 | 0.2403 | -0.4571 | -0.4571 | -2.29 | 0.147 | DISABLE |
| ICT_OTE_PremiumShort::BEARISH_TREND | 147 | 0.3605 | -0.3617 | -0.3617 | -1.81 | 0.233 | DISABLE |
| ICT_OTE_DiscountLong::BULLISH_TREND | 143 | 0.2937 | -0.4641 | -0.4641 | -2.32 | 0.154 | DISABLE |
| BreakOfStructureLong::BULLISH_TREND | 136 | 0.2059 | -0.5698 | -0.5698 | -2.85 | 0.065 | DISABLE |
| TrendPullbackLong::BULLISH_TREND | 114 | 0.3158 | -0.5007 | -0.5007 | -2.5 | 0.108 | DISABLE |
| ChartPattern_HeadAndShoulders::BEARISH_TREND | 108 | 0.2593 | -0.5212 | -0.5212 | -2.61 | 0.105 | DISABLE |
| TrendPullbackShort::BEARISH_TREND | 101 | 0.3465 | -0.4191 | -0.4191 | -2.1 | 0.154 | DISABLE |
| DonchianATRBreakoutLong::BULLISH_TREND | 100 | 0.18 | -0.5691 | -0.5691 | -2.85 | 0.141 | DISABLE |
| RangeBoundarySnapbackLong::MEAN_REVERSION_RANGE | 94 | 0.3298 | -0.4025 | -0.4025 | -2.01 | 0.11 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::BULLISH_TREND | 87 | 0.2644 | -0.4338 | -0.4338 | -2.17 | 0.131 | DISABLE |
| BollingerMeanReversionShort::MEAN_REVERSION_RANGE | 68 | 0.3235 | -0.3592 | -0.3592 | -1.8 | 0.205 | DISABLE |
| ChartPattern_DoubleTop::MEAN_REVERSION_RANGE | 49 | 0.4898 | -0.2342 | -0.2342 | -1.17 | 0.26 | DISABLE |
| TTMSqueezeLong::BULLISH_TREND | 44 | 0.2273 | -0.5849 | -0.5849 | -2.92 | 0.05 | DISABLE |
| ChartPattern_DoubleBottom::MEAN_REVERSION_RANGE | 44 | 0.2045 | -0.4845 | -0.4845 | -2.42 | 0.067 | DISABLE |
| LiquiditySweepReversalLong::MEAN_REVERSION_RANGE | 36 | 0.3056 | -0.3421 | -0.3421 | -1.71 | 0.25 | DISABLE |
| LiquiditySweepReversalShort::MEAN_REVERSION_RANGE | 35 | 0.4 | -0.2439 | -0.2439 | -1.22 | 0.303 | DISABLE |
| ChartPattern_DescendingTriangle::BEARISH_TREND | 35 | 0.3429 | -0.3765 | -0.3765 | -1.88 | 0.313 | DISABLE |
| ValueAreaLowRejection::MEAN_REVERSION_RANGE | 34 | 0.2353 | -0.4983 | -0.4983 | -2.49 | 0.075 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::MEAN_REVERSION_RANGE | 33 | 0.1818 | -0.4083 | -0.4083 | -2.04 | 0.147 | DISABLE |
| ChartPattern_DoubleTop::BULLISH_TREND | 30 | 0.2 | -0.5241 | -0.5241 | -2.62 | 0.053 | DISABLE |
| ChartPattern_AscendingTriangle::BULLISH_TREND | 28 | 0.25 | -0.5053 | -0.5053 | -2.53 | 0.053 | INSUFFICIENT |
| FairValueGapFillLong::MEAN_REVERSION_RANGE | 24 | 0.25 | -0.2291 | -0.2291 | -1.15 | 0.341 | INSUFFICIENT |
| ICT_OTE_DiscountLong::DAY_TRADE_MOMENTUM | 23 | 0.3913 | -0.4493 | -0.4493 | -2.25 | 0.115 | INSUFFICIENT |
| BearishBreakdown::BEARISH_TREND | 21 | 0.5238 | -0.1519 | -0.1519 | -0.76 | 0.55 | INSUFFICIENT |
| RangeBoundarySnapbackShort::MEAN_REVERSION_RANGE | 20 | 0.5 | -0.2573 | -0.2573 | -1.29 | 0.254 | INSUFFICIENT |
| TSMomentumVolScaledLong::DAY_TRADE_MOMENTUM | 18 | 0.2222 | -0.3411 | -0.3411 | -1.71 | 0.051 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::MEAN_REVERSION_RANGE | 18 | 0.1667 | -0.4488 | -0.4488 | -2.24 | 0.247 | INSUFFICIENT |
| ICT_OTE_PremiumShort::DAY_TRADE_MOMENTUM | 16 | 0.3125 | -0.6093 | -0.6093 | -3.05 | 0.157 | INSUFFICIENT |
| ChartPattern_InverseHeadAndShoulders::BEARISH_TREND | 15 | 0.2 | -0.4838 | -0.4838 | -2.42 | 0.07 | INSUFFICIENT |
| FairValueGapFillShort::MEAN_REVERSION_RANGE | 13 | 0.6154 | -0.1475 | -0.1475 | -0.74 | 0.381 | INSUFFICIENT |
| MACDMomentumAccelerationShort::DAY_TRADE_MOMENTUM | 13 | 0.3077 | -0.4294 | -0.4294 | -2.15 | 0.139 | INSUFFICIENT |
| ICT_SweepMSS_FVGLong::MEAN_REVERSION_RANGE | 12 | 0.3333 | -0.179 | -0.179 | -0.9 | 0.672 | INSUFFICIENT |
| OrderBlockRetestLong::DAY_TRADE_MOMENTUM | 12 | 0.4167 | -0.2509 | -0.2509 | -1.25 | 0.417 | INSUFFICIENT |
| ChartPattern_InverseHeadAndShoulders::DAY_TRADE_MOMENTUM | 12 | 0.3333 | -0.3781 | -0.3781 | -1.89 | 0.115 | INSUFFICIENT |
| OrderBlockRetestShort::DAY_TRADE_MOMENTUM | 11 | 0.4545 | -0.2957 | -0.2957 | -1.48 | 0.188 | INSUFFICIENT |
| ChartPattern_DoubleBottom::BEARISH_TREND | 11 | 0.1818 | -0.5763 | -0.5763 | -2.88 | 0.039 | INSUFFICIENT |
| BollingerSqueezeBreakoutLong::BULLISH_TREND | 10 | 0.2 | -0.4163 | -0.4163 | -2.08 | 0.079 | INSUFFICIENT |
| TSMomentumVolScaledShort::DAY_TRADE_MOMENTUM | 9 | 0.4444 | -0.1247 | -0.1247 | -0.62 | 0.509 | INSUFFICIENT |
| BreakOfStructureShort::DAY_TRADE_MOMENTUM | 9 | 0.6667 | 0.1209 | 0.1209 | 0.6 | 1.346 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::BULLISH_TREND | 9 | 0.3333 | -0.2361 | -0.2361 | -1.18 | 0.214 | INSUFFICIENT |
| OpeningRangeBreakout::BULLISH_TREND | 9 | 0.0 | -0.8642 | -0.8642 | -4.32 | 0.0 | INSUFFICIENT |
| MACDMomentumAccelerationLong::DAY_TRADE_MOMENTUM | 7 | 0.4286 | -0.1595 | -0.1595 | -0.8 | 0.341 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::BEARISH_TREND | 7 | 0.2857 | -0.4532 | -0.4532 | -2.27 | 0.117 | INSUFFICIENT |
| TTMSqueezeLong::DAY_TRADE_MOMENTUM | 6 | 0.5 | -0.1187 | -0.1187 | -0.59 | 0.214 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::MEAN_REVERSION_RANGE | 6 | 0.1667 | -0.4062 | -0.4062 | -2.03 | 0.05 | INSUFFICIENT |
| TrendPullbackLong::DAY_TRADE_MOMENTUM | 5 | 0.8 | 0.4242 | 0.4242 | 2.12 | 2.698 | INSUFFICIENT |
| ChartPattern_DoubleTop::DAY_TRADE_MOMENTUM | 5 | 0.2 | -0.7161 | -0.7161 | -3.58 | 0.048 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::MEAN_REVERSION_RANGE | 4 | 0.25 | -0.4026 | -0.4026 | -2.01 | 0.014 | INSUFFICIENT |
| DonchianATRBreakoutShort::DAY_TRADE_MOMENTUM | 3 | 0.3333 | 0.4042 | 0.4042 | 2.02 | 4.584 | INSUFFICIENT |
| BreakOfStructureLong::DAY_TRADE_MOMENTUM | 3 | 0.0 | -0.8323 | -0.8323 | -4.16 | 0.0 | INSUFFICIENT |
| ICT_SweepMSS_FVGShort::MEAN_REVERSION_RANGE | 3 | 0.3333 | -0.4467 | -0.4467 | -2.23 | 0.116 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::BULLISH_TREND | 3 | 0.3333 | -0.3074 | -0.3074 | -1.54 | 0.627 | INSUFFICIENT |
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
| NEARUSDT | 603 | 0.2919 | -0.4759 | -0.4759 | -2.38 | 0.165 | DISABLE |
| DOGEUSDT | 578 | 0.2976 | -0.4287 | -0.4287 | -2.14 | 0.155 | DISABLE |
| ADAUSDT | 533 | 0.3189 | -0.434 | -0.434 | -2.17 | 0.179 | DISABLE |
| AVAXUSDT | 442 | 0.2805 | -0.4723 | -0.4723 | -2.36 | 0.146 | DISABLE |
| LINKUSDT | 436 | 0.3028 | -0.4747 | -0.4747 | -2.37 | 0.147 | DISABLE |
| SOLUSDT | 367 | 0.3052 | -0.4086 | -0.4086 | -2.04 | 0.163 | DISABLE |
| XRPUSDT | 362 | 0.3011 | -0.4136 | -0.4136 | -2.07 | 0.16 | DISABLE |
| ETHUSDT | 306 | 0.2059 | -0.4587 | -0.4587 | -2.29 | 0.097 | DISABLE |
| BNBUSDT | 281 | 0.274 | -0.3589 | -0.3589 | -1.79 | 0.189 | DISABLE |
| BTCUSDT | 250 | 0.244 | -0.401 | -0.401 | -2.01 | 0.107 | DISABLE |