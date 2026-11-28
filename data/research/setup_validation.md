# Setup Validation Report

Runtime: 1.3 min. Total trades: 4284. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ChartPattern_DoubleTop | 313 | 0.2428 | -0.4587 | -0.4587 | -2.29 | 0.091 | 17 | -159.212 | 158.76 | -0.4968 | 0/4 | DISABLE |
| TSMomentumVolScaledLong | 311 | 0.2444 | -0.4464 | -0.4464 | -2.23 | 0.085 | 21 | -153.528 | 153.111 | -0.4789 | 0/4 | DISABLE |
| OrderBlockRetestShort | 307 | 0.2834 | -0.4524 | -0.4524 | -2.26 | 0.105 | 16 | -156.028 | 155.427 | -0.4902 | 0/4 | DISABLE |
| BreakOfStructureShort | 257 | 0.2529 | -0.511 | -0.511 | -2.55 | 0.058 | 14 | -145.571 | 144.988 | -0.5386 | 0/4 | DISABLE |
| TSMomentumVolScaledShort | 246 | 0.435 | -0.2677 | -0.2677 | -1.34 | 0.189 | 15 | -78.539 | 78.673 | -0.2947 | 0/4 | DISABLE |
| OrderBlockRetestLong | 242 | 0.2025 | -0.5206 | -0.5206 | -2.6 | 0.061 | 18 | -140.501 | 139.761 | -0.5517 | 0/4 | DISABLE |
| ChartPattern_DoubleBottom | 234 | 0.1709 | -0.5329 | -0.5329 | -2.66 | 0.057 | 35 | -138.369 | 137.704 | -0.5672 | 0/4 | DISABLE |
| MACDMomentumAccelerationShort | 224 | 0.2009 | -0.4961 | -0.4961 | -2.48 | 0.093 | 19 | -124.11 | 123.74 | -0.5445 | 0/4 | DISABLE |
| MACDMomentumAccelerationLong | 183 | 0.235 | -0.4672 | -0.4672 | -2.34 | 0.112 | 10 | -98.1 | 97.699 | -0.5154 | 0/4 | DISABLE |
| DonchianATRBreakoutShort | 171 | 0.2047 | -0.5384 | -0.5384 | -2.69 | 0.118 | 12 | -106.375 | 105.884 | -0.6013 | 0/4 | DISABLE |
| TTMSqueezeShort | 171 | 0.3099 | -0.4203 | -0.4203 | -2.1 | 0.1 | 10 | -84.131 | 83.849 | -0.4488 | 0/4 | DISABLE |
| ICT_OTE_PremiumShort | 161 | 0.2733 | -0.4302 | -0.4302 | -2.15 | 0.095 | 14 | -80.385 | 80.502 | -0.4596 | 0/4 | DISABLE |
| ICT_OTE_DiscountLong | 155 | 0.271 | -0.4791 | -0.4791 | -2.4 | 0.079 | 10 | -85.259 | 84.697 | -0.5115 | 0/4 | DISABLE |
| ChartPattern_InverseHeadAndShoulders | 151 | 0.2119 | -0.4545 | -0.4545 | -2.27 | 0.087 | 14 | -78.424 | 77.982 | -0.4922 | 0/4 | DISABLE |
| BreakOfStructureLong | 142 | 0.2113 | -0.5312 | -0.5312 | -2.66 | 0.061 | 21 | -85.527 | 85.086 | -0.5603 | 0/4 | DISABLE |
| ChartPattern_HeadAndShoulders | 141 | 0.2411 | -0.5007 | -0.5007 | -2.5 | 0.091 | 11 | -81.454 | 81.19 | -0.5413 | 0/4 | DISABLE |
| TrendPullbackLong | 125 | 0.264 | -0.4647 | -0.4647 | -2.32 | 0.107 | 10 | -69.317 | 68.604 | -0.5092 | 0/4 | DISABLE |
| DonchianATRBreakoutLong | 107 | 0.1215 | -0.6355 | -0.6355 | -3.18 | 0.067 | 21 | -77.254 | 76.603 | -0.6875 | 0/4 | DISABLE |
| TrendPullbackShort | 102 | 0.2353 | -0.4349 | -0.4349 | -2.17 | 0.063 | 9 | -52.341 | 52.332 | -0.4539 | 0/4 | DISABLE |
| RangeBoundarySnapbackLong | 89 | 0.3258 | -0.3862 | -0.3862 | -1.93 | 0.134 | 7 | -42.594 | 42.031 | -0.4264 | 0/4 | DISABLE |
| BollingerMeanReversionShort | 64 | 0.2969 | -0.4233 | -0.4233 | -2.12 | 0.084 | 9 | -33.6 | 33.441 | -0.4436 | 0/4 | DISABLE |
| TTMSqueezeLong | 60 | 0.2167 | -0.5506 | -0.5506 | -2.75 | 0.034 | 12 | -39.878 | 39.197 | -0.5754 | 0/4 | DISABLE |
| ChartPattern_AscendingTriangle | 53 | 0.2453 | -0.495 | -0.495 | -2.48 | 0.059 | 9 | -32.463 | 31.889 | -0.5227 | 0/4 | DISABLE |
| ChartPattern_DescendingTriangle | 45 | 0.2444 | -0.4061 | -0.4061 | -2.03 | 0.233 | 11 | -25.778 | 25.884 | -0.4515 | 0/4 | DISABLE |
| LiquiditySweepReversalLong | 37 | 0.2703 | -0.3523 | -0.3523 | -1.76 | 0.233 | 7 | -19.733 | 19.75 | -0.4051 | 0/4 | DISABLE |
| LiquiditySweepReversalShort | 37 | 0.2973 | -0.3268 | -0.3268 | -1.63 | 0.097 | 8 | -16.731 | 16.106 | -0.3413 | 0/4 | DISABLE |
| ValueAreaLowRejection | 30 | 0.1333 | -0.5216 | -0.5216 | -2.61 | 0.028 | 7 | -20.247 | 19.6 | -0.5454 | 0/4 | DISABLE |
| FairValueGapFillLong | 27 | 0.2593 | -0.2297 | -0.2297 | -1.15 | 0.371 | 10 | -11.251 | 11.281 | -0.2983 | 1/4 | INSUFFICIENT |
| RangeBoundarySnapbackShort | 22 | 0.5 | -0.3037 | -0.3037 | -1.52 | 0.179 | 4 | -11.223 | 10.911 | -0.3345 | 0/4 | INSUFFICIENT |
| BearishBreakdown | 22 | 0.3182 | -0.3853 | -0.3853 | -1.93 | 0.053 | 5 | -11.993 | 11.599 | -0.4104 | 0/4 | INSUFFICIENT |
| ICT_SweepMSS_FVGLong | 15 | 0.2 | -0.353 | -0.353 | -1.76 | 0.384 | 9 | -10.657 | 10.224 | -0.4908 | n/a | INSUFFICIENT |
| FairValueGapFillShort | 12 | 0.6667 | -0.1471 | -0.1471 | -0.74 | 0.399 | 1 | -4.493 | 4.263 | -0.1767 | n/a | INSUFFICIENT |
| BollingerSqueezeBreakoutLong | 12 | 0.25 | -0.4908 | -0.4908 | -2.45 | 0.062 | 4 | -8.971 | 8.321 | -0.5538 | n/a | INSUFFICIENT |
| OpeningRangeBreakout | 10 | 0.1 | -0.8401 | -0.8401 | -4.2 | 0.01 | 6 | -10.667 | 9.783 | -0.9433 | n/a | INSUFFICIENT |
| ICT_SweepMSS_FVGShort | 4 | 0.5 | -0.3104 | -0.3104 | -1.55 | 0.215 | 1 | None | None | None | n/a | INSUFFICIENT |
| ValueAreaHighRejection | 2 | 0.0 | -0.6336 | -0.6336 | -3.17 | 0.0 | 2 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| TSMomentumVolScaledLong::BULLISH_TREND | 298 | 0.2416 | -0.4521 | -0.4521 | -2.26 | 0.085 | DISABLE |
| OrderBlockRetestShort::BEARISH_TREND | 297 | 0.2828 | -0.4552 | -0.4552 | -2.28 | 0.106 | DISABLE |
| BreakOfStructureShort::BEARISH_TREND | 248 | 0.2419 | -0.523 | -0.523 | -2.61 | 0.048 | DISABLE |
| TSMomentumVolScaledShort::BEARISH_TREND | 236 | 0.4449 | -0.268 | -0.268 | -1.34 | 0.193 | DISABLE |
| ChartPattern_DoubleTop::BEARISH_TREND | 232 | 0.2371 | -0.4689 | -0.4689 | -2.34 | 0.099 | DISABLE |
| OrderBlockRetestLong::BULLISH_TREND | 229 | 0.1921 | -0.5384 | -0.5384 | -2.69 | 0.048 | DISABLE |
| MACDMomentumAccelerationShort::BEARISH_TREND | 210 | 0.1952 | -0.5039 | -0.5039 | -2.52 | 0.094 | DISABLE |
| MACDMomentumAccelerationLong::BULLISH_TREND | 176 | 0.2273 | -0.4782 | -0.4782 | -2.39 | 0.11 | DISABLE |
| ChartPattern_DoubleBottom::BULLISH_TREND | 176 | 0.1648 | -0.5486 | -0.5486 | -2.74 | 0.057 | DISABLE |
| TTMSqueezeShort::BEARISH_TREND | 169 | 0.3136 | -0.4201 | -0.4201 | -2.1 | 0.101 | DISABLE |
| DonchianATRBreakoutShort::BEARISH_TREND | 168 | 0.2024 | -0.5553 | -0.5553 | -2.78 | 0.104 | DISABLE |
| ICT_OTE_PremiumShort::BEARISH_TREND | 145 | 0.2759 | -0.3996 | -0.3996 | -2.0 | 0.103 | DISABLE |
| BreakOfStructureLong::BULLISH_TREND | 139 | 0.2158 | -0.5247 | -0.5247 | -2.62 | 0.062 | DISABLE |
| ICT_OTE_DiscountLong::BULLISH_TREND | 135 | 0.2741 | -0.486 | -0.486 | -2.43 | 0.083 | DISABLE |
| TrendPullbackLong::BULLISH_TREND | 120 | 0.2417 | -0.5015 | -0.5015 | -2.51 | 0.056 | DISABLE |
| ChartPattern_HeadAndShoulders::BEARISH_TREND | 117 | 0.2479 | -0.525 | -0.525 | -2.63 | 0.076 | DISABLE |
| DonchianATRBreakoutLong::BULLISH_TREND | 106 | 0.1226 | -0.6297 | -0.6297 | -3.15 | 0.068 | DISABLE |
| TrendPullbackShort::BEARISH_TREND | 100 | 0.24 | -0.4307 | -0.4307 | -2.15 | 0.064 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::BULLISH_TREND | 90 | 0.2333 | -0.4641 | -0.4641 | -2.32 | 0.078 | DISABLE |
| RangeBoundarySnapbackLong::MEAN_REVERSION_RANGE | 89 | 0.3258 | -0.3862 | -0.3862 | -1.93 | 0.134 | DISABLE |
| BollingerMeanReversionShort::MEAN_REVERSION_RANGE | 64 | 0.2969 | -0.4233 | -0.4233 | -2.12 | 0.084 | DISABLE |
| TTMSqueezeLong::BULLISH_TREND | 54 | 0.2037 | -0.5919 | -0.5919 | -2.96 | 0.032 | DISABLE |
| ChartPattern_DoubleTop::MEAN_REVERSION_RANGE | 47 | 0.3191 | -0.3463 | -0.3463 | -1.73 | 0.101 | DISABLE |
| ChartPattern_DoubleBottom::MEAN_REVERSION_RANGE | 44 | 0.2045 | -0.4659 | -0.4659 | -2.33 | 0.064 | DISABLE |
| ChartPattern_DescendingTriangle::BEARISH_TREND | 38 | 0.2368 | -0.4481 | -0.4481 | -2.24 | 0.184 | DISABLE |
| LiquiditySweepReversalLong::MEAN_REVERSION_RANGE | 37 | 0.2703 | -0.3523 | -0.3523 | -1.76 | 0.233 | DISABLE |
| ChartPattern_AscendingTriangle::BULLISH_TREND | 37 | 0.2973 | -0.4481 | -0.4481 | -2.24 | 0.069 | DISABLE |
| LiquiditySweepReversalShort::MEAN_REVERSION_RANGE | 37 | 0.2973 | -0.3268 | -0.3268 | -1.63 | 0.097 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::MEAN_REVERSION_RANGE | 33 | 0.1515 | -0.4336 | -0.4336 | -2.17 | 0.129 | DISABLE |
| ValueAreaLowRejection::MEAN_REVERSION_RANGE | 30 | 0.1333 | -0.5216 | -0.5216 | -2.61 | 0.028 | DISABLE |
| ChartPattern_DoubleTop::BULLISH_TREND | 29 | 0.1724 | -0.515 | -0.515 | -2.57 | 0.03 | INSUFFICIENT |
| FairValueGapFillLong::MEAN_REVERSION_RANGE | 27 | 0.2593 | -0.2297 | -0.2297 | -1.15 | 0.371 | INSUFFICIENT |
| RangeBoundarySnapbackShort::MEAN_REVERSION_RANGE | 22 | 0.5 | -0.3037 | -0.3037 | -1.52 | 0.179 | INSUFFICIENT |
| BearishBreakdown::BEARISH_TREND | 21 | 0.3333 | -0.3917 | -0.3917 | -1.96 | 0.055 | INSUFFICIENT |
| ICT_OTE_DiscountLong::DAY_TRADE_MOMENTUM | 20 | 0.25 | -0.4325 | -0.4325 | -2.16 | 0.048 | INSUFFICIENT |
| ChartPattern_InverseHeadAndShoulders::BEARISH_TREND | 17 | 0.1765 | -0.4566 | -0.4566 | -2.28 | 0.064 | INSUFFICIENT |
| ICT_OTE_PremiumShort::DAY_TRADE_MOMENTUM | 16 | 0.25 | -0.707 | -0.707 | -3.53 | 0.049 | INSUFFICIENT |
| ICT_SweepMSS_FVGLong::MEAN_REVERSION_RANGE | 15 | 0.2 | -0.353 | -0.353 | -1.76 | 0.384 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::MEAN_REVERSION_RANGE | 15 | 0.2 | -0.4658 | -0.4658 | -2.33 | 0.199 | INSUFFICIENT |
| MACDMomentumAccelerationShort::DAY_TRADE_MOMENTUM | 14 | 0.2857 | -0.379 | -0.379 | -1.9 | 0.083 | INSUFFICIENT |
| TSMomentumVolScaledLong::DAY_TRADE_MOMENTUM | 13 | 0.3077 | -0.3152 | -0.3152 | -1.58 | 0.062 | INSUFFICIENT |
| OrderBlockRetestLong::DAY_TRADE_MOMENTUM | 13 | 0.3846 | -0.2068 | -0.2068 | -1.03 | 0.428 | INSUFFICIENT |
| FairValueGapFillShort::MEAN_REVERSION_RANGE | 12 | 0.6667 | -0.1471 | -0.1471 | -0.74 | 0.399 | INSUFFICIENT |
| BollingerSqueezeBreakoutLong::BULLISH_TREND | 12 | 0.25 | -0.4908 | -0.4908 | -2.45 | 0.062 | INSUFFICIENT |
| ChartPattern_DoubleBottom::BEARISH_TREND | 11 | 0.0909 | -0.5963 | -0.5963 | -2.98 | 0.026 | INSUFFICIENT |
| ChartPattern_InverseHeadAndShoulders::DAY_TRADE_MOMENTUM | 11 | 0.2727 | -0.435 | -0.435 | -2.17 | 0.067 | INSUFFICIENT |
| TSMomentumVolScaledShort::DAY_TRADE_MOMENTUM | 10 | 0.2 | -0.2598 | -0.2598 | -1.3 | 0.072 | INSUFFICIENT |
| OrderBlockRetestShort::DAY_TRADE_MOMENTUM | 10 | 0.3 | -0.3671 | -0.3671 | -1.84 | 0.088 | INSUFFICIENT |
| OpeningRangeBreakout::BULLISH_TREND | 10 | 0.1 | -0.8401 | -0.8401 | -4.2 | 0.01 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::BEARISH_TREND | 10 | 0.2 | -0.6919 | -0.6919 | -3.46 | 0.057 | INSUFFICIENT |
| BreakOfStructureShort::DAY_TRADE_MOMENTUM | 9 | 0.5556 | -0.1799 | -0.1799 | -0.9 | 0.487 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::BULLISH_TREND | 8 | 0.25 | -0.2573 | -0.2573 | -1.29 | 0.089 | INSUFFICIENT |
| MACDMomentumAccelerationLong::DAY_TRADE_MOMENTUM | 7 | 0.4286 | -0.1895 | -0.1895 | -0.95 | 0.217 | INSUFFICIENT |
| TTMSqueezeLong::DAY_TRADE_MOMENTUM | 6 | 0.3333 | -0.1789 | -0.1789 | -0.89 | 0.097 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::MEAN_REVERSION_RANGE | 6 | 0.0 | -0.4565 | -0.4565 | -2.28 | 0.0 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::MEAN_REVERSION_RANGE | 5 | 0.2 | -0.3153 | -0.3153 | -1.58 | 0.092 | INSUFFICIENT |
| TrendPullbackLong::DAY_TRADE_MOMENTUM | 5 | 0.8 | 0.4184 | 0.4184 | 2.09 | 2.675 | INSUFFICIENT |
| ChartPattern_DoubleTop::DAY_TRADE_MOMENTUM | 5 | 0.2 | -0.7161 | -0.7161 | -3.58 | 0.048 | INSUFFICIENT |
| ICT_SweepMSS_FVGShort::MEAN_REVERSION_RANGE | 4 | 0.5 | -0.3104 | -0.3104 | -1.55 | 0.215 | INSUFFICIENT |
| DonchianATRBreakoutShort::DAY_TRADE_MOMENTUM | 3 | 0.3333 | 0.4042 | 0.4042 | 2.02 | 4.584 | INSUFFICIENT |
| BreakOfStructureLong::DAY_TRADE_MOMENTUM | 3 | 0.0 | -0.8323 | -0.8323 | -4.16 | 0.0 | INSUFFICIENT |
| ChartPattern_DoubleBottom::DAY_TRADE_MOMENTUM | 3 | 0.3333 | -0.3634 | -0.3634 | -1.82 | 0.038 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::BULLISH_TREND | 2 | 0.5 | 0.1649 | 0.1649 | 0.82 | 1.27 | INSUFFICIENT |
| ValueAreaHighRejection::MEAN_REVERSION_RANGE | 2 | 0.0 | -0.6336 | -0.6336 | -3.17 | 0.0 | INSUFFICIENT |
| TTMSqueezeShort::DAY_TRADE_MOMENTUM | 2 | 0.0 | -0.4376 | -0.4376 | -2.19 | 0.0 | INSUFFICIENT |
| TrendPullbackShort::DAY_TRADE_MOMENTUM | 2 | 0.0 | -0.6447 | -0.6447 | -3.22 | 0.0 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::DAY_TRADE_MOMENTUM | 1 | 0.0 | -0.1188 | -0.1188 | -0.59 | 0.0 | INSUFFICIENT |
| BearishBreakdown::DAY_TRADE_MOMENTUM | 1 | 0.0 | -0.251 | -0.251 | -1.26 | 0.0 | INSUFFICIENT |
| DonchianATRBreakoutLong::DAY_TRADE_MOMENTUM | 1 | 0.0 | -1.2408 | -1.2408 | -6.2 | 0.0 | INSUFFICIENT |

## By Symbol

| Symbol | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| NEARUSDT | 619 | 0.2375 | -0.5007 | -0.5007 | -2.5 | 0.096 | DISABLE |
| DOGEUSDT | 603 | 0.2471 | -0.4596 | -0.4596 | -2.3 | 0.098 | DISABLE |
| ADAUSDT | 563 | 0.2753 | -0.4639 | -0.4639 | -2.32 | 0.11 | DISABLE |
| AVAXUSDT | 468 | 0.2543 | -0.4911 | -0.4911 | -2.46 | 0.08 | DISABLE |
| LINKUSDT | 448 | 0.2366 | -0.5116 | -0.5116 | -2.56 | 0.08 | DISABLE |
| XRPUSDT | 374 | 0.2861 | -0.4207 | -0.4207 | -2.1 | 0.104 | DISABLE |
| SOLUSDT | 373 | 0.2708 | -0.4376 | -0.4376 | -2.19 | 0.1 | DISABLE |
| ETHUSDT | 300 | 0.21 | -0.4529 | -0.4529 | -2.26 | 0.081 | DISABLE |
| BNBUSDT | 288 | 0.2674 | -0.3988 | -0.3988 | -1.99 | 0.097 | DISABLE |
| BTCUSDT | 248 | 0.2258 | -0.4225 | -0.4225 | -2.11 | 0.075 | DISABLE |