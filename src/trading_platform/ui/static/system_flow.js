/* ==========================================================================
   Macro Desk — Interactive Bot Architecture & Live Background Flow
   Visualizes every service, stage, gate, AI check, and daemon end-to-end.
   ========================================================================== */
(function () {
  'use strict';

  const sfState = {
    view: 'pipeline', // 'pipeline' | 'daemons'
    symbol: 'BTC-USDT',
    selectedNodeId: 'layer0_watchdog',
    loading: false,
    lastUpdated: null,
    timerId: null,
    telemetry: {
      live: null,
      system: null,
      autonomous: null,
      positions: null,
      providers: null,
      ai: null,
      analyze: null,
      errors: {},
    },
  };

  function esc(val) {
    return String(val ?? '')
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#39;');
  }

  function fmtNum(n, decimals = 2) {
    const v = Number(n);
    if (!Number.isFinite(v)) return '--';
    return v.toLocaleString(undefined, {
      minimumFractionDigits: decimals,
      maximumFractionDigits: decimals,
    });
  }

  function fmtAge(sec) {
    const v = Number(sec);
    if (!Number.isFinite(v)) return '--';
    if (v < 60) return `${v.toFixed(1)}s`;
    if (v < 3600) return `${(v / 60).toFixed(1)}m`;
    return `${(v / 3600).toFixed(1)}h`;
  }

  function statusLabel(state) {
    if (state === 'ok') return 'LIVE';
    if (state === 'warn') return 'DEGRADED';
    if (state === 'down') return 'DOWN';
    return 'IDLE';
  }

  function buildTelemetryHelpers(t) {
    const live = t.live || {};
    const sys = t.system || {};
    const auto = t.autonomous || {};
    const pos = t.positions || {};
    const prov = t.providers || {};
    const ai = t.ai || {};
    const an = t.analyze || {};

    const provEntries = Object.entries(prov);
    const connectedFeeds = provEntries.filter(([, p]) => p && p.is_connected).length;
    const healthyFeeds = provEntries.filter(([, p]) => p && p.status === 'healthy').length;
    const totalMsgs = provEntries.reduce((acc, [, p]) => acc + Number(p?.message_count || 0), 0);

    const models = Array.isArray(ai.models) ? ai.models : [];
    const enabledModels = models.filter((m) => m && m.enabled !== false);
    const okModels = enabledModels.filter((m) => m.state === 'AVAILABLE' || m.state === 'OK');
    const degradedModels = enabledModels.filter((m) => m.state === 'DEGRADED' || m.state === 'DOWN');
    const untestedModels = enabledModels.filter((m) => m.state === 'UNTESTED');

    const htf = an.htf_volume_profile || {};
    const entry = an.entry || {};
    const mac = an.multi_agent_consensus || {};
    const hb = an.hummingbot_confluence || {};
    const rc = an.risk_committee || {};
    const tox = an.order_book_toxicity || {};
    const cvd = an.cvd_analysis || {};
    const reg = an.market_regime || {};
    const ec = an.economic_calendar || {};
    const whale = an.whale_intelligence || {};
    const openPositions = Array.isArray(pos.positions) ? pos.positions : [];
    const recentLogs = Array.isArray(auto.recent_logs) ? auto.recent_logs : [];

    return {
      live, sys, auto, pos, prov, ai, an,
      provEntries, connectedFeeds, healthyFeeds, totalMsgs,
      models, enabledModels, okModels, degradedModels, untestedModels,
      htf, entry, mac, hb, rc, tox, cvd, reg, ec, whale,
      openPositions, recentLogs,
    };
  }

  function getLayers(d) {
    const sym = sfState.symbol;
    const killActive = Boolean(d.sys.kill_switch_active);
    const autoEnabled = Boolean(d.auto.enabled);
    const mtfDir = d.htf.mtf_bias_direction || d.mac.mtf_bias_direction || 'NEUTRAL';
    const mtfScore = d.htf.mtf_weighted_score ?? d.mac.mtf_weighted_score;
    const htfTarget = d.htf.mtf_target_price;
    const lastAutoLog = d.recentLogs[0];
    const targetInfo = d.auto.active_targets && d.auto.active_targets[sym];
    const lastReview = d.ai.review && Array.isArray(d.ai.review.last) ? d.ai.review.last[0] : null;

    return [
      {
        id: 'layer_infra',
        step: 'LAYER 1',
        title: 'Process Supervision, Health & Runtime Control',
        subtitle: 'Keeps uvicorn alive, monitors heartbeats, and enforces mode / kill-switch safety',
        connectorLabel: 'Market streams & historical candles prewarmed into memory',
        nodes: [
          {
            id: 'layer0_watchdog',
            badge: '1A',
            title: 'Process Watchdog',
            file: 'scripts/run_forever.py',
            status: d.live.ok ? 'ok' : d.telemetry_errors?.live ? 'down' : 'warn',
            metrics: [
              `Server probe: ${d.live.ok ? 'HTTP 200 OK' : 'Unreachable'}`,
              `Env: ${d.sys.environment || '--'} (${d.sys.trading_mode || '--'})`,
            ],
            role: 'OS-level self-healing launcher supervising uvicorn on 127.0.0.1:8000 with exponential restart backoff.',
            inputs: ['GET /api/v1/health/live every probe interval', 'Child PID exit status'],
            outputs: ['Auto-restarts server on hang/OOM/crash', 'Logs to data/watchdog.log & data/health_events.jsonl'],
            rules: 'Restarts only when /api/v1/health/live fails consecutively or autonomous heartbeat exceeds --autonomous-stall.',
            liveData: { ok: d.live.ok, status: d.live.status, env: d.sys.environment, mode: d.sys.trading_mode },
          },
          {
            id: 'layer0_health',
            badge: '1B',
            title: 'In-Process HealthService',
            file: 'src/trading_platform/api/health_service.py',
            status: d.live.ok && Number(d.live.autonomous_age_s ?? 0) < 30 ? 'ok' : 'warn',
            metrics: [
              `Monitor age: ${fmtAge(d.live.monitor_age_s)}`,
              `Scanner age: ${fmtAge(d.live.autonomous_age_s)}`,
            ],
            role: 'Watches every critical asyncio background daemon heartbeat inside FastAPI and restarts stalled loops automatically.',
            inputs: ['health_service.beat(...) from autonomous_daemon & trade_guardian', 'Feed adapter health hooks'],
            outputs: ['/api/v1/health/live telemetry', 'Per-task automatic Task restart on exception/stall'],
            rules: 'Critical tasks: autonomous_daemon, trade_guardian. Non-critical: ai_position_review, research_service, continuous_backtest.',
            liveData: { monitor_age_s: d.live.monitor_age_s, autonomous_age_s: d.live.autonomous_age_s, status: d.live.status },
          },
          {
            id: 'layer0_killswitch',
            badge: '1C',
            title: 'Control Plane & Kill Switch',
            file: 'src/trading_platform/api/server.py',
            status: killActive ? 'down' : 'ok',
            metrics: [
              `Kill switch: ${killActive ? 'ACTIVE' : 'DISARMED'}`,
              `Autopilot: ${autoEnabled ? 'ACTIVE' : 'PAUSED'} (${d.sys.live_enabled ? 'LIVE' : 'PAPER'})`,
            ],
            role: 'Persisted safety guard governing whether new entries run (Autopilot) and halting all execution when armed.',
            inputs: ['Operator toggles in UI / Settings', 'Risk limit breach escalations'],
            outputs: ['Global kill_switch.is_active() gate', 'Order blocking across autonomous & guardian loops'],
            rules: 'If Kill Switch is ACTIVE, both entries and guardian orders are halted. If Autopilot is PAUSED, Trade Guardian still manages open exits.',
            liveData: { kill_switch_active: killActive, reason: d.sys.kill_switch_reason, autopilot_enabled: autoEnabled, live_enabled: d.sys.live_enabled },
          },
        ],
      },
      {
        id: 'layer_feeds',
        step: 'LAYER 2',
        title: 'Market Data Ingestion & Microstructure Adapters',
        subtitle: 'Streams real-time quotes/orderbooks and computes CVD, VPIN toxicity, whales, liquidations & macro events',
        connectorLabel: 'Synchronized multi-timeframe candles (1m, 5m, 15m, 30m, 1h, 4h) + order flow context',
        nodes: [
          {
            id: 'layer1_ws_feeds',
            badge: '2A',
            title: 'Exchange WS & Yahoo Feeds',
            file: 'feed_manager + binance_ws.py',
            status: d.connectedFeeds > 0 ? (d.healthyFeeds === d.provEntries.length ? 'ok' : 'warn') : 'down',
            metrics: [
              `Feeds: ${d.connectedFeeds}/${d.provEntries.length || 0} connected`,
              `Messages: ${d.totalMsgs.toLocaleString()} total`,
            ],
            role: 'Streams real-time L1/L2 market data from Binance, Coinbase, Bybit & Yahoo Finance into _benchmark_market_prices and PaperVenueAdapter.',
            inputs: ['Live WebSocket ticks & REST OHLCV prewarm', 'Instrument universe (Crypto + Metals + FX)'],
            outputs: ['Live price callback -> venue_adapter.set_market_price', 'Multi-timeframe _timeframe_candle_cache'],
            rules: 'Tracks per-provider latency (p50/p95), disconnect counts, and heartbeat freshness.',
            liveData: Object.fromEntries(d.provEntries.slice(0, 6).map(([k, v]) => [k, `${v.status} (msgs:${v.message_count}, conn:${v.is_connected})`])),
          },
          {
            id: 'layer1_microstructure',
            badge: '2B',
            title: 'Order Flow, VPIN & CVD',
            file: 'cvd_adapter.py + order_book_toxicity.py',
            status: d.tox.toxicity_state === 'TOXIC' ? 'warn' : d.tox.toxicity_state ? 'ok' : 'idle',
            metrics: [
              `Regime: ${d.reg.regime || '--'} (${d.reg.bias || '--'})`,
              `VPIN/Tox: ${d.tox.toxicity_state || '--'} | CVD: ${d.cvd.cvd_trend || '--'}`,
            ],
            role: 'Measures Cumulative Volume Delta (CVD), Volume-Synchronized Probability of Informed Trading (VPIN), and L2 OBI depth imbalance.',
            inputs: [`L2 order book & trade tape for ${sym}`, 'Recent volume buckets'],
            outputs: ['toxicity_state & vpin score', 'cvd_trend, absorption_signal & buy/sell ratio %'],
            rules: 'High VPIN / toxic flow warns downstream risk sizing and can veto low-quality scalp entries.',
            liveData: { regime: d.reg.regime, bias: d.reg.bias, toxicity: d.tox.toxicity_state, vpin: d.tox.vpin, cvd_trend: d.cvd.cvd_trend, absorption: d.cvd.absorption_signal },
          },
          {
            id: 'layer1_intel',
            badge: '2C',
            title: 'Whales, Liquidations & Calendar Shield',
            file: 'whale_intelligence + liquidation_heatmap + economic_calendar_shield',
            status: d.ec.is_blackout_active ? 'down' : (d.whale.whale_sentiment || d.ec.blackout_reason) ? 'ok' : 'idle',
            metrics: [
              `Calendar: ${d.ec.is_blackout_active ? 'BLACKOUT ACTIVE' : `CLEAR (${d.ec.next_high_impact_event || 'none'})`}`,
              `Whales: ${d.whale.whale_sentiment || '--'} (L/S ${fmtNum(d.whale.top_position_ratio, 2)})`,
            ],
            role: 'Monitors whale accumulation, leverage liquidation magnets, funding/basis spreads, and upcoming high-impact FOMC/CPI calendar events.',
            inputs: ['Futures OI / funding rates', 'Economic calendar & whale scanner telemetry'],
            outputs: ['Whale L/S accumulation & order blocks', 'Macro / event blackout vetoes'],
            rules: 'High-impact macro events trigger blackout_active / veto_trade across downstream execution.',
            liveData: { calendar: d.ec, whale: d.whale, lead_lag_macro: d.an.lead_lag_macro, basis_arbitrage: d.an.basis_arbitrage },
          },
        ],
      },
      {
        id: 'layer_scout',
        step: 'LAYER 3',
        title: 'Stage 1: Fast Market Scout & 4-Timeframe Trend Engine',
        subtitle: 'Scans 27+ instruments continuously; extracts 15m/30m/1h/4h directional bias + scalp trigger',
        connectorLabel: 'Qualified setups + 4-TF target direction passed into full multi-agent pipeline',
        nodes: [
          {
            id: 'layer2_scanner',
            badge: '3A',
            title: 'Autonomous Universe Scanner',
            file: 'execute_autonomous_cycle (server.py)',
            status: killActive ? 'down' : autoEnabled ? 'ok' : 'warn',
            metrics: [
              `Loop: ${autoEnabled ? 'SCANNING (1s cycle)' : 'PAUSED'}`,
              `Latest event: ${lastAutoLog ? lastAutoLog.event : '--'}`,
            ],
            role: 'Asynchronous continuous scanner sweeping Metals & Crypto watchlists, throttling per-symbol analysis safely inside AUTONOMOUS_CYCLE_TIMEOUT_S.',
            inputs: ['Universe symbols', 'Live prices & candle cache'],
            outputs: ['Batch fast_scout_instrument triggers', 'Live audit log entries in /autonomous/status'],
            rules: 'If Autopilot is off or Kill Switch is armed, cycle skips new entries immediately while keeping telemetry alive.',
            liveData: { enabled: autoEnabled, last_event: lastAutoLog?.event, last_detail: lastAutoLog?.detail, target: targetInfo },
          },
          {
            id: 'layer2_htf',
            badge: '3B',
            title: '4-Timeframe HTF Engine (15m/30m/1h/4h)',
            file: 'data/adapters/htf_volume_profile.py',
            status: mtfDir !== 'NEUTRAL' ? 'ok' : 'warn',
            metrics: [
              `4-TF Bias: ${mtfDir} (${fmtNum(mtfScore, 2)})`,
              `Target: ${fmtNum(htfTarget, 2)} | POC: ${fmtNum(d.htf.poc_price, 2)}`,
            ],
            role: 'Computes directional alignment and volume profile levels across larger timeframes so short-term scalps ride the macro wave.',
            inputs: [`15m, 30m, 1h, 4h candles for ${sym}`],
            outputs: ['mtf_bias_direction (BULLISH/BEARISH/NEUTRAL)', 'mtf_target_price, POC, VAH, VAL'],
            rules: 'Exact weights: 4h (35%) + 1h (30%) + 30m (20%) + 15m (15%). Provides structural target aligned with larger timeframe momentum.',
            liveData: { '15m': d.htf.htf_15m_trend, '30m': d.htf.htf_30m_trend, '1h': d.htf.htf_1h_trend, '4h': d.htf.htf_4h_trend, mtf_bias: mtfDir, mtf_score: mtfScore, target: htfTarget },
          },
          {
            id: 'layer2_scout_entry',
            badge: '3C',
            title: 'Domain Scouts & Chart Signals',
            file: 'domain_agents.py + mtf_pattern_strategy.py',
            status: d.entry.triggered ? 'ok' : 'idle',
            metrics: [
              `Setup (${sym}): ${d.entry.triggered ? `${d.entry.direction} (${d.entry.setup})` : 'NO ENTRY'}`,
              `Reason: ${(d.entry.reason || 'Waiting for trigger').slice(0, 42)}`,
            ],
            role: 'MetalsCommodityScoutAgent & CryptoQuantScoutAgent evaluate ChartSignal BUY/SELL arrows, multi-TF patterns, and setup_policy rules.',
            inputs: ['Live 1m/5m price action', '4-TF bias from Layer 3B', 'data/setup_policy.json thresholds'],
            outputs: ['Triggered candidate setup (direction, setup tag, pattern score)'],
            rules: 'Both indicator BUY/SELL triggers and pattern breakouts are routed into Stage 2 consensus instead of firing blindly.',
            liveData: { triggered: d.entry.triggered, setup: d.entry.setup, direction: d.entry.direction, reason: d.entry.reason },
          },
        ],
      },
      {
        id: 'layer_swarm',
        step: 'LAYER 4',
        title: 'Stage 2: 13-Agent Swarm, Debate, Hummingbot & Risk Committee',
        subtitle: 'Deep multi-perspective confirmation pipeline scoring conviction, AI forecast & position sizing',
        connectorLabel: 'Weighted consensus, sizing multiplier, and trade plan sent to final approval gates',
        nodes: [
          {
            id: 'layer3_swarm13',
            badge: '4A',
            title: '13-Agent Orchestrator & Debate',
            file: 'agents/skills_adapter.py',
            status: !d.mac.consensus_action ? 'idle' : /(HOLD|VETO|WAIT)/i.test(d.mac.consensus_action) ? 'warn' : 'ok',
            metrics: [
              `Consensus: ${d.mac.consensus_action || '--'} (${fmtNum(d.mac.conviction_score, 2)}/5)`,
              `Votes: +${d.mac.bullish_votes ?? '--'} / -${d.mac.bearish_votes ?? '--'} (Veto:${d.mac.veto_votes ?? 0})`,
            ],
            role: 'Aggregates 13 specialized quantitative agents, Bull vs Bear Research Debate, and Kronos-small 30m price projection.',
            inputs: [`All Layer 2 & 3 intelligence for ${sym}`, 'Kronos-small 30m trajectory', 'Groq/LLM Bull vs Bear debate'],
            outputs: ['consensus_action, conviction_score (0..5), composite_score', 'bullish/bearish/veto vote breakdown'],
            rules: 'Multi-agent quorum must avoid veto flags and reach conviction thresholds aligned with setup policy.',
            liveData: { action: d.mac.consensus_action, conviction: d.mac.conviction_score, composite: d.mac.composite_score, swarm_votes: d.mac.swarm_votes, kronos: d.mac.kronos_prediction, debate: d.mac.research_debate },
          },
          {
            id: 'layer3_hummingbot',
            badge: '4B',
            title: 'Hummingbot 5-Strategy Confluence',
            file: 'analyze_skills_for_market (server.py)',
            status: d.hb.is_authorized ? 'ok' : d.hb.confluence_score_pct != null ? 'warn' : 'idle',
            metrics: [
              `Passed: ${d.hb.passed_strategies_count ?? '--'}/${d.hb.total_strategies_count ?? 5} strategies`,
              `Confluence: ${fmtNum(d.hb.confluence_score_pct, 1)}% (${d.hb.is_authorized ? 'AUTH' : 'WAIT'})`,
            ],
            role: 'Runs 5 independent algorithmic strategy voters (trend/mean-reversion/momentum/orderbook/volatility) for cross-confirmation.',
            inputs: ['1m/5m/15m OHLCV indicators', 'Order book imbalance & spread'],
            outputs: ['passed_strategies_count, confluence_score_pct', 'is_authorized boolean flag'],
            rules: 'Boosts conviction when algorithmic strategies agree with scout trigger & 4-TF trend direction.',
            liveData: { is_authorized: d.hb.is_authorized, score_pct: d.hb.confluence_score_pct, passed: d.hb.passed_strategies_count, total: d.hb.total_strategies_count },
          },
          {
            id: 'layer3_risk_committee',
            badge: '4C',
            title: '3-Persona Risk Committee & Barriers',
            file: 'server.py + Triple-Barrier Planner',
            status: d.rc.committee_authorized ? 'ok' : d.rc.winning_persona ? 'warn' : 'idle',
            metrics: [
              `Authorized: ${d.rc.committee_authorized ? 'YES' : 'NO'} (${d.rc.winning_persona || '--'})`,
              `Size: $${fmtNum(d.rc.recommended_usd, 2)} (x${fmtNum(d.rc.sizing_multiplier, 2)})`,
            ],
            role: 'Conservative, Balanced, and Aggressive personas vote on capital allocation, exposure limits, and ATR-based SL/TP/Time barriers.',
            inputs: ['Current equity & exposure from /positions', 'Volatility, VPIN toxicity & conviction score'],
            outputs: ['recommended_usd & sizing_multiplier', 'Stop-loss, take-profit & max hold barriers'],
            rules: 'Checks portfolio concentration caps, drawdown limits, and scales down size in elevated turbulence.',
            liveData: { authorized: d.rc.committee_authorized, persona: d.rc.winning_persona, recommended_usd: d.rc.recommended_usd, multiplier: d.rc.sizing_multiplier },
          },
        ],
      },
      {
        id: 'layer_gates',
        step: 'LAYER 5',
        title: 'Stage 3: Ranking, 4-TF Alignment Filter & Final AI Confidence Gate',
        subtitle: 'Filters counter-trend trades, applies historical learning policy, and asks AI models for >=60% confidence',
        connectorLabel: 'Approved order ticket -> Bracket execution with SL / TP / Chandelier trailing',
        nodes: [
          {
            id: 'layer4_htf_filter',
            badge: '5A',
            title: 'Ranking & 4-TF Counter-Trend Filter',
            file: '_ranking_key & HTF Gate (server.py)',
            status: d.mac.mtf_counter_trend ? 'warn' : 'ok',
            metrics: [
              `4-TF Alignment: ${d.mac.mtf_counter_trend ? 'COUNTER-TREND' : 'WITH TREND'}`,
              `Direction vs Bias: ${d.entry.direction || 'NONE'} vs ${mtfDir}`,
            ],
            role: 'Prioritizes Metals focus and With-4-TF setups; enforces strict rules whenever a short-timeframe signal opposes 15m/30m/1h/4h bias.',
            inputs: ['Candidate setups across universe', '4-TF weighted direction from Layer 3B'],
            outputs: ['Ranked execution queue', '0.5x counter-trend size haircut or strict block'],
            rules: 'Standard setups against 4-TF bias require >=4.5/5 conviction & 0.5x size (else skipped). ChartSignal_*/Pattern_* counter-trend entries pass to AI check at 0.5x size.',
            liveData: { counter_trend: d.mac.mtf_counter_trend, mtf_bias: mtfDir, mtf_score: mtfScore, setup: d.entry.setup },
          },
          {
            id: 'layer4_supervisor',
            badge: '5B',
            title: 'LiveLearningSupervisor Policy Gate',
            file: 'src/trading_platform/learning/supervisor.py',
            status: 'ok',
            metrics: [
              `Policy engine: ONLINE`,
              `Target sym tracked: ${targetInfo ? 'YES' : 'STANDBY'}`,
            ],
            role: 'Consults realized trade memory per setup type, regime, and asset class to suppress historically losing patterns and tune size.',
            inputs: ['Proposed setup tag & regime', 'TradeMemoryEngine historical winrate/expectancy'],
            outputs: ['Setup approval / block + dynamic policy adjustment'],
            rules: 'Adaptive learning prevents repeating unprofitable setup/regime combinations identified in settled ledger trades.',
            liveData: { active_target: targetInfo || 'No active candidate queued for this symbol' },
          },
          {
            id: 'layer4_ai_gate',
            badge: '5C',
            title: 'Final AI Confidence Gate (>=60%)',
            file: 'src/trading_platform/agents/ai_trade_gate.py',
            status: d.degradedModels.length === 0 && d.okModels.length > 0 ? 'ok' : (d.okModels.length > 0 || d.untestedModels.length > 0) ? 'warn' : 'down',
            metrics: [
              `AI Pool: ${d.ai.overall || '--'} (${d.okModels.length} ok, ${d.degradedModels.length} deg, ${d.untestedModels.length} unt)`,
              `Debate Judge: ${(d.mac.research_debate?.judge_verdict || 'STANDBY').slice(0, 38)}`,
            ],
            role: 'Mandatory last gate before capital is risked: asks enabled LLM models (Claude/Groq/OpenAI fallback) to audit full context & verify confidence.',
            inputs: ['Full Layer 1-5 bundle (price, 4-TF bias, swarm, indicators, R:R)', 'Active model pool from /api/v1/ai/status'],
            outputs: ['{ approve: bool, confidence_pct: int, rationale: str }'],
            rules: 'Trade executes ONLY when AI returns approve === true AND confidence_pct >= 60%. Failover routes around DEGRADED/DOWN models.',
            liveData: { overall: d.ai.overall, judge_verdict: d.mac.research_debate?.judge_verdict, judge_reason: d.mac.research_debate?.llm_judge_reason, models: d.models.map((m) => `${m.key}:${m.state} (ok:${m.ok}, fail:${m.fail})`) },
          },
        ],
      },
      {
        id: 'layer_exec',
        step: 'LAYER 6',
        title: 'Execution, Dual Exit Guardian & Continuous Learning',
        subtitle: 'Places paper/live bracket orders, trails stops every 2.5s, reviews open positions via AI, and learns from outcomes',
        connectorLabel: 'Closed trade outcomes & walk-forward backtests feed directly back into Layer 5B & setup_policy.json',
        nodes: [
          {
            id: 'layer5_exec',
            badge: '6A',
            title: 'OrderManager & Paper/Live Venue',
            file: 'OrderManager + PaperVenueAdapter',
            status: killActive ? 'down' : 'ok',
            metrics: [
              `Equity: $${fmtNum(d.pos.total_equity_usd, 2)} | Cash: $${fmtNum(d.pos.cash_usdt, 2)}`,
              `Open Pos: ${d.openPositions.length} | uPnL: $${fmtNum(d.pos.total_unrealized_pnl, 2)}`,
            ],
            role: 'Submits idempotent bracket orders with attached stop-loss and take-profit targets, updating SQLite/ledger positions & equity.',
            inputs: ['Approved AI-gated signal + Committee size & barriers'],
            outputs: ['Executed fill in /positions', 'Open bracket position tracked for Guardian'],
            rules: 'Enforces position sizing caps, exposure limits, and clean paper/live routing.',
            liveData: { equity_usd: d.pos.total_equity_usd, cash_usdt: d.pos.cash_usdt, exposure_usd: d.pos.total_exposure_usd, open_positions: d.openPositions.length, unrealized_pnl: d.pos.total_unrealized_pnl },
          },
          {
            id: 'layer5_guardian',
            badge: '6B',
            title: 'Trade Guardian (2.5s) & AI Position Advisor',
            file: 'execution/trade_guardian.py + chandelier_exit.py + position_advisor.py',
            status: d.openPositions.length > 0 ? 'ok' : 'idle',
            metrics: [
              `Guardian tick: 2.5s | AI Review: ${d.ai.review?.enabled ? 'ON' : 'OFF'}`,
              `Last review: ${lastReview ? `${lastReview.market} (${lastReview.action || 'HOLD'})` : 'None yet'}`,
            ],
            role: 'Dual exit protection: fast deterministic Chandelier ATR trailing + breakeven shifts every 2.5s, paired with periodic Claude + Kronos AI position reviews.',
            inputs: ['Live price ticks vs open entry/SL/TP', `AI Review interval (${d.ai.review?.interval_s || 180}s) + Kronos 30m`],
            outputs: ['Tightened stop-loss updates', 'Partial/full close orders on target or thesis invalidation'],
            rules: 'Guardian keeps managing open exits even when Autopilot is PAUSED (only full Kill Switch pauses guardian).',
            liveData: { open_count: d.openPositions.length, ai_review_enabled: d.ai.review?.enabled, ai_review_totals: d.ai.review?.totals, last_review: lastReview },
          },
          {
            id: 'layer5_learning',
            badge: '6C',
            title: 'TradeMemory & Continuous Research',
            file: 'TradeMemoryEngine + ResearchService + continuous_backtest',
            status: 'ok',
            metrics: [
              `Backtest/Research: SUPERVISED`,
              `Logs buffered: ${d.recentLogs.length} cycles`,
            ],
            role: 'Records realized win/loss attribution on close and runs periodic offline optimization & walk-forward backtesting to refine policies.',
            inputs: ['Closed trade telemetry & slippage', 'Historical multi-timeframe dataset'],
            outputs: ['Updated setup_policy.json', 'LiveLearningSupervisor empirical priors'],
            rules: 'Closes the feedback loop so strategy thresholds evolve empirically without manual intervention.',
            liveData: { recent_logs_count: d.recentLogs.length, sample_logs: d.recentLogs.slice(0, 3) },
          },
        ],
      },
    ];
  }

  function getDaemons(d) {
    const killActive = Boolean(d.sys.kill_switch_active);
    const autoEnabled = Boolean(d.auto.enabled);
    return [
      {
        id: 'daemon_watchdog',
        name: 'scripts/run_forever.py',
        title: 'OS Process Watchdog',
        cadence: 'Continuous HTTP Probe',
        critical: true,
        status: d.live.ok ? 'ok' : 'down',
        heartbeat: `Server /health/live: ${d.live.ok ? '200 OK' : 'FAILED'}`,
        detail: 'Launches uvicorn trading_platform.api.server:app and restarts the OS process tree with capped exponential backoff (up to 60s) if unresponsive or stalled.',
      },
      {
        id: 'daemon_health',
        name: 'health_service.monitor',
        title: 'In-Process HealthService',
        cadence: 'Background Monitor',
        critical: true,
        status: d.live.ok ? 'ok' : 'warn',
        heartbeat: `Monitor age: ${fmtAge(d.live.monitor_age_s)}`,
        detail: 'Tracks heartbeats for autonomous_daemon, trade_guardian, ai_position_review, research_service, and continuous_backtest, respawning dead tasks.',
      },
      {
        id: 'daemon_feeds',
        name: 'feed_manager',
        title: 'Live Exchange WebSocket Streams',
        cadence: 'Real-time Push',
        critical: true,
        status: d.connectedFeeds > 0 ? 'ok' : 'down',
        heartbeat: `${d.connectedFeeds}/${d.provEntries.length || 0} connected (${d.totalMsgs.toLocaleString()} msgs)`,
        detail: 'Maintains persistent WebSockets to Binance, Coinbase, Bybit & Yahoo Finance, feeding live ticks to venue_adapter and multi-timeframe candle caches.',
      },
      {
        id: 'daemon_autonomous',
        name: 'run_autonomous_daemon',
        title: 'High-Frequency Quantitative Scanner',
        cadence: 'Every 1.0s',
        critical: true,
        status: killActive ? 'down' : autoEnabled ? 'ok' : 'warn',
        heartbeat: `Scanner age: ${fmtAge(d.live.autonomous_age_s)} | Mode: ${autoEnabled ? 'ACTIVE' : 'PAUSED'}`,
        detail: 'Runs execute_autonomous_cycle(): 4-TF bias (15m/30m/1h/4h), Metals/Crypto scouts, 13-agent consensus, Hummingbot confluence, Risk Committee, and Final AI Confidence Gate.',
      },
      {
        id: 'daemon_guardian',
        name: 'run_trade_guardian_daemon',
        title: 'Trade Guardian Exit Engine',
        cadence: 'Every 2.5s',
        critical: true,
        status: killActive ? 'down' : d.openPositions.length > 0 ? 'ok' : 'idle',
        heartbeat: `Managing ${d.openPositions.length} open position(s)`,
        detail: 'Evaluates open positions on every 2.5s tick using ATR Chandelier trailing stops, breakeven ratchets, and hard barriers even when Autopilot is paused.',
      },
      {
        id: 'daemon_ai_review',
        name: 'run_ai_position_review_daemon',
        title: 'AI Position Review (Claude + Kronos)',
        cadence: `Check every 15.0s / Review ${d.ai.review?.interval_s || 180}s`,
        critical: false,
        status: d.ai.review?.enabled ? (d.okModels.length > 0 ? 'ok' : 'warn') : 'idle',
        heartbeat: `Enabled: ${d.ai.review?.enabled ? 'YES' : 'NO'} | Errors: ${d.ai.review?.errors ?? 0}`,
        detail: 'Queries Claude/Groq + Kronos 30m forecast per open trade to validate whether to HOLD, tighten stops, or exit early when market regime shifts.',
      },
      {
        id: 'daemon_research',
        name: 'research_service.background_loop',
        title: 'Continuous Research Service',
        cadence: 'Periodic Async Loop',
        critical: false,
        status: 'ok',
        heartbeat: 'Non-critical supervised daemon',
        detail: 'Runs macro/strategy research sweeps in the background without blocking execution latency.',
      },
      {
        id: 'daemon_backtest',
        name: 'run_continuous_backtest_daemon',
        title: 'Continuous Walk-Forward Backtester',
        cadence: 'Supervised Loop (1800s timeout)',
        critical: false,
        status: 'ok',
        heartbeat: 'Non-critical supervised daemon',
        detail: 'Continuously tests candidate policies against recent market history and updates empirical setup statistics.',
      },
    ];
  }

  function findNodeById(layers, nodeId) {
    for (const layer of layers) {
      for (const node of layer.nodes) {
        if (node.id === nodeId) return { layer, node };
      }
    }
    return { layer: layers[0], node: layers[0].nodes[0] };
  }

  function renderTraceBanner(d) {
    const sym = sfState.symbol;
    const price = d.an.current_price ?? d.htf.poc_price;
    const mtfDir = d.htf.mtf_bias_direction || d.mac.mtf_bias_direction || 'NEUTRAL';
    const setupText = d.entry.triggered ? `${d.entry.direction} (${d.entry.setup})` : 'Waiting';
    const macText = d.mac.consensus_action ? `${d.mac.consensus_action} (${fmtNum(d.mac.conviction_score, 2)}/5)` : '--';
    const macWait = /(HOLD|VETO|WAIT)/i.test(d.mac.consensus_action || '');
    const gatePass = Boolean(
      d.entry.triggered &&
      !macWait &&
      d.rc.committee_authorized &&
      (d.okModels.length > 0 || d.untestedModels.length > 0) &&
      !d.sys.kill_switch_active
    );

    const aiCls = d.okModels.length > 0 ? 'ok' : d.untestedModels.length > 0 ? 'warn' : 'down';

    const pills = [
      { label: `1. Price (${sym})`, val: price ? `$${fmtNum(price, 2)}` : '--', cls: price ? 'ok' : 'idle' },
      { label: '2. 4-TF Target Bias', val: `${mtfDir} (${fmtNum(d.htf.mtf_weighted_score, 2)})`, cls: mtfDir === 'NEUTRAL' ? 'warn' : 'ok' },
      { label: '3. Scout Trigger', val: setupText, cls: d.entry.triggered ? 'ok' : 'idle' },
      { label: '4. 13-Agent Swarm', val: macText, cls: !d.mac.consensus_action ? 'idle' : macWait ? 'warn' : 'ok' },
      { label: '5. Risk Committee', val: d.rc.committee_authorized ? `PASS ($${fmtNum(d.rc.recommended_usd, 0)})` : 'HOLD', cls: d.rc.committee_authorized ? 'ok' : 'warn' },
      { label: '6. AI Gate (>=60%)', val: `${d.okModels.length}/${d.enabledModels.length} ready`, cls: aiCls },
      { label: '7. Verdict', val: d.sys.kill_switch_active ? 'KILL SWITCH' : gatePass ? 'READY TO EXECUTE' : 'STANDBY / GATED', cls: d.sys.kill_switch_active ? 'down' : gatePass ? 'ok' : 'idle' },
    ];

    return `
      <div class="sf-trace-strip">
        <div class="sf-trace-title">Live Trace Funnel for <strong>${esc(sym)}</strong></div>
        <div class="sf-trace-steps">
          ${pills
            .map(
              (p, idx) => `
              <div class="sf-trace-step sf-trace-${p.cls}">
                <span class="sf-trace-k">${esc(p.label)}</span>
                <span class="sf-trace-v">${esc(p.val)}</span>
              </div>
              ${idx < pills.length - 1 ? '<span class="sf-trace-arrow" aria-hidden="true">&#8594;</span>' : ''}
            `
            )
            .join('')}
        </div>
      </div>
    `;
  }

  function renderFlowConnector(label, stepIdx) {
    return `
      <div class="sf-connector" aria-hidden="true">
        <svg class="sf-connector-svg" viewBox="0 0 24 28" width="24" height="28">
          <defs>
            <marker id="sf-arrow-${stepIdx}" markerWidth="6" markerHeight="6" refX="3" refY="3" orient="auto">
              <path d="M0,0 L6,3 L0,6 Z" fill="#c9a45c"></path>
            </marker>
          </defs>
          <line x1="12" y1="2" x2="12" y2="21" stroke="#c9a45c" stroke-width="2" stroke-dasharray="4 3" marker-end="url(#sf-arrow-${stepIdx})"></line>
        </svg>
        <span class="sf-connector-label">${esc(label)}</span>
      </div>
    `;
  }

  function renderPipelineView(d) {
    const layers = getLayers(d);
    const blocks = layers
      .map((layer, idx) => {
        const cardsHtml = layer.nodes
          .map((node, nodeIdx) => {
            const isSelected = sfState.selectedNodeId === node.id;
            return `
              <button type="button" class="sf-node ${isSelected ? 'selected' : ''}" data-sf-node="${esc(node.id)}">
                <div class="sf-node-top">
                  <span class="sf-node-badge">${esc(node.badge)}</span>
                  <span class="sf-node-title">${esc(node.title)}</span>
                  <span class="sf-status-pill sf-st-${esc(node.status)}">
                    <span class="sf-status-dot sf-dot-${esc(node.status)}"></span>
                    ${esc(statusLabel(node.status))}
                  </span>
                </div>
                <div class="sf-node-file">${esc(node.file)}</div>
                <div class="sf-node-metrics">
                  ${node.metrics.map((m) => `<div class="sf-node-metric">${esc(m)}</div>`).join('')}
                </div>
                ${nodeIdx < layer.nodes.length - 1 ? '<span class="sf-h-arrow" aria-hidden="true">&#8594;</span>' : ''}
              </button>
            `;
          })
          .join('');

        return `
          <div class="sf-layer">
            <div class="sf-layer-head">
              <div>
                <span class="sf-layer-step">${esc(layer.step)}</span>
                <strong class="sf-layer-title">${esc(layer.title)}</strong>
              </div>
              <span class="sf-layer-sub">${esc(layer.subtitle)}</span>
            </div>
            <div class="sf-grid">${cardsHtml}</div>
          </div>
          ${idx < layers.length - 1 ? renderFlowConnector(layer.connectorLabel, idx) : ''}
        `;
      })
      .join('');

    return renderTraceBanner(d) + blocks;
  }

  function renderDaemonsView(d) {
    const daemons = getDaemons(d);
    return `
      <div class="sf-daemon-banner">
        <strong>Two-Tier Self-Healing Supervision:</strong> External OS watchdog (<code>scripts/run_forever.py</code>) restarts crashed or frozen processes, while in-process <code>HealthService</code> restarts individual async loops cleanly without losing open positions.
      </div>
      <div class="sf-daemon-grid">
        ${daemons
          .map(
            (dm) => `
          <div class="sf-daemon-card">
            <div class="sf-node-top">
              <span class="sf-node-badge">${dm.critical ? 'CRIT' : 'BG'}</span>
              <span class="sf-node-title">${esc(dm.title)}</span>
              <span class="sf-status-pill sf-st-${esc(dm.status)}">
                <span class="sf-status-dot sf-dot-${esc(dm.status)}"></span>
                ${esc(statusLabel(dm.status))}
              </span>
            </div>
            <div class="sf-node-file">${esc(dm.name)} &bull; ${esc(dm.cadence)}</div>
            <div class="sf-daemon-hb">${esc(dm.heartbeat)}</div>
            <p class="sf-daemon-desc">${esc(dm.detail)}</p>
          </div>
        `
          )
          .join('')}
      </div>
    `;
  }

  function renderInspector(d) {
    const inspector = document.getElementById('sf-inspector');
    if (!inspector) return;
    const layers = getLayers(d);
    const { layer, node } = findNodeById(layers, sfState.selectedNodeId);

    inspector.innerHTML = `
      <div class="sf-insp-head">
        <div>
          <div class="sf-insp-eyebrow">${esc(layer.step)} &bull; ${esc(node.badge)}</div>
          <h3 class="sf-insp-title">${esc(node.title)}</h3>
        </div>
        <span class="sf-status-pill sf-st-${esc(node.status)}">
          <span class="sf-status-dot sf-dot-${esc(node.status)}"></span>
          ${esc(statusLabel(node.status))}
        </span>
      </div>
      <div class="sf-insp-file">${esc(node.file)}</div>
      <p class="sf-insp-role">${esc(node.role)}</p>

      <div class="sf-insp-sec">
        <div class="sf-insp-label">Inputs</div>
        <ul>${node.inputs.map((i) => `<li>${esc(i)}</li>`).join('')}</ul>
      </div>
      <div class="sf-insp-sec">
        <div class="sf-insp-label">Outputs</div>
        <ul>${node.outputs.map((o) => `<li>${esc(o)}</li>`).join('')}</ul>
      </div>
      <div class="sf-insp-sec">
        <div class="sf-insp-label">Decision Rules</div>
        <div class="sf-insp-rule">${esc(node.rules)}</div>
      </div>
      <div class="sf-insp-sec">
        <div class="sf-insp-label">Live Telemetry (${esc(sfState.symbol)})</div>
        <pre class="sf-insp-json">${esc(JSON.stringify(node.liveData, null, 2))}</pre>
      </div>
    `;
  }

  function updateKpis(d) {
    const overallBadge = document.getElementById('sf-overall-badge');
    const healthEl = document.getElementById('sf-kpi-health');
    const healthSub = document.getElementById('sf-kpi-health-sub');
    const feedsEl = document.getElementById('sf-kpi-feeds');
    const feedsSub = document.getElementById('sf-kpi-feeds-sub');
    const htfEl = document.getElementById('sf-kpi-htf');
    const htfSub = document.getElementById('sf-kpi-htf-sub');
    const aiEl = document.getElementById('sf-kpi-ai');
    const aiSub = document.getElementById('sf-kpi-ai-sub');
    const execEl = document.getElementById('sf-kpi-exec');
    const execSub = document.getElementById('sf-kpi-exec-sub');
    const updatedEl = document.getElementById('sf-last-updated');

    if (overallBadge) {
      const ok = Boolean(d.live.ok) && !d.sys.kill_switch_active;
      overallBadge.textContent = d.sys.kill_switch_active ? 'KILL SWITCH ACTIVE' : d.live.ok ? 'PIPELINE HEALTHY' : 'DEGRADED';
      overallBadge.className = 'badge-status ' + (d.sys.kill_switch_active ? 'badge-rejected' : ok ? 'badge-approved' : 'badge-pending');
    }

    if (healthEl) healthEl.textContent = d.live.ok ? 'ONLINE' : 'STALLED';
    if (healthSub) healthSub.textContent = `Scanner: ${fmtAge(d.live.autonomous_age_s)} | Monitor: ${fmtAge(d.live.monitor_age_s)}`;

    if (feedsEl) feedsEl.textContent = `${d.connectedFeeds}/${d.provEntries.length || 0}`;
    if (feedsSub) feedsSub.textContent = `${d.healthyFeeds} healthy | ${d.totalMsgs.toLocaleString()} msgs`;

    const mtfDir = d.htf.mtf_bias_direction || d.mac.mtf_bias_direction || 'NEUTRAL';
    if (htfEl) htfEl.textContent = mtfDir;
    if (htfSub) htfSub.textContent = `${sfState.symbol} score ${fmtNum(d.htf.mtf_weighted_score, 2)} -> ${fmtNum(d.htf.mtf_target_price, 2)}`;

    if (aiEl) aiEl.textContent = `${d.okModels.length}/${d.enabledModels.length}`;
    if (aiSub) aiSub.textContent = `${d.ai.overall || '--'} | ${d.degradedModels.length} degraded`;

    if (execEl) execEl.textContent = `${d.openPositions.length} Open`;
    if (execSub) execSub.textContent = `Autopilot ${d.auto.enabled ? 'ACTIVE' : 'PAUSED'} | Eq $${fmtNum(d.pos.total_equity_usd, 0)}`;

    if (updatedEl && sfState.lastUpdated) {
      updatedEl.textContent = `Last traced: ${sfState.lastUpdated}`;
    }
  }

  function renderAll() {
    const d = buildTelemetryHelpers(sfState.telemetry);
    d.telemetry_errors = sfState.telemetry.errors;
    updateKpis(d);

    const host = document.getElementById('sf-diagram-host');
    if (host) {
      host.innerHTML = sfState.view === 'daemons' ? renderDaemonsView(d) : renderPipelineView(d);
      host.querySelectorAll('[data-sf-node]').forEach((btn) => {
        btn.addEventListener('click', () => {
          sfState.selectedNodeId = btn.getAttribute('data-sf-node');
          host.querySelectorAll('[data-sf-node]').forEach((b) => b.classList.remove('selected'));
          btn.classList.add('selected');
          renderInspector(d);
        });
      });
    }
    renderInspector(d);
  }

  async function fetchJsonSafe(url, key) {
    try {
      const resp = await fetch(url, { cache: 'no-store' });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      sfState.telemetry.errors[key] = null;
      return await resp.json();
    } catch (err) {
      sfState.telemetry.errors[key] = err.message || String(err);
      return null;
    }
  }

  async function refreshSystemFlow() {
    if (sfState.loading) return;
    sfState.loading = true;
    const btn = document.getElementById('sf-refresh-btn');
    if (btn) btn.textContent = 'Tracing...';

    const sym = encodeURIComponent(sfState.symbol);
    const [live, system, autonomous, positions, providers, ai, analyze] = await Promise.all([
      fetchJsonSafe('/api/v1/health/live', 'live'),
      fetchJsonSafe('/system/status', 'system'),
      fetchJsonSafe('/autonomous/status', 'autonomous'),
      fetchJsonSafe('/positions', 'positions'),
      fetchJsonSafe('/api/v1/providers/health', 'providers'),
      fetchJsonSafe('/api/v1/ai/status', 'ai'),
      fetchJsonSafe(`/skills/analyze?instrument_id=${sym}`, 'analyze'),
    ]);

    if (live) sfState.telemetry.live = live;
    if (system) sfState.telemetry.system = system;
    if (autonomous) sfState.telemetry.autonomous = autonomous;
    if (positions) sfState.telemetry.positions = positions;
    if (providers) sfState.telemetry.providers = providers;
    if (ai) sfState.telemetry.ai = ai;
    if (analyze) sfState.telemetry.analyze = analyze;

    sfState.lastUpdated = new Date().toISOString().slice(11, 19) + ' UTC';
    sfState.loading = false;
    if (btn) btn.textContent = 'Trace live now';

    renderAll();
  }

  function setupSystemFlowUi() {
    const symSel = document.getElementById('sf-trace-symbol');
    if (symSel) {
      sfState.symbol = symSel.value || 'BTC-USDT';
      symSel.addEventListener('change', () => {
        sfState.symbol = symSel.value;
        refreshSystemFlow();
      });
    }

    const refreshBtn = document.getElementById('sf-refresh-btn');
    if (refreshBtn) {
      refreshBtn.addEventListener('click', () => refreshSystemFlow());
    }

    document.querySelectorAll('[data-sf-view]').forEach((pill) => {
      pill.addEventListener('click', () => {
        document.querySelectorAll('[data-sf-view]').forEach((p) => p.classList.remove('active'));
        pill.classList.add('active');
        sfState.view = pill.getAttribute('data-sf-view') || 'pipeline';
        renderAll();
      });
    });

    const autoChk = document.getElementById('sf-auto-refresh');
    if (sfState.timerId) clearInterval(sfState.timerId);
    sfState.timerId = setInterval(() => {
      const viewEl = document.getElementById('view-architecture');
      const isVisible = viewEl && viewEl.classList.contains('active');
      const autoOn = !autoChk || autoChk.checked;
      if (isVisible && autoOn) {
        refreshSystemFlow();
      }
    }, 10000);

    // Initial offline/placeholder render so DOM is never empty before first fetch completes
    renderAll();
  }

  window.refreshSystemFlow = refreshSystemFlow;

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', setupSystemFlowUi);
  } else {
    setupSystemFlowUi();
  }
})();
