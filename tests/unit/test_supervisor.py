from datetime import UTC, datetime, timedelta
from pathlib import Path

from trading_platform.learning.supervisor import LiveLearningSupervisor, TradeOutcome


class Clock:
    def __init__(self) -> None:
        self.t = datetime(2026, 11, 13, 12, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.t


def make(tmp_path: Path) -> tuple[LiveLearningSupervisor, Clock]:
    clock = Clock()
    sup = LiveLearningSupervisor(tmp_path / "state.json", tmp_path / "events.jsonl", now_fn=clock)
    return sup, clock


_counter = iter(range(10**9))


def trade(r: float, setup: str = "S", inst: str = "BTC-USD", regime: str = "NEUTRAL") -> TradeOutcome:
    i = next(_counter)
    return TradeOutcome(f"t{i}", inst, "crypto", setup, regime, "LONG", r * 10, r, 0.5, 60, "x",
                        datetime(2026, 11, 13, tzinfo=UTC))


def feed(sup: LiveLearningSupervisor, rs: list[float], **kw: str) -> None:
    for r in rs:
        sup.record_trade(trade(r, **kw))


def test_idempotent(tmp_path: Path) -> None:
    sup, _ = make(tmp_path)
    t = trade(1.0)
    sup.record_trade(t)
    sup.record_trade(t)
    assert sup.snapshot()["stats"]["setup::S::NEUTRAL"]["n"] == 1


def test_exploration_then_full(tmp_path: Path) -> None:
    sup, _ = make(tmp_path)
    assert sup.evaluate_entry("S", "NEUTRAL", "BTC-USD", "LONG", "crypto").size_multiplier == 0.5
    feed(sup, [1.0, -0.5] * 4)
    assert sup.evaluate_entry("S", "NEUTRAL", "ETH-USD", "LONG", "crypto").size_multiplier == 1.0


def test_negative_expectancy_disable_probation_restore(tmp_path: Path) -> None:
    sup, clock = make(tmp_path)
    # never 3 losses in a row (that is the loss-streak cooldown, tested separately)
    feed(sup, [1.0, -1.0, -1.0] * 4)
    d = sup.evaluate_entry("S", "NEUTRAL", "ETH-USD", "LONG", "crypto")
    assert not d.allowed and "negative_expectancy" in d.reason
    assert "setup::S::NEUTRAL" in sup.snapshot()["disabled"]
    clock.t += timedelta(hours=6, minutes=1)
    d = sup.evaluate_entry("S", "NEUTRAL", "ETH-USD", "LONG", "crypto")
    assert d.allowed and d.size_multiplier == 0.35
    feed(sup, [1.0, -0.5] * 4, inst="SOL-USD")
    assert sup.state["gates"]["setup::S::NEUTRAL"]["status"] == "active"


def test_probation_failure_doubles_cooldown(tmp_path: Path) -> None:
    sup, clock = make(tmp_path)
    feed(sup, [1.0, -1.0, -1.0] * 4)
    clock.t += timedelta(hours=7)
    sup.evaluate_entry("S", "NEUTRAL", "X", "LONG", "crypto")
    feed(sup, [-1.0, 0.5] * 4, inst="SOL-USD")
    g = sup.state["gates"]["setup::S::NEUTRAL"]
    assert g["status"] == "disabled" and g["reason"] == "probation_failed"
    until = datetime.fromisoformat(g["until"])
    assert until - clock.t == timedelta(hours=12)


def test_drift_alarm(tmp_path: Path) -> None:
    sup, _ = make(tmp_path)
    feed(sup, [1.0] * 20 + [-1.0] * 3, setup="D")
    snap = sup.snapshot()
    assert "setup::D::NEUTRAL" in snap["drift_alarms"]
    assert snap["disabled"]["setup::D::NEUTRAL"]["reason"] == "drift_alarm"


def test_loss_streak_short_cooldown(tmp_path: Path) -> None:
    sup, clock = make(tmp_path)
    feed(sup, [-1.0] * 4, setup="L", inst="A")
    assert not sup.evaluate_entry("L", "NEUTRAL", "B", "LONG", "crypto").allowed
    clock.t += timedelta(minutes=31)
    assert sup.evaluate_entry("L", "NEUTRAL", "B", "LONG", "crypto").allowed


def test_strong_setup_boost_capped(tmp_path: Path) -> None:
    sup, _ = make(tmp_path)
    for i in range(30):
        feed(sup, [2.0, 1.0, -0.5][i % 3:i % 3 + 1], setup="G", inst=f"I{i}")
    d = sup.evaluate_entry("G", "NEUTRAL", "Z", "LONG", "crypto")
    assert 1.0 < d.size_multiplier <= 1.25


def test_portfolio_guard(tmp_path: Path) -> None:
    sup, clock = make(tmp_path)
    d = sup.portfolio_guard(9_500, 10_000, [], 500)
    assert d.allowed and d.size_multiplier == 0.5 and "daily_loss_limit" in d.reason  # advisory, never pauses
    longs = [{"instrument_id": f"I{i}", "direction": "LONG", "asset_class": "crypto"} for i in range(3)]
    d = sup.portfolio_guard(10_000, 10_000, longs, 500, direction="LONG", asset_class="crypto")
    assert d.reason == "max_same_class_direction"
    assert sup.portfolio_guard(10_000, 10_000, longs, 500, direction="LONG", asset_class="equity").allowed
    four = longs + [{"instrument_id": "E", "direction": "LONG", "asset_class": "equity"}]
    assert sup.portfolio_guard(10_000, 10_000, four, 500, direction="LONG", asset_class="fx").reason == "max_same_direction"
    assert sup.portfolio_guard(10_000, 10_000, four, 500, direction="SHORT", asset_class="fx").allowed
    d = sup.portfolio_guard(9_600, 10_000, [], 500)
    assert d.allowed and d.size_multiplier == 0.5
    for i in range(5):
        sup.record_trade(trade(-0.5, setup=f"P{i}", inst=f"J{i}"))
    d = sup.portfolio_guard(10_000, 10_000, [], 500)
    assert d.allowed and d.size_multiplier == 0.5 and "loss_streak" in d.reason
    clock.t += timedelta(minutes=46)
    assert sup.portfolio_guard(10_000, 10_000, [], 500).allowed


def test_portfolio_guard_max_drawdown_is_advisory(tmp_path: Path) -> None:
    sup, _ = make(tmp_path)
    sup.portfolio_guard(10_000, 10_000, [], 1e9)  # establish peak at 10_000
    # 8% drawdown: below a 10% cap, still allowed (soft size-cut only)
    d = sup.portfolio_guard(9_200, 9_200, [], 1e9, max_drawdown_percent=10.0)
    assert d.allowed
    # 11% drawdown: breaches a 10% cap -> hard block, independent of daily-loss/pause gates
    d = sup.portfolio_guard(8_900, 8_900, [], 1e9, max_drawdown_percent=10.0)
    assert d.allowed and d.size_multiplier == 0.5 and "max_drawdown_breached" in d.reason
    # no cap configured (None) -> never blocks on drawdown alone
    assert sup.portfolio_guard(5_000, 5_000, [], 1e9).allowed


def test_tuned_parameters_bounds(tmp_path: Path) -> None:
    sup, _ = make(tmp_path)
    for i in range(300):
        sup.record_trade(trade(-0.3 if i % 2 else 0.1, setup=f"T{i}", inst=f"K{i}"))
    p = sup.tuned_parameters()
    assert 58 <= p["min_conviction_percent"] <= 80 and p["min_conviction_percent"] > 65
    assert 1.8 <= p["reward_risk_target"] <= 3.0
    assert any(e["event"] == "params_tuned" for e in sup.recent_events(500))
    sup.portfolio_guard(5_000, 5_000, [], 1e9)  # peak was None -> peak 5000
    sup.portfolio_guard(4_000, 5_000, [], 1e9)  # 20% drawdown
    assert sup.tuned_parameters()["risk_per_trade_pct"] == 0.25


def test_tuning_rate_limited(tmp_path: Path) -> None:
    sup, _ = make(tmp_path)
    for i in range(54):
        sup.record_trade(trade(-0.3, setup=f"T{i}", inst=f"K{i}"))
    assert sup.tuned_parameters()["min_conviction_percent"] == 67.0


def test_persistence_roundtrip_and_corrupt(tmp_path: Path) -> None:
    sup, clock = make(tmp_path)
    feed(sup, [1.0, -1.0, -1.0, -1.0] * 3)
    sup2 = LiveLearningSupervisor(tmp_path / "state.json", tmp_path / "events.jsonl", now_fn=clock)
    assert not sup2.evaluate_entry("S", "NEUTRAL", "Q", "LONG", "crypto").allowed
    assert sup2.recent_events(5)
    (tmp_path / "state.json").write_text("{not json", encoding="utf-8")
    sup3 = LiveLearningSupervisor(tmp_path / "state.json", tmp_path / "events.jsonl", now_fn=clock)
    assert sup3.snapshot()["stats"] == {}


def test_pooled_setup_gate_catches_a_loser_spread_over_regimes(tmp_path: Path) -> None:
    """7 trades (6 losers) in each of two regimes: no single setup::regime key reaches the MIN_N_GATE
    trade gate, the pooled setup_all key does."""
    sup, clock = make(tmp_path)
    for i in range(7):
        sup.record_trade(trade(0.1 if i == 3 else -1.0, regime="BULLISH_TREND", inst=f"A{i}-USD"))
        # 16 min per step: each key's 30-minute loss-streak cooldown lapses (32 min between its trades),
        # while the whole run (~3.7h) stays inside the 6h disable cooldown of the pooled gate
        clock.t += timedelta(minutes=16)
        sup.record_trade(trade(0.1 if i == 5 else -1.0, regime="DAY_TRADE_MOMENTUM", inst=f"B{i}-USD"))
        clock.t += timedelta(minutes=16)
    snap = sup.snapshot()
    assert not any(v["reason"] == "negative_expectancy" for k, v in snap["disabled"].items() if k.startswith("setup::"))
    assert snap["disabled"]["setup_all::S"]["reason"] == "negative_expectancy"
    d = sup.evaluate_entry("S", "MEAN_REVERSION_RANGE", "NEW-USD", "LONG", "crypto")
    assert not d.allowed and "setup_all::S" in d.reason


def test_pooled_record_is_backfilled_from_existing_state(tmp_path: Path) -> None:
    sup, _ = make(tmp_path)
    for i in range(3):
        sup.record_trade(trade(-1.0, regime="BULLISH_TREND", inst=f"A{i}-USD"))
        sup.record_trade(trade(0.5, regime="NEUTRAL", inst=f"B{i}-USD"))
    for k in [k for k in sup.state["stats"] if k.startswith("setup_all::")]:
        del sup.state["stats"][k]  # state written before the pooled key existed
    sup._save()
    again = LiveLearningSupervisor(state_path=sup.state_path, events_path=sup.events_path)
    pooled = again.state["stats"]["setup_all::S"]
    assert pooled["n"] == 6 and pooled["wins"] == 3 and abs(pooled["sum_r"] + 1.5) < 1e-9


def test_swing_lane_can_skip_the_per_coin_gate(tmp_path: Path) -> None:
    sup = LiveLearningSupervisor(tmp_path / "state.json", tmp_path / "events.jsonl")
    sup._disable("instrument::BNB-USDT", "probation_failed", {})
    assert not sup.evaluate_entry("Intraday", "NEUTRAL", "BNB-USDT", "SHORT", "crypto").allowed
    assert sup.evaluate_entry("DailyTrend_MA10x50", "DAILY_TREND", "BNB-USDT", "SHORT", "crypto", check_instrument=False).allowed
    sup._disable("setup_all::DailyTrend_MA10x50", "probation_failed", {})  # the lane's own record still counts
    assert not sup.evaluate_entry("DailyTrend_MA10x50", "DAILY_TREND", "BNB-USDT", "SHORT", "crypto", check_instrument=False).allowed
