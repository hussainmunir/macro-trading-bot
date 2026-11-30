# Component attribution (live paper ledger)

516 trades: win rate 39.5%, avg -0.4R, net $-137.98. 12 carry component votes; 240 carry prediction features. Verdicts need >= 15 trades on both sides.

## Component votes (agree vs disagree with the trade)

| component | agree n / win% / avgR | disagree n / win% / avgR | verdict |
|---|---|---|---|
| chart_pattern | 10 / 50.0 / -0.03 | 1 / 0.0 / -0.031 | insufficient data |
| cvd | 7 / 57.1 / 0.015 | 1 / 0.0 / -0.261 | insufficient data |
| htf_1h | 9 / 33.3 / -0.216 | 3 / 100.0 / 0.643 | insufficient data |
| htf_4h | 8 / 37.5 / -0.186 | 4 / 75.0 / 0.367 | insufficient data |
| kalman | 3 / 33.3 / -0.135 | 2 / 0.0 / -0.225 | insufficient data |
| kronos | 3 / 33.3 / -0.073 | 0 / - / - | insufficient data |
| lead_lag | 0 / - / - | 0 / - / - | insufficient data |
| mtf_bias | 8 / 25.0 / -0.272 | 3 / 100.0 / 0.643 | insufficient data |
| news | 0 / - / - | 0 / - / - | insufficient data |
| orderbook | 3 / 66.7 / 0.045 | 5 / 40.0 / -0.194 | insufficient data |
| regime_bias | 8 / 25.0 / -0.272 | 3 / 100.0 / 0.643 | insufficient data |
| time_machine | 2 / 100.0 / 0.496 | 5 / 40.0 / -0.129 | insufficient data |
| whales | 3 / 0.0 / -0.377 | 3 / 66.7 / -0.005 | insufficient data |

## Prediction features (top half vs bottom half)

| feature | high n / win% / avgR | low n / win% / avgR | verdict |
|---|---|---|---|
| composite_score | 119 / 30.3 / -0.431 | 121 / 47.1 / -0.25 | HURTS (anti-predictive) |
| conviction_score | 119 / 34.5 / -0.425 | 121 / 43.0 / -0.256 | HURTS (anti-predictive) |
| cvd_buy_ratio | 118 / 40.7 / -0.372 | 122 / 36.9 / -0.309 | no measurable edge |
| htf_aligned | 199 / 36.2 / -0.376 | 41 / 51.2 / -0.165 | HURTS (anti-predictive) |
| kalman_trend | 35 / 31.4 / -0.501 | 205 / 40.0 / -0.312 | HURTS (anti-predictive) |
| lead_lag_boost | - | - | DEAD (constant value - input never varies) |
| macd_hist | 93 / 40.9 / -0.343 | 147 / 37.4 / -0.338 | no measurable edge |
| obi_ratio | 106 / 39.6 / -0.301 | 134 / 38.1 / -0.371 | no measurable edge |
| patterns_confirmed | 57 / 56.1 / -0.163 | 183 / 33.3 / -0.395 | HELPS |
| rsi_14 | 81 / 33.3 / -0.553 | 159 / 41.5 / -0.231 | HURTS (anti-predictive) |
| top_pattern_conf | 114 / 46.5 / -0.31 | 126 / 31.7 / -0.367 | no measurable edge |
| vpin | 119 / 41.2 / -0.296 | 121 / 36.4 / -0.383 | no measurable edge |

## By net_component_agreement

| value | n | win% | avg R | net $ | PF |
|---|---|---|---|---|---|
| net <= 0 | 3 | 100.0 | 0.643 | 1.25 | None |
| net >= 3 | 9 | 33.3 | -0.216 | -1.79 | 0.25 |

## By setup

| value | n | win% | avg R | net $ | PF |
|---|---|---|---|---|---|
| Sub1m_MicroMomentum | 118 | 40.7 | -0.538 | -27.03 | 0.15 |
| Pattern_DeadCatBounceFadeShort | 30 | 50.0 | -0.162 | -3.39 | 0.28 |
| TrendPullbackShort | 27 | 48.1 | -0.047 | -1.77 | 0.48 |
| OrderBlockRetestShort | 24 | 50.0 | -0.141 | -2.6 | 0.47 |
| AI_Vision_15m | 22 | 45.5 | -0.69 | -39.21 | 0.07 |
| AI_Vision_5m_Trend | 20 | 60.0 | -0.119 | -1.33 | 0.56 |
| ManualOrExecution | 19 | 52.6 | 1.174 | -1.41 | 0.68 |
| Pattern_EngulfingHighVolShort | 18 | 33.3 | -0.484 | -5.77 | 0.16 |
| ChartPattern_HeadAndShoulders | 18 | 27.8 | -0.181 | -5.9 | 0.22 |
| OrderBlockRetestLong | 15 | 33.3 | -0.642 | -3.41 | 0.31 |
| ChartPattern_BearFlag | 15 | 40.0 | -0.39 | -4.41 | 0.38 |
| TTMSqueezeShort | 14 | 7.1 | -0.505 | -2.34 | 0.07 |
| ChartPattern_DoubleTop | 14 | 42.9 | -0.214 | -6.2 | 0.24 |
| TrendContinuation | 13 | 15.4 | -0.755 | -1.73 | 0.04 |
| TrendPullbackLong | 12 | 8.3 | -1.0 | -4.69 | 0.01 |
| TTMSqueezeLong | 10 | 10.0 | -0.661 | -3.12 | 0.01 |
| DailyTrend_MA10x50 | 9 | 77.8 | 0.02 | 0.76 | 1.68 |
| RangeBoundarySnapbackShort | 8 | 37.5 | -0.635 | -1.64 | 0.24 |
| OpeningRangeBreakout | 8 | 12.5 | -0.839 | -2.03 | 0.09 |
| BollingerMeanReversionLong | 7 | 28.6 | -0.218 | -1.06 | 0.07 |
| Pattern_ThreeCrowsExhaustionShort | 6 | 50.0 | -0.085 | 0.01 | 1.03 |
| Pattern_MatHoldBearBreakdown | 6 | 66.7 | -0.076 | -0.17 | 0.63 |
| ChartSignal_15m_EMACrossShort | 5 | 100.0 | 0.483 | 1.65 | None |
| Pattern_EveningStarExhaustionShort | 5 | 80.0 | 0.222 | 0.51 | 28.46 |
| ChartSignal_EMACrossShort | 5 | 40.0 | -0.451 | -1.12 | 0.23 |
| ChartSignal_15m_BBReversionLong | 4 | 50.0 | -0.082 | -0.07 | 0.61 |
| ChartSignal_15m_EngulfingLong | 4 | 50.0 | -0.252 | -0.02 | 0.88 |
| Pattern_StochRSICrossDownShort4h | 4 | 0.0 | -1.119 | -1.68 | 0.0 |
| BearishBreakdown | 4 | 25.0 | -0.271 | -0.55 | 0.05 |
| ChartSignal_4h_EMACrossLong | 3 | 0.0 | -0.234 | -0.61 | 0.0 |
| Pattern_ThreeWhiteSoldiersLong | 3 | 66.7 | 0.091 | 0.39 | 3.33 |
| FluxFVGRetestLong | 3 | 33.3 | -0.942 | -0.77 | 0.03 |
| FluxLiquiditySweepLong | 3 | 0.0 | -0.824 | -0.67 | 0.0 |
| ChartSignal_EMACrossLong | 3 | 0.0 | -1.413 | -0.91 | 0.0 |
| MACDMomentumAccelerationLong | 3 | 33.3 | -0.172 | -0.57 | 0.06 |
| Pattern_MorningStarReversalLong | 2 | 50.0 | -0.056 | 0.23 | 2.18 |
| ChartSignal_1h_EngulfingShort | 2 | 50.0 | 0.421 | 0.11 | 2.4 |
| FluxSuperTrendVolumeLong | 2 | 50.0 | -0.401 | -0.21 | 0.27 |
| ChartSignal_EngulfingShort | 2 | 50.0 | -0.796 | -0.19 | 0.17 |
| VWAPMeanReversionSnapbackShort | 2 | 0.0 | -0.744 | -0.71 | 0.0 |
| RangeBoundarySnapbackLong | 2 | 0.0 | -0.592 | -0.88 | 0.0 |
| ChartPattern_DescendingTriangle | 2 | 50.0 | -0.163 | -0.16 | 0.16 |
| ChartPattern_InverseHeadAndShoulders | 2 | 0.0 | -0.345 | -0.72 | 0.0 |
| BearishTrendContinuation | 2 | 0.0 | None | -4.62 | 0.0 |
| ChartSignal_1h_BBReversionLong | 1 | 0.0 | -0.076 | -0.06 | 0.0 |
| ChartSignal_1h_BBReversionShort | 1 | 100.0 | 0.008 | 0.01 | None |
| ChartSignal_1h_EMACrossLong | 1 | 0.0 | -0.461 | -0.41 | 0.0 |
| Pattern_InsideBarBreakdownShort4h | 1 | 0.0 | -1.083 | -0.99 | 0.0 |
| ChartSignal_4h_EMACrossShort | 1 | 0.0 | -0.418 | -0.39 | 0.0 |
| LiquiditySweepReversalLong | 1 | 100.0 | 0.347 | 0.05 | None |
| ChartSignal_15m_EngulfingShort | 1 | 100.0 | 0.368 | 0.05 | None |
| ChartSignal_15m_BBReversionShort | 1 | 100.0 | 0.095 | 0.01 | None |
| FluxLiquiditySweepShort | 1 | 100.0 | 0.151 | 0.03 | None |
| ChartSignal_EngulfingLong | 1 | 100.0 | 0.871 | 0.34 | None |
| ChartSignal_BBReversionLong | 1 | 0.0 | -1.246 | -0.47 | 0.0 |
| ChartPattern_BullFlag | 1 | 0.0 | -1.07 | -1.05 | 0.0 |
| ChartPattern_AscendingTriangle | 1 | 0.0 | -0.757 | -0.83 | 0.0 |
| BollingerSqueezeBreakoutLong | 1 | 0.0 | -0.239 | -0.26 | 0.0 |
| DonchianATRBreakoutShort | 1 | 0.0 | -1.767 | -1.99 | 0.0 |
| TSMomentumVolScaledLong | 1 | 0.0 | -1.769 | -2.01 | 0.0 |

## By lane

| value | n | win% | avg R | net $ | PF |
|---|---|---|---|---|---|
| mtf_pattern | 17 | 52.9 | 0.025 | -0.17 | 0.93 |
| ai_vision | 3 | 66.7 | 0.013 | -0.47 | 0.51 |
| swing | 1 | 100.0 | 0.075 | 0.15 | None |

## By timeframe

| value | n | win% | avg R | net $ | PF |
|---|---|---|---|---|---|
| 15m | 7 | 85.7 | 0.349 | 1.67 | 101.25 |
| 4h | 6 | 16.7 | -0.286 | -1.57 | 0.21 |
| 5m | 4 | 75.0 | 0.067 | -0.28 | 0.71 |
| 1h | 3 | 33.3 | -0.177 | -0.46 | 0.01 |

## By domain_agent

| value | n | win% | avg R | net $ | PF |
|---|---|---|---|---|---|
| crypto_quant_scout | 10 | 60.0 | -0.017 | -0.72 | 0.67 |
| metals_commodity_scout | 7 | 42.9 | 0.086 | 0.55 | 2.81 |

## By regime

| value | n | win% | avg R | net $ | PF |
|---|---|---|---|---|---|
| BEARISH_TREND | 138 | 35.5 | -0.376 | -33.03 | 0.26 |
| BULLISH_TREND | 121 | 34.7 | -0.472 | -26.98 | 0.19 |
| MEAN_REVERSION_RANGE | 97 | 43.3 | -0.348 | -14.83 | 0.2 |
| DAY_TRADE_MOMENTUM | 90 | 35.6 | -0.453 | -21.96 | 0.16 |
| UNKNOWN | 61 | 52.5 | -0.381 | -41.95 | 0.16 |
| DAILY_TREND | 9 | 77.8 | 0.02 | 0.76 | 1.68 |

## By direction

| value | n | win% | avg R | net $ | PF |
|---|---|---|---|---|---|
| CLOSED_SHORT | 323 | 42.4 | -0.348 | -84.04 | 0.24 |
| CLOSED_LONG | 193 | 34.7 | -0.485 | -53.94 | 0.14 |

## By exit_trigger

| value | n | win% | avg R | net $ | PF |
|---|---|---|---|---|---|
| SHORT_STOP_LOSS_HIT | 211 | 44.1 | -0.479 | -71.34 | 0.14 |
| STOP_LOSS_HIT | 124 | 35.5 | -0.685 | -45.3 | 0.08 |
| GUARDIAN_THESIS_INVALIDATION | 37 | 0.0 | -0.881 | -14.29 | 0.0 |
| TIME_STOP_NO_PROGRESS | 31 | 3.2 | -0.341 | -14.15 | 0.0 |
| AI_REVIEW_CLOSE | 19 | 15.8 | -0.363 | -2.48 | 0.06 |
| STAGNANT_PROFIT_RECYCLE | 18 | 100.0 | 0.756 | 5.27 | None |
| DYNAMIC_TP_EXHAUSTION_HARVEST | 18 | 100.0 | 0.982 | 7.25 | None |
| GUARDIAN_DEAD_TRADE_CUT | 11 | 0.0 | -0.515 | -3.15 | 0.0 |
| MTF_24BAR_HORIZON | 11 | 27.3 | -0.437 | -3.12 | 0.02 |
| BRACKET_MAX_HOLD | 6 | 0.0 | -0.445 | -1.13 | 0.0 |
| PARTIAL_PROFIT_BANK_60PCT | 5 | 100.0 | 0.634 | 1.79 | None |
| SWING_PROFIT_DEFENSE | 5 | 100.0 | 0.029 | 0.65 | None |
| SHORT_TAKE_PROFIT_HIT | 5 | 80.0 | 0.449 | 0.99 | 10.76 |
| MARKET_CATEGORY_DISABLED | 4 | 50.0 | -0.011 | -0.05 | 0.43 |
| TAKE_PROFIT_HIT | 3 | 100.0 | 1.063 | 0.98 | None |
| SOLID_PROFIT_HARVEST_EXIT | 2 | 100.0 | 1.197 | 0.75 | None |
| SWING_DISASTER_STOP | 2 | 0.0 | -0.059 | -1.13 | 0.0 |
| SWING_TIME_DECAY_STRUCTURAL_HARVEST | 1 | 100.0 | 0.106 | 0.56 | None |
| OPERATOR_REQUEST_CLOSE_SWING | 1 | 100.0 | 0.046 | 0.68 | None |
| GUARDIAN_PROFIT_RESCUE | 1 | 100.0 | 0.277 | 0.05 | None |
| TIME_TIGHTENED_STOP_HIT | 1 | 0.0 | -0.841 | -0.81 | 0.0 |

## By ai_gate_model

| value | n | win% | avg R | net $ | PF |
|---|---|---|---|---|---|
| ensemble(antling:Ling-3.2-flash+nvidia:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning+explabs:gpt-6-luna) | 2 | 0.0 | -0.225 | -0.42 | 0.0 |
| ensemble(nvidia:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning+antling:Ling-3.2-flash+explabs:gpt-6-luna+packet:deepseek-v4.1-flash+packet:minimax-m3.1-flash+packet:nv-deepseek-v4.1-flash+grok-4.6) | 2 | 100.0 | 0.496 | 0.42 | None |
| ensemble(nvidia:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning+antling:Ling-3.2-flash+packet:minimax-m3.1-flash+packet:deepseek-v4.1-flash+explabs:gpt-6-luna+packet:nv-deepseek-v4.1-flash) | 1 | 100.0 | 0.937 | 0.82 | None |
| ensemble(antling:Ling-3.2-flash+packet:nv-deepseek-v4.1-flash+nvidia:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning+packet:minimax-m3.1-flash+explabs:gpt-6-luna) | 1 | 0.0 | -0.261 | -0.2 | 0.0 |
| ensemble(packet:deepseek-v4.1-flash+antling:Ling-3.2-flash+packet:nv-deepseek-v4.1-flash+explabs:gpt-6-luna+nvidia:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning+packet:minimax-m3.1-flash) | 1 | 0.0 | -0.41 | -0.38 | 0.0 |
| claude:claude-sonnet-5-5 | 1 | 0.0 | -0.461 | -0.41 | 0.0 |
| ensemble(antling:Ling-3.2-flash+packet:deepseek-v4.1-flash+nvidia:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning+explabs:gpt-6-luna+packet:nv-deepseek-v4.1-flash) | 1 | 100.0 | 0.232 | 0.2 | None |
| ensemble(packet:deepseek-v4.1-flash+packet:nv-deepseek-v4.1-flash+packet:minimax-m3.1-flash+antling:Ling-3.2-flash+nvidia:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning+explabs:gpt-6-luna) | 1 | 0.0 | -1.083 | -0.99 | 0.0 |
| ensemble(packet:deepseek-v4.1-flash+packet:minimax-m3.1-flash+packet:nv-deepseek-v4.1-flash+antling:Ling-3.2-flash+nvidia:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning+explabs:gpt-6-luna) | 1 | 100.0 | 0.172 | 0.14 | None |
| ensemble(packet:deepseek-v4.1-flash+antling:Ling-3.2-flash+packet:minimax-m3.1-flash+explabs:gpt-6-luna+nvidia:nvidia/nemotron-3-nano-omni-30b-a3b-reasoning+packet:nv-deepseek-v4.1-flash) | 1 | 100.0 | 0.314 | 0.26 | None |
