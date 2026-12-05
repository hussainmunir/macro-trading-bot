# Setup Validation Report

Runtime: 1.9 min. Total trades: 4599. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ChartPattern_DoubleTop | 331 | 0.287 | -0.4345 | -0.4345 | -2.17 | 0.148 | 15 | -161.478 | 161.205 | -0.4859 | 0/4 | DISABLE |
| OrderBlockRetestShort | 326 | 0.3313 | -0.4054 | -0.4054 | -2.03 | 0.204 | 13 | -149.679 | 149.796 | -0.4631 | 0/4 | DISABLE |
| TSMomentumVolScaledLong | 315 | 0.2381 | -0.4388 | -0.4388 | -2.19 | 0.122 | 16 | -152.913 | 152.86 | -0.485 | 0/4 | DISABLE |
| BreakOfStructureShort | 288 | 0.2847 | -0.4699 | -0.4699 | -2.35 | 0.14 | 10 | -152.695 | 152.361 | -0.5203 | 0/4 | DISABLE |
| TSMomentumVolScaledShort | 265 | 0.4491 | -0.2347 | -0.2347 | -1.17 | 0.341 | 13 | -78.753 | 79.0 | -0.2845 | 0/4 | DISABLE |
| OrderBlockRetestLong | 247 | 0.2551 | -0.4838 | -0.4838 | -2.42 | 0.123 | 18 | -134.54 | 134.001 | -0.5337 | 0/4 | DISABLE |
| MACDMomentumAccelerationShort | 226 | 0.3009 | -0.4409 | -0.4409 | -2.2 | 0.184 | 11 | -115.832 | 115.415 | -0.5018 | 0/4 | DISABLE |
| ChartPattern_DoubleBottom | 216 | 0.2083 | -0.4756 | -0.4756 | -2.38 | 0.113 | 19 | -116.169 | 115.72 | -0.5222 | 0/4 | DISABLE |
| TTMSqueezeShort | 206 | 0.3107 | -0.465 | -0.465 | -2.33 | 0.152 | 12 | -110.333 | 110.084 | -0.5203 | 0/4 | DISABLE |
| DonchianATRBreakoutShort | 196 | 0.2347 | -0.4959 | -0.4959 | -2.48 | 0.174 | 11 | -114.362 | 114.342 | -0.5617 | 0/4 | DISABLE |
| ICT_OTE_PremiumShort | 179 | 0.3966 | -0.3454 | -0.3454 | -1.73 | 0.252 | 9 | -77.201 | 77.262 | -0.3917 | 0/4 | DISABLE |
| ICT_OTE_DiscountLong | 166 | 0.2831 | -0.4879 | -0.4879 | -2.44 | 0.125 | 8 | -93.656 | 93.063 | -0.5333 | 0/4 | DISABLE |
| MACDMomentumAccelerationLong | 162 | 0.2593 | -0.4298 | -0.4298 | -2.15 | 0.17 | 18 | -82.432 | 82.474 | -0.4871 | 0/4 | DISABLE |
| ChartPattern_HeadAndShoulders | 154 | 0.2662 | -0.4773 | -0.4773 | -2.39 | 0.129 | 12 | -86.501 | 85.871 | -0.5299 | 0/4 | DISABLE |
| ChartPattern_InverseHeadAndShoulders | 148 | 0.2365 | -0.4393 | -0.4393 | -2.2 | 0.122 | 16 | -76.362 | 76.069 | -0.4825 | 0/4 | DISABLE |
| BreakOfStructureLong | 143 | 0.2238 | -0.5446 | -0.5446 | -2.72 | 0.078 | 12 | -88.619 | 88.204 | -0.579 | 0/4 | DISABLE |
| TrendPullbackLong | 117 | 0.2906 | -0.5099 | -0.5099 | -2.55 | 0.114 | 10 | -70.417 | 69.827 | -0.559 | 0/4 | DISABLE |
| TrendPullbackShort | 112 | 0.375 | -0.3747 | -0.3747 | -1.87 | 0.201 | 8 | -53.205 | 53.314 | -0.4237 | 0/4 | DISABLE |
| DonchianATRBreakoutLong | 103 | 0.1845 | -0.5856 | -0.5856 | -2.93 | 0.138 | 13 | -71.027 | 70.418 | -0.6507 | 0/4 | DISABLE |
| RangeBoundarySnapbackLong | 92 | 0.3478 | -0.3931 | -0.3931 | -1.97 | 0.118 | 6 | -44.412 | 44.283 | -0.419 | 0/4 | DISABLE |
| BollingerMeanReversionShort | 59 | 0.3559 | -0.3008 | -0.3008 | -1.5 | 0.258 | 7 | -25.501 | 25.363 | -0.366 | 0/4 | DISABLE |
| SniperScalp_SmallRange_Short | 53 | 0.3774 | -0.3459 | -0.3459 | -1.73 | 0.198 | 5 | -25.032 | 24.888 | -0.3842 | 0/4 | DISABLE |
| ChartPattern_DescendingTriangle | 51 | 0.3529 | -0.3838 | -0.3838 | -1.92 | 0.31 | 5 | -28.474 | 28.7 | -0.4636 | 0/4 | DISABLE |
| SniperScalp_OBICVD_Long | 49 | 0.2857 | -0.4037 | -0.4037 | -2.02 | 0.089 | 8 | -25.477 | 25.062 | -0.4159 | 0/4 | DISABLE |
| TTMSqueezeLong | 44 | 0.2727 | -0.5156 | -0.5156 | -2.58 | 0.062 | 21 | -28.279 | 27.757 | -0.5317 | 0/4 | DISABLE |
| SniperScalp_SmallRange_Long | 43 | 0.3023 | -0.3639 | -0.3639 | -1.82 | 0.277 | 8 | -24.106 | 23.614 | -0.4101 | 0/4 | DISABLE |
| ChartPattern_AscendingTriangle | 36 | 0.2778 | -0.4685 | -0.4685 | -2.34 | 0.08 | 7 | -21.968 | 21.575 | -0.4919 | 0/4 | DISABLE |
| ValueAreaLowRejection | 36 | 0.2778 | -0.4648 | -0.4648 | -2.32 | 0.086 | 6 | -21.711 | 21.45 | -0.4888 | 0/4 | DISABLE |
| LiquiditySweepReversalShort | 29 | 0.4138 | -0.2486 | -0.2486 | -1.24 | 0.238 | 6 | -11.639 | 11.545 | -0.2798 | 0/4 | INSUFFICIENT |
| FairValueGapFillLong | 28 | 0.25 | -0.2672 | -0.2672 | -1.34 | 0.288 | 9 | -12.146 | 12.057 | -0.3343 | 0/4 | INSUFFICIENT |
| LiquiditySweepReversalLong | 27 | 0.2593 | -0.4324 | -0.4324 | -2.16 | 0.056 | 13 | -16.342 | 15.67 | -0.4559 | 0/4 | INSUFFICIENT |
| SniperScalp_OBICVD_Short | 23 | 0.3913 | -0.1266 | -0.1266 | -0.63 | 0.639 | 4 | -8.902 | 9.322 | -0.204 | 1/4 | INSUFFICIENT |
| BearishBreakdown | 21 | 0.5238 | -0.1262 | -0.1262 | -0.63 | 0.592 | 2 | -7.571 | 8.121 | -0.21 | 1/4 | INSUFFICIENT |
| RangeBoundarySnapbackShort | 16 | 0.5 | -0.2515 | -0.2515 | -1.26 | 0.287 | 3 | -8.246 | 8.187 | -0.2933 | n/a | INSUFFICIENT |
| PA_NR7_InsideBreakoutLong | 16 | 0.3125 | -0.4299 | -0.4299 | -2.15 | 0.061 | 4 | -9.887 | 9.47 | -0.4691 | n/a | INSUFFICIENT |
| FairValueGapFillShort | 14 | 0.6429 | -0.1328 | -0.1328 | -0.66 | 0.399 | 2 | -4.32 | 4.492 | -0.1569 | n/a | INSUFFICIENT |
| PA_SFP_RSIDivLong | 13 | 0.1538 | -0.5827 | -0.5827 | -2.91 | 0.036 | 8 | -11.04 | 10.289 | -0.6458 | n/a | INSUFFICIENT |
| ICT_SweepMSS_FVGLong | 10 | 0.3 | -0.223 | -0.223 | -1.11 | 0.597 | 5 | -7.378 | 7.193 | -0.4228 | n/a | INSUFFICIENT |
| BollingerSqueezeBreakoutLong | 10 | 0.2 | -0.3895 | -0.3895 | -1.95 | 0.084 | 7 | -6.506 | 5.995 | -0.4527 | n/a | INSUFFICIENT |
| PA_SFP_RSIDivShort | 8 | 0.25 | -0.4695 | -0.4695 | -2.35 | 0.051 | 5 | None | None | None | n/a | INSUFFICIENT |
| OpeningRangeBreakout | 7 | 0.0 | -1.0236 | -1.0236 | -5.12 | 0.0 | 7 | None | None | None | n/a | INSUFFICIENT |
| PA_NR7_InsideBreakoutShort | 6 | 0.1667 | -0.0897 | -0.0897 | -0.45 | 0.672 | 5 | None | None | None | n/a | INSUFFICIENT |
| ICT_SweepMSS_FVGShort | 3 | 0.6667 | -0.3049 | -0.3049 | -1.52 | 0.278 | 1 | None | None | None | n/a | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapLong | 2 | 0.5 | 0.0607 | 0.0607 | 0.3 | 15.743 | 1 | None | None | None | n/a | INSUFFICIENT |
| ValueAreaHighRejection | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | 1 | None | None | None | n/a | INSUFFICIENT |
| ChartPattern_BullFlag | 1 | 0.0 | -0.624 | -0.624 | -3.12 | 0.0 | 1 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| OrderBlockRetestShort::BEARISH_TREND | 316 | 0.3259 | -0.4112 | -0.4112 | -2.06 | 0.203 | DISABLE |
| TSMomentumVolScaledLong::BULLISH_TREND | 296 | 0.2399 | -0.4411 | -0.4411 | -2.21 | 0.126 | DISABLE |
| BreakOfStructureShort::BEARISH_TREND | 275 | 0.2727 | -0.4913 | -0.4913 | -2.46 | 0.116 | DISABLE |
| TSMomentumVolScaledShort::BEARISH_TREND | 255 | 0.4471 | -0.2402 | -0.2402 | -1.2 | 0.335 | DISABLE |
| ChartPattern_DoubleTop::BEARISH_TREND | 239 | 0.2385 | -0.4892 | -0.4892 | -2.45 | 0.121 | DISABLE |
| OrderBlockRetestLong::BULLISH_TREND | 236 | 0.25 | -0.4929 | -0.4929 | -2.46 | 0.113 | DISABLE |
| MACDMomentumAccelerationShort::BEARISH_TREND | 214 | 0.2991 | -0.4408 | -0.4408 | -2.2 | 0.186 | DISABLE |
| TTMSqueezeShort::BEARISH_TREND | 204 | 0.3137 | -0.4653 | -0.4653 | -2.33 | 0.153 | DISABLE |
| DonchianATRBreakoutShort::BEARISH_TREND | 193 | 0.2332 | -0.5099 | -0.5099 | -2.55 | 0.161 | DISABLE |
| ICT_OTE_PremiumShort::BEARISH_TREND | 161 | 0.4099 | -0.308 | -0.308 | -1.54 | 0.277 | DISABLE |
| ChartPattern_DoubleBottom::BULLISH_TREND | 161 | 0.205 | -0.4787 | -0.4787 | -2.39 | 0.128 | DISABLE |
| MACDMomentumAccelerationLong::BULLISH_TREND | 156 | 0.25 | -0.4431 | -0.4431 | -2.22 | 0.165 | DISABLE |
| ICT_OTE_DiscountLong::BULLISH_TREND | 144 | 0.2708 | -0.4892 | -0.4892 | -2.45 | 0.127 | DISABLE |
| BreakOfStructureLong::BULLISH_TREND | 138 | 0.2174 | -0.5536 | -0.5536 | -2.77 | 0.068 | DISABLE |
| ChartPattern_HeadAndShoulders::BEARISH_TREND | 125 | 0.272 | -0.5039 | -0.5039 | -2.52 | 0.105 | DISABLE |
| TrendPullbackLong::BULLISH_TREND | 113 | 0.2743 | -0.533 | -0.533 | -2.66 | 0.088 | DISABLE |
| TrendPullbackShort::BEARISH_TREND | 110 | 0.3818 | -0.3698 | -0.3698 | -1.85 | 0.206 | DISABLE |
| DonchianATRBreakoutLong::BULLISH_TREND | 102 | 0.1863 | -0.5791 | -0.5791 | -2.9 | 0.14 | DISABLE |
| RangeBoundarySnapbackLong::MEAN_REVERSION_RANGE | 92 | 0.3478 | -0.3931 | -0.3931 | -1.97 | 0.118 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::BULLISH_TREND | 88 | 0.25 | -0.4424 | -0.4424 | -2.21 | 0.126 | DISABLE |
| BollingerMeanReversionShort::MEAN_REVERSION_RANGE | 59 | 0.3559 | -0.3008 | -0.3008 | -1.5 | 0.258 | DISABLE |
| ChartPattern_DoubleTop::MEAN_REVERSION_RANGE | 54 | 0.5185 | -0.1643 | -0.1643 | -0.82 | 0.457 | DISABLE |
| SniperScalp_SmallRange_Short::MEAN_REVERSION_RANGE | 53 | 0.3774 | -0.3459 | -0.3459 | -1.73 | 0.198 | DISABLE |
| SniperScalp_OBICVD_Long::BULLISH_TREND | 47 | 0.2766 | -0.419 | -0.419 | -2.1 | 0.089 | DISABLE |
| SniperScalp_SmallRange_Long::MEAN_REVERSION_RANGE | 43 | 0.3023 | -0.3639 | -0.3639 | -1.82 | 0.277 | DISABLE |
| ChartPattern_DoubleBottom::MEAN_REVERSION_RANGE | 42 | 0.1905 | -0.4642 | -0.4642 | -2.32 | 0.066 | DISABLE |
| ChartPattern_DescendingTriangle::BEARISH_TREND | 41 | 0.3902 | -0.3275 | -0.3275 | -1.64 | 0.35 | DISABLE |
| TTMSqueezeLong::BULLISH_TREND | 38 | 0.2368 | -0.5782 | -0.5782 | -2.89 | 0.056 | DISABLE |
| ValueAreaLowRejection::MEAN_REVERSION_RANGE | 36 | 0.2778 | -0.4648 | -0.4648 | -2.32 | 0.086 | DISABLE |
| ChartPattern_DoubleTop::BULLISH_TREND | 33 | 0.2727 | -0.4568 | -0.4568 | -2.28 | 0.075 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::MEAN_REVERSION_RANGE | 32 | 0.1875 | -0.4229 | -0.4229 | -2.11 | 0.143 | DISABLE |
| LiquiditySweepReversalShort::MEAN_REVERSION_RANGE | 29 | 0.4138 | -0.2486 | -0.2486 | -1.24 | 0.238 | INSUFFICIENT |
| FairValueGapFillLong::MEAN_REVERSION_RANGE | 28 | 0.25 | -0.2672 | -0.2672 | -1.34 | 0.288 | INSUFFICIENT |
| LiquiditySweepReversalLong::MEAN_REVERSION_RANGE | 27 | 0.2593 | -0.4324 | -0.4324 | -2.16 | 0.056 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::BULLISH_TREND | 27 | 0.2963 | -0.4554 | -0.4554 | -2.28 | 0.067 | INSUFFICIENT |
| SniperScalp_OBICVD_Short::BEARISH_TREND | 23 | 0.3913 | -0.1266 | -0.1266 | -0.63 | 0.639 | INSUFFICIENT |
| ICT_OTE_DiscountLong::DAY_TRADE_MOMENTUM | 22 | 0.3636 | -0.4794 | -0.4794 | -2.4 | 0.112 | INSUFFICIENT |
| BearishBreakdown::BEARISH_TREND | 20 | 0.55 | -0.1199 | -0.1199 | -0.6 | 0.616 | INSUFFICIENT |
| TSMomentumVolScaledLong::DAY_TRADE_MOMENTUM | 19 | 0.2105 | -0.4023 | -0.4023 | -2.01 | 0.041 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::MEAN_REVERSION_RANGE | 18 | 0.2222 | -0.4244 | -0.4244 | -2.12 | 0.279 | INSUFFICIENT |
| ICT_OTE_PremiumShort::DAY_TRADE_MOMENTUM | 18 | 0.2778 | -0.6806 | -0.6806 | -3.4 | 0.129 | INSUFFICIENT |
| RangeBoundarySnapbackShort::MEAN_REVERSION_RANGE | 16 | 0.5 | -0.2515 | -0.2515 | -1.26 | 0.287 | INSUFFICIENT |
| PA_NR7_InsideBreakoutLong::BULLISH_TREND | 16 | 0.3125 | -0.4299 | -0.4299 | -2.15 | 0.061 | INSUFFICIENT |
| ChartPattern_InverseHeadAndShoulders::BEARISH_TREND | 16 | 0.1875 | -0.5295 | -0.5295 | -2.65 | 0.061 | INSUFFICIENT |
| FairValueGapFillShort::MEAN_REVERSION_RANGE | 14 | 0.6429 | -0.1328 | -0.1328 | -0.66 | 0.399 | INSUFFICIENT |
| BreakOfStructureShort::DAY_TRADE_MOMENTUM | 13 | 0.5385 | -0.018 | -0.018 | -0.09 | 0.949 | INSUFFICIENT |
| PA_SFP_RSIDivLong::MEAN_REVERSION_RANGE | 13 | 0.1538 | -0.5827 | -0.5827 | -2.91 | 0.036 | INSUFFICIENT |
| MACDMomentumAccelerationShort::DAY_TRADE_MOMENTUM | 12 | 0.3333 | -0.4413 | -0.4413 | -2.21 | 0.145 | INSUFFICIENT |
| ChartPattern_InverseHeadAndShoulders::DAY_TRADE_MOMENTUM | 12 | 0.3333 | -0.3406 | -0.3406 | -1.7 | 0.126 | INSUFFICIENT |
| ChartPattern_DoubleBottom::BEARISH_TREND | 11 | 0.1818 | -0.5763 | -0.5763 | -2.88 | 0.039 | INSUFFICIENT |
| OrderBlockRetestLong::DAY_TRADE_MOMENTUM | 11 | 0.3636 | -0.2896 | -0.2896 | -1.45 | 0.383 | INSUFFICIENT |
| ICT_SweepMSS_FVGLong::MEAN_REVERSION_RANGE | 10 | 0.3 | -0.223 | -0.223 | -1.11 | 0.597 | INSUFFICIENT |
| TSMomentumVolScaledShort::DAY_TRADE_MOMENTUM | 10 | 0.5 | -0.0946 | -0.0946 | -0.47 | 0.586 | INSUFFICIENT |
| OrderBlockRetestShort::DAY_TRADE_MOMENTUM | 10 | 0.5 | -0.2244 | -0.2244 | -1.12 | 0.251 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::BULLISH_TREND | 10 | 0.3 | -0.2751 | -0.2751 | -1.38 | 0.173 | INSUFFICIENT |
| BollingerSqueezeBreakoutLong::BULLISH_TREND | 9 | 0.2222 | -0.3572 | -0.3572 | -1.79 | 0.1 | INSUFFICIENT |
| PA_SFP_RSIDivShort::MEAN_REVERSION_RANGE | 8 | 0.25 | -0.4695 | -0.4695 | -2.35 | 0.051 | INSUFFICIENT |
| OpeningRangeBreakout::BULLISH_TREND | 7 | 0.0 | -1.0236 | -1.0236 | -5.12 | 0.0 | INSUFFICIENT |
| TTMSqueezeLong::DAY_TRADE_MOMENTUM | 6 | 0.5 | -0.1187 | -0.1187 | -0.59 | 0.214 | INSUFFICIENT |
| MACDMomentumAccelerationLong::DAY_TRADE_MOMENTUM | 6 | 0.5 | -0.082 | -0.082 | -0.41 | 0.54 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::MEAN_REVERSION_RANGE | 6 | 0.1667 | -0.6596 | -0.6596 | -3.3 | 0.006 | INSUFFICIENT |
| PA_NR7_InsideBreakoutShort::BEARISH_TREND | 6 | 0.1667 | -0.0897 | -0.0897 | -0.45 | 0.672 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::BEARISH_TREND | 6 | 0.3333 | -0.369 | -0.369 | -1.84 | 0.209 | INSUFFICIENT |
| BreakOfStructureLong::DAY_TRADE_MOMENTUM | 5 | 0.4 | -0.298 | -0.298 | -1.49 | 0.403 | INSUFFICIENT |
| ChartPattern_DoubleTop::DAY_TRADE_MOMENTUM | 5 | 0.2 | -0.5924 | -0.5924 | -2.96 | 0.057 | INSUFFICIENT |
| TrendPullbackLong::DAY_TRADE_MOMENTUM | 4 | 0.75 | 0.1435 | 0.1435 | 0.72 | 1.46 | INSUFFICIENT |
| DonchianATRBreakoutShort::DAY_TRADE_MOMENTUM | 3 | 0.3333 | 0.4042 | 0.4042 | 2.02 | 4.584 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::BULLISH_TREND | 3 | 0.3333 | -0.3074 | -0.3074 | -1.54 | 0.627 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::MEAN_REVERSION_RANGE | 3 | 0.0 | -0.7846 | -0.7846 | -3.92 | 0.0 | INSUFFICIENT |
| ICT_SweepMSS_FVGShort::MEAN_REVERSION_RANGE | 3 | 0.6667 | -0.3049 | -0.3049 | -1.52 | 0.278 | INSUFFICIENT |
| SniperScalp_OBICVD_Long::DAY_TRADE_MOMENTUM | 2 | 0.5 | -0.0433 | -0.0433 | -0.22 | 0.154 | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapLong::MEAN_REVERSION_RANGE | 2 | 0.5 | 0.0607 | 0.0607 | 0.3 | 15.743 | INSUFFICIENT |
| ChartPattern_DoubleBottom::DAY_TRADE_MOMENTUM | 2 | 1.0 | 0.0913 | 0.0913 | 0.46 | None | INSUFFICIENT |
| ValueAreaHighRejection::MEAN_REVERSION_RANGE | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | INSUFFICIENT |
| TTMSqueezeShort::DAY_TRADE_MOMENTUM | 2 | 0.0 | -0.4376 | -0.4376 | -2.19 | 0.0 | INSUFFICIENT |
| TrendPullbackShort::DAY_TRADE_MOMENTUM | 2 | 0.0 | -0.6447 | -0.6447 | -3.22 | 0.0 | INSUFFICIENT |
| BollingerSqueezeBreakoutLong::DAY_TRADE_MOMENTUM | 1 | 0.0 | -0.6802 | -0.6802 | -3.4 | 0.0 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::DAY_TRADE_MOMENTUM | 1 | 0.0 | -0.1188 | -0.1188 | -0.59 | 0.0 | INSUFFICIENT |
| ChartPattern_BullFlag::MEAN_REVERSION_RANGE | 1 | 0.0 | -0.624 | -0.624 | -3.12 | 0.0 | INSUFFICIENT |
| BearishBreakdown::DAY_TRADE_MOMENTUM | 1 | 0.0 | -0.251 | -0.251 | -1.26 | 0.0 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::DAY_TRADE_MOMENTUM | 1 | 0.0 | -1.266 | -1.266 | -6.33 | 0.0 | INSUFFICIENT |
| DonchianATRBreakoutLong::DAY_TRADE_MOMENTUM | 1 | 0.0 | -1.2408 | -1.2408 | -6.2 | 0.0 | INSUFFICIENT |

## By Symbol

| Symbol | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| NEARUSDT | 674 | 0.2864 | -0.4821 | -0.4821 | -2.41 | 0.166 | DISABLE |
| DOGEUSDT | 607 | 0.2949 | -0.4332 | -0.4332 | -2.17 | 0.151 | DISABLE |
| ADAUSDT | 560 | 0.3286 | -0.4318 | -0.4318 | -2.16 | 0.186 | DISABLE |
| LINKUSDT | 491 | 0.3198 | -0.452 | -0.452 | -2.26 | 0.158 | DISABLE |
| AVAXUSDT | 490 | 0.2878 | -0.4646 | -0.4646 | -2.32 | 0.152 | DISABLE |
| SOLUSDT | 413 | 0.322 | -0.3908 | -0.3908 | -1.95 | 0.191 | DISABLE |
| XRPUSDT | 407 | 0.3145 | -0.3955 | -0.3955 | -1.98 | 0.177 | DISABLE |
| ETHUSDT | 349 | 0.235 | -0.4295 | -0.4295 | -2.15 | 0.109 | DISABLE |
| BNBUSDT | 320 | 0.2812 | -0.3467 | -0.3467 | -1.73 | 0.19 | DISABLE |
| BTCUSDT | 288 | 0.2535 | -0.3846 | -0.3846 | -1.92 | 0.138 | DISABLE |