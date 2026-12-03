# Setup Validation Report

Runtime: 2.2 min. Total trades: 4428. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| TSMomentumVolScaledLong | 317 | 0.2397 | -0.4395 | -0.4395 | -2.2 | 0.122 | 16 | -156.246 | 156.103 | -0.4882 | 0/4 | DISABLE |
| ChartPattern_DoubleTop | 310 | 0.2774 | -0.4412 | -0.4412 | -2.21 | 0.149 | 19 | -153.937 | 153.628 | -0.4934 | 0/4 | DISABLE |
| OrderBlockRetestShort | 308 | 0.3279 | -0.4086 | -0.4086 | -2.04 | 0.203 | 12 | -145.187 | 145.01 | -0.4649 | 0/4 | DISABLE |
| BreakOfStructureShort | 266 | 0.2707 | -0.4742 | -0.4742 | -2.37 | 0.142 | 12 | -142.112 | 142.209 | -0.5233 | 0/4 | DISABLE |
| TSMomentumVolScaledShort | 261 | 0.4444 | -0.2383 | -0.2383 | -1.19 | 0.337 | 13 | -78.635 | 79.197 | -0.289 | 0/4 | DISABLE |
| OrderBlockRetestLong | 248 | 0.2581 | -0.4837 | -0.4837 | -2.42 | 0.124 | 18 | -135.969 | 135.856 | -0.5333 | 0/4 | DISABLE |
| ChartPattern_DoubleBottom | 213 | 0.2113 | -0.4755 | -0.4755 | -2.38 | 0.115 | 18 | -114.036 | 113.768 | -0.5229 | 0/4 | DISABLE |
| MACDMomentumAccelerationShort | 205 | 0.2829 | -0.4384 | -0.4384 | -2.19 | 0.183 | 13 | -105.33 | 105.04 | -0.4979 | 0/4 | DISABLE |
| DonchianATRBreakoutShort | 176 | 0.233 | -0.5241 | -0.5241 | -2.62 | 0.153 | 14 | -106.593 | 106.287 | -0.5849 | 0/4 | DISABLE |
| TTMSqueezeShort | 176 | 0.3295 | -0.4299 | -0.4299 | -2.15 | 0.177 | 12 | -88.6 | 88.644 | -0.4849 | 0/4 | DISABLE |
| ICT_OTE_PremiumShort | 167 | 0.3653 | -0.3746 | -0.3746 | -1.87 | 0.221 | 9 | -76.756 | 77.181 | -0.4227 | 0/4 | DISABLE |
| ICT_OTE_DiscountLong | 166 | 0.2831 | -0.4877 | -0.4877 | -2.44 | 0.125 | 8 | -93.617 | 93.06 | -0.5331 | 0/4 | DISABLE |
| MACDMomentumAccelerationLong | 160 | 0.25 | -0.4281 | -0.4281 | -2.14 | 0.169 | 18 | -80.321 | 80.35 | -0.4862 | 0/4 | DISABLE |
| ChartPattern_InverseHeadAndShoulders | 147 | 0.2381 | -0.4341 | -0.4341 | -2.17 | 0.124 | 16 | -74.522 | 74.197 | -0.4773 | 0/4 | DISABLE |
| BreakOfStructureLong | 145 | 0.2207 | -0.552 | -0.552 | -2.76 | 0.076 | 12 | -90.208 | 89.981 | -0.5861 | 0/4 | DISABLE |
| ChartPattern_HeadAndShoulders | 144 | 0.25 | -0.496 | -0.496 | -2.48 | 0.126 | 12 | -82.876 | 82.389 | -0.5465 | 0/4 | DISABLE |
| TrendPullbackLong | 115 | 0.2957 | -0.5063 | -0.5063 | -2.53 | 0.116 | 10 | -68.771 | 68.324 | -0.5487 | 0/4 | DISABLE |
| DonchianATRBreakoutLong | 105 | 0.181 | -0.5942 | -0.5942 | -2.97 | 0.134 | 14 | -73.815 | 73.491 | -0.6584 | 0/4 | DISABLE |
| TrendPullbackShort | 104 | 0.3654 | -0.3974 | -0.3974 | -1.99 | 0.173 | 7 | -51.654 | 51.66 | -0.444 | 0/4 | DISABLE |
| RangeBoundarySnapbackLong | 90 | 0.3556 | -0.3788 | -0.3788 | -1.89 | 0.124 | 6 | -42.156 | 41.579 | -0.4048 | 0/4 | DISABLE |
| BollingerMeanReversionShort | 59 | 0.3559 | -0.3008 | -0.3008 | -1.5 | 0.258 | 7 | -25.501 | 25.363 | -0.366 | 0/4 | DISABLE |
| SniperScalp_SmallRange_Short | 53 | 0.3774 | -0.3459 | -0.3459 | -1.73 | 0.198 | 5 | -25.032 | 24.888 | -0.3842 | 0/4 | DISABLE |
| SniperScalp_OBICVD_Long | 48 | 0.2917 | -0.3861 | -0.3861 | -1.93 | 0.094 | 8 | -24.413 | 23.924 | -0.3981 | 0/4 | DISABLE |
| TTMSqueezeLong | 46 | 0.2609 | -0.5472 | -0.5472 | -2.74 | 0.056 | 22 | -31.76 | 31.35 | -0.5633 | 0/4 | DISABLE |
| ChartPattern_DescendingTriangle | 44 | 0.3409 | -0.3657 | -0.3657 | -1.83 | 0.345 | 6 | -24.652 | 24.543 | -0.4112 | 1/4 | DISABLE |
| SniperScalp_SmallRange_Long | 43 | 0.3023 | -0.3639 | -0.3639 | -1.82 | 0.277 | 8 | -24.106 | 23.614 | -0.4101 | 0/4 | DISABLE |
| ChartPattern_AscendingTriangle | 41 | 0.2927 | -0.4391 | -0.4391 | -2.2 | 0.09 | 6 | -23.749 | 23.475 | -0.4589 | 0/4 | DISABLE |
| ValueAreaLowRejection | 37 | 0.2703 | -0.4825 | -0.4825 | -2.41 | 0.081 | 6 | -23.231 | 22.864 | -0.5063 | 0/4 | DISABLE |
| FairValueGapFillLong | 28 | 0.25 | -0.2672 | -0.2672 | -1.34 | 0.288 | 9 | -12.146 | 12.057 | -0.3343 | 0/4 | INSUFFICIENT |
| LiquiditySweepReversalShort | 28 | 0.3929 | -0.269 | -0.269 | -1.35 | 0.204 | 6 | -12.171 | 12.132 | -0.3022 | 0/4 | INSUFFICIENT |
| LiquiditySweepReversalLong | 27 | 0.2593 | -0.4324 | -0.4324 | -2.16 | 0.056 | 13 | -16.342 | 15.67 | -0.4559 | 0/4 | INSUFFICIENT |
| SniperScalp_OBICVD_Short | 24 | 0.375 | -0.1735 | -0.1735 | -0.87 | 0.553 | 4 | -10.217 | 10.598 | -0.2496 | 0/4 | INSUFFICIENT |
| BearishBreakdown | 19 | 0.5263 | -0.0837 | -0.0837 | -0.42 | 0.701 | 2 | -6.146 | 6.474 | -0.1744 | n/a | INSUFFICIENT |
| RangeBoundarySnapbackShort | 16 | 0.5 | -0.2515 | -0.2515 | -1.26 | 0.287 | 3 | -8.246 | 8.187 | -0.2933 | n/a | INSUFFICIENT |
| PA_NR7_InsideBreakoutLong | 15 | 0.3333 | -0.4525 | -0.4525 | -2.26 | 0.062 | 4 | -10.016 | 9.543 | -0.4961 | n/a | INSUFFICIENT |
| FairValueGapFillShort | 14 | 0.6429 | -0.1328 | -0.1328 | -0.66 | 0.399 | 2 | -4.32 | 4.492 | -0.1569 | n/a | INSUFFICIENT |
| PA_SFP_RSIDivLong | 13 | 0.1538 | -0.5827 | -0.5827 | -2.91 | 0.036 | 8 | -11.04 | 10.289 | -0.6458 | n/a | INSUFFICIENT |
| ICT_SweepMSS_FVGLong | 10 | 0.3 | -0.223 | -0.223 | -1.11 | 0.597 | 5 | -7.378 | 7.193 | -0.4228 | n/a | INSUFFICIENT |
| BollingerSqueezeBreakoutLong | 10 | 0.2 | -0.3895 | -0.3895 | -1.95 | 0.084 | 7 | -6.506 | 5.995 | -0.4527 | n/a | INSUFFICIENT |
| OpeningRangeBreakout | 9 | 0.0 | -0.8642 | -0.8642 | -4.32 | 0.0 | 9 | None | None | None | n/a | INSUFFICIENT |
| PA_SFP_RSIDivShort | 7 | 0.1429 | -0.5613 | -0.5613 | -2.81 | 0.007 | 6 | None | None | None | n/a | INSUFFICIENT |
| PA_NR7_InsideBreakoutShort | 6 | 0.1667 | -0.0897 | -0.0897 | -0.45 | 0.672 | 5 | None | None | None | n/a | INSUFFICIENT |
| ICT_SweepMSS_FVGShort | 3 | 0.6667 | -0.3049 | -0.3049 | -1.52 | 0.278 | 1 | None | None | None | n/a | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapLong | 2 | 0.5 | 0.0607 | 0.0607 | 0.3 | 15.743 | 1 | None | None | None | n/a | INSUFFICIENT |
| ValueAreaHighRejection | 2 | 0.5 | -0.5591 | -0.5591 | -2.8 | 0.107 | 1 | None | None | None | n/a | INSUFFICIENT |
| ChartPattern_BullFlag | 1 | 0.0 | -0.624 | -0.624 | -3.12 | 0.0 | 1 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| OrderBlockRetestShort::BEARISH_TREND | 298 | 0.3221 | -0.4148 | -0.4148 | -2.07 | 0.202 | DISABLE |
| TSMomentumVolScaledLong::BULLISH_TREND | 298 | 0.2416 | -0.4418 | -0.4418 | -2.21 | 0.126 | DISABLE |
| BreakOfStructureShort::BEARISH_TREND | 253 | 0.2569 | -0.4977 | -0.4977 | -2.49 | 0.116 | DISABLE |
| TSMomentumVolScaledShort::BEARISH_TREND | 251 | 0.4422 | -0.2441 | -0.2441 | -1.22 | 0.331 | DISABLE |
| OrderBlockRetestLong::BULLISH_TREND | 237 | 0.2532 | -0.4927 | -0.4927 | -2.46 | 0.114 | DISABLE |
| ChartPattern_DoubleTop::BEARISH_TREND | 222 | 0.2342 | -0.4926 | -0.4926 | -2.46 | 0.124 | DISABLE |
| MACDMomentumAccelerationShort::BEARISH_TREND | 193 | 0.2798 | -0.4382 | -0.4382 | -2.19 | 0.185 | DISABLE |
| TTMSqueezeShort::BEARISH_TREND | 174 | 0.3333 | -0.4298 | -0.4298 | -2.15 | 0.179 | DISABLE |
| DonchianATRBreakoutShort::BEARISH_TREND | 173 | 0.2312 | -0.5402 | -0.5402 | -2.7 | 0.14 | DISABLE |
| ChartPattern_DoubleBottom::BULLISH_TREND | 158 | 0.2089 | -0.4787 | -0.4787 | -2.39 | 0.13 | DISABLE |
| MACDMomentumAccelerationLong::BULLISH_TREND | 154 | 0.2403 | -0.4416 | -0.4416 | -2.21 | 0.164 | DISABLE |
| ICT_OTE_PremiumShort::BEARISH_TREND | 149 | 0.3758 | -0.3376 | -0.3376 | -1.69 | 0.241 | DISABLE |
| ICT_OTE_DiscountLong::BULLISH_TREND | 144 | 0.2708 | -0.489 | -0.489 | -2.45 | 0.127 | DISABLE |
| BreakOfStructureLong::BULLISH_TREND | 140 | 0.2143 | -0.5611 | -0.5611 | -2.81 | 0.066 | DISABLE |
| ChartPattern_HeadAndShoulders::BEARISH_TREND | 116 | 0.2586 | -0.5226 | -0.5226 | -2.61 | 0.104 | DISABLE |
| TrendPullbackLong::BULLISH_TREND | 111 | 0.2793 | -0.5297 | -0.5297 | -2.65 | 0.09 | DISABLE |
| DonchianATRBreakoutLong::BULLISH_TREND | 104 | 0.1827 | -0.588 | -0.588 | -2.94 | 0.136 | DISABLE |
| TrendPullbackShort::BEARISH_TREND | 102 | 0.3725 | -0.3925 | -0.3925 | -1.96 | 0.178 | DISABLE |
| RangeBoundarySnapbackLong::MEAN_REVERSION_RANGE | 90 | 0.3556 | -0.3788 | -0.3788 | -1.89 | 0.124 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::BULLISH_TREND | 88 | 0.25 | -0.4424 | -0.4424 | -2.21 | 0.126 | DISABLE |
| BollingerMeanReversionShort::MEAN_REVERSION_RANGE | 59 | 0.3559 | -0.3008 | -0.3008 | -1.5 | 0.258 | DISABLE |
| ChartPattern_DoubleTop::MEAN_REVERSION_RANGE | 53 | 0.5094 | -0.1701 | -0.1701 | -0.85 | 0.448 | DISABLE |
| SniperScalp_SmallRange_Short::MEAN_REVERSION_RANGE | 53 | 0.3774 | -0.3459 | -0.3459 | -1.73 | 0.198 | DISABLE |
| SniperScalp_OBICVD_Long::BULLISH_TREND | 46 | 0.2826 | -0.401 | -0.401 | -2.0 | 0.094 | DISABLE |
| SniperScalp_SmallRange_Long::MEAN_REVERSION_RANGE | 43 | 0.3023 | -0.3639 | -0.3639 | -1.82 | 0.277 | DISABLE |
| ChartPattern_DoubleBottom::MEAN_REVERSION_RANGE | 42 | 0.1905 | -0.4642 | -0.4642 | -2.32 | 0.066 | DISABLE |
| TTMSqueezeLong::BULLISH_TREND | 40 | 0.225 | -0.6115 | -0.6115 | -3.06 | 0.051 | DISABLE |
| ValueAreaLowRejection::MEAN_REVERSION_RANGE | 37 | 0.2703 | -0.4825 | -0.4825 | -2.41 | 0.081 | DISABLE |
| ChartPattern_DescendingTriangle::BEARISH_TREND | 36 | 0.3611 | -0.3414 | -0.3414 | -1.71 | 0.359 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::MEAN_REVERSION_RANGE | 32 | 0.1875 | -0.4229 | -0.4229 | -2.11 | 0.143 | DISABLE |
| ChartPattern_DoubleTop::BULLISH_TREND | 30 | 0.2 | -0.5139 | -0.5139 | -2.57 | 0.054 | DISABLE |
| FairValueGapFillLong::MEAN_REVERSION_RANGE | 28 | 0.25 | -0.2672 | -0.2672 | -1.34 | 0.288 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::BULLISH_TREND | 28 | 0.2857 | -0.4835 | -0.4835 | -2.42 | 0.061 | INSUFFICIENT |
| LiquiditySweepReversalShort::MEAN_REVERSION_RANGE | 28 | 0.3929 | -0.269 | -0.269 | -1.35 | 0.204 | INSUFFICIENT |
| LiquiditySweepReversalLong::MEAN_REVERSION_RANGE | 27 | 0.2593 | -0.4324 | -0.4324 | -2.16 | 0.056 | INSUFFICIENT |
| SniperScalp_OBICVD_Short::BEARISH_TREND | 24 | 0.375 | -0.1735 | -0.1735 | -0.87 | 0.553 | INSUFFICIENT |
| ICT_OTE_DiscountLong::DAY_TRADE_MOMENTUM | 22 | 0.3636 | -0.4794 | -0.4794 | -2.4 | 0.112 | INSUFFICIENT |
| TSMomentumVolScaledLong::DAY_TRADE_MOMENTUM | 19 | 0.2105 | -0.4023 | -0.4023 | -2.01 | 0.041 | INSUFFICIENT |
| BearishBreakdown::BEARISH_TREND | 18 | 0.5556 | -0.0744 | -0.0744 | -0.37 | 0.736 | INSUFFICIENT |
| ICT_OTE_PremiumShort::DAY_TRADE_MOMENTUM | 18 | 0.2778 | -0.6806 | -0.6806 | -3.4 | 0.129 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::MEAN_REVERSION_RANGE | 17 | 0.1765 | -0.4666 | -0.4666 | -2.33 | 0.251 | INSUFFICIENT |
| RangeBoundarySnapbackShort::MEAN_REVERSION_RANGE | 16 | 0.5 | -0.2515 | -0.2515 | -1.26 | 0.287 | INSUFFICIENT |
| PA_NR7_InsideBreakoutLong::BULLISH_TREND | 15 | 0.3333 | -0.4525 | -0.4525 | -2.26 | 0.062 | INSUFFICIENT |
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
| OpeningRangeBreakout::BULLISH_TREND | 9 | 0.0 | -0.8642 | -0.8642 | -4.32 | 0.0 | INSUFFICIENT |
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
| NEARUSDT | 647 | 0.2906 | -0.4808 | -0.4808 | -2.4 | 0.167 | DISABLE |
| DOGEUSDT | 596 | 0.2903 | -0.435 | -0.435 | -2.17 | 0.146 | DISABLE |
| ADAUSDT | 549 | 0.3224 | -0.4359 | -0.4359 | -2.18 | 0.185 | DISABLE |
| AVAXUSDT | 473 | 0.2854 | -0.4639 | -0.4639 | -2.32 | 0.155 | DISABLE |
| LINKUSDT | 469 | 0.3134 | -0.4521 | -0.4521 | -2.26 | 0.16 | DISABLE |
| SOLUSDT | 394 | 0.3096 | -0.3959 | -0.3959 | -1.98 | 0.183 | DISABLE |
| XRPUSDT | 388 | 0.3067 | -0.4052 | -0.4052 | -2.03 | 0.166 | DISABLE |
| ETHUSDT | 332 | 0.2229 | -0.438 | -0.438 | -2.19 | 0.107 | DISABLE |
| BNBUSDT | 306 | 0.2745 | -0.3523 | -0.3523 | -1.76 | 0.184 | DISABLE |
| BTCUSDT | 274 | 0.2482 | -0.3871 | -0.3871 | -1.94 | 0.139 | DISABLE |