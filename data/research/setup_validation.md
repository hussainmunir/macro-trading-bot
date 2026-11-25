# Setup Validation Report

Runtime: 3.2 min. Total trades: 5174. Eval step: every 2 closed 1m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| TSMomentumVolScaledShort | 448 | 0.3304 | -0.2151 | -0.2151 | -1.08 | 0.385 | 11 | -116.16 | 116.802 | -0.2672 | 0/4 | DISABLE |
| TSMomentumVolScaledLong | 424 | 0.1627 | -0.3266 | -0.3266 | -1.63 | 0.133 | 29 | -151.961 | 151.759 | -0.3697 | 0/4 | DISABLE |
| RangeBoundarySnapbackLong | 399 | 0.2256 | -0.2573 | -0.2573 | -1.29 | 0.196 | 18 | -115.541 | 115.767 | -0.3013 | 0/4 | DISABLE |
| ChartPattern_HeadAndShoulders | 366 | 0.2869 | -0.2769 | -0.2769 | -1.38 | 0.238 | 13 | -117.524 | 117.479 | -0.3252 | 0/4 | DISABLE |
| ChartPattern_InverseHeadAndShoulders | 350 | 0.1743 | -0.326 | -0.326 | -1.63 | 0.154 | 26 | -126.817 | 126.662 | -0.3717 | 0/4 | DISABLE |
| BollingerMeanReversionShort | 319 | 0.2571 | -0.237 | -0.237 | -1.19 | 0.302 | 23 | -91.248 | 91.83 | -0.2874 | 0/4 | DISABLE |
| MACDMomentumAccelerationShort | 258 | 0.3062 | -0.2519 | -0.2519 | -1.26 | 0.331 | 14 | -80.327 | 80.438 | -0.3091 | 0/4 | DISABLE |
| FairValueGapFillLong | 229 | 0.1397 | -0.2904 | -0.2904 | -1.45 | 0.125 | 19 | -75.45 | 75.447 | -0.3284 | 0/4 | DISABLE |
| TTMSqueezeShort | 198 | 0.3131 | -0.2225 | -0.2225 | -1.11 | 0.386 | 12 | -58.225 | 58.843 | -0.2779 | 0/4 | DISABLE |
| MACDMomentumAccelerationLong | 182 | 0.2143 | -0.3228 | -0.3228 | -1.61 | 0.149 | 18 | -69.154 | 68.878 | -0.3689 | 0/4 | DISABLE |
| DonchianATRBreakoutShort | 175 | 0.2971 | -0.2757 | -0.2757 | -1.38 | 0.324 | 16 | -60.532 | 61.092 | -0.3285 | 0/4 | DISABLE |
| OrderBlockRetestShort | 169 | 0.355 | -0.2964 | -0.2964 | -1.48 | 0.336 | 13 | -65.004 | 65.531 | -0.3525 | 0/4 | DISABLE |
| FairValueGapFillShort | 167 | 0.2335 | -0.2797 | -0.2797 | -1.4 | 0.21 | 11 | -55.899 | 55.715 | -0.3229 | 0/4 | DISABLE |
| ChartPattern_DoubleTop | 160 | 0.35 | -0.2434 | -0.2434 | -1.22 | 0.451 | 10 | -54.602 | 55.108 | -0.3013 | 0/4 | DISABLE |
| ChartPattern_DescendingTriangle | 150 | 0.2733 | -0.2721 | -0.2721 | -1.36 | 0.278 | 10 | -52.42 | 52.61 | -0.322 | 0/4 | DISABLE |
| BreakOfStructureShort | 141 | 0.2553 | -0.3557 | -0.3557 | -1.78 | 0.213 | 15 | -61.126 | 61.144 | -0.4112 | 0/4 | DISABLE |
| LiquiditySweepReversalLong | 119 | 0.2353 | -0.2321 | -0.2321 | -1.16 | 0.255 | 11 | -34.842 | 34.826 | -0.2813 | 0/4 | DISABLE |
| ValueAreaLowRejection | 115 | 0.113 | -0.3103 | -0.3103 | -1.55 | 0.082 | 17 | -41.369 | 41.047 | -0.3376 | 0/4 | DISABLE |
| LiquiditySweepReversalShort | 114 | 0.2982 | -0.1834 | -0.1834 | -0.92 | 0.402 | 11 | -29.867 | 30.342 | -0.2301 | 0/4 | DISABLE |
| ChartPattern_AscendingTriangle | 96 | 0.3021 | -0.2616 | -0.2616 | -1.31 | 0.257 | 8 | -33.223 | 32.967 | -0.3123 | 0/4 | DISABLE |
| BreakOfStructureLong | 90 | 0.2444 | -0.4236 | -0.4236 | -2.12 | 0.13 | 9 | -46.15 | 45.826 | -0.4702 | 0/4 | DISABLE |
| DonchianATRBreakoutLong | 86 | 0.1977 | -0.2967 | -0.2967 | -1.48 | 0.235 | 17 | -33.272 | 33.137 | -0.3556 | 0/4 | DISABLE |
| ChartPattern_DoubleBottom | 84 | 0.1667 | -0.4655 | -0.4655 | -2.33 | 0.123 | 19 | -46.677 | 46.417 | -0.5241 | 0/4 | DISABLE |
| OrderBlockRetestLong | 80 | 0.2375 | -0.3422 | -0.3422 | -1.71 | 0.14 | 16 | -34.171 | 34.059 | -0.3811 | 0/4 | DISABLE |
| TrendPullbackLong | 70 | 0.2429 | -0.268 | -0.268 | -1.34 | 0.117 | 14 | -23.82 | 23.516 | -0.29 | 0/4 | DISABLE |
| BearishBreakdown | 49 | 0.3265 | -0.2391 | -0.2391 | -1.2 | 0.278 | 6 | -16.862 | 16.849 | -0.276 | 0/4 | DISABLE |
| TrendPullbackShort | 49 | 0.3878 | -0.1032 | -0.1032 | -0.52 | 0.633 | 9 | -11.933 | 12.608 | -0.1368 | 1/4 | DISABLE |
| TTMSqueezeLong | 43 | 0.1395 | -0.3771 | -0.3771 | -1.89 | 0.047 | 11 | -19.694 | 19.3 | -0.3919 | 0/4 | DISABLE |
| OpeningRangeBreakout | 12 | 0.0833 | -0.4572 | -0.4572 | -2.29 | 0.22 | 9 | -8.973 | 8.405 | -0.6395 | n/a | INSUFFICIENT |
| BollingerSqueezeBreakoutLong | 10 | 0.0 | -0.4173 | -0.4173 | -2.09 | 0.0 | 10 | -5.677 | 5.212 | -0.4603 | n/a | INSUFFICIENT |
| RangeBoundarySnapbackShort | 9 | 0.4444 | -0.3316 | -0.3316 | -1.66 | 0.188 | 2 | None | None | None | n/a | INSUFFICIENT |
| VWAPMeanReversionSnapbackLong | 8 | 0.25 | -0.2686 | -0.2686 | -1.34 | 0.149 | 3 | None | None | None | n/a | INSUFFICIENT |
| ChartPattern_BearFlag | 3 | 0.0 | -0.8223 | -0.8223 | -4.11 | 0.0 | 3 | None | None | None | n/a | INSUFFICIENT |
| ChartPattern_BullFlag | 2 | 0.5 | 0.3316 | 0.3316 | 1.66 | 1.801 | 1 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| RangeBoundarySnapbackLong::MEAN_REVERSION_RANGE | 399 | 0.2256 | -0.2573 | -0.2573 | -1.29 | 0.196 | DISABLE |
| TSMomentumVolScaledShort::BEARISH_TREND | 348 | 0.3649 | -0.1993 | -0.1993 | -1.0 | 0.425 | DISABLE |
| BollingerMeanReversionShort::MEAN_REVERSION_RANGE | 319 | 0.2571 | -0.237 | -0.237 | -1.19 | 0.302 | DISABLE |
| TSMomentumVolScaledLong::BULLISH_TREND | 244 | 0.1844 | -0.3513 | -0.3513 | -1.76 | 0.136 | DISABLE |
| FairValueGapFillLong::MEAN_REVERSION_RANGE | 229 | 0.1397 | -0.2904 | -0.2904 | -1.45 | 0.125 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::MEAN_REVERSION_RANGE | 216 | 0.1574 | -0.3111 | -0.3111 | -1.56 | 0.115 | DISABLE |
| ChartPattern_HeadAndShoulders::MEAN_REVERSION_RANGE | 205 | 0.2732 | -0.283 | -0.283 | -1.42 | 0.214 | DISABLE |
| TSMomentumVolScaledLong::DAY_TRADE_MOMENTUM | 180 | 0.1333 | -0.2931 | -0.2931 | -1.47 | 0.128 | DISABLE |
| FairValueGapFillShort::MEAN_REVERSION_RANGE | 167 | 0.2335 | -0.2797 | -0.2797 | -1.4 | 0.21 | DISABLE |
| MACDMomentumAccelerationShort::BEARISH_TREND | 149 | 0.3624 | -0.245 | -0.245 | -1.22 | 0.387 | DISABLE |
| OrderBlockRetestShort::BEARISH_TREND | 146 | 0.3425 | -0.3109 | -0.3109 | -1.55 | 0.342 | DISABLE |
| DonchianATRBreakoutShort::BEARISH_TREND | 128 | 0.3203 | -0.2785 | -0.2785 | -1.39 | 0.34 | DISABLE |
| BreakOfStructureShort::BEARISH_TREND | 123 | 0.2602 | -0.3614 | -0.3614 | -1.81 | 0.227 | DISABLE |
| MACDMomentumAccelerationLong::DAY_TRADE_MOMENTUM | 119 | 0.2017 | -0.3188 | -0.3188 | -1.59 | 0.084 | DISABLE |
| LiquiditySweepReversalLong::MEAN_REVERSION_RANGE | 119 | 0.2353 | -0.2321 | -0.2321 | -1.16 | 0.255 | DISABLE |
| ValueAreaLowRejection::MEAN_REVERSION_RANGE | 115 | 0.113 | -0.3103 | -0.3103 | -1.55 | 0.082 | DISABLE |
| LiquiditySweepReversalShort::MEAN_REVERSION_RANGE | 114 | 0.2982 | -0.1834 | -0.1834 | -0.92 | 0.402 | DISABLE |
| TTMSqueezeShort::BEARISH_TREND | 112 | 0.3125 | -0.2566 | -0.2566 | -1.28 | 0.423 | DISABLE |
| MACDMomentumAccelerationShort::DAY_TRADE_MOMENTUM | 109 | 0.2294 | -0.2613 | -0.2613 | -1.31 | 0.241 | DISABLE |
| ChartPattern_HeadAndShoulders::BULLISH_TREND | 106 | 0.3019 | -0.2613 | -0.2613 | -1.31 | 0.243 | DISABLE |
| TSMomentumVolScaledShort::DAY_TRADE_MOMENTUM | 100 | 0.21 | -0.2703 | -0.2703 | -1.35 | 0.254 | DISABLE |
| ChartPattern_InverseHeadAndShoulders::BEARISH_TREND | 94 | 0.1809 | -0.3809 | -0.3809 | -1.9 | 0.161 | DISABLE |
| TTMSqueezeShort::DAY_TRADE_MOMENTUM | 86 | 0.314 | -0.178 | -0.178 | -0.89 | 0.302 | DISABLE |
| ChartPattern_DescendingTriangle::MEAN_REVERSION_RANGE | 80 | 0.275 | -0.2355 | -0.2355 | -1.18 | 0.341 | DISABLE |
| BreakOfStructureLong::BULLISH_TREND | 69 | 0.2464 | -0.4849 | -0.4849 | -2.42 | 0.105 | DISABLE |
| MACDMomentumAccelerationLong::BULLISH_TREND | 63 | 0.2381 | -0.3302 | -0.3302 | -1.65 | 0.248 | DISABLE |
| ChartPattern_AscendingTriangle::MEAN_REVERSION_RANGE | 63 | 0.2857 | -0.2551 | -0.2551 | -1.28 | 0.23 | DISABLE |
| ChartPattern_DoubleTop::BEARISH_TREND | 61 | 0.377 | -0.2759 | -0.2759 | -1.38 | 0.423 | DISABLE |
| ChartPattern_DoubleTop::BULLISH_TREND | 61 | 0.2787 | -0.2992 | -0.2992 | -1.5 | 0.356 | DISABLE |
| TrendPullbackLong::DAY_TRADE_MOMENTUM | 53 | 0.2642 | -0.2038 | -0.2038 | -1.02 | 0.161 | DISABLE |
| DonchianATRBreakoutLong::DAY_TRADE_MOMENTUM | 50 | 0.2 | -0.2225 | -0.2225 | -1.11 | 0.223 | DISABLE |
| OrderBlockRetestLong::BULLISH_TREND | 50 | 0.22 | -0.3788 | -0.3788 | -1.89 | 0.173 | DISABLE |
| DonchianATRBreakoutShort::DAY_TRADE_MOMENTUM | 47 | 0.234 | -0.2681 | -0.2681 | -1.34 | 0.275 | DISABLE |
| ChartPattern_DescendingTriangle::BULLISH_TREND | 45 | 0.2 | -0.3721 | -0.3721 | -1.86 | 0.139 | DISABLE |
| ChartPattern_HeadAndShoulders::BEARISH_TREND | 43 | 0.3256 | -0.296 | -0.296 | -1.48 | 0.332 | DISABLE |
| ChartPattern_DoubleBottom::BEARISH_TREND | 43 | 0.1628 | -0.5003 | -0.5003 | -2.5 | 0.114 | DISABLE |
| DonchianATRBreakoutLong::BULLISH_TREND | 36 | 0.1944 | -0.3997 | -0.3997 | -2.0 | 0.244 | DISABLE |
| ChartPattern_DoubleTop::MEAN_REVERSION_RANGE | 34 | 0.4118 | -0.1533 | -0.1533 | -0.77 | 0.584 | DISABLE |
| OrderBlockRetestLong::DAY_TRADE_MOMENTUM | 30 | 0.2667 | -0.2812 | -0.2812 | -1.41 | 0.056 | DISABLE |
| TrendPullbackShort::DAY_TRADE_MOMENTUM | 27 | 0.2593 | -0.2077 | -0.2077 | -1.04 | 0.314 | INSUFFICIENT |
| BearishBreakdown::BEARISH_TREND | 26 | 0.3462 | -0.3013 | -0.3013 | -1.51 | 0.26 | INSUFFICIENT |
| TTMSqueezeLong::DAY_TRADE_MOMENTUM | 24 | 0.1667 | -0.3509 | -0.3509 | -1.75 | 0.046 | INSUFFICIENT |
| OrderBlockRetestShort::DAY_TRADE_MOMENTUM | 23 | 0.4348 | -0.2046 | -0.2046 | -1.02 | 0.265 | INSUFFICIENT |
| BearishBreakdown::DAY_TRADE_MOMENTUM | 23 | 0.3043 | -0.1689 | -0.1689 | -0.84 | 0.313 | INSUFFICIENT |
| ChartPattern_DoubleBottom::BULLISH_TREND | 23 | 0.1739 | -0.4602 | -0.4602 | -2.3 | 0.171 | INSUFFICIENT |
| TrendPullbackShort::BEARISH_TREND | 22 | 0.5455 | 0.0251 | 0.0251 | 0.13 | 1.099 | INSUFFICIENT |
| BreakOfStructureLong::DAY_TRADE_MOMENTUM | 21 | 0.2381 | -0.2223 | -0.2223 | -1.11 | 0.273 | INSUFFICIENT |
| ChartPattern_InverseHeadAndShoulders::DAY_TRADE_MOMENTUM | 20 | 0.15 | -0.3179 | -0.3179 | -1.59 | 0.153 | INSUFFICIENT |
| ChartPattern_InverseHeadAndShoulders::BULLISH_TREND | 20 | 0.35 | -0.2364 | -0.2364 | -1.18 | 0.458 | INSUFFICIENT |
| TTMSqueezeLong::BULLISH_TREND | 19 | 0.1053 | -0.4102 | -0.4102 | -2.05 | 0.048 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::BEARISH_TREND | 18 | 0.5 | -0.1324 | -0.1324 | -0.66 | 0.559 | INSUFFICIENT |
| BreakOfStructureShort::DAY_TRADE_MOMENTUM | 18 | 0.2222 | -0.3164 | -0.3164 | -1.58 | 0.08 | INSUFFICIENT |
| TrendPullbackLong::BULLISH_TREND | 17 | 0.1765 | -0.4681 | -0.4681 | -2.34 | 0.05 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::BEARISH_TREND | 16 | 0.375 | -0.3279 | -0.3279 | -1.64 | 0.222 | INSUFFICIENT |
| ChartPattern_DoubleBottom::MEAN_REVERSION_RANGE | 15 | 0.0667 | -0.4569 | -0.4569 | -2.28 | 0.034 | INSUFFICIENT |
| ChartPattern_HeadAndShoulders::DAY_TRADE_MOMENTUM | 12 | 0.25 | -0.2408 | -0.2408 | -1.2 | 0.166 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::BULLISH_TREND | 11 | 0.2727 | -0.206 | -0.206 | -1.03 | 0.453 | INSUFFICIENT |
| OpeningRangeBreakout::DAY_TRADE_MOMENTUM | 10 | 0.0 | -0.6959 | -0.6959 | -3.48 | 0.0 | INSUFFICIENT |
| RangeBoundarySnapbackShort::MEAN_REVERSION_RANGE | 9 | 0.4444 | -0.3316 | -0.3316 | -1.66 | 0.188 | INSUFFICIENT |
| VWAPMeanReversionSnapbackLong::MEAN_REVERSION_RANGE | 8 | 0.25 | -0.2686 | -0.2686 | -1.34 | 0.149 | INSUFFICIENT |
| BollingerSqueezeBreakoutLong::DAY_TRADE_MOMENTUM | 7 | 0.0 | -0.3285 | -0.3285 | -1.64 | 0.0 | INSUFFICIENT |
| ChartPattern_DescendingTriangle::DAY_TRADE_MOMENTUM | 7 | 0.1429 | -0.4073 | -0.4073 | -2.04 | 0.079 | INSUFFICIENT |
| ChartPattern_AscendingTriangle::DAY_TRADE_MOMENTUM | 6 | 0.3333 | -0.2548 | -0.2548 | -1.27 | 0.242 | INSUFFICIENT |
| ChartPattern_DoubleTop::DAY_TRADE_MOMENTUM | 4 | 0.5 | 0.3372 | 0.3372 | 1.69 | 2.625 | INSUFFICIENT |
| BollingerSqueezeBreakoutLong::BULLISH_TREND | 3 | 0.0 | -0.6245 | -0.6245 | -3.12 | 0.0 | INSUFFICIENT |
| ChartPattern_DoubleBottom::DAY_TRADE_MOMENTUM | 3 | 0.6667 | -0.0509 | -0.0509 | -0.25 | 0.67 | INSUFFICIENT |
| OpeningRangeBreakout::BULLISH_TREND | 2 | 0.5 | 0.7359 | 0.7359 | 3.68 | 20.35 | INSUFFICIENT |
| ChartPattern_BearFlag::BEARISH_TREND | 1 | 0.0 | -1.2423 | -1.2423 | -6.21 | 0.0 | INSUFFICIENT |
| ChartPattern_BearFlag::BULLISH_TREND | 1 | 0.0 | -0.3868 | -0.3868 | -1.93 | 0.0 | INSUFFICIENT |
| ChartPattern_BearFlag::MEAN_REVERSION_RANGE | 1 | 0.0 | -0.8377 | -0.8377 | -4.19 | 0.0 | INSUFFICIENT |
| ChartPattern_BullFlag::BULLISH_TREND | 1 | 1.0 | 1.491 | 1.491 | 7.46 | None | INSUFFICIENT |
| ChartPattern_BullFlag::BEARISH_TREND | 1 | 0.0 | -0.8278 | -0.8278 | -4.14 | 0.0 | INSUFFICIENT |

## By Symbol

| Symbol | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| DOGEUSDT | 647 | 0.2164 | -0.2851 | -0.2851 | -1.43 | 0.194 | DISABLE |
| NEARUSDT | 646 | 0.3467 | -0.3109 | -0.3109 | -1.55 | 0.332 | DISABLE |
| LINKUSDT | 583 | 0.2624 | -0.272 | -0.272 | -1.36 | 0.278 | DISABLE |
| AVAXUSDT | 564 | 0.2677 | -0.2957 | -0.2957 | -1.48 | 0.243 | DISABLE |
| XRPUSDT | 518 | 0.2548 | -0.2848 | -0.2848 | -1.42 | 0.198 | DISABLE |
| ADAUSDT | 492 | 0.2317 | -0.2891 | -0.2891 | -1.45 | 0.249 | DISABLE |
| ETHUSDT | 462 | 0.21 | -0.28 | -0.28 | -1.4 | 0.198 | DISABLE |
| SOLUSDT | 437 | 0.2677 | -0.248 | -0.248 | -1.24 | 0.304 | DISABLE |
| BNBUSDT | 426 | 0.1972 | -0.232 | -0.232 | -1.16 | 0.235 | DISABLE |
| BTCUSDT | 399 | 0.203 | -0.272 | -0.272 | -1.36 | 0.162 | DISABLE |