# Setup Validation Report

Runtime: 3.2 min. Total trades: 1729. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| SniperScalp_OBICVD_Short | 490 | 0.3408 | -0.3708 | -0.3708 | -1.85 | 0.213 | 13 | -204.486 | 204.442 | -0.4269 | 0/4 | DISABLE |
| SniperScalp_OBICVD_Long | 468 | 0.2585 | -0.5077 | -0.5077 | -2.54 | 0.1 | 14 | -257.361 | 256.787 | -0.5524 | 0/4 | DISABLE |
| PA_NR7_InsideBreakoutShort | 211 | 0.2701 | -0.4142 | -0.4142 | -2.07 | 0.137 | 19 | -100.522 | 100.343 | -0.4591 | 0/4 | DISABLE |
| PA_NR7_InsideBreakoutLong | 169 | 0.1716 | -0.5505 | -0.5505 | -2.75 | 0.05 | 20 | -103.627 | 103.046 | -0.579 | 0/4 | DISABLE |
| SniperScalp_SmallRange_Short | 147 | 0.3878 | -0.2759 | -0.2759 | -1.38 | 0.273 | 6 | -52.138 | 52.481 | -0.3225 | 0/4 | DISABLE |
| SniperScalp_SmallRange_Long | 146 | 0.3151 | -0.328 | -0.328 | -1.64 | 0.211 | 12 | -58.849 | 58.796 | -0.3765 | 0/4 | DISABLE |
| PA_SFP_RSIDivLong | 50 | 0.32 | -0.3538 | -0.3538 | -1.77 | 0.14 | 6 | -24.1 | 23.786 | -0.3837 | 0/4 | DISABLE |
| PA_SFP_RSIDivShort | 26 | 0.3846 | -0.2163 | -0.2163 | -1.08 | 0.382 | 6 | -10.51 | 10.644 | -0.2642 | 2/4 | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapLong | 16 | 0.1875 | -0.7268 | -0.7268 | -3.63 | 0.031 | 7 | -15.069 | 14.118 | -0.787 | n/a | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapShort | 6 | 0.3333 | -0.0384 | -0.0384 | -0.19 | 0.883 | 3 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| SniperScalp_OBICVD_Short::BEARISH_TREND | 474 | 0.3376 | -0.3807 | -0.3807 | -1.9 | 0.205 | DISABLE |
| SniperScalp_OBICVD_Long::BULLISH_TREND | 454 | 0.2533 | -0.5132 | -0.5132 | -2.57 | 0.101 | DISABLE |
| PA_NR7_InsideBreakoutShort::BEARISH_TREND | 203 | 0.266 | -0.4236 | -0.4236 | -2.12 | 0.12 | DISABLE |
| PA_NR7_InsideBreakoutLong::BULLISH_TREND | 158 | 0.1772 | -0.5473 | -0.5473 | -2.74 | 0.052 | DISABLE |
| SniperScalp_SmallRange_Short::MEAN_REVERSION_RANGE | 147 | 0.3878 | -0.2759 | -0.2759 | -1.38 | 0.273 | DISABLE |
| SniperScalp_SmallRange_Long::MEAN_REVERSION_RANGE | 146 | 0.3151 | -0.328 | -0.328 | -1.64 | 0.211 | DISABLE |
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
| DOGEUSDT | 263 | 0.2966 | -0.4295 | -0.4295 | -2.15 | 0.13 | DISABLE |
| NEARUSDT | 227 | 0.2819 | -0.4861 | -0.4861 | -2.43 | 0.133 | DISABLE |
| AVAXUSDT | 203 | 0.3054 | -0.4048 | -0.4048 | -2.02 | 0.202 | DISABLE |
| LINKUSDT | 199 | 0.3166 | -0.4426 | -0.4426 | -2.21 | 0.136 | DISABLE |
| ADAUSDT | 198 | 0.3131 | -0.4326 | -0.4326 | -2.16 | 0.171 | DISABLE |
| SOLUSDT | 151 | 0.3311 | -0.3887 | -0.3887 | -1.94 | 0.18 | DISABLE |
| XRPUSDT | 148 | 0.3041 | -0.4278 | -0.4278 | -2.14 | 0.125 | DISABLE |
| ETHUSDT | 131 | 0.2443 | -0.4134 | -0.4134 | -2.07 | 0.13 | DISABLE |
| BNBUSDT | 115 | 0.2609 | -0.3042 | -0.3042 | -1.52 | 0.237 | DISABLE |
| BTCUSDT | 94 | 0.234 | -0.3509 | -0.3509 | -1.75 | 0.106 | DISABLE |