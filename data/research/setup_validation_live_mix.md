# Setup Validation Report

Runtime: 3.2 min. Total trades: 1741. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| SniperScalp_OBICVD_Short | 495 | 0.3434 | -0.3657 | -0.3657 | -1.83 | 0.22 | 13 | -202.489 | 202.6 | -0.4226 | 0/4 | DISABLE |
| SniperScalp_OBICVD_Long | 468 | 0.2585 | -0.5077 | -0.5077 | -2.54 | 0.1 | 14 | -257.361 | 256.787 | -0.5524 | 0/4 | DISABLE |
| PA_NR7_InsideBreakoutShort | 220 | 0.2864 | -0.3865 | -0.3865 | -1.93 | 0.172 | 19 | -99.048 | 99.299 | -0.4421 | 0/4 | DISABLE |
| PA_NR7_InsideBreakoutLong | 169 | 0.1716 | -0.5505 | -0.5505 | -2.75 | 0.05 | 20 | -103.627 | 103.046 | -0.579 | 0/4 | DISABLE |
| SniperScalp_SmallRange_Short | 147 | 0.3878 | -0.2759 | -0.2759 | -1.38 | 0.273 | 6 | -52.138 | 52.481 | -0.3225 | 0/4 | DISABLE |
| SniperScalp_SmallRange_Long | 144 | 0.3194 | -0.3299 | -0.3299 | -1.65 | 0.212 | 12 | -58.784 | 58.865 | -0.3792 | 0/4 | DISABLE |
| PA_SFP_RSIDivLong | 50 | 0.32 | -0.3538 | -0.3538 | -1.77 | 0.14 | 6 | -24.1 | 23.786 | -0.3837 | 0/4 | DISABLE |
| PA_SFP_RSIDivShort | 26 | 0.3846 | -0.2163 | -0.2163 | -1.08 | 0.382 | 6 | -10.51 | 10.644 | -0.2642 | 2/4 | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapLong | 16 | 0.1875 | -0.7268 | -0.7268 | -3.63 | 0.031 | 7 | -15.069 | 14.118 | -0.787 | n/a | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapShort | 6 | 0.3333 | -0.0384 | -0.0384 | -0.19 | 0.883 | 3 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| SniperScalp_OBICVD_Short::BEARISH_TREND | 479 | 0.3403 | -0.3753 | -0.3753 | -1.88 | 0.212 | DISABLE |
| SniperScalp_OBICVD_Long::BULLISH_TREND | 454 | 0.2533 | -0.5132 | -0.5132 | -2.57 | 0.101 | DISABLE |
| PA_NR7_InsideBreakoutShort::BEARISH_TREND | 212 | 0.283 | -0.3945 | -0.3945 | -1.97 | 0.157 | DISABLE |
| PA_NR7_InsideBreakoutLong::BULLISH_TREND | 158 | 0.1772 | -0.5473 | -0.5473 | -2.74 | 0.052 | DISABLE |
| SniperScalp_SmallRange_Short::MEAN_REVERSION_RANGE | 147 | 0.3878 | -0.2759 | -0.2759 | -1.38 | 0.273 | DISABLE |
| SniperScalp_SmallRange_Long::MEAN_REVERSION_RANGE | 144 | 0.3194 | -0.3299 | -0.3299 | -1.65 | 0.212 | DISABLE |
| PA_SFP_RSIDivLong::MEAN_REVERSION_RANGE | 50 | 0.32 | -0.3538 | -0.3538 | -1.77 | 0.14 | DISABLE |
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
| DOGEUSDT | 264 | 0.2992 | -0.4308 | -0.4308 | -2.15 | 0.131 | DISABLE |
| NEARUSDT | 230 | 0.2826 | -0.4735 | -0.4735 | -2.37 | 0.146 | DISABLE |
| AVAXUSDT | 204 | 0.3088 | -0.4022 | -0.4022 | -2.01 | 0.204 | DISABLE |
| LINKUSDT | 199 | 0.3166 | -0.4426 | -0.4426 | -2.21 | 0.136 | DISABLE |
| ADAUSDT | 198 | 0.3182 | -0.4306 | -0.4306 | -2.15 | 0.173 | DISABLE |
| SOLUSDT | 153 | 0.3399 | -0.3719 | -0.3719 | -1.86 | 0.205 | DISABLE |
| XRPUSDT | 149 | 0.3087 | -0.4248 | -0.4248 | -2.12 | 0.125 | DISABLE |
| ETHUSDT | 133 | 0.2556 | -0.3941 | -0.3941 | -1.97 | 0.158 | DISABLE |
| BNBUSDT | 115 | 0.2609 | -0.3042 | -0.3042 | -1.52 | 0.237 | DISABLE |
| BTCUSDT | 96 | 0.2292 | -0.3572 | -0.3572 | -1.79 | 0.103 | DISABLE |