# Spec: DailyTrend_MA10x50 (spec hash `99ac2ef754000c2d`)

Rebuild this from scratch, without reading our code.

## Universe and data
- Coins: BTC, ETH, SOL, BNB, XRP, ADA, DOGE, LINK, NEAR, AVAX, all quoted in USDT.
- Data: Binance spot daily candles (UTC day, 00:00-23:59). If you can, use a different source,
  such as CoinGecko or another exchange, so data errors show up as differences.
- Use only completed daily closes.

## Signal (per coin, evaluated at each daily close t)
- SMA10(t) = the simple mean of the last 10 closes, including close t.
- SMA50(t) = the simple mean of the last 50 closes, including close t.
- With fewer than 50 closes, the signal is 0 (flat).
- signal(t) = +1 (long) if SMA10 > SMA50, -1 (short) if SMA10 < SMA50, 0 if they are equal.

## Position and fills
- position(t+1) = signal(t). The position decided at close t is held through day t+1 and earns
  day t+1's close-to-close return. It never earns day t's own return; doing so is look-ahead.
- Fill price: the close of day t, the day the signal was computed.
- The strategy is always in the market once warmed up, and flips straight from long to short.

## Costs
- 0.13% of notional per side: 0.10% fee plus 0.03% slippage. A flip is 2 sides.
- Daily net return = position * return - |position change| * 0.0013.
- Uninvested cash earns 0%.

## Portfolio
- Equal weight: each day, take the mean of the daily net returns of the coins that have data that day.

## Periods
- Build: everything before 2025-01-01. Holdout: 2025-01-01 to the last date.

## Report
- Per period: CAGR, max drawdown, worst calendar year, time in market, number of trades, win rate,
  average trade.
- A trade is one continuous non-zero position run. Its net return is the compounded return minus
  2 x 0.13%.

## Edge cases
- If SMA10 equals SMA50 exactly, the signal is 0.
- Duplicate days: keep the first. Missing days: do not fill them; the return spans the gap.

## Not in this spec (live-only overlays)
- Volatility sizing (target 50% / realised 20-day volatility, clamped to 0.25-2x).
- 20% disaster stop, profit locks, and a maximum of 3 positions.

## Diagnosing differences
- Different trade count: the spec is ambiguous. Find the first differing day.
- Same trades, different returns: check costs, fill timing or cash yield.
- Positions off by exactly one day: look-ahead or lag bug, on one side or the other.
- A few isolated days: a value exactly on the threshold, or a difference between data sources.
