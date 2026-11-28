# Component attribution (live paper ledger)

491 trades: win rate 38.7%, avg -0.423R, net $-137.95. 0 carry component votes; 223 carry prediction features. Verdicts need >= 15 trades on both sides.

## Prediction features (top half vs bottom half)

| feature | high n / win% / avgR | low n / win% / avgR | verdict |
|---|---|---|---|
| composite_score | 111 / 30.6 / -0.443 | 112 / 44.6 / -0.293 | HURTS (anti-predictive) |
| conviction_score | 106 / 33.0 / -0.485 | 117 / 41.9 / -0.262 | HURTS (anti-predictive) |
| cvd_buy_ratio | 110 / 39.1 / -0.405 | 113 / 36.3 / -0.332 | no measurable edge |
| htf_aligned | 189 / 36.5 / -0.386 | 34 / 44.1 / -0.269 | no measurable edge |
| kalman_trend | 32 / 31.2 / -0.535 | 191 / 38.7 / -0.34 | no measurable edge |
| lead_lag_boost | - | - | DEAD (constant value - input never varies) |
| macd_hist | 83 / 39.8 / -0.386 | 140 / 36.4 / -0.357 | no measurable edge |
| obi_ratio | 101 / 39.6 / -0.306 | 122 / 36.1 / -0.419 | no measurable edge |
| patterns_confirmed | 46 / 56.5 / -0.211 | 177 / 32.8 / -0.409 | HELPS |
| rsi_14 | 75 / 33.3 / -0.585 | 148 / 39.9 / -0.258 | no measurable edge |
| top_pattern_conf | 99 / 45.5 / -0.358 | 124 / 31.5 / -0.375 | no measurable edge |
| vpin | 110 / 39.1 / -0.325 | 113 / 36.3 / -0.409 | no measurable edge |

## By setup

| value | n | win% | avg R | net $ | PF |
|---|---|---|---|---|---|
| Sub1m_MicroMomentum | 118 | 40.7 | -0.538 | -27.03 | 0.15 |
| Pattern_DeadCatBounceFadeShort | 30 | 50.0 | -0.162 | -3.39 | 0.28 |
| TrendPullbackShort | 27 | 48.1 | -0.047 | -1.77 | 0.48 |
| OrderBlockRetestShort | 24 | 50.0 | -0.141 | -2.6 | 0.47 |
| AI_Vision_15m | 22 | 45.5 | -0.69 | -39.21 | 0.07 |
| Pattern_EngulfingHighVolShort | 18 | 33.3 | -0.484 | -5.77 | 0.16 |
| ChartPattern_HeadAndShoulders | 18 | 27.8 | -0.181 | -5.9 | 0.22 |
| AI_Vision_5m_Trend | 17 | 58.8 | -0.143 | -0.85 | 0.58 |
| ManualOrExecution | 15 | 53.3 | None | -1.88 | 0.52 |
| OrderBlockRetestLong | 15 | 33.3 | -0.642 | -3.41 | 0.31 |
| ChartPattern_BearFlag | 15 | 40.0 | -0.39 | -4.41 | 0.38 |
| TTMSqueezeShort | 14 | 7.1 | -0.505 | -2.34 | 0.07 |
| ChartPattern_DoubleTop | 14 | 42.9 | -0.214 | -6.2 | 0.24 |
| TrendContinuation | 13 | 15.4 | -0.755 | -1.73 | 0.04 |
| TrendPullbackLong | 12 | 8.3 | -1.0 | -4.69 | 0.01 |
| TTMSqueezeLong | 10 | 10.0 | -0.661 | -3.12 | 0.01 |
| DailyTrend_MA10x50 | 8 | 75.0 | 0.013 | 0.62 | 1.55 |
| RangeBoundarySnapbackShort | 8 | 37.5 | -0.635 | -1.64 | 0.24 |
| OpeningRangeBreakout | 8 | 12.5 | -0.839 | -2.03 | 0.09 |
| BollingerMeanReversionLong | 7 | 28.6 | -0.218 | -1.06 | 0.07 |
| Pattern_MatHoldBearBreakdown | 6 | 66.7 | -0.076 | -0.17 | 0.63 |
| Pattern_EveningStarExhaustionShort | 5 | 80.0 | 0.222 | 0.51 | 28.46 |
| ChartSignal_EMACrossShort | 5 | 40.0 | -0.451 | -1.12 | 0.23 |
| Pattern_ThreeCrowsExhaustionShort | 5 | 40.0 | -0.148 | -0.19 | 0.48 |
| ChartSignal_15m_EngulfingLong | 4 | 50.0 | -0.252 | -0.02 | 0.88 |
| Pattern_StochRSICrossDownShort4h | 4 | 0.0 | -1.119 | -1.68 | 0.0 |
| BearishBreakdown | 4 | 25.0 | -0.271 | -0.55 | 0.05 |
| Pattern_ThreeWhiteSoldiersLong | 3 | 66.7 | 0.091 | 0.39 | 3.33 |
| FluxFVGRetestLong | 3 | 33.3 | -0.942 | -0.77 | 0.03 |
| FluxLiquiditySweepLong | 3 | 0.0 | -0.824 | -0.67 | 0.0 |
| ChartSignal_EMACrossLong | 3 | 0.0 | -1.413 | -0.91 | 0.0 |
| MACDMomentumAccelerationLong | 3 | 33.3 | -0.172 | -0.57 | 0.06 |
| ChartSignal_1h_EngulfingShort | 2 | 50.0 | 0.421 | 0.11 | 2.4 |
| FluxSuperTrendVolumeLong | 2 | 50.0 | -0.401 | -0.21 | 0.27 |
| ChartSignal_15m_BBReversionLong | 2 | 50.0 | -0.177 | -0.08 | 0.5 |
| ChartSignal_EngulfingShort | 2 | 50.0 | -0.796 | -0.19 | 0.17 |
| VWAPMeanReversionSnapbackShort | 2 | 0.0 | -0.744 | -0.71 | 0.0 |
| RangeBoundarySnapbackLong | 2 | 0.0 | -0.592 | -0.88 | 0.0 |
| ChartPattern_DescendingTriangle | 2 | 50.0 | -0.163 | -0.16 | 0.16 |
| ChartPattern_InverseHeadAndShoulders | 2 | 0.0 | -0.345 | -0.72 | 0.0 |
| BearishTrendContinuation | 2 | 0.0 | None | -4.62 | 0.0 |
| LiquiditySweepReversalLong | 1 | 100.0 | 0.347 | 0.05 | None |
| ChartSignal_15m_EngulfingShort | 1 | 100.0 | 0.368 | 0.05 | None |
| ChartSignal_15m_BBReversionShort | 1 | 100.0 | 0.095 | 0.01 | None |
| FluxLiquiditySweepShort | 1 | 100.0 | 0.151 | 0.03 | None |
| ChartSignal_EngulfingLong | 1 | 100.0 | 0.871 | 0.34 | None |
| ChartSignal_BBReversionLong | 1 | 0.0 | -1.246 | -0.47 | 0.0 |
| Pattern_MorningStarReversalLong | 1 | 0.0 | -0.6 | -0.19 | 0.0 |
| ChartPattern_BullFlag | 1 | 0.0 | -1.07 | -1.05 | 0.0 |
| ChartPattern_AscendingTriangle | 1 | 0.0 | -0.757 | -0.83 | 0.0 |
| BollingerSqueezeBreakoutLong | 1 | 0.0 | -0.239 | -0.26 | 0.0 |
| DonchianATRBreakoutShort | 1 | 0.0 | -1.767 | -1.99 | 0.0 |
| TSMomentumVolScaledLong | 1 | 0.0 | -1.769 | -2.01 | 0.0 |

## By regime

| value | n | win% | avg R | net $ | PF |
|---|---|---|---|---|---|
| BEARISH_TREND | 133 | 34.6 | -0.386 | -32.47 | 0.25 |
| BULLISH_TREND | 114 | 34.2 | -0.507 | -27.21 | 0.16 |
| MEAN_REVERSION_RANGE | 93 | 41.9 | -0.365 | -15.0 | 0.18 |
| DAY_TRADE_MOMENTUM | 89 | 36.0 | -0.458 | -21.94 | 0.16 |
| UNKNOWN | 54 | 51.9 | -0.452 | -41.94 | 0.13 |
| DAILY_TREND | 8 | 75.0 | 0.013 | 0.62 | 1.55 |

## By direction

| value | n | win% | avg R | net $ | PF |
|---|---|---|---|---|---|
| CLOSED_SHORT | 306 | 40.8 | -0.373 | -84.66 | 0.21 |
| CLOSED_LONG | 185 | 35.1 | -0.503 | -53.29 | 0.14 |

## By exit_trigger

| value | n | win% | avg R | net $ | PF |
|---|---|---|---|---|---|
| SHORT_STOP_LOSS_HIT | 203 | 43.3 | -0.494 | -70.34 | 0.14 |
| STOP_LOSS_HIT | 123 | 35.0 | -0.694 | -45.72 | 0.07 |
| GUARDIAN_THESIS_INVALIDATION | 37 | 0.0 | -0.881 | -14.29 | 0.0 |
| TIME_STOP_NO_PROGRESS | 31 | 3.2 | -0.341 | -14.15 | 0.0 |
| AI_REVIEW_CLOSE | 19 | 15.8 | -0.363 | -2.48 | 0.06 |
| DYNAMIC_TP_EXHAUSTION_HARVEST | 17 | 100.0 | 0.971 | 6.86 | None |
| STAGNANT_PROFIT_RECYCLE | 17 | 100.0 | 0.745 | 4.44 | None |
| MTF_24BAR_HORIZON | 11 | 27.3 | -0.437 | -3.12 | 0.02 |
| GUARDIAN_DEAD_TRADE_CUT | 7 | 0.0 | -0.558 | -1.48 | 0.0 |
| SHORT_TAKE_PROFIT_HIT | 5 | 80.0 | 0.449 | 0.99 | 10.76 |
| BRACKET_MAX_HOLD | 4 | 0.0 | -0.594 | -0.91 | 0.0 |
| SWING_PROFIT_DEFENSE | 4 | 100.0 | 0.017 | 0.5 | None |
| TAKE_PROFIT_HIT | 3 | 100.0 | 1.063 | 0.98 | None |
| PARTIAL_PROFIT_BANK_60PCT | 2 | 100.0 | 0.695 | 0.66 | None |
| SOLID_PROFIT_HARVEST_EXIT | 2 | 100.0 | 1.197 | 0.75 | None |
| SWING_DISASTER_STOP | 2 | 0.0 | -0.059 | -1.13 | 0.0 |
| SWING_TIME_DECAY_STRUCTURAL_HARVEST | 1 | 100.0 | 0.106 | 0.56 | None |
| OPERATOR_REQUEST_CLOSE_SWING | 1 | 100.0 | 0.046 | 0.68 | None |
| GUARDIAN_PROFIT_RESCUE | 1 | 100.0 | 0.277 | 0.05 | None |
| TIME_TIGHTENED_STOP_HIT | 1 | 0.0 | -0.841 | -0.81 | 0.0 |
