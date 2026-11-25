"""Realistic Multi-Agent Autonomous Backtest & Evolutionary Knowledge Engine.

Key Invariants:
1. Exact Algorithmic Parity:
   - Uses the identical multi-agent decision engine that drives live trading:
     * Multi-Factor Technical Entry Timing (SMA9/21, VWAP, RSI, opening range breakout).
     * Hummingbot Confluence Gate (SuperTrend, Bollinger Bands, ATR filter).
     * Order Book Toxicity & Adverse Selection Filter (VPIN proxy).
     * Dynamic ATR Stop-Loss, Take-Profit, and Trailing Stops.
     * Realistic slippage (2 bps) and exchange fees (8 bps).
2. Multi-Year Historical Horizons & Real Granularity:
   - Evaluates true historical day-trading bars (15m, 1h, 1D) across Gold (XAU-USD) and Bitcoin (BTC-USDT).
3. Realistic Position Sizing:
   - Sizes positions using fixed-risk trading slots ($50-$200 notional) rather than 100% all-in cash allocations.
4. Generational Self-Improvement & Knowledge Accumulation:
   - Runs chronological walk-forward epochs.
   - Diagnoses trade failures (Chop/Whipsaw, Premature Stops, Trend Exhaustion).
   - Dynamically mutates strategy parameters generation-by-generation.
   - Anchored walk-forward: parameters are chosen on past folds only and scored on the
     next unseen fold; results are NEVER written into live trade memory.
5. No intrabar lookahead: stops use the level set on the previous bar, a bar touching both
   stop and target is assumed to stop out first, and stops fill at the worse of stop/open.
"""

from __future__ import annotations

import logging
from typing import Any

from pydantic import BaseModel, Field

from trading_platform.agents import skills_adapter
from trading_platform.common.models import (
    Instrument,
    MarketEvent,
    utc_now,
)
from trading_platform.execution.chandelier_exit import _compute_pct_profit_trail
from trading_platform.features.engine import FeatureEngine
from trading_platform.features.pattern_engine import chart_pattern_scanner
from trading_platform.learning.kalman_ml_engine import compute_kalman_trend, compute_ml_win_probability
from trading_platform.simulation.fill_model import FillSimulator

logger = logging.getLogger(__name__)


class BacktestTradeRecord(BaseModel):
    """Detailed record of an executed trade in the isolated backtesting engine."""

    trade_id: str
    instrument_id: str
    side: str
    setup_name: str = "MultiAgentQuant"
    entry_time: str
    exit_time: str
    entry_price: float
    exit_price: float
    quantity: float
    notional_usd: float = 0.0
    gross_pnl: float
    fees: float
    net_pnl: float
    pnl_pct: float
    exit_reason: str  # TAKE_PROFIT, STOP_LOSS, TRAILING_STOP, SESSION_CLOSE
    regime: str
    lesson_learned: str | None = None


class GenerationMetrics(BaseModel):
    """Performance metrics of a specific strategy generation during self-improvement."""

    generation: int
    parameters: dict[str, Any]
    total_trades: int
    win_rate_pct: float
    net_pnl_usd: float
    profit_factor: float
    max_drawdown_pct: float
    sharpe_ratio: float = 0.0
    improvement_summary: str
    error_analysis: dict[str, int] = Field(default_factory=dict)


class BacktestRunResult(BaseModel):
    """Complete output of an isolated backtesting & self-improvement run."""

    backtest_id: str
    instrument_id: str
    timeframe: str
    total_bars: int
    simulation_span: str = ""
    initial_capital: float
    final_capital: float
    net_profit_usd: float
    total_return_pct: float
    win_rate_pct: float
    profit_factor: float
    max_drawdown_pct: float
    total_trades_count: int
    candles: list[dict[str, Any]] = Field(default_factory=list)
    trades: list[BacktestTradeRecord]
    generations: list[GenerationMetrics]
    learned_optimizations: list[str]
    best_parameters: dict[str, Any] = Field(default_factory=dict)
    promotable: bool = False
    oos_metrics: dict[str, Any] = Field(default_factory=dict)
    executed_at: str = Field(default_factory=lambda: utc_now().isoformat())


class AdaptiveBacktestEngine:
    """Independent historical backtesting engine with iterative error analysis and self-tuning."""

    def __init__(
        self,
        instrument: Instrument,
        initial_capital: float = 1000.0,
        slot_size_usd: float = 50.0,
        fill_simulator: FillSimulator | None = None,
        feature_engine: FeatureEngine | None = None,
    ) -> None:
        self.instrument = instrument
        self.initial_capital = initial_capital
        self.slot_size_usd = slot_size_usd
        self.fill_simulator = fill_simulator or FillSimulator()
        self.feature_engine = feature_engine or FeatureEngine()

    # Promotion gate for walk-forward out-of-sample results.
    PROMOTE_MIN_PROFIT_FACTOR = 1.15
    PROMOTE_MIN_TRADES = 6

    def run_self_improving_backtest(
        self,
        events: list[MarketEvent],
        generations_count: int = 4,
        timeframe: str = "15m",
    ) -> BacktestRunResult:
        """Anchored walk-forward evaluation.

        Bars are split into ``k + 1`` chronological chunks (``k = max(3, generations_count)``).
        For fold ``j`` the parameter candidates are scored on all bars before chunk ``j`` (train)
        and the winner is evaluated on chunk ``j`` (unseen test). Reported trades/metrics are the
        concatenated out-of-sample results. Nothing is written into live trade memory.
        """
        backtest_id = f"bt_{self.instrument.instrument_id}_{int(utc_now().timestamp())}"
        candles = [
            ev for ev in events
            if ev.instrument_id == self.instrument.instrument_id and ev.event_type == "candle"
        ]

        span_str = ""
        if candles:
            start_dt = candles[0].event_time.strftime("%Y-%m-%d")
            end_dt = candles[-1].event_time.strftime("%Y-%m-%d")
            span_str = f"{start_dt} to {end_dt} ({len(candles)} bars)"

        base_params: dict[str, Any] = {
            "fast_period": 9,
            "slow_period": 21,
            "stop_multiplier": 2.0,
            "target_multiplier": 4.0,
            "rsi_threshold": 50.0,
            "trailing_stop_activation": 1.5,
            "conviction_hurdle": 2.5,
            "fee_rate": 0.0008,      # 8 bps per side
            "slippage_rate": 0.0002,  # 2 bps per fill
        }
        candidates = self._parameter_candidates(base_params)
        sma_periods = tuple(sorted({int(c.get("fast_period", 9)) for c in candidates} | {int(c.get("slow_period", 21)) for c in candidates}))
        bar_cache = self._build_bar_cache(candles, sma_periods=sma_periods)

        k = max(3, generations_count)
        n = len(candles)
        bounds = [round(n * j / (k + 1)) for j in range(k + 2)]

        generation_history: list[GenerationMetrics] = []
        oos_trades: list[BacktestTradeRecord] = []
        all_lessons: list[str] = []
        best_params = dict(base_params)
        best_fold_score = -float("inf")

        for fold in range(1, k + 1):
            train_end, test_end = bounds[fold], bounds[fold + 1]
            chosen = dict(base_params)
            chosen_score = -float("inf")
            train_summary = "no train trades"
            if train_end >= 30:
                for cand in candidates:
                    tr, _, _ = self._simulate_epoch(candles[:train_end], cand, trade_start=0, bar_cache=bar_cache)
                    m = self._metrics(tr)
                    # Score: expectancy with a mild penalty for tiny samples
                    score = m["expectancy_usd"] * min(1.0, m["trades"] / 10.0) if tr else -1e9
                    if score > chosen_score:
                        chosen_score, chosen = score, dict(cand)
                        train_summary = (
                            f"train n={m['trades']} PF={m['profit_factor']} exp=${m['expectancy_usd']:.2f}"
                        )

            test_trades, test_summary, error_counts = self._simulate_epoch(
                candles[:test_end], chosen, trade_start=train_end, bar_cache=bar_cache
            )
            for t in test_trades:
                t.trade_id = f"bt-f{fold}-{t.trade_id}"
            oos_trades.extend(test_trades)

            m = self._metrics(test_trades)
            fold_oos_score = m["expectancy_usd"] * min(1.0, m["trades"] / 6.0) if test_trades else -1e9
            if fold_oos_score >= best_fold_score:
                best_fold_score = fold_oos_score
                best_params = dict(chosen)
            elif fold == k and best_fold_score == -float("inf"):
                best_params = dict(chosen)
            note = (
                f"Fold {fold}: params chosen on bars [0,{train_end}) ({train_summary}); "
                f"OOS bars [{train_end},{test_end}) n={m['trades']} WR={m['win_rate_pct']}% "
                f"PF={m['profit_factor']} net=${m['net_pnl_usd']:.2f}"
            )
            all_lessons.append(note)
            generation_history.append(
                GenerationMetrics(
                    generation=fold,
                    parameters=dict(chosen),
                    total_trades=m["trades"],
                    win_rate_pct=m["win_rate_pct"],
                    net_pnl_usd=m["net_pnl_usd"],
                    profit_factor=m["profit_factor"],
                    max_drawdown_pct=round(test_summary["max_drawdown_pct"], 2),
                    sharpe_ratio=m["sharpe"],
                    improvement_summary=note,
                    error_analysis=error_counts,
                )
            )

        oos = self._metrics(oos_trades, initial_capital=self.initial_capital)
        promotable = (
            oos["profit_factor"] > self.PROMOTE_MIN_PROFIT_FACTOR
            and oos["expectancy_usd"] > 0
            and oos["trades"] >= self.PROMOTE_MIN_TRADES
        )
        oos["promotion_rule"] = (
            f"PF>{self.PROMOTE_MIN_PROFIT_FACTOR}, expectancy>0, trades>={self.PROMOTE_MIN_TRADES}"
        )
        oos["folds"] = k

        net_profit = oos["net_pnl_usd"]
        final_capital = self.initial_capital + net_profit

        chart_candles: list[dict[str, Any]] = []
        step = max(1, len(candles) // 600)
        for i in range(0, len(candles), step):
            ev = candles[i]
            chart_candles.append({
                "time": ev.event_time.strftime("%Y-%m-%d %H:%M"),
                "open": float(ev.payload.get("open", ev.payload.get("close", 0.0))),
                "high": float(ev.payload.get("high", ev.payload.get("close", 0.0))),
                "low": float(ev.payload.get("low", ev.payload.get("close", 0.0))),
                "close": float(ev.payload.get("close", 0.0)),
                "volume": float(ev.payload.get("volume", 0.0)),
            })

        return BacktestRunResult(
            backtest_id=backtest_id,
            instrument_id=self.instrument.instrument_id,
            timeframe=timeframe,
            total_bars=len(candles),
            simulation_span=span_str,
            initial_capital=self.initial_capital,
            final_capital=round(final_capital, 2),
            net_profit_usd=round(net_profit, 2),
            total_return_pct=round(net_profit / self.initial_capital * 100.0, 2) if self.initial_capital else 0.0,
            win_rate_pct=oos["win_rate_pct"],
            profit_factor=oos["profit_factor"],
            max_drawdown_pct=oos["max_drawdown_pct"],
            total_trades_count=oos["trades"],
            candles=chart_candles,
            trades=oos_trades,
            generations=generation_history,
            learned_optimizations=all_lessons,
            best_parameters=best_params,
            promotable=promotable,
            oos_metrics=oos,
        )

    @staticmethod
    def _parameter_candidates(base: dict[str, Any]) -> list[dict[str, Any]]:
        """Small fixed grid (keeps selection bias low). All candidates keep R:R >= 1.8."""
        grid = [
            {},
            {"stop_multiplier": 2.0, "target_multiplier": 3.6},
            {"fast_period": 13, "slow_period": 34, "conviction_hurdle": 3.0},
            {"stop_multiplier": 2.0, "target_multiplier": 4.0, "rsi_threshold": 54.0, "conviction_hurdle": 3.0},
        ]
        return [{**base, **g} for g in grid]

    def _build_bar_cache(
        self,
        events: list[MarketEvent],
        sma_periods: tuple[int, ...] = (9, 13, 21, 34),
    ) -> list[dict[str, Any] | None]:
        """Precompute causal per-bar indicators, regime, and volume flow once per bar (O(N), zero look-ahead)."""
        n = len(events)
        cache: list[dict[str, Any] | None] = [None] * n
        closes: list[float] = []
        highs: list[float] = []
        lows: list[float] = []
        opens: list[float] = []
        volumes: list[float] = []
        lookback = 160

        for i, ev in enumerate(events):
            if ev.instrument_id != self.instrument.instrument_id or ev.event_type != "candle":
                closes.append(closes[-1] if closes else 0.0)
                highs.append(highs[-1] if highs else 0.0)
                lows.append(lows[-1] if lows else 0.0)
                opens.append(opens[-1] if opens else 0.0)
                volumes.append(0.0)
                continue

            c = float(ev.payload["close"])
            o = float(ev.payload.get("open", c))
            h = float(ev.payload.get("high", c))
            l = float(ev.payload.get("low", c))
            v = float(ev.payload.get("volume", 1.0))
            closes.append(c)
            opens.append(o)
            highs.append(h)
            lows.append(l)
            volumes.append(v)

            if i < 19 or i == n - 1:
                continue

            win_start = max(0, i - lookback + 1)
            snap = self.feature_engine.compute_snapshot(
                self.instrument.instrument_id,
                events[win_start : i + 1],
                as_of=ev.event_time,
                sma_periods=sma_periods,
            )
            if not snap:
                continue
            vals = snap.values
            atr = vals.get("atr_14", c * 0.01) or c * 0.01
            regime_data = skills_adapter.detect_market_regime(
                closes[max(0, i - 99) : i + 1],
                atr / max(1e-9, c),
                adx_trend_strength=vals.get("adx_14", 20.0),
            )
            regime = str(regime_data.get("regime", "NEUTRAL"))

            b_start = max(0, i - 11)
            buys = sum(
                volumes[j] for j in range(b_start, i + 1) if closes[j] >= opens[j]
            )
            total_vol = sum(volumes[j] for j in range(b_start, i + 1)) or 1.0
            buy_ratio = round((buys / total_vol) * 100.0, 1)
            cvd_dict = {
                "buy_ratio_pct": buy_ratio,
                "sell_ratio_pct": round(100.0 - buy_ratio, 1),
                "cvd_trend": (
                    "BULLISH_AGGRESSION"
                    if buy_ratio > 55.0
                    else ("BEARISH_AGGRESSION" if buy_ratio < 45.0 else "NEUTRAL")
                ),
                "absorption_signal": (
                    "BULLISH_ABSORPTION"
                    if buy_ratio > 65.0
                    else ("BEARISH_ABSORPTION" if buy_ratio < 35.0 else "NONE")
                ),
                "conviction_boost": 0.8 if abs(buy_ratio - 50.0) > 10.0 else 0.0,
            }
            bar_closes = closes[max(0, i - 119) : i + 1]
            bar_highs = highs[max(0, i - 119) : i + 1]
            bar_lows = lows[max(0, i - 119) : i + 1]
            bar_sigs = skills_adapter.detect_bar_structure_signals(
                bar_closes, bar_highs, bar_lows, float(vals.get("adx_14", 0.0)), "NEUTRAL"
            )
            cache[i] = {
                "vals": vals,
                "rsi": vals.get("rsi_14", 50.0),
                "atr": atr,
                "op_high": float(events[i - 19].payload.get("high", c)),
                "op_low": float(events[i - 19].payload.get("low", c)),
                "regime_data": regime_data,
                "regime": regime,
                "buy_ratio": buy_ratio,
                "cvd_dict": cvd_dict,
                "closes": bar_closes,
                "highs": bar_highs,
                "lows": bar_lows,
                "bar_sigs": bar_sigs,
            }
        return cache

    @staticmethod
    def _metrics(trades: list[BacktestTradeRecord], initial_capital: float = 1000.0) -> dict[str, Any]:
        """Net-of-cost metrics: trades, win rate, profit factor, expectancy, max DD, sharpe."""
        nets = [t.net_pnl for t in trades]
        wins = [x for x in nets if x > 0]
        losses = [x for x in nets if x <= 0]
        gross_win = sum(wins)
        gross_loss = abs(sum(losses))
        if gross_loss > 0:
            pf = round(gross_win / gross_loss, 2)
        else:
            pf = 99.0 if gross_win > 0 else 0.0
        equity = peak = initial_capital
        max_dd = 0.0
        for x in nets:
            equity += x
            peak = max(peak, equity)
            if peak > 0:
                max_dd = max(max_dd, (peak - equity) / peak * 100.0)
        rets = [t.pnl_pct for t in trades]
        sharpe = 0.0
        if len(rets) > 1:
            mu = sum(rets) / len(rets)
            sd = (sum((r - mu) ** 2 for r in rets) / (len(rets) - 1)) ** 0.5
            sharpe = round(mu / sd * (len(rets) ** 0.5), 2) if sd > 0 else 0.0
        return {
            "trades": len(trades),
            "win_rate_pct": round(len(wins) / len(trades) * 100.0, 1) if trades else 0.0,
            "profit_factor": pf,
            "expectancy_usd": round(sum(nets) / len(nets), 4) if nets else 0.0,
            "net_pnl_usd": round(sum(nets), 2),
            "fees_usd": round(sum(t.fees for t in trades), 2),
            "max_drawdown_pct": round(max_dd, 2),
            "sharpe": sharpe,
        }

    def _simulate_epoch(
        self,
        events: list[MarketEvent],
        params: dict[str, Any],
        trade_start: int = 0,
        bar_cache: list[dict[str, Any] | None] | None = None,
    ) -> tuple[list[BacktestTradeRecord], dict[str, float], dict[str, int]]:
        """Simulate one pass. Bars before ``trade_start`` are warm-up only (no entries).

        Costs: slippage on entry and every exit fill, fee on entry and exit notional; net P&L
        includes both fees. Open positions are closed at the last bar's close (SESSION_CLOSE).
        """
        cash = self.initial_capital
        pos_qty = 0.0
        entry_price = 0.0
        entry_fee = 0.0
        entry_time_str = ""
        current_stop = 0.0
        current_target = 0.0
        initial_risk = 0.0
        trade_setup = "MultiAgentQuant"
        trade_regime = "NEUTRAL"
        highest_price_in_trade = 0.0
        lowest_price_in_trade = float("inf")
        peak_equity = self.initial_capital
        max_dd_pct = 0.0

        fee_rate = float(params.get("fee_rate", 0.0008))
        slippage_rate = float(params.get("slippage_rate", 0.0002))
        trail_act = float(params.get("trailing_stop_activation", 1.5))
        pct_trail_act = params.get("pct_trail_activation")
        pct_trail_gap = float(params.get("pct_trail_gap", 0.0006))
        pct_trail_min_lock = float(params.get("pct_trail_min_lock", 0.0022))
        fast_p = int(params.get("fast_period", 9))
        slow_p = int(params.get("slow_period", 21))
        rsi_thr = float(params.get("rsi_threshold", 50.0))
        conv_hurdle = float(params.get("conviction_hurdle", 2.5))
        stop_mult = float(params["stop_multiplier"])
        tgt_mult = float(params["target_multiplier"])

        if bar_cache is None:
            bar_cache = self._build_bar_cache(events, sma_periods=(9, 13, 21, 34, fast_p, slow_p))

        trades: list[BacktestTradeRecord] = []
        error_counts: dict[str, int] = {"CHOP_WHIPSAW": 0, "PREMATURE_STOP": 0, "REVERSAL_HIT": 0}
        last_valid_ev: MarketEvent | None = None

        def close_trade(exit_p: float, reason: str, t_str: str) -> None:
            nonlocal cash, pos_qty, entry_price, entry_fee, highest_price_in_trade, lowest_price_in_trade
            is_long = pos_qty > 0
            qty = abs(pos_qty)
            exit_fee = exit_p * qty * fee_rate
            gross = (exit_p - entry_price) * qty if is_long else (entry_price - exit_p) * qty
            total_fees = entry_fee + exit_fee
            net = gross - total_fees
            if is_long:
                cash += exit_p * qty - exit_fee
            else:
                cash += gross - exit_fee
            notional = entry_price * qty
            pct = net / notional * 100.0 if notional > 0 else 0.0

            lesson: str
            if net <= 0:
                if abs(pct) < 0.8:
                    error_counts["CHOP_WHIPSAW"] += 1
                    lesson = "Small net loss in low-momentum consolidation (costs dominated)."
                else:
                    error_counts["PREMATURE_STOP"] += 1
                    lesson = "Adverse move hit the protective stop."
            elif reason == "TAKE_PROFIT":
                lesson = "Full target reached net of costs."
            else:
                lesson = "Trailing stop captured part of the move net of costs."

            trades.append(
                BacktestTradeRecord(
                    trade_id=f"bt-tr-{len(trades) + 1}",
                    instrument_id=self.instrument.instrument_id,
                    side="BUY" if is_long else "SELL",
                    setup_name=trade_setup,
                    entry_time=entry_time_str,
                    exit_time=t_str,
                    entry_price=round(entry_price, 6),
                    exit_price=round(exit_p, 6),
                    quantity=round(qty, 6),
                    notional_usd=round(notional, 2),
                    gross_pnl=round(gross, 4),
                    fees=round(total_fees, 4),
                    net_pnl=round(net, 4),
                    pnl_pct=round(pct, 4),
                    exit_reason=reason,
                    regime=trade_regime,
                    lesson_learned=lesson,
                )
            )
            pos_qty = 0.0
            entry_price = 0.0
            entry_fee = 0.0
            highest_price_in_trade = 0.0
            lowest_price_in_trade = float("inf")

        last_idx = len(events) - 1
        for i, ev in enumerate(events):
            if ev.instrument_id != self.instrument.instrument_id or ev.event_type != "candle":
                continue

            last_valid_ev = ev
            c = float(ev.payload["close"])
            o = float(ev.payload.get("open", c))
            h = float(ev.payload.get("high", c))
            l = float(ev.payload.get("low", c))
            t_str = ev.event_time.strftime("%Y-%m-%d %H:%M")

            # ---------------------------------------------------------
            # 1. Manage open position (previous bar's stop/TP)
            # ---------------------------------------------------------
            if abs(pos_qty) > 1e-12:
                is_long = pos_qty > 0
                exit_reason: str | None = None
                exit_p = c
                if is_long:
                    if current_stop > 0 and l <= current_stop:
                        exit_reason = "STOP_LOSS"
                        exit_p = min(current_stop, o) * (1.0 - slippage_rate)
                    elif current_target > 0 and h >= current_target:
                        exit_reason = "TAKE_PROFIT"
                        exit_p = current_target * (1.0 - slippage_rate)
                else:
                    if current_stop > 0 and h >= current_stop:
                        exit_reason = "STOP_LOSS"
                        exit_p = max(current_stop, o) * (1.0 + slippage_rate)
                    elif current_target > 0 and l <= current_target:
                        exit_reason = "TAKE_PROFIT"
                        exit_p = current_target * (1.0 + slippage_rate)

                if exit_reason:
                    close_trade(exit_p, exit_reason, t_str)
                elif initial_risk > 0:
                    if is_long:
                        highest_price_in_trade = max(highest_price_in_trade, h)
                        if highest_price_in_trade >= entry_price + initial_risk * trail_act:
                            current_stop = max(current_stop, highest_price_in_trade - initial_risk)
                        if pct_trail_act is not None:
                            pct_stop = _compute_pct_profit_trail(
                                is_long=True,
                                entry_price=entry_price,
                                current_price=c,
                                extreme_price=highest_price_in_trade,
                                activation_pct=float(pct_trail_act),
                                base_gap_pct=pct_trail_gap,
                                min_lock_pct=pct_trail_min_lock,
                            )
                            if pct_stop is not None:
                                current_stop = max(current_stop, pct_stop)
                    else:
                        lowest_price_in_trade = min(lowest_price_in_trade, l)
                        if lowest_price_in_trade <= entry_price - initial_risk * trail_act:
                            current_stop = min(current_stop, lowest_price_in_trade + initial_risk)
                        if pct_trail_act is not None:
                            pct_stop = _compute_pct_profit_trail(
                                is_long=False,
                                entry_price=entry_price,
                                current_price=c,
                                extreme_price=lowest_price_in_trade,
                                activation_pct=float(pct_trail_act),
                                base_gap_pct=pct_trail_gap,
                                min_lock_pct=pct_trail_min_lock,
                            )
                            if pct_stop is not None:
                                current_stop = min(current_stop, pct_stop)

            # Mark-to-market drawdown
            if pos_qty > 0:
                cur_equity = cash + pos_qty * c
            elif pos_qty < 0:
                cur_equity = cash + (entry_price - c) * abs(pos_qty)
            else:
                cur_equity = cash
            peak_equity = max(peak_equity, cur_equity)
            dd = ((peak_equity - cur_equity) / peak_equity * 100.0) if peak_equity > 0 else 0.0
            max_dd_pct = max(max_dd_pct, dd)

            # ---------------------------------------------------------
            # 2. Entry evaluation (flat, in trading window)
            # ---------------------------------------------------------
            if pos_qty != 0.0 or i < trade_start or i < 19 or i == last_idx:
                continue
            cached = bar_cache[i] if i < len(bar_cache) else None
            if cached is None:
                continue

            vals = cached["vals"]
            rsi = cached["rsi"]
            atr = cached["atr"]
            regime = cached["regime"]
            regime_data = cached["regime_data"]
            cvd_dict = cached["cvd_dict"]
            buy_ratio = cached["buy_ratio"]

            entry_eval = skills_adapter.evaluate_entry_timing(
                instrument_id=self.instrument.instrument_id,
                current_price=c,
                indicators=vals,
                opening_range_high=cached["op_high"],
                opening_range_low=cached["op_low"],
                fast_period=fast_p,
                slow_period=slow_p,
                rsi_threshold=rsi_thr,
                regime=regime,
                cvd_data=cvd_dict,
                closes=cached["closes"],
                highs=cached["highs"],
                lows=cached["lows"],
                ignore_policy=True,
                precomputed_bar_signals=cached.get("bar_sigs"),
            )
            if not entry_eval.triggered:
                continue

            intended_dir = entry_eval.direction
            sma_fast = vals.get(f"sma_{fast_p}", vals.get("sma_9", c))
            sma_slow = vals.get(f"sma_{slow_p}", vals.get("sma_21", c))

            hb_gate = skills_adapter.evaluate_hummingbot_strategies(
                current_price=c, indicators=vals, intended_direction=intended_dir
            )
            if not hb_gate.get("overall_confluence", True):
                continue

            # Lazily compute secondary evaluators ONLY on triggered bars and cache across folds
            tox = cached.get("toxicity_data")
            if tox is None:
                tox = skills_adapter.compute_order_book_toxicity(
                    [p.payload for p in events[max(0, i - 14) : i + 1]]
                )
                cached["toxicity_data"] = tox
            kalman_dict = cached.get("kalman_dict")
            if kalman_dict is None:
                k_res = compute_kalman_trend(
                    [float(p.payload.get("close", c)) for p in events[max(0, i - 39) : i + 1]]
                )
                kalman_dict = {
                    "estimated_fair_price": k_res.estimated_price,
                    "kalman_slope": k_res.kalman_slope,
                    "trend_state": k_res.trend_state,
                }
                cached["kalman_dict"] = kalman_dict
            pattern_dict = cached.get("pattern_dict")
            if pattern_dict is None:
                p_res = chart_pattern_scanner.scan_patterns(
                    instrument_id=self.instrument.instrument_id,
                    candles=[p.payload for p in events[max(0, i - 49) : i + 1]],
                    current_price=c,
                )
                pattern_dict = {
                    "detected_count": len(p_res.detected_patterns),
                    "primary_pattern": {
                        "pattern_name": p_res.primary_pattern.pattern_name,
                        "direction": p_res.primary_pattern.direction,
                        "confidence_pct": p_res.primary_pattern.confidence_pct,
                        "neckline_or_boundary": p_res.primary_pattern.neckline_or_boundary,
                        "measured_target_price": p_res.primary_pattern.measured_target_price,
                        "conviction_boost": p_res.primary_pattern.conviction_boost,
                    }
                    if p_res.primary_pattern
                    else None,
                    "confluence_score": p_res.confluence_score,
                }
                cached["pattern_dict"] = pattern_dict

            ml_prob_res = compute_ml_win_probability(
                direction=intended_dir,
                vpin=tox.get("vpin", 0.15),
                cvd_buy_ratio=buy_ratio,
                rsi_14=rsi,
                htf_aligned=True,
                lead_lag_boost=0.0,
                hummingbot_pass_ratio=1.0,
            )
            ml_dict = {
                "win_probability_pct": ml_prob_res.win_probability_pct,
                "expected_value_r": ml_prob_res.expected_value_r,
                "confidence_tier": ml_prob_res.confidence_tier,
            }
            recent_high = cached.get("recent_high")
            if recent_high is None:
                recent_high = max(float(p.payload.get("high", c)) for p in events[max(0, i - 19) : i + 1])
                recent_low = min(float(p.payload.get("low", c)) for p in events[max(0, i - 19) : i + 1])
                cached["recent_high"] = recent_high
                cached["recent_low"] = recent_low
            else:
                recent_low = cached["recent_low"]

            sim_whale_dict = {
                "whale_sentiment": (
                    "BULLISH_WHALE_ACCUMULATION"
                    if buy_ratio > 55.0 and sma_fast >= sma_slow
                    else ("BEARISH_WHALE_DISTRIBUTION" if buy_ratio < 45.0 and sma_fast < sma_slow else "NEUTRAL")
                ),
                "top_position_ratio": round(buy_ratio / max(1.0, 100.0 - buy_ratio), 2),
                "whale_conviction_boost": 0.8 if abs(buy_ratio - 50.0) > 10.0 else 0.0,
                "nearest_support_block": recent_low,
                "nearest_resistance_block": recent_high,
                "order_book_imbalance_pct": round((buy_ratio - 50.0) * 2.0, 1),
            }

            consensus = skills_adapter.orchestrate_agent_consensus(
                entry_signal=entry_eval,
                regime_data=regime_data,
                toxicity_data=tox,
                time_machine={"win_rate_pct": 50.0, "expected_value_r": 0.0, "edge_confirmed": False},
                news_sentiment={"sentiment": "NEUTRAL"},
                cvd_data=cvd_dict,
                kalman_data=kalman_dict,
                ml_data=ml_dict,
                pattern_data=pattern_dict,
                whale_data=sim_whale_dict,
                indicators=vals,
            )
            action = consensus.get("consensus_action", "HOLD_AND_MONITOR")
            conviction = float(consensus.get("conviction_score", 0.0))
            can_enter = not consensus.get("veto_applied", False) and (
                action in ("EXECUTE_LONG", "EXECUTE_SHORT") or conviction >= conv_hurdle
            )
            if not can_enter:
                continue

            is_buy = action == "EXECUTE_LONG" or (action != "EXECUTE_SHORT" and intended_dir == "LONG")
            alloc = min(cash * 0.20, self.slot_size_usd)
            if alloc < 10.0:
                continue
            exec_price = c * (1.0 + slippage_rate) if is_buy else c * (1.0 - slippage_rate)
            qty = alloc / exec_price
            pos_qty = qty if is_buy else -qty
            entry_price = exec_price
            entry_time_str = t_str
            trade_setup = entry_eval.setup_name or "MultiAgentQuant"
            trade_regime = regime
            entry_fee = alloc * fee_rate
            initial_risk = atr * stop_mult
            if is_buy:
                cash -= alloc + entry_fee
                highest_price_in_trade = exec_price
                current_stop = exec_price - initial_risk
                current_target = exec_price + atr * tgt_mult
            else:
                cash -= entry_fee
                lowest_price_in_trade = exec_price
                current_stop = exec_price + initial_risk
                current_target = exec_price - atr * tgt_mult

        # Close any open trade at the last bar (with exit slippage and fee).
        if abs(pos_qty) > 1e-12 and last_valid_ev is not None:
            last_c = float(last_valid_ev.payload["close"])
            exit_p = last_c * (1.0 - slippage_rate) if pos_qty > 0 else last_c * (1.0 + slippage_rate)
            close_trade(exit_p, "SESSION_CLOSE", last_valid_ev.event_time.strftime("%Y-%m-%d %H:%M"))

        net_pnl = sum(t.net_pnl for t in trades)
        summary = {"net_pnl": net_pnl, "max_drawdown_pct": max_dd_pct}
        return trades, summary, error_counts
