# Setup Validation Report

Runtime: 3.6 min. Total trades: 1713. Eval step: every 1 closed 15m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.
- Walk-forward here means fold-consistency (expectancy checked across N consecutive time slices), not fitted-parameter in-sample/out-of-sample validation -- these setups have no parameters to overfit to a training window. Monte Carlo resamples trade order 1000x (bootstrap, seeded) to show the range of outcomes luck alone could produce. The jackpot test removes the top ~3% of winners to check the edge isn't just a few outlier trades. KEEP now requires all three to pass, not just the win-rate/PF/split-half checks -- see flag_setup() in this script.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | MC p5 TotalR | MC p95 MaxDD | Jackpot ExpR | WF Folds+/N | Flag |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| SniperScalp_OBICVD_Short | 480 | 0.3458 | -0.3628 | -0.3628 | -1.81 | 0.22 | 13 | -197.87 | 198.387 | -0.4169 | 0/4 | DISABLE |
| SniperScalp_OBICVD_Long | 474 | 0.2574 | -0.5088 | -0.5088 | -2.54 | 0.099 | 14 | -263.557 | 262.675 | -0.553 | 0/4 | DISABLE |
| PA_NR7_InsideBreakoutShort | 200 | 0.275 | -0.4144 | -0.4144 | -2.07 | 0.142 | 15 | -96.387 | 96.5 | -0.4618 | 0/4 | DISABLE |
| PA_NR7_InsideBreakoutLong | 171 | 0.1696 | -0.5539 | -0.5539 | -2.77 | 0.049 | 20 | -105.445 | 104.828 | -0.5822 | 0/4 | DISABLE |
| SniperScalp_SmallRange_Short | 147 | 0.3878 | -0.2759 | -0.2759 | -1.38 | 0.273 | 6 | -52.138 | 52.481 | -0.3225 | 0/4 | DISABLE |
| SniperScalp_SmallRange_Long | 145 | 0.3172 | -0.3294 | -0.3294 | -1.65 | 0.211 | 12 | -58.996 | 58.719 | -0.3782 | 0/4 | DISABLE |
| PA_SFP_RSIDivLong | 50 | 0.32 | -0.3538 | -0.3538 | -1.77 | 0.14 | 6 | -24.1 | 23.786 | -0.3837 | 0/4 | DISABLE |
| PA_SFP_RSIDivShort | 24 | 0.3333 | -0.2551 | -0.2551 | -1.28 | 0.327 | 6 | -10.889 | 10.734 | -0.3088 | 1/4 | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapLong | 16 | 0.1875 | -0.7268 | -0.7268 | -3.63 | 0.031 | 7 | -15.069 | 14.118 | -0.787 | n/a | INSUFFICIENT |
| SniperScalp_MicroVWAP_SnapShort | 6 | 0.3333 | -0.0384 | -0.0384 | -0.19 | 0.883 | 3 | None | None | None | n/a | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| SniperScalp_OBICVD_Short::BEARISH_TREND | 464 | 0.3427 | -0.3725 | -0.3725 | -1.86 | 0.211 | DISABLE |
| SniperScalp_OBICVD_Long::BULLISH_TREND | 460 | 0.2522 | -0.5143 | -0.5143 | -2.57 | 0.1 | DISABLE |
| PA_NR7_InsideBreakoutShort::BEARISH_TREND | 192 | 0.2708 | -0.4243 | -0.4243 | -2.12 | 0.125 | DISABLE |
| PA_NR7_InsideBreakoutLong::BULLISH_TREND | 159 | 0.1761 | -0.5516 | -0.5516 | -2.76 | 0.051 | DISABLE |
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
| DOGEUSDT | 263 | 0.2966 | -0.4346 | -0.4346 | -2.17 | 0.128 | DISABLE |
| NEARUSDT | 225 | 0.28 | -0.4915 | -0.4915 | -2.46 | 0.131 | DISABLE |
| AVAXUSDT | 201 | 0.3085 | -0.4026 | -0.4026 | -2.01 | 0.205 | DISABLE |
| ADAUSDT | 198 | 0.3131 | -0.4251 | -0.4251 | -2.13 | 0.173 | DISABLE |
| LINKUSDT | 192 | 0.3229 | -0.4433 | -0.4433 | -2.22 | 0.139 | DISABLE |
| SOLUSDT | 149 | 0.3289 | -0.3865 | -0.3865 | -1.93 | 0.182 | DISABLE |
| XRPUSDT | 147 | 0.3061 | -0.4225 | -0.4225 | -2.11 | 0.127 | DISABLE |
| ETHUSDT | 130 | 0.2462 | -0.4151 | -0.4151 | -2.08 | 0.13 | DISABLE |
| BNBUSDT | 114 | 0.2544 | -0.3084 | -0.3084 | -1.54 | 0.234 | DISABLE |
| BTCUSDT | 94 | 0.234 | -0.3509 | -0.3509 | -1.75 | 0.106 | DISABLE |