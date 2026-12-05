# Setup Validation Report

Runtime: 3.3 min. Total trades: 1746. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| SniperScalp_OBICVD_Short | 505 | 0.3485 | -0.3531 | -0.3531 | -1.77 | 0.235 | 13 | -201.992 | 202.139 | -0.411 | 0/4 | DISABLE |
| SniperScalp_OBICVD_Long | 463 | 0.257 | -0.5077 | -0.5077 | -2.54 | 0.101 | 14 | -255.183 | 254.971 | -0.5529 | 0/4 | DISABLE |
| PA_NR7_InsideBreakoutShort | 221 | 0.2851 | -0.3855 | -0.3855 | -1.93 | 0.172 | 19 | -100.15 | 99.646 | -0.4407 | 0/4 | DISABLE |
| PA_NR7_InsideBreakoutLong | 169 | 0.1716 | -0.5505 | -0.5505 | -2.75 | 0.05 | 20 | -103.627 | 103.046 | -0.579 | 0/4 | DISABLE |
| SniperScalp_SmallRange_Short | 147 | 0.3878 | -0.2759 | -0.2759 | -1.38 | 0.273 | 6 | -52.138 | 52.481 | -0.3225 | 0/4 | DISABLE |
| SniperScalp_SmallRange_Long | 144 | 0.3194 | -0.3299 | -0.3299 | -1.65 | 0.212 | 12 | -58.784 | 58.865 | -0.3792 | 0/4 | DISABLE |
| PA_SFP_RSIDivLong | 49 | 0.3061 | -0.3647 | -0.3647 | -1.82 | 0.131 | 6 | -24.048 | 23.656 | -0.3801 | 0/4 | DISABLE |
| PA_SFP_RSIDivShort | 26 | 0.3846 | -0.2163 | -0.2163 | -1.08 | 0.382 | 6 | -10.51 | 10.644 | -0.2642 | 2/4 | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapLong | 16 | 0.1875 | -0.7268 | -0.7268 | -3.63 | 0.031 | 7 | -15.069 | 14.118 | -0.787 | n/a | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapShort | 6 | 0.3333 | -0.0384 | -0.0384 | -0.19 | 0.883 | 3 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| SniperScalp_OBICVD_Short::BEARISH_TREND | 489 | 0.3456 | -0.3621 | -0.3621 | -1.81 | 0.228 | DISABLE |
| SniperScalp_OBICVD_Long::BULLISH_TREND | 449 | 0.2517 | -0.5132 | -0.5132 | -2.57 | 0.101 | DISABLE |
| PA_NR7_InsideBreakoutShort::BEARISH_TREND | 213 | 0.2817 | -0.3933 | -0.3933 | -1.97 | 0.157 | DISABLE |
| PA_NR7_InsideBreakoutLong::BULLISH_TREND | 158 | 0.1772 | -0.5473 | -0.5473 | -2.74 | 0.052 | DISABLE |
| SniperScalp_SmallRange_Short::MEAN_REVERSION_RANGE | 147 | 0.3878 | -0.2759 | -0.2759 | -1.38 | 0.273 | DISABLE |
| SniperScalp_SmallRange_Long::MEAN_REVERSION_RANGE | 144 | 0.3194 | -0.3299 | -0.3299 | -1.65 | 0.212 | DISABLE |
| PA_SFP_RSIDivLong::MEAN_REVERSION_RANGE | 49 | 0.3061 | -0.3647 | -0.3647 | -1.82 | 0.131 | DISABLE |
| PA_SFP_RSIDivShort::MEAN_REVERSION_RANGE | 26 | 0.3846 | -0.2163 | -0.2163 | -1.08 | 0.382 | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapLong::MEAN_REVERSION_RANGE | 16 | 0.1875 | -0.7268 | -0.7268 | -3.63 | 0.031 | INSUFFICIENT |
| SniperScalp_OBICVD_Short::DAY_TRADE_MOMENTUM | 16 | 0.4375 | -0.0795 | -0.0795 | -0.4 | 0.68 | INSUFFICIENT |
| SniperScalp_OBICVD_Long::DAY_TRADE_MOMENTUM | 14 | 0.4286 | -0.3294 | -0.3294 | -1.65 | 0.074 | INSUFFICIENT |
| PA_NR7_InsideBreakoutLong::DAY_TRADE_MOMENTUM | 11 | 0.0909 | -0.596 | -0.596 | -2.98 | 0.026 | INSUFFICIENT |
| PA_NR7_InsideBreakoutShort::DAY_TRADE_MOMENTUM | 8 | 0.375 | -0.1766 | -0.1766 | -0.88 | 0.596 | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapShort::MEAN_REVERSION_RANGE | 6 | 0.3333 | -0.0384 | -0.0384 | -0.19 | 0.883 | INSUFFICIENT |

## By Symbol

| Symbol | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| DOGEUSDT | 264 | 0.2992 | -0.4257 | -0.4257 | -2.13 | 0.134 | DISABLE |
| NEARUSDT | 232 | 0.2845 | -0.4701 | -0.4701 | -2.35 | 0.146 | DISABLE |
| AVAXUSDT | 205 | 0.3122 | -0.3925 | -0.3925 | -1.96 | 0.219 | DISABLE |
| LINKUSDT | 199 | 0.3166 | -0.4426 | -0.4426 | -2.21 | 0.136 | DISABLE |
| ADAUSDT | 196 | 0.3214 | -0.4272 | -0.4272 | -2.14 | 0.175 | DISABLE |
| SOLUSDT | 154 | 0.3442 | -0.3589 | -0.3589 | -1.79 | 0.228 | DISABLE |
| XRPUSDT | 149 | 0.3087 | -0.4248 | -0.4248 | -2.12 | 0.125 | DISABLE |
| ETHUSDT | 134 | 0.2537 | -0.3929 | -0.3929 | -1.96 | 0.157 | DISABLE |
| BNBUSDT | 116 | 0.2586 | -0.3077 | -0.3077 | -1.54 | 0.234 | DISABLE |
| BTCUSDT | 97 | 0.2268 | -0.3545 | -0.3545 | -1.77 | 0.102 | DISABLE |