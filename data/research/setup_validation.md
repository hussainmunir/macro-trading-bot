# Setup Validation Report

Runtime: 1.6 min. Total trades: 4475. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| TSMomentumVolScaledLong | 318 | 0.239 | -0.4424 | -0.4424 | -2.21 | 0.12 | 16 | -157.041 | 156.583 | -0.4911 | 0/4 | DISABLE |
| ChartPattern_DoubleTop | 314 | 0.2739 | -0.4473 | -0.4473 | -2.24 | 0.145 | 19 | -157.443 | 156.904 | -0.4991 | 0/4 | DISABLE |
| OrderBlockRetestShort | 312 | 0.3301 | -0.4074 | -0.4074 | -2.04 | 0.207 | 12 | -144.541 | 144.644 | -0.4628 | 0/4 | DISABLE |
| BreakOfStructureShort | 275 | 0.2764 | -0.4677 | -0.4677 | -2.34 | 0.143 | 13 | -146.121 | 145.813 | -0.5149 | 0/4 | DISABLE |
| TSMomentumVolScaledShort | 263 | 0.4487 | -0.2348 | -0.2348 | -1.17 | 0.342 | 13 | -78.015 | 78.037 | -0.285 | 0/4 | DISABLE |
| OrderBlockRetestLong | 247 | 0.2591 | -0.4795 | -0.4795 | -2.4 | 0.125 | 18 | -133.632 | 133.346 | -0.5292 | 0/4 | DISABLE |
| ChartPattern_DoubleBottom | 216 | 0.2083 | -0.4756 | -0.4756 | -2.38 | 0.113 | 19 | -116.169 | 115.72 | -0.5222 | 0/4 | DISABLE |
| MACDMomentumAccelerationShort | 209 | 0.2775 | -0.4525 | -0.4525 | -2.26 | 0.175 | 14 | -110.073 | 109.6 | -0.5112 | 0/4 | DISABLE |
| TTMSqueezeShort | 184 | 0.3261 | -0.438 | -0.438 | -2.19 | 0.169 | 14 | -94.911 | 95.094 | -0.4991 | 0/4 | DISABLE |
| DonchianATRBreakoutShort | 181 | 0.232 | -0.5236 | -0.5236 | -2.62 | 0.151 | 14 | -110.226 | 110.013 | -0.5827 | 0/4 | DISABLE |
| ICT_OTE_PremiumShort | 173 | 0.3815 | -0.3546 | -0.3546 | -1.77 | 0.247 | 9 | -74.95 | 74.994 | -0.4027 | 0/4 | DISABLE |
| ICT_OTE_DiscountLong | 166 | 0.2831 | -0.4877 | -0.4877 | -2.44 | 0.125 | 8 | -93.617 | 93.06 | -0.5331 | 0/4 | DISABLE |
| MACDMomentumAccelerationLong | 160 | 0.2562 | -0.4305 | -0.4305 | -2.15 | 0.169 | 18 | -81.23 | 81.066 | -0.4886 | 0/4 | DISABLE |
| ChartPattern_InverseHeadAndShoulders | 147 | 0.2381 | -0.4341 | -0.4341 | -2.17 | 0.124 | 16 | -74.522 | 74.197 | -0.4773 | 0/4 | DISABLE |
| ChartPattern_HeadAndShoulders | 145 | 0.2483 | -0.5004 | -0.5004 | -2.5 | 0.124 | 12 | -84.341 | 84.129 | -0.5507 | 0/4 | DISABLE |
| BreakOfStructureLong | 144 | 0.2222 | -0.5495 | -0.5495 | -2.75 | 0.077 | 12 | -90.171 | 89.784 | -0.5838 | 0/4 | DISABLE |
| TrendPullbackLong | 117 | 0.2991 | -0.4991 | -0.4991 | -2.5 | 0.118 | 10 | -69.561 | 68.909 | -0.5479 | 0/4 | DISABLE |
| TrendPullbackShort | 107 | 0.3551 | -0.4097 | -0.4097 | -2.05 | 0.165 | 7 | -54.214 | 54.278 | -0.4553 | 0/4 | DISABLE |
| DonchianATRBreakoutLong | 103 | 0.1845 | -0.5856 | -0.5856 | -2.93 | 0.138 | 13 | -71.027 | 70.418 | -0.6507 | 0/4 | DISABLE |
| RangeBoundarySnapbackLong | 90 | 0.3556 | -0.3788 | -0.3788 | -1.89 | 0.124 | 6 | -42.156 | 41.579 | -0.4048 | 0/4 | DISABLE |
| BollingerMeanReversionShort | 59 | 0.3559 | -0.3008 | -0.3008 | -1.5 | 0.258 | 7 | -25.501 | 25.363 | -0.366 | 0/4 | DISABLE |
| SniperScalp_SmallRange_Short | 53 | 0.3774 | -0.3459 | -0.3459 | -1.73 | 0.198 | 5 | -25.032 | 24.888 | -0.3842 | 0/4 | DISABLE |
| SniperScalp_OBICVD_Long | 48 | 0.2917 | -0.3861 | -0.3861 | -1.93 | 0.094 | 8 | -24.413 | 23.924 | -0.3981 | 0/4 | DISABLE |
| TTMSqueezeLong | 45 | 0.2667 | -0.5319 | -0.5319 | -2.66 | 0.059 | 21 | -30.235 | 29.75 | -0.548 | 0/4 | DISABLE |
| ChartPattern_DescendingTriangle | 44 | 0.3409 | -0.3657 | -0.3657 | -1.83 | 0.345 | 6 | -24.652 | 24.543 | -0.4112 | 1/4 | DISABLE |
| SniperScalp_SmallRange_Long | 43 | 0.3023 | -0.3639 | -0.3639 | -1.82 | 0.277 | 8 | -24.106 | 23.614 | -0.4101 | 0/4 | DISABLE |
| ChartPattern_AscendingTriangle | 41 | 0.2927 | -0.4391 | -0.4391 | -2.2 | 0.09 | 6 | -23.749 | 23.475 | -0.4589 | 0/4 | DISABLE |
| ValueAreaLowRejection | 37 | 0.2703 | -0.4825 | -0.4825 | -2.41 | 0.081 | 6 | -23.231 | 22.864 | -0.5063 | 0/4 | DISABLE |
| FairValueGapFillLong | 28 | 0.25 | -0.2672 | -0.2672 | -1.34 | 0.288 | 9 | -12.146 | 12.057 | -0.3343 | 0/4 | INSUFFICIENT |
| LiquiditySweepReversalShort | 28 | 0.3929 | -0.269 | -0.269 | -1.35 | 0.204 | 6 | -12.171 | 12.132 | -0.3022 | 0/4 | INSUFFICIENT |
| LiquiditySweepReversalLong | 27 | 0.2593 | -0.4324 | -0.4324 | -2.16 | 0.056 | 13 | -16.342 | 15.67 | -0.4559 | 0/4 | INSUFFICIENT |
| SniperScalp_OBICVD_Short | 23 | 0.3913 | -0.1266 | -0.1266 | -0.63 | 0.639 | 4 | -8.902 | 9.322 | -0.204 | 1/4 | INSUFFICIENT |
| BearishBreakdown | 20 | 0.5 | -0.1381 | -0.1381 | -0.69 | 0.574 | 2 | -7.898 | 8.136 | -0.227 | 1/4 | INSUFFICIENT |
| RangeBoundarySnapbackShort | 16 | 0.5 | -0.2515 | -0.2515 | -1.26 | 0.287 | 3 | -8.246 | 8.187 | -0.2933 | n/a | INSUFFICIENT |
| PA_NR7_InsideBreakoutLong | 16 | 0.3125 | -0.4299 | -0.4299 | -2.15 | 0.061 | 4 | -9.887 | 9.47 | -0.4691 | n/a | INSUFFICIENT |
| FairValueGapFillShort | 14 | 0.6429 | -0.1328 | -0.1328 | -0.66 | 0.399 | 2 | -4.32 | 4.492 | -0.1569 | n/a | INSUFFICIENT |
| PA_SFP_RSIDivLong | 13 | 0.1538 | -0.5827 | -0.5827 | -2.91 | 0.036 | 8 | -11.04 | 10.289 | -0.6458 | n/a | INSUFFICIENT |
| ICT_SweepMSS_FVGLong | 10 | 0.3 | -0.223 | -0.223 | -1.11 | 0.597 | 5 | -7.378 | 7.193 | -0.4228 | n/a | INSUFFICIENT |
| BollingerSqueezeBreakoutLong | 10 | 0.2 | -0.3895 | -0.3895 | -1.95 | 0.084 | 7 | -6.506 | 5.995 | -0.4527 | n/a | INSUFFICIENT |
| OpeningRangeBreakout | 8 | 0.0 | -0.9175 | -0.9175 | -4.59 | 0.0 | 8 | None | None | None | n/a | INSUFFICIENT |
| PA_SFP_RSIDivShort | 7 | 0.1429 | -0.5613 | -0.5613 | -2.81 | 0.007 | 6 | None | None | None | n/a | INSUFFICIENT |
| PA_NR7_InsideBreakoutShort | 6 | 0.1667 | -0.0897 | -0.0897 | -0.45 | 0.672 | 5 | None | None | None | n/a | INSUFFICIENT |
| ICT_SweepMSS_FVGShort | 3 | 0.6667 | -0.3049 | -0.3049 | -1.52 | 0.278 | 1 | None | None | None | n/a | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapLong | 2 | 0.5 | 0.0607 | 0.0607 | 0.3 | 15.743 | 1 | None | None | None | n/a | INSUFFICIENT |
| ValueAreaHighRejection | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | 1 | None | None | None | n/a | INSUFFICIENT |
| ChartPattern_BullFlag | 1 | 0.0 | -0.624 | -0.624 | -3.12 | 0.0 | 1 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| OrderBlockRetestShort::BEARISH_TREND | 302 | 0.3245 | -0.4134 | -0.4134 | -2.07 | 0.206 | DISABLE |
| TSMomentumVolScaledLong::BULLISH_TREND | 299 | 0.2408 | -0.445 | -0.445 | -2.22 | 0.124 | DISABLE |
| BreakOfStructureShort::BEARISH_TREND | 262 | 0.2634 | -0.49 | -0.49 | -2.45 | 0.117 | DISABLE |
| TSMomentumVolScaledShort::BEARISH_TREND | 253 | 0.4466 | -0.2403 | -0.2403 | -1.2 | 0.336 | DISABLE |
| OrderBlockRetestLong::BULLISH_TREND | 236 | 0.2542 | -0.4883 | -0.4883 | -2.44 | 0.115 | DISABLE |
| ChartPattern_DoubleTop::BEARISH_TREND | 226 | 0.2301 | -0.5003 | -0.5003 | -2.5 | 0.121 | DISABLE |
| MACDMomentumAccelerationShort::BEARISH_TREND | 197 | 0.2741 | -0.4532 | -0.4532 | -2.27 | 0.177 | DISABLE |
| TTMSqueezeShort::BEARISH_TREND | 182 | 0.3297 | -0.438 | -0.438 | -2.19 | 0.171 | DISABLE |
| DonchianATRBreakoutShort::BEARISH_TREND | 178 | 0.2303 | -0.5393 | -0.5393 | -2.7 | 0.138 | DISABLE |
| ChartPattern_DoubleBottom::BULLISH_TREND | 161 | 0.205 | -0.4787 | -0.4787 | -2.39 | 0.128 | DISABLE |
| ICT_OTE_PremiumShort::BEARISH_TREND | 155 | 0.3935 | -0.3167 | -0.3167 | -1.58 | 0.272 | DISABLE |
| MACDMomentumAccelerationLong::BULLISH_TREND | 154 | 0.2468 | -0.4441 | -0.4441 | -2.22 | 0.165 | DISABLE |
| ICT_OTE_DiscountLong::BULLISH_TREND | 144 | 0.2708 | -0.489 | -0.489 | -2.45 | 0.127 | DISABLE |
| BreakOfStructureLong::BULLISH_TREND | 139 | 0.2158 | -0.5586 | -0.5586 | -2.79 | 0.067 | DISABLE |
| ChartPattern_HeadAndShoulders::BEARISH_TREND | 117 | 0.2564 | -0.5279 | -0.5279 | -2.64 | 0.103 | DISABLE |
| TrendPullbackLong::BULLISH_TREND | 113 | 0.2832 | -0.5218 | -0.5218 | -2.61 | 0.092 | DISABLE |
| TrendPullbackShort::BEARISH_TREND | 105 | 0.3619 | -0.4052 | -0.4052 | -2.03 | 0.169 | DISABLE |
| DonchianATRBreakoutLong::BULLISH_TREND | 102 | 0.1863 | -0.5791 | -0.5791 | -2.9 | 0.14 | DISABLE |
| RangeBoundarySnapbackLong::MEAN_REVERSION_RANGE | 90 | 0.3556 | -0.3788 | -0.3788 | -1.89 | 0.124 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::BULLISH_TREND | 88 | 0.25 | -0.4424 | -0.4424 | -2.21 | 0.126 | DISABLE |
| BollingerMeanReversionShort::MEAN_REVERSION_RANGE | 59 | 0.3559 | -0.3008 | -0.3008 | -1.5 | 0.258 | DISABLE |
| ChartPattern_DoubleTop::MEAN_REVERSION_RANGE | 53 | 0.5094 | -0.1701 | -0.1701 | -0.85 | 0.448 | DISABLE |
| SniperScalp_SmallRange_Short::MEAN_REVERSION_RANGE | 53 | 0.3774 | -0.3459 | -0.3459 | -1.73 | 0.198 | DISABLE |
| SniperScalp_OBICVD_Long::BULLISH_TREND | 46 | 0.2826 | -0.401 | -0.401 | -2.0 | 0.094 | DISABLE |
| SniperScalp_SmallRange_Long::MEAN_REVERSION_RANGE | 43 | 0.3023 | -0.3639 | -0.3639 | -1.82 | 0.277 | DISABLE |
| ChartPattern_DoubleBottom::MEAN_REVERSION_RANGE | 42 | 0.1905 | -0.4642 | -0.4642 | -2.32 | 0.066 | DISABLE |
| TTMSqueezeLong::BULLISH_TREND | 39 | 0.2308 | -0.5954 | -0.5954 | -2.98 | 0.053 | DISABLE |
| ValueAreaLowRejection::MEAN_REVERSION_RANGE | 37 | 0.2703 | -0.4825 | -0.4825 | -2.41 | 0.081 | DISABLE |
| ChartPattern_DescendingTriangle::BEARISH_TREND | 36 | 0.3611 | -0.3414 | -0.3414 | -1.71 | 0.359 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::MEAN_REVERSION_RANGE | 32 | 0.1875 | -0.4229 | -0.4229 | -2.11 | 0.143 | DISABLE |
| ChartPattern_DoubleTop::BULLISH_TREND | 30 | 0.2 | -0.5139 | -0.5139 | -2.57 | 0.054 | DISABLE |
| FairValueGapFillLong::MEAN_REVERSION_RANGE | 28 | 0.25 | -0.2672 | -0.2672 | -1.34 | 0.288 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::BULLISH_TREND | 28 | 0.2857 | -0.4835 | -0.4835 | -2.42 | 0.061 | INSUFFICIENT |
| LiquiditySweepReversalShort::MEAN_REVERSION_RANGE | 28 | 0.3929 | -0.269 | -0.269 | -1.35 | 0.204 | INSUFFICIENT |
| LiquiditySweepReversalLong::MEAN_REVERSION_RANGE | 27 | 0.2593 | -0.4324 | -0.4324 | -2.16 | 0.056 | INSUFFICIENT |
| SniperScalp_OBICVD_Short::BEARISH_TREND | 23 | 0.3913 | -0.1266 | -0.1266 | -0.63 | 0.639 | INSUFFICIENT |
| ICT_OTE_DiscountLong::DAY_TRADE_MOMENTUM | 22 | 0.3636 | -0.4794 | -0.4794 | -2.4 | 0.112 | INSUFFICIENT |
| TSMomentumVolScaledLong::DAY_TRADE_MOMENTUM | 19 | 0.2105 | -0.4023 | -0.4023 | -2.01 | 0.041 | INSUFFICIENT |
| BearishBreakdown::BEARISH_TREND | 19 | 0.5263 | -0.1322 | -0.1322 | -0.66 | 0.598 | INSUFFICIENT |
| ICT_OTE_PremiumShort::DAY_TRADE_MOMENTUM | 18 | 0.2778 | -0.6806 | -0.6806 | -3.4 | 0.129 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::MEAN_REVERSION_RANGE | 17 | 0.1765 | -0.4666 | -0.4666 | -2.33 | 0.251 | INSUFFICIENT |
| RangeBoundarySnapbackShort::MEAN_REVERSION_RANGE | 16 | 0.5 | -0.2515 | -0.2515 | -1.26 | 0.287 | INSUFFICIENT |
| PA_NR7_InsideBreakoutLong::BULLISH_TREND | 16 | 0.3125 | -0.4299 | -0.4299 | -2.15 | 0.061 | INSUFFICIENT |
| ChartPattern_InverseHeadAndShoulders::BEARISH_TREND | 15 | 0.2 | -0.4838 | -0.4838 | -2.42 | 0.07 | INSUFFICIENT |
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
| OpeningRangeBreakout::BULLISH_TREND | 8 | 0.0 | -0.9175 | -0.9175 | -4.59 | 0.0 | INSUFFICIENT |
| PA_SFP_RSIDivShort::MEAN_REVERSION_RANGE | 7 | 0.1429 | -0.5613 | -0.5613 | -2.81 | 0.007 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::BEARISH_TREND | 7 | 0.4286 | -0.29 | -0.29 | -1.45 | 0.275 | INSUFFICIENT |
| TTMSqueezeLong::DAY_TRADE_MOMENTUM | 6 | 0.5 | -0.1187 | -0.1187 | -0.59 | 0.214 | INSUFFICIENT |
| MACDMomentumAccelerationLong::DAY_TRADE_MOMENTUM | 6 | 0.5 | -0.082 | -0.082 | -0.41 | 0.54 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::MEAN_REVERSION_RANGE | 6 | 0.1667 | -0.4062 | -0.4062 | -2.03 | 0.05 | INSUFFICIENT |
| PA_NR7_InsideBreakoutShort::BEARISH_TREND | 6 | 0.1667 | -0.0897 | -0.0897 | -0.45 | 0.672 | INSUFFICIENT |
| BreakOfStructureLong::DAY_TRADE_MOMENTUM | 5 | 0.4 | -0.298 | -0.298 | -1.49 | 0.403 | INSUFFICIENT |
| ChartPattern_DoubleTop::DAY_TRADE_MOMENTUM | 5 | 0.2 | -0.5924 | -0.5924 | -2.96 | 0.057 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::MEAN_REVERSION_RANGE | 4 | 0.25 | -0.4026 | -0.4026 | -2.01 | 0.014 | INSUFFICIENT |
| TrendPullbackLong::DAY_TRADE_MOMENTUM | 4 | 0.75 | 0.1435 | 0.1435 | 0.72 | 1.46 | INSUFFICIENT |
| DonchianATRBreakoutShort::DAY_TRADE_MOMENTUM | 3 | 0.3333 | 0.4042 | 0.4042 | 2.02 | 4.584 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::BULLISH_TREND | 3 | 0.3333 | -0.3074 | -0.3074 | -1.54 | 0.627 | INSUFFICIENT |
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
| NEARUSDT | 656 | 0.2881 | -0.4793 | -0.4793 | -2.4 | 0.166 | DISABLE |
| DOGEUSDT | 597 | 0.2931 | -0.4326 | -0.4326 | -2.16 | 0.151 | DISABLE |
| ADAUSDT | 553 | 0.3237 | -0.4377 | -0.4377 | -2.19 | 0.184 | DISABLE |
| AVAXUSDT | 480 | 0.2854 | -0.4624 | -0.4624 | -2.31 | 0.154 | DISABLE |
| LINKUSDT | 474 | 0.3122 | -0.4548 | -0.4548 | -2.27 | 0.158 | DISABLE |
| SOLUSDT | 399 | 0.3133 | -0.3951 | -0.3951 | -1.98 | 0.184 | DISABLE |
| XRPUSDT | 393 | 0.3079 | -0.4039 | -0.4039 | -2.02 | 0.17 | DISABLE |
| ETHUSDT | 338 | 0.2249 | -0.4376 | -0.4376 | -2.19 | 0.106 | DISABLE |
| BNBUSDT | 308 | 0.276 | -0.3535 | -0.3535 | -1.77 | 0.184 | DISABLE |
| BTCUSDT | 277 | 0.2527 | -0.3859 | -0.3859 | -1.93 | 0.14 | DISABLE |