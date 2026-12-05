# Trading ebook research: extracted strategies, validation, and roadmap

_Date: 2026-12-03. Sources: the 12 PDFs in `trading ebooks/`. Code: `scripts/research_ebook_concepts.py`,
`scripts/research_ebook_strategies_v2.py`. Raw results: `data/ebook_strategies_v2.json`._

## 1. Summary

- **Intraday:** none of the seven intraday entry setups from the ICT, SMC and gold-scalping books made money on data the strategy hadn't been tuned on once real costs were charged. Every one had a negative expectancy, profit factor 0.65–0.92. **No new intraday entry strategy is recommended for integration.**
- **Daily:**
  - The bot's own daily **SMA10/50 lane (baseline B0)** was the best daily model on data it hadn't been tuned on: Sharpe 0.82, CAGR 15.6%, max drawdown 14.1%.
  - The books' Donchian ensemble (S8) and EMA-cross momentum (S9) did not beat it.
  - Buy-and-hold over the same period: Sharpe 0.02.
- **Risk management:** the books' **risk rules** are the material that helped. On the bot's own ledger, stopping after 2 losing trades a day and blocking entries after 16:00 UTC cut losses in both halves of the history. They reduce how much a losing system trades; **they do not create an edge.**
- **Root problem:** the bot's live intraday baseline has a negative edge: 508 trades, 39% win rate, profit factor 0.19, −$140. Nothing in the books fixes that. The evidence points to cutting intraday activity, not adding setups.

## 2. Source inventory

| Document | Type | Evidence quality | Usable for the bot |
|---|---|---|---|
| `Catching-Crypto-Trends.pdf` (Concretum Research) | Research paper, 2015–2025 BTC/crypto backtests | **High**: formulas, costs, out-of-sample, significance | Donchian ensemble, vol targeting, rebalance threshold |
| `1-straipsnis.pdf` (Gbadebo, EMA momentum in crypto) | Peer-reviewed paper | **High**: 2020–2025 daily, 8 coins | EMA-cross time-series and cross-sectional momentum |
| `Mon-BG-SDSS-2026…Buzeti, Kavkler.pdf` | Academic review | Medium: reports another study's bot (Sharpe 10+, ~50% hit rate) | Backtest methodology checklist (p.12) |
| `ict-concepts-guide.pdf` (Freedom Trading School) | Educational, discretionary | **Low**: chart examples picked "because they read clearly, not because they won" (p.3) | Precise definitions of 32 ICT notions |
| `Trading-Hub-3.0-Advanced-SMC` parts 1–3 | Educational, image-only PDFs | **Low**: no statistics | SMC entry schemes (CHoCH → IDM sweep → order-block entry) |
| `xauusd-scalping-playbook.pdf` | Vendor guide | **Low**: no results published | Session windows, 3 gold setups, risk limits |
| `gold-risk-management-blueprint.pdf` | Vendor guide | Medium: standard risk practice | Sizing formula, daily, weekly and drawdown limits |
| `gold-trading-framework-en-v2.pdf` | Research-process handbook | Medium: methodology, not signals | Macro drivers of gold (real yields, dollar, ETF flows), event-surprise decomposition |
| `The-Complete-Guide-to-Trading.pdf` (CFI) | Textbook | Low or N/A | ADX, MACD, triangles, pin bars, trader psychology |
| `Binance_Academy…Trading_eBook.pdf` | Textbook | Low or N/A | Basics: Dow, Wyckoff, Elliott, RSI, Ichimoku, order types |

The claim in Buzeti & Kavkler, p.13, of a Sharpe ratio of 10.5–12.5 at a ~50% hit rate is quoted from a third-party study. It is **not verifiable** and is treated as an unverified claim.

## 3. What the bot already had vs. what was new

Already implemented in `src/` before this review:

| Concept | Where it appears in the bot |
|---|---|
| Order blocks | `OrderBlockRetest*` setups |
| Fair value gaps | FVG detection |
| Liquidity sweeps | `LiquiditySweepReversal*`, `FluxLiquiditySweep*` |
| Breaker blocks | breaker detection |
| Displacement | displacement detection |
| Premium/discount, OTE | references in code |
| Killzones | references in code |
| Donchian, SuperTrend | indicators |
| Funding, open interest | data feeds |
| MACD, RSI, ADX, Bollinger bands | standard indicators |
| Multi-timeframe confluence | HTF confluence |
| Daily SMA10/50 trend lane | swing lane |

New or incomplete:
- The Asian-range / Power of Three model.
- The failed breakout of the prior-day high or low.
- Turtle Soup.
- Explicit CHoCH.
- Inducement, mitigation block and IFVG.
- The Silver Bullet window.
- SMT divergence.
- The London continuation.
- The Donchian **ensemble** with midline trailing stop and vol targeting.
- EMA-cross momentum.
- The books' daily, weekly and drawdown risk limits.
- A news blackout.

## 4. Extracted rules (independently testable)

Where the books leave a choice open, this document uses one fixed definition, written exactly as the code
tests it. Shared conventions:
- ATR is a 14-bar ATR on the setup timeframe.
- "Close back inside" means a bar close.
- A swing is a 3-bar fractal (`k=3`). It is only usable 3 bars after it prints, so the tests never see a swing before it could be known.

### Intraday setups

**S1 – Asian-range sweep reversal (Power of Three / Judas swing)**
Sources: XAUUSD playbook p.1–2 ("Setup one"); ICT guide p.44 (Power of Three), p.45 (Judas Swing), p.41 (sessions).
- Markets and timeframe: gold and crypto, 15m.
- Range: the high and low from 00:00 to 07:00 UTC.
- Entry window: 07:00–10:00 UTC.
- Short: a bar trades above the range high and closes back below it, then the next bar closes below that bar's low. Enter at that close. The long is the mirror image.
- Stop: beyond the sweep wick, plus 0.1 ATR.
- Target: the opposite edge of the range (the "natural" target), or 2R or 3R.
- Invalidation: price trades through the stop, or 40 bars pass.
- Limit: one trade per day.

**S2 – Failed breakout of the prior-day high or low**
Source: XAUUSD playbook p.2 ("Setup three").
- Markets and timeframe: gold and crypto, 15m.
- Window: 07:00–16:00 UTC.
- Trigger: the bar breaks the prior-day high or low by less than 1/3 of the prior-day range, then closes back inside within 2 bars.
- Entry: on that reclaim close.
- Stop: beyond the failed extreme, plus 0.1 ATR.
- Target: the prior-day midpoint.

**S3 – Turtle Soup**
Source: ICT guide p.20 (Notion 12).
- Timeframe: 1h.
- Trigger: the bar breaks the 20-bar low (or high), and that extreme was set at least 4 bars earlier. The bar closes back inside.
- Entry: on that close.
- Stop: beyond the bar's wick, plus 0.1 ATR.
- Target: 2R, 3R, or the natural target.

**S4 – CHoCH and OTE pullback**
Sources: ICT guide p.11 (CHoCH), p.10 (BOS), p.28 (OTE 62–79%, entry at 70.5%); Trading Hub SMC Part 3, entry schemes 1–3.
- Timeframe: 15m.
- Trend: set by closes beyond the last confirmed swing. A close below the last swing low makes the trend bearish; a close above the last swing high makes it bullish.
- Entry: a resting limit at the 70.5% retracement of the latest leg in the trend direction, if price reaches it within 12 bars.
- Stop: beyond the origin of that leg, plus 0.1 ATR.
- Target: the end of the leg (natural), or 2R or 3R.

**S5 – Displacement FVG retest**
Sources: ICT guide p.12 (displacement), p.31 (FVG), p.30 (imbalance).
- Timeframe: 15m.
- FVG: a three-candle gap whose middle candle's body is more than 1.5 ATR, in the direction of the S4 structure.
- Entry: a limit at the gap midpoint, if touched within 12 bars.
- Stop: beyond the far edge of the gap, plus 0.5 ATR.
- Target: 2R (natural), or the grid options.

**S6 – Silver Bullet**
Source: ICT guide p.43.
- Timeframe: 5m.
- Window: 15:00–16:00 UTC (10–11 New York time).
- Trigger: the bar sweeps the high or low of the 12:30–15:00 UTC session, then an FVG forms in the reversal direction.
- Entry: at the close.
- Stop: beyond the window's extreme.
- Target: the opposite session extreme.

**S7 – London continuation**
Source: XAUUSD playbook p.2 ("Setup two").
- Timeframe: 15m.
- Trend: price above or below the 200-bar EMA on 15m, roughly the 50-period EMA on 1h.
- Trigger: a displacement FVG with the trend, 07:00–10:00 UTC.
- Entry: a limit at the gap midpoint.
- Stop: beyond the gap, plus 0.5 ATR.
- Target: 2.5R.

### Daily models (portfolio form)

**S8 – Donchian ensemble trend**
Source: Concretum, *Catching Crypto Trends*, p.7–10 (rules), p.9 (25% volatility target), p.16 (20% rebalance threshold, 10 bps costs).
- Lookbacks: 5, 10, 20, 30, 60, 90, 150, 250 and 360 days.
- Entry: go long when the close equals the top of the Donchian channel.
- Exit: on a close at or below a trailing stop that equals the channel midline and never moves down.
- Weighting: the average of the nine sub-models.
- Sizing: 25% annualised volatility target over 90 days, capped at 2x.
- Direction: long-only, as in the paper.

**S9 – EMA-cross momentum**
Source: Gbadebo (`1-straipsnis.pdf`), p.5–7 (EMA pairs 8/24, 16/48, 32/96), p.13–15 (time-series and cross-sectional portfolios).
- Signal: the sign of the average of the three EMA crosses.
- Sizing: vol-targeted.
- Variants: long/short (S9) and long-only (S9b).

**B0 – Baseline: the bot's live daily lane**
- Long when SMA10 is above SMA50, short when it is below.
- Same vol targeting and costs as S8 and S9.

### Risk rules

| ID | Rule | Source |
|---|---|---|
| R1 | Stop for the day after 2 losing trades | Gold risk blueprint p.1–2; playbook p.3 |
| R2 | No new entries after 16:00 UTC | Playbook p.1 |
| R3 | Stop for the week at −4R | Blueprint p.2 |
| R4 | Halve risk after an 8R drawdown until recovered; no risk increase after winning streaks | Blueprint p.2 |
| R5 | No new positions in the 15 minutes before a high-impact release (CPI, NFP, FOMC); open positions must be at breakeven or closed | Blueprint p.2; playbook p.3 |
| R6 | Size = account × risk% ÷ (stop distance + spread), never rounded up | Blueprint p.1 |
| R7 | Score every trade in R; review by setup; delete a setup that is negative over 30 trades instead of tuning it | Playbook p.3 |

## 5. Methodology

- **Data:** Binance spot candles for BTC, ETH, SOL, BNB, XRP and PAXG (the gold proxy).
  - 730 days at 15m and 1h.
  - 365 days at 5m.
  - About 2000 days daily.
- **Costs per round trip:**
  - Taker fees: 0.10%.
  - Spread and slippage: 0.06% for crypto, 0.10% for PAXG.
  - Perp funding: 0.01% per 8 hours held, charged on every position.
  - Daily models pay 10 bps per unit of turnover, plus funding.
- **No look-ahead:**
  - Signals use only closed bars.
  - Swing points are usable only after confirmation.
  - Limit entries fill only when a later bar touches the price.
  - When a bar touches both stop and target, the stop is assumed to fill first.
- **Overfitting control:** anchored walk-forward with 4 folds.
  - Each fold picks one of 9 parameter sets (target natural/2R/3R × minimum stop 0.3/0.6/0.9%) using training expectancy only.
  - That choice then trades the next, unseen fold.
  - **Only unseen-fold trades are reported.**
  - The daily models use a 60/40 split with fixed parameters taken from the papers. Nothing was tuned on them.
- **Metrics:** at 0.5% risk per trade, compounded, the report gives:
  - Trade count, win rate, profit factor and expectancy in R.
  - Net return.
  - Sharpe and Sortino on daily equity returns, annualised.
  - Maximum drawdown.

## 6. Results

### 6.1 Intraday setups (walk-forward, unseen folds only, after all costs)

| Strategy | Timeframe | Trades | Win % | PF | Expectancy | Net return | Sharpe | Sortino | Max DD |
|---|---|---|---|---|---|---|---|---|---|
| S1 Asian-range sweep | 15m | 271 | 35.8 | 0.68 | −0.256R | −29.8% | −2.05 | −2.83 | 32.5% |
| S2 Failed prior-day breakout | 15m | 370 | 37.0 | 0.65 | −0.243R | −36.6% | −2.68 | −3.55 | 38.4% |
| S3 Turtle Soup | 1h | 786 | 30.2 | 0.77 | −0.183R | −52.4% | −2.25 | −3.18 | 56.7% |
| S4 CHoCH + OTE | 15m | 839 | 35.0 | 0.92 | −0.065R | −26.0% | −0.77 | −1.17 | 38.4% |
| S5 Displacement FVG retest | 15m | 729 | 33.5 | 0.74 | −0.211R | −54.6% | −2.44 | −3.14 | 57.6% |
| S6 Silver Bullet | 5m | ~10 signals per coin per year | — | — | — | — | — | — | — |
| S7 London continuation | 15m | 111 | 30.6 | 0.65 | −0.336R | −17.3% | −1.90 | −2.50 | 18.5% |

Notes:
- **S6** fires about once a month per coin. That is too rare to validate, and a 1-year in-sample check on BTC, ETH and SOL was negative (−0.47 to −0.66R, n=3–7).
- **S4 is the closest to breakeven.** Before costs it was positive in the 1-year check (+0.13R per trade, out-of-sample). Out-of-sample per coin after costs:
  - BTC +0.11R (n=23).
  - ETH +0.13R (n=129).
  - SOL +0.10R (n=190).
  - BNB −0.14R.
  - XRP −0.01R.
  - PAXG −0.36R.

  Keeping only the three positive coins would be picking winners after the fact. It is a **hypothesis for shadow testing**, not a result.
- **Gold (PAXG) was the worst market for every setup.** These books are mainly about XAUUSD, yet their setups lost most there. One reason is that the PAXG token has a wider spread relative to its intraday range than real XAUUSD does.
- An earlier 1-year run (`research_ebook_concepts.py`, 0.12% costs, 60/40 split) gave the same verdict for S1–S4. At **zero cost**, S1–S3 were roughly breakeven (−0.11 to +0.02R). Their only "edge" is too small to pay fees.

### 6.2 Daily models (equal-weight BTC, ETH, SOL, BNB, XRP; vol-targeted; after costs)

| Model | In-sample CAGR / Sharpe / MDD | Out-of-sample CAGR / Sharpe / Sortino / MDD |
|---|---|---|
| **B0 Bot SMA10/50, long/short (baseline)** | 2.4% / 0.22 / 34.3% | **15.6% / 0.82 / 1.21 / 14.1%** |
| S8 Donchian ensemble, long-only | 8.0% / 0.96 / 11.2% | 4.2% / 0.48 / 0.70 / 12.0% |
| S9 EMA-cross momentum, long/short | −2.2% / −0.06 / 33.3% | 13.4% / 0.78 / 1.16 / 12.3% |
| S9b EMA-cross momentum, long-only | 3.6% / 0.37 / 22.2% | 8.3% / 0.72 / 1.05 / **9.3%** |
| Buy-and-hold, vol-targeted | 13.0% / 0.66 / 36.4% | −2.4% / 0.02 / 0.03 / 37.5% |

How to read this:
- All the trend models beat buy-and-hold in a period when the market didn't go up. That matches Concretum p.13–14, which shows trend models beating passive exposure.
- **B0, the bot's existing lane, is the best out-of-sample**, so it stays.
- S8 is the most stable in-sample but has the weakest out-of-sample.
- S9 is close to B0 (Sharpe 0.78 vs 0.82), and S9b has the lowest drawdown.
- No model beats B0 by a margin bigger than the noise in about 2 years of out-of-sample data.

### 6.3 Risk rules replayed on the bot's live intraday ledger

Ledger: 508 intraday trades, 2026-11-12 to 2026-12-02. Manual trades and the daily lane are excluded.

| Rule set | Trades | Win % | PF | Net | Per trade | Max DD |
|---|---|---|---|---|---|---|
| **B1 Live baseline** | 508 | 39.0 | 0.19 | −$140.18 | −$0.276 | $140.18 |
| R1 2 losses per day | 70 | 44.3 | 0.20 | −$14.79 | −$0.211 | $14.79 |
| R2 no entries 16–24 UTC | 372 | 42.2 | 0.21 | −$92.36 | −$0.248 | $92.71 |
| R3 weekly −4R | 36 | 36.1 | 0.27 | −$10.14 | −$0.282 | $10.14 |
| R1 + R2 | 64 | 43.8 | 0.20 | −$17.30 | −$0.270 | $17.30 |

Stability across the two halves of the ledger (net):

| | Base | R1 | R2 | R1 + R2 |
|---|---|---|---|---|
| First half | −$70.4 | −$7.9 | −$45.8 | −$7.6 |
| Second half | −$69.8 | −$7.6 | −$46.6 | −$10.4 |

How to read this:
- R1 and R2 help consistently, mainly by **trading less**.
- Loss per trade barely moves: −$0.28 becomes −$0.21 to −$0.27.
- They limit damage but don't make the system profitable.
- R3 is almost redundant once R1 is in place.

## 7. Conflicts between the books and the bot

1. **Breakeven moves.** The playbook (p.3) and blueprint (p.2) want positions at breakeven before news.
   The bot's Nov 30 ledger review found early breakeven locks cut winners, so it uses a +0.8R shield.
   *Resolution:* keep +0.8R. Add breakeven only as part of a news rule (R5), once a calendar feed exists.
2. **Fixed-percent risk vs a dollar cap.** The books size by % of equity (R6). The bot has a $1.50 per-trade
   net-loss cap.
   Swing trades used to risk more than the cap. Since 2026-12-01, `server.py` shrinks a swing position so its stop risks at most 85% of the cap.
3. **Discretionary confirmation.** The ICT and SMC books require lower-timeframe confirmation (CHoCH or IDM sweep)
   inside a higher-timeframe POI.
   The bot's AI Vision lane already applies a candle-structure confirmation (added 2026-12-01). The CHoCH model (S4) did not show an edge on its own after costs.
4. **Scalping frequency.** The books' timeframes (M5 entries, ~0.2–0.5% stops) are where the cost-to-risk ratio is worst. That is why every intraday setup turns negative after fees.

## 8. Recommendations

**Risk layer: removed from the bot at the owner's request (2026-12-03), because the bot must never stop taking trades.** The replay results above are kept for reference only. The original recommendation was:
- R1, the 2-losing-trades-per-day stop: `trade_rules.session_and_daily_loss_block`.
- R2, no new intraday entries from 16:00 to 24:00 UTC: same function.
- Note: these went live on 2026-12-03, before this review recommended paper validation. The whole bot trades a paper account, so no capital is at risk. They will be judged over the next 30 intraday trades as `DAILY_LOSS_LIMIT` and `LATE_SESSION` blocks, against the per-trade P&L of the trades that were allowed.

**Shadow-test only (log signals, no orders):**
- S4 CHoCH + OTE on BTC, ETH and SOL, 15m, minimum stop 0.6%, natural target.
- S9b EMA-cross long-only as a candidate second daily lane next to B0, for diversification. Its drawdown was 9.3% vs B0's 14.1%.

**Do not integrate:**
- S1, S2, S3, S5, S6 and S7: negative after costs on unseen data.
- S8 as a replacement for B0: weaker out-of-sample.
- Gold scalping setups on the PAXG/XAU feed.

**Not testable here (needs data the project doesn't have):**
- R5 news blackout: needs a reliable economic calendar with timestamps.
- SMT divergence (gold vs silver): needs synchronised XAU and XAG intraday history.
- The gold macro framework (real yields, broad dollar, ETF holdings; gold framework p.17–25, 42): needs FRED and ETF-holdings feeds. It is the most promising untested idea for a gold lane, at a daily/weekly horizon, not scalping.

## 9. Implementation roadmap

| Step | Work | Exit criterion |
|---|---|---|
| 1 (now) | Monitor R1/R2 blocks and the win-model gate in the paper ledger | 30 new intraday trades; per-trade P&L of allowed trades vs the −$0.276 baseline |
| 2 | Add a **shadow-signal logger**: S4 (BTC/ETH/SOL) and S9b write would-be trades to `data/shadow_signals.jsonl`, scored later against real prices; never places orders | 60 days of shadow trades |
| 3 | Promote S4 to a small paper lane **only if** shadow expectancy is above +0.05R after costs with at least 100 trades | — |
| 4 | Evaluate S9b as a second daily lane, equal risk with B0, in shadow; promote if the combined portfolio's drawdown falls with no loss of Sharpe over 90 days | — |
| 5 | Add an economic-calendar feed → R5 news blackout | — |
| 6 | Gold macro lane research (real yields, DXY, ETF flows) on daily data, using the gold framework's "three paths" plan (p.54–57) | Walk-forward Sharpe above 0.5 after costs |
| 7 | Every quarter, rerun `scripts/research_ebook_strategies_v2.py` on fresh data; delete any live setup with negative expectancy over 30 trades (R7) | — |

## 10. Reproducing

```
python scripts/research_ebook_strategies_v2.py    # ~10 min; caches candles in data/research_cache/
python scripts/research_ebook_concepts.py 365     # earlier 60/40 check of S1-S4
RESEARCH_COST=0 python scripts/research_ebook_concepts.py 365   # gross (no-cost) edge
```

## 11. Round 3 (2026-12-03): shadow logger, new book setups, filters on existing setups

**Shadow logger (roadmap step 2, live).** `learning/shadow_setups.py` runs every 15 minutes. It records would-be trades, scores them against real candles with the same costs as the backtest, and never places an order. Results: `GET /api/v1/research/shadow-setups`, `data/shadow_trades.jsonl`. A setup becomes `PROMOTION_CANDIDATE` at ≥100 trades and ≥ +0.05R; promotion stays a manual decision.

**New setups** (`strategies/book_setups.py`, tested with `scripts/research_book_setups_v3.py`, 730 days, walk-forward, after costs):

| Setup | OOS n | PF | Expectancy | Gross | Decision |
|---|---|---|---|---|---|
| S4 CHoCH + OTE (BTC/ETH/SOL) | 342 | 1.16 | +0.113R | +0.259R | shadow |
| N1 Inversion FVG | 402 | 0.97 | −0.028R | +0.233R | shadow (near breakeven; BTC +0.07R, XRP +0.76R) |
| N2 SMT divergence BTC/ETH/SOL | 665 | 0.65 | −0.285R | +0.033R | rejected |
| N3 Inducement sweep | 474 | 0.65 | −0.30R | +0.02R | rejected |

S4's symbol list was chosen after seeing earlier results, so its +0.11R may be optimistic. The shadow run is the unbiased test.

**Book filters on existing setups** (`scripts/research_book_filters.py`, `strategies/book_context.py`). Six context tags were measured on 6,700 replayed trades of the bot's own setups: discount/premium, HTF EMA200 bias, killzone, prior liquidity sweep, displacement, 15m structure. A filter is adopted only when it raises expectancy above the setup's baseline **and** above zero in both halves.
- Adopted: `structure_aligned` on `Pattern_InsideBarBreakdownShort4h` (+0.423R → +0.462R; drops 3 of 52 trades). It rejects only that setup's entry, never all trading.
- No filter rescues PA_NR7, PA_SFP, SniperScalp or the disabled SMC setups. All of them stayed negative in both halves under every filter.

## 12. Analysis layer (2026-12-03): book-style chart read and fundamental read

**Chart read** (`features/chart_read.py`, `GET /api/v1/analysis/chart-read/{id}`). The read covers:
- structure on 1h, 4h and 1d, and how well the three timeframes agree;
- a fresh trend change (CHoCH);
- premium/discount over 48 hours and 20 days;
- liquidity sweeps;
- breaks of the prior-day range and the Asian range;
- balance of unfilled fair value gaps;
- EMA20/50/200 stack and extension from EMA200.

It is tested by `scripts/research_chart_read.py` (6 markets, 730 days of 1h data, 26k samples):
- Features that agreed on all 6 markets in both halves: 1h and 4h structure, FVG balance and timeframe alignment at 24h. Their correlation with the next day's return was about +0.02 to +0.03: real, but tiny.
- The book's "buy discount, sell premium" rule pointed the **wrong** way. Premium tended to keep rising.
- A learned direction model reached out-of-sample AUC 0.51–0.53 and did not beat plain momentum. Its direction probability stays **inactive**.

**Fundamental read** (`features/fundamental_read.py`, `GET /api/v1/analysis/fundamentals/{id}`). Tested by `scripts/research_fundamentals.py`:
- **Gold macro** (FRED real yield, broad dollar, breakevens, lagged to publication). These relationships flip sign between 2021–23 and 2024–26. For example, the 20-day real-yield change had a correlation of +0.05 with the next 20 days' return in the first half and −0.09 in the second. It is display only.
- **Crypto funding**. High 7-day funding preceded weaker 1–3 day returns on 4 of 5 coins in both halves (BTC 3-day correlation −0.13 in both halves). BNB went the other way. It is reported as `crowding_tilt`.

A background job (`analysis_refresh`, every 15 minutes) stores both reads for the main markets. Every entry's prediction snapshot now records `cr_*` and `fr_*` features, so the win model can learn from them once enough trades accumulate.

## 13. Direction study v2 (2026-12-04): book ideas not tested in v1

`scripts/research_direction_v2.py` → `data/research/direction_study_v2.json`. 5 coins, 730 days of 1h data, walk-forward.
A feature counts as stable only if its IC has the same sign in both halves (each at least 0.015) and agrees on ≥4 of 5 coins.

| Feature (source) | 24h IC halves | Verdict |
|---|---|---|
| taker_imb: taker-buy share of 24h volume, z (order flow) | +0.047 / +0.029, 5/5 coins | **stable**, the strongest feature measured so far |
| donch_ens (Concretum) | +0.007 / +0.051 | positive but unstable |
| ema_cross (Gbadebo) | +0.012 / +0.042 (72h: stable) | weak |
| xs_mom (Gbadebo cross-sectional) | ~0 | none, as the paper warns (high correlation) |
| ichimoku (Binance ebook) | +0.003 / +0.020 | none |
| vol_confirm (Dow volume confirmation) | −0.041 / +0.062 | flips sign |
| basis_z (perp premium) | −0.022 / +0.021 | flips sign |
| funding_z | ~0 at 24h | none at this horizon |

Models (out-of-sample folds, top-20% most confident predictions):
- 24h: chart read + taker_imb lifts the hit rate from 51.0/53.5% to 52.2/55.4%, but the confident calls still lose on size (−7.5 / −5.6 bp). **No usable direction signal at 24h.**
- 72h: the v1 chart read's confident calls are positive in both folds (+48 / +27 bp, hit 56.6 / 55.1%). This is the only positive result, and its AUC (0.53 / 0.54) does not beat momentum, so it stays inactive.
- `struct_1d`, `premium_discount_1d` and `ret_7d` flip sign between halves: they depend on the regime and must not be trusted as fixed rules.

Changes: `flow_tilt` / `taker_imb` were added to the crypto fundamental read and to the entry snapshot (`fr_flow_tilt`), and `against_order_flow` was added as a loss-investigator condition. A fix is applied only if losses under that condition repeat in both halves of the history.

## 14. Gold COT and 2-year yield (2026-12-04)

`scripts/research_gold_cot.py` → `data/research/gold_cot_study.json`. Gold framework p.21–22. Data: CFTC Legacy COMEX gold, used from the Saturday after each report; FRED DGS2, lagged 1 day. Target: PAXG forward 5d and 20d returns, 396 samples, Jun 2021 – Nov 2026.

| Feature | 20d IC by third | Verdict |
|---|---|---|
| y2_chg_20d (2-year yield change) | −0.04 / −0.10 / −0.16 (5d also negative in every third) | **stable, as the framework predicts**. Added as `y2_tilt` |
| real_yield_chg_20d | −0.05 / −0.07 / −0.00 | right sign, too weak |
| cot_chg_3w (framework's COT factor) | −0.16 / +0.18 / +0.07 | flips sign, rejected |
| cot_net_oi, cot_net_z_1y | negative in 2021–23, positive after | flips sign, rejected |
| dollar_chg_20d | +0.10 / −0.10 / −0.15 | flips sign |
| price_vs_120d | +0.02 / −0.17 / +0.08 | none |

Caveat: 20d windows overlap, so the effective sample is only about 100 independent periods. `y2_tilt` is shown in the gold read and recorded in entry snapshots (`fr_y2_tilt`) for the win model. It does not gate any trades.

## 15. Whale and liquidation feeds audit (2026-12-05)

`scripts/research_whale_liq.py` → `data/research/whale_liq_study.json`. 10 coins, the 30 days of history Binance keeps, 1h data, 6,710 samples. That month fell an average of −124 bp per day.

- **The whale rule was a permanent bullish vote.** The top-trader long/short ratio averaged 1.5–2.1 on 9 of 10 coins and was ≥1.35 almost all the time.
  - "Accumulation" fired on 33% of samples. "Distribution" never fired.
  - When it fired, returns were no better than the base rate: −112 bp at 24h vs −124 bp overall.
  - The score boost (+0.6 to +1.2) and the "whale_agent" vote therefore pushed every setup toward longs.
- **Higher top-trader long ratios came before weaker returns**: 9 of 10 coins, both halves (24h correlation −0.07 / −0.06). This is the opposite of what the rule assumes.
- **The liquidation heatmap uses no real liquidations.** Its pools are fixed leverage-tier distances from the current price (0.8%, 1.8%, 3.8%, 9.5%), sized from open interest.
  - The veto needs a pool within 0.35%, but the nearest modelled pool is always 0.8% away, so the veto can never fire.
  - The crowded-side rule fired 27 times in 30 days, with no edge over the base rate.
- **Taker ratio, OI change and the smart-vs-retail ratio** showed no stable sign.
- **The mempool scanner** counts any transaction of 10 BTC or more, not just transfers to exchanges. Display only.
- **Ledger:** of 88 trades with attribution, the 4 trades where the whale vote agreed won 25% (−$0.82). Too few to conclude anything, but no sign of value.

Changes:
- The whale and liquidation agents are now info only: no score change and no confirmation vote.
- Added `top_ratio_z` and `whale_tilt` (contrarian, z-scored against each coin's own last 20 days) to the crypto fundamental read and to entry snapshots as `fr_whale_tilt`. It is telemetry for the win model, not a gate, because there are only 30 days of evidence.
- Real liquidation data needs recording going forward from Binance's `!forceOrder@arr` stream, because no history is available. That is not built yet.
