# Setup Validation Report

Runtime: 14.5 min. Total trades: 553. Eval step: every 2 closed 1m bar(s) when flat.

## Limitations
- Orderbook OBI/CVD/whale walls, funding, and news inputs are unavailable offline and treated as neutral/absent.
- The live consensus orchestrator (regime veto + >=2-confirmation quorum) is not replayed; only entry trigger + regime gate + exit plan are evaluated, so this validator shows MORE trades than live. Treat win rates/expectancy here as upper-bound estimates of the entry+exit logic alone.
- Dynamic take-profit extension/tightening (requires live OBI) is not applied; only the R-based chandelier trailing stop + symmetric time stop are simulated, which is a conservative (lower) bound on PF.

## By Setup

| Setup | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | MaxConsecLoss | Flag |
|---|---|---|---|---|---|---|---|---|
| TrendContinuation | 419 | 0.1695 | -0.3087 | -0.3087 | -1.54 | 0.11 | 17 | DISABLE |
| BollingerSqueezeBreakoutLong | 97 | 0.1649 | -0.3219 | -0.3219 | -1.61 | 0.073 | 16 | DISABLE |
| ChartPattern_BearFlag | 28 | 0.4643 | -0.2261 | -0.2261 | -1.13 | 0.475 | 4 | INSUFFICIENT |
| ChartPattern_BullFlag | 9 | 0.3333 | -0.49 | -0.49 | -2.45 | 0.076 | 3 | INSUFFICIENT |

## By Setup::Regime

| Setup::Regime | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| TrendContinuation::DAY_TRADE_MOMENTUM | 265 | 0.1623 | -0.2822 | -0.2822 | -1.41 | 0.115 | DISABLE |
| TrendContinuation::BULLISH_TREND | 154 | 0.1818 | -0.3543 | -0.3543 | -1.77 | 0.104 | DISABLE |
| BollingerSqueezeBreakoutLong::BULLISH_TREND | 52 | 0.1731 | -0.3982 | -0.3982 | -1.99 | 0.08 | DISABLE |
| BollingerSqueezeBreakoutLong::DAY_TRADE_MOMENTUM | 45 | 0.1556 | -0.2336 | -0.2336 | -1.17 | 0.058 | DISABLE |
| ChartPattern_BearFlag::BEARISH_TREND | 17 | 0.5882 | -0.1156 | -0.1156 | -0.58 | 0.669 | INSUFFICIENT |
| ChartPattern_BearFlag::MEAN_REVERSION_RANGE | 5 | 0.4 | -0.1903 | -0.1903 | -0.95 | 0.63 | INSUFFICIENT |
| ChartPattern_BullFlag::DAY_TRADE_MOMENTUM | 4 | 0.25 | -0.5842 | -0.5842 | -2.92 | 0.055 | INSUFFICIENT |
| ChartPattern_BearFlag::DAY_TRADE_MOMENTUM | 3 | 0.0 | -0.5547 | -0.5547 | -2.77 | 0.0 | INSUFFICIENT |
| ChartPattern_BullFlag::BULLISH_TREND | 3 | 0.3333 | -0.4646 | -0.4646 | -2.32 | 0.052 | INSUFFICIENT |
| ChartPattern_BearFlag::BULLISH_TREND | 3 | 0.3333 | -0.5832 | -0.5832 | -2.92 | 0.066 | INSUFFICIENT |
| ChartPattern_BullFlag::BEARISH_TREND | 2 | 0.5 | -0.3398 | -0.3398 | -1.7 | 0.179 | INSUFFICIENT |

## By Symbol

| Symbol | Trades | WinRate | AvgR | ExpR | ExpUSD | PF | Flag |
|---|---|---|---|---|---|---|---|
| BNBUSDT | 91 | 0.0989 | -0.2381 | -0.2381 | -1.19 | 0.036 | DISABLE |
| XRPUSDT | 67 | 0.209 | -0.3118 | -0.3118 | -1.56 | 0.133 | DISABLE |
| LINKUSDT | 62 | 0.2258 | -0.2809 | -0.2809 | -1.4 | 0.196 | DISABLE |
| DOGEUSDT | 59 | 0.1864 | -0.3454 | -0.3454 | -1.73 | 0.055 | DISABLE |
| NEARUSDT | 57 | 0.3333 | -0.3328 | -0.3328 | -1.66 | 0.292 | DISABLE |
| BTCUSDT | 50 | 0.1 | -0.2721 | -0.2721 | -1.36 | 0.02 | DISABLE |
| ETHUSDT | 48 | 0.1042 | -0.2973 | -0.2973 | -1.49 | 0.035 | DISABLE |
| ADAUSDT | 48 | 0.2292 | -0.419 | -0.419 | -2.1 | 0.082 | DISABLE |
| SOLUSDT | 39 | 0.1282 | -0.387 | -0.387 | -1.94 | 0.037 | DISABLE |
| AVAXUSDT | 32 | 0.3125 | -0.2778 | -0.2778 | -1.39 | 0.319 | DISABLE |