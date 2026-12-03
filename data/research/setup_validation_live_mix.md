# Setup Validation Report

Runtime: 2.6 min. Total trades: 1718. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| SniperScalp_OBICVD_Short | 486 | 0.3416 | -0.3708 | -0.3708 | -1.85 | 0.214 | 13 | -203.009 | 203.437 | -0.4274 | 0/4 | DISABLE |
| SniperScalp_OBICVD_Long | 471 | 0.2569 | -0.5102 | -0.5102 | -2.55 | 0.099 | 14 | -262.5 | 261.924 | -0.5548 | 0/4 | DISABLE |
| PA_NR7_InsideBreakoutShort | 202 | 0.2723 | -0.412 | -0.412 | -2.06 | 0.142 | 16 | -97.263 | 97.157 | -0.4589 | 0/4 | DISABLE |
| PA_NR7_InsideBreakoutLong | 171 | 0.1696 | -0.5473 | -0.5473 | -2.74 | 0.05 | 20 | -103.911 | 103.511 | -0.5754 | 0/4 | DISABLE |
| SniperScalp_SmallRange_Short | 147 | 0.3878 | -0.2759 | -0.2759 | -1.38 | 0.273 | 6 | -52.138 | 52.481 | -0.3225 | 0/4 | DISABLE |
| SniperScalp_SmallRange_Long | 145 | 0.3172 | -0.3294 | -0.3294 | -1.65 | 0.211 | 12 | -58.996 | 58.719 | -0.3782 | 0/4 | DISABLE |
| PA_SFP_RSIDivLong | 50 | 0.32 | -0.3538 | -0.3538 | -1.77 | 0.14 | 6 | -24.1 | 23.786 | -0.3837 | 0/4 | DISABLE |
| PA_SFP_RSIDivShort | 24 | 0.3333 | -0.2551 | -0.2551 | -1.28 | 0.327 | 6 | -10.889 | 10.734 | -0.3088 | 1/4 | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapLong | 16 | 0.1875 | -0.7268 | -0.7268 | -3.63 | 0.031 | 7 | -15.069 | 14.118 | -0.787 | n/a | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapShort | 6 | 0.3333 | -0.0384 | -0.0384 | -0.19 | 0.883 | 3 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| SniperScalp_OBICVD_Short::BEARISH_TREND | 470 | 0.3383 | -0.3807 | -0.3807 | -1.9 | 0.206 | DISABLE |
| SniperScalp_OBICVD_Long::BULLISH_TREND | 457 | 0.2516 | -0.5158 | -0.5158 | -2.58 | 0.1 | DISABLE |
| PA_NR7_InsideBreakoutShort::BEARISH_TREND | 194 | 0.268 | -0.4218 | -0.4218 | -2.11 | 0.125 | DISABLE |
| PA_NR7_InsideBreakoutLong::BULLISH_TREND | 159 | 0.1761 | -0.5445 | -0.5445 | -2.72 | 0.052 | DISABLE |
| SniperScalp_SmallRange_Short::MEAN_REVERSION_RANGE | 147 | 0.3878 | -0.2759 | -0.2759 | -1.38 | 0.273 | DISABLE |
| SniperScalp_SmallRange_Long::MEAN_REVERSION_RANGE | 145 | 0.3172 | -0.3294 | -0.3294 | -1.65 | 0.211 | DISABLE |
| PA_SFP_RSIDivLong::MEAN_REVERSION_RANGE | 50 | 0.32 | -0.3538 | -0.3538 | -1.77 | 0.14 | DISABLE |
| PA_SFP_RSIDivShort::MEAN_REVERSION_RANGE | 24 | 0.3333 | -0.2551 | -0.2551 | -1.28 | 0.327 | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapLong::MEAN_REVERSION_RANGE | 16 | 0.1875 | -0.7268 | -0.7268 | -3.63 | 0.031 | INSUFFICIENT |
| SniperScalp_OBICVD_Short::DAY_TRADE_MOMENTUM | 16 | 0.4375 | -0.0795 | -0.0795 | -0.4 | 0.68 | INSUFFICIENT |
| SniperScalp_OBICVD_Long::DAY_TRADE_MOMENTUM | 14 | 0.4286 | -0.3294 | -0.3294 | -1.65 | 0.074 | INSUFFICIENT |
| PA_NR7_InsideBreakoutLong::DAY_TRADE_MOMENTUM | 12 | 0.0833 | -0.5846 | -0.5846 | -2.92 | 0.024 | INSUFFICIENT |
| PA_NR7_InsideBreakoutShort::DAY_TRADE_MOMENTUM | 8 | 0.375 | -0.1766 | -0.1766 | -0.88 | 0.596 | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapShort::MEAN_REVERSION_RANGE | 6 | 0.3333 | -0.0384 | -0.0384 | -0.19 | 0.883 | INSUFFICIENT |

## By Symbol

| Symbol | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| DOGEUSDT | 262 | 0.2939 | -0.437 | -0.437 | -2.19 | 0.128 | DISABLE |
| NEARUSDT | 226 | 0.2788 | -0.4897 | -0.4897 | -2.45 | 0.131 | DISABLE |
| AVAXUSDT | 201 | 0.3085 | -0.4026 | -0.4026 | -2.01 | 0.205 | DISABLE |
| ADAUSDT | 198 | 0.3131 | -0.4313 | -0.4313 | -2.16 | 0.171 | DISABLE |
| LINKUSDT | 195 | 0.3179 | -0.4444 | -0.4444 | -2.22 | 0.137 | DISABLE |
| SOLUSDT | 150 | 0.3267 | -0.3917 | -0.3917 | -1.96 | 0.179 | DISABLE |
| XRPUSDT | 147 | 0.3061 | -0.4225 | -0.4225 | -2.11 | 0.127 | DISABLE |
| ETHUSDT | 131 | 0.2443 | -0.4134 | -0.4134 | -2.07 | 0.13 | DISABLE |
| BNBUSDT | 114 | 0.2544 | -0.3084 | -0.3084 | -1.54 | 0.234 | DISABLE |
| BTCUSDT | 94 | 0.234 | -0.3509 | -0.3509 | -1.75 | 0.106 | DISABLE |