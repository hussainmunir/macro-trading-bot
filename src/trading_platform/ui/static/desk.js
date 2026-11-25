/* AI Desk: one-screen operator view built on the existing bot API (no new backend state). */
(function () {
  'use strict';
  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const get = async (u) => { const r = await fetch(u); if (!r.ok) throw new Error(u + ' ' + r.status); return r.json(); };
  const post = async (u, b) => { const r = await fetch(u, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(b || {}) }); if (!r.ok) throw new Error(u + ' ' + r.status); return r.json(); };
  const money = (v) => (v >= 0 ? '+$' : '-$') + Math.abs(v).toFixed(2);
  const px = (p) => (p == null ? '--' : p >= 1000 ? p.toFixed(2) : p >= 1 ? p.toFixed(3) : p.toFixed(5));
  const cls = (v) => (v > 0 ? 'up' : v < 0 ? 'down' : '');
  const S = { pos: null, auto: null, trades: null, health: null, news: [], cfg: null, sys: null, sup: null, inst: [], equity: [], events: [] };

  // ---------------------------------------------------------------- agents
  const AGENTS = [
    { k: 'chief', n: 'CHIEF', role: 'writes the call', c: '#9aa5ff' },
    { k: 'scan', n: 'SCAN', role: 'finds the setups', c: '#ff6b81' },
    { k: 'vet', n: 'VET', role: 'asks the AI yes or no', c: '#e07ad0' },
    { k: 'social', n: 'SOCIAL', role: 'reads the news mood', c: '#3fbf8a' },
    { k: 'size', n: 'SIZE', role: 'sizes every ticket', c: '#5aa9e6' },
    { k: 'fills', n: 'FILLS', role: 'places the orders', c: '#e2b04a' },
    { k: 'risk', n: 'RISK', role: 'can always say no', c: '#ff9a4d' },
    { k: 'crawler', n: 'CRAWLER', role: 'reads the headlines', c: '#b07cff' },
    { k: 'whale', n: 'WHALE', role: 'tracks smart money', c: '#4dd0e1' },
  ];
  const EV_AGENT = {
    SWARM_SCAN_COMPLETE: 'scan', AI_TRADE_VETO: 'vet', AI_TRADE_APPROVED: 'vet', AI_GATE_FALLBACK: 'vet',
    AUTO_ORDER_EXECUTED: 'fills', AUTO_EXIT_TRIGGERED: 'fills', SWING_ENTRY: 'fills', AUTO_ORDER_REFUSED: 'risk',
    SUPERVISOR_SETUP_BLOCK: 'risk', SUPERVISOR_PORTFOLIO_BLOCK: 'risk', SWING_STOP_RATCHET: 'chief',
    STRATEGY_AUTO_PROMOTED: 'chief', AUTONOMOUS_ENGINE_ACTIVE: 'chief', AUTONOMOUS_ENGINE_PAUSED: 'chief',
  };
  const lastEv = (agent, names) => S.events.find((e) => (names ? names.includes(e.event) : EV_AGENT[e.event] === agent || (e.event || '').startsWith('TRAILING_STOP') && agent === 'chief'));
  const ageSec = (e) => { if (!e || !e.time) return 9e9; const [h, m, s] = e.time.split(':').map(Number); const n = new Date(); const t = Date.UTC(n.getUTCFullYear(), n.getUTCMonth(), n.getUTCDate(), h, m, s); return Math.abs(Date.now() - t) / 1000; };

  const BULL = /(surge|rally|gain|rise|jump|soar|bull|record high|beat|upgrade|rebound|climb)/i;
  const BEAR = /(fall|drop|slump|plunge|bear|crash|sell-?off|downgrade|slip|decline|fear|loss|lag)/i;
  function mood() {
    let b = 0, r = 0, n = 0;
    S.news.slice(0, 40).forEach((a) => { const t = a.title || ''; const bu = BULL.test(t), be = BEAR.test(t); if (bu && !be) b++; else if (be && !bu) r++; else n++; });
    return { b, r, n, score: Math.round(((b - r) / Math.max(1, b + r + n)) * 100), total: b + r + n };
  }

  const ST_ON = new Set(['DONE', 'YES', 'FILLED', 'EXIT', 'TRADE', 'SIZED', 'WATCH', 'ACTIVE']);
  function agentState() {
    const R = S.rep || {}, cfg = S.cfg || {}, sys = S.sys || {}, a = S.auto || {}, p = S.pos || {};
    const open = (p.positions || []).length, killed = !!sys.kill_switch_active;
    const out = {};
    AGENTS.forEach((ag) => {
      const r = R[ag.k];
      if (!r) { out[ag.k] = { on: false, st: 'IDLE', msg: 'Waiting for the desk', score: null, age: null }; return; }
      const fresh = (r.age_s ?? 9e9) < (ag.k === 'social' || ag.k === 'crawler' || ag.k === 'whale' ? 120 : 300);
      out[ag.k] = { on: fresh && ST_ON.has(r.status), st: r.status, msg: r.message, score: r.score, age: r.age_s, every: r.interval_s,
        warn: ['VETO', 'BLOCKED', 'PASS'].includes(r.status), bad: ['REFUSED'].includes(r.status) };
    });
    // live standing state overrides stale event reports for the controls the operator can flip
    out.chief.on = !!a.enabled && out.chief.on; if (!a.enabled) { out.chief.st = 'PAUSED'; out.chief.msg = 'Autopilot paused: nothing will trade'; out.chief.bad = true; out.chief.score = null; }
    if (killed) { out.risk.st = 'KILL SWITCH'; out.risk.bad = true; out.risk.on = false; out.risk.msg = sys.kill_switch_reason || 'Kill switch engaged'; }
    out.fills.st = open ? `${open} OPEN` : out.fills.st;
    return out;
  }

  function renderAgents() {
    const st = agentState();
    $('#agents').innerHTML = AGENTS.map((a) => {
      const s = st[a.k];
      return `<div class="agent ${s.on ? 'on' : ''} ${s.warn ? 'warn' : ''} ${s.bad ? 'bad' : ''}" style="--c:${a.c}">
        <h4><span>${a.n}</span><span class="sc ${s.score > 0 && (a.k === 'social' || a.k === 'whale') ? 'up' : s.score < 0 && (a.k === 'social' || a.k === 'whale') ? 'down' : ''}">${s.score == null ? '&ndash;' : ((a.k === 'social' || a.k === 'whale') && s.score > 0 ? '+' : '') + (Math.abs(s.score) >= 100 ? Math.round(s.score) : +Number(s.score).toFixed(1))}</span></h4><div class="role">${a.role}</div>
        <div class="st"><i></i>${esc(s.st)}${s.age != null ? ` · ${s.age < 90 ? Math.round(s.age) + 's' : Math.round(s.age / 60) + 'm'} ago` : ''}</div>
        <div class="bar"><span style="width:${s.on ? Math.max(8, 100 - Math.min(100, (s.age || 0) / 3)) : 0}%"></span></div>
        <div class="msg">${esc(String(s.msg).slice(0, 170))}</div></div>`;
    }).join('');
    drawOffice(st);
    $('#officeCap').textContent = S.auto && S.auto.enabled ? 'Desk live · agents light up as they work' : 'Autopilot paused · desk idle';
  }

  // ---------------------------------------------------------------- office canvas
  const SEATS = { scan: [80, 120], vet: [210, 120], chief: [380, 90], fills: [80, 235], size: [210, 235], social: [340, 235], risk: [60, 305], crawler: [440, 300], whale: [250, 305] };
  function drawOffice(st) {
    const c = $('#office'); if (!c) return; const g = c.getContext('2d');
    g.fillStyle = '#0e1018'; g.fillRect(0, 0, c.width, c.height);
    g.fillStyle = '#161a26'; for (let x = 0; x < c.width; x += 40) g.fillRect(x, 0, 1, c.height); for (let y = 0; y < c.height; y += 40) g.fillRect(0, y, c.width, 1);
    g.fillStyle = '#1b2033'; g.fillRect(150, 8, 220, 50); g.strokeStyle = '#2c3350'; g.strokeRect(150, 8, 220, 50);
    const w = S.wall; if (w && w.candles.length > 3) {
      const cs = w.candles, hi = Math.max(...cs.map((c) => c.high)), lo = Math.min(...cs.map((c) => c.low)), rg = hi - lo || 1, cw = 210 / cs.length;
      cs.forEach((c, i) => { const x = 155 + i * cw, y = (v) => 52 - ((v - lo) / rg) * 40; g.strokeStyle = g.fillStyle = c.close >= c.open ? '#3fbf8a' : '#ef5f67'; g.beginPath(); g.moveTo(x + cw / 2, y(c.high)); g.lineTo(x + cw / 2, y(c.low)); g.stroke(); g.fillRect(x, Math.min(y(c.open), y(c.close)), Math.max(1, cw - 1), Math.max(1, Math.abs(y(c.open) - y(c.close)))); });
      g.fillStyle = '#9aa0b4'; g.font = '9px monospace'; g.textAlign = 'left'; g.fillText(w.inst + ' 15m', 156, 20);
    }
    AGENTS.forEach((a) => {
      const [x, y] = SEATS[a.k]; const on = st[a.k].on; const bob = on ? Math.sin(Date.now() / 220 + x) * 2 : 0;
      g.fillStyle = '#1b2033'; g.fillRect(x - 38, y + 6, 76, 28); g.fillStyle = on ? a.c : '#3a4052'; g.fillRect(x - 14, y + 10, 28, 6);
      g.fillStyle = a.c; g.globalAlpha = on ? 1 : .45; g.fillRect(x - 10, y - 18 + bob, 20, 20); g.fillStyle = '#0b0c10'; g.fillRect(x - 6, y - 10 + bob, 4, 4); g.fillRect(x + 2, y - 10 + bob, 4, 4); g.globalAlpha = 1;
      g.fillStyle = '#9aa0b4'; g.font = '10px monospace'; g.textAlign = 'center'; g.fillText(a.n, x, y + 48);
    });
  }
  setInterval(() => { if (S.auto) drawOffice(agentState()); }, 120);

  // ---------------------------------------------------------------- panels
  function renderKpis() {
    const p = S.pos || {}, t = S.trades || {};
    const k = [
      ['EQUITY', '$' + (p.total_equity_usd ?? 0).toFixed(2), ''], ['CASH', '$' + (p.cash_usdt ?? 0).toFixed(2), ''],
      ['UNREALIZED', money(p.total_unrealized_pnl ?? 0), cls(p.total_unrealized_pnl)], ['REALIZED (v2)', money(t.total_realized_pnl ?? 0), cls(t.total_realized_pnl)],
      ['WIN RATE', (t.win_rate_pct ?? 0) + '%', ''], ['TRADES', t.total_trades ?? 0, ''], ['EXPOSURE', '$' + (p.total_exposure_usd ?? 0).toFixed(2), ''],
      ['OPEN', (p.positions || []).length + '/' + ((S.cfg || {}).max_concurrent_positions ?? '?'), ''],
    ];
    $('#kpis').innerHTML = k.map(([l, v, c]) => `<div class="kpi"><label>${l}</label><b class="${c}">${v}</b></div>`).join('');
  }

  function drawEquity() {
    const c = $('#eqChart'), g = c.getContext('2d'); g.clearRect(0, 0, c.width, c.height);
    const d = S.equity; if (d.length < 2) { g.fillStyle = '#7d8294'; g.font = '12px monospace'; g.fillText('The curve builds while this page is open', 20, 95); return; }
    const mn = Math.min(...d), mx = Math.max(...d), rg = mx - mn || 1; g.strokeStyle = d[d.length - 1] >= d[0] ? '#3fbf8a' : '#ef5f67'; g.lineWidth = 2; g.beginPath();
    d.forEach((v, i) => { const x = 10 + (i / (d.length - 1)) * (c.width - 20), y = c.height - 14 - ((v - mn) / rg) * (c.height - 28); i ? g.lineTo(x, y) : g.moveTo(x, y); }); g.stroke();
    g.fillStyle = '#7d8294'; g.font = '10px monospace'; g.fillText('$' + mx.toFixed(2), 12, 12); g.fillText('$' + mn.toFixed(2), 12, c.height - 3);
  }

  function renderLog() {
    $('#logCount').textContent = S.events.length + ' events';
    $('#logBody').innerHTML = S.events.slice(0, 80).map((e) => {
      const a = AGENTS.find((x) => x.k === (EV_AGENT[e.event] || 'chief'));
      return `<div class="ev"><time>${esc(e.time)}</time><em style="color:${a.c}">${a.n.toLowerCase()}</em><span>${esc((e.instrument_id ? e.instrument_id + ' ' : '') + (e.detail || e.event))}</span></div>`;
    }).join('') || '<div class="ev">Nothing yet.</div>';
  }

  function renderAnalysis() {
    const v = S.events.filter((e) => ['AI_TRADE_VETO', 'AI_TRADE_APPROVED', 'AI_GATE_FALLBACK', 'AUTO_ORDER_EXECUTED'].includes(e.event));
    const dec = v.filter((e) => e.event !== 'AUTO_ORDER_EXECUTED'); const yes = dec.filter((e) => e.event !== 'AI_TRADE_VETO').length;
    $('#anYes').textContent = dec.length ? Math.round((yes / dec.length) * 100) + '%' : '--';
    const ex = v.find((e) => e.event === 'AUTO_ORDER_EXECUTED'); $('#anScore').textContent = ex && ex.conviction != null ? Number(ex.conviction).toFixed(1) + '/5' : '--';
    const nw = S.news2 || {}; $('#anMarket').textContent = nw.headlines_on_markets ? (nw.mood > 10 ? 'BULLISH' : nw.mood < -10 ? 'BEARISH' : 'MIXED') + (nw.top_market ? ' · ' + nw.top_market : '') : '--';
    $('#anSub').textContent = dec.length + ' recent AI decisions';
    $('#verdicts').innerHTML = v.slice(0, 12).map((e) => `<div class="v"><b class="${e.event === 'AI_TRADE_VETO' ? 'n' : 'y'}">${e.event === 'AI_TRADE_VETO' ? 'NO' : e.event === 'AUTO_ORDER_EXECUTED' ? 'FILLED' : 'YES'}</b> ${esc(e.instrument_id || '')} <span style="color:#7d8294">${esc(e.time)}</span><br>${esc((e.detail || (e.setup ? e.setup + ' @ ' + px(e.price) : '')).slice(0, 200))}</div>`).join('') || '<div class="v">No AI verdicts yet. They appear when a setup reaches the gate.</div>';
  }

  function renderPositions() {
    const ps = (S.pos || {}).positions || []; $('#posCount').textContent = ps.length + ' open';
    $('#posBody').innerHTML = ps.map((p) => {
      const short = p.side === 'SHORT', sl = p.stop_loss, e = p.entry_price;
      const locked = sl && (short ? sl < e : sl > e) ? ((short ? e - sl : sl - e) * Math.abs(p.quantity)) : null;
      return `<tr><td>${esc(p.instrument_id)}</td><td class="${short ? 'down' : 'up'}">${p.side}</td><td>${Math.abs(p.quantity)}</td><td>${px(e)}</td><td>${px(p.current_price)}</td>
        <td class="${cls(p.unrealized_pnl)}">${money(p.unrealized_pnl)} (${p.unrealized_pnl_pct}%)</td><td>${px(sl)}</td><td>${px(p.take_profit)}</td>
        <td class="${locked ? 'up' : ''}">${locked ? money(locked) : '--'}</td><td><button class="btn" data-close="${esc(p.instrument_id)}">Close</button></td></tr>`;
    }).join('') || '<tr><td colspan="10" style="color:#7d8294">No open positions</td></tr>';
    document.querySelectorAll('[data-close]').forEach((b) => b.onclick = async () => {
      if (!(await ask('Close ' + b.dataset.close + ' at market?', 'Close position'))) return;
      try { await post('/positions/close', { instrument_id: b.dataset.close, exit_trigger: 'DESK_MANUAL_CLOSE' }); refresh(); } catch (e) { tell('Close failed: ' + e.message); }
    });
    const tr = ((S.trades || {}).trades || []).filter((t) => !t.legacy).slice(0, 10); $('#tradeSub').textContent = 'last ' + tr.length;
    $('#tradeBody').innerHTML = tr.map((t) => `<tr><td>${esc((t.close_time || '').slice(11))}</td><td>${esc(t.instrument_id)}</td><td>${esc((t.action || '').replace('CLOSED_', ''))}</td><td>${esc((t.setup || '').replace('Pattern_', ''))}</td><td class="${cls(t.realized_pnl)}">${money(t.realized_pnl)}</td><td>${esc((t.trigger || '').split(' ')[0])}</td></tr>`).join('') || '<tr><td colspan="6" style="color:#7d8294">No closed trades yet</td></tr>';
  }

  function renderTop() {
    const sys = S.sys || {}, a = S.auto || {}, h = S.health || {};
    const set = (id, t, c) => { const e = $(id); e.textContent = t; e.className = 'pill ' + (c || ''); };
    set('#modePill', (sys.trading_mode || 'paper').toUpperCase(), sys.live_enabled ? 'bad' : 'ok');
    set('#autoPill', a.enabled ? 'AUTOPILOT ON' : 'AUTOPILOT OFF', a.enabled ? 'ok' : 'warn');
    set('#healthPill', 'HEALTH ' + String(h.status || '?').toUpperCase(), h.status === 'ok' ? 'ok' : 'bad');
    $('#btnAuto').textContent = a.enabled ? 'Pause autopilot' : 'Resume autopilot';
    $('#btnKill').textContent = sys.kill_switch_active ? 'Release kill switch' : 'Kill switch';
    $('#ticker').innerHTML = S.inst.map((i) => `<span>${esc(i.instrument_id)} ${px(i.current_price)} <span class="${i.change_24h_pct >= 0 ? 'u' : 'd'}">${i.change_24h_pct >= 0 ? '▲' : '▼'}${Math.abs(i.change_24h_pct)}%</span></span>`).join('');
  }

  // ---------------------------------------------------------------- data loop
  async function refresh() {
    const tasks = {
      pos: () => get('/positions'), auto: () => get('/autonomous/status'), sys: () => get('/system/status'), cfg: () => get('/settings/trading'),
      health: () => get('/api/v1/health/live'), inst: () => get('/instruments'),
      rep2: () => get('/api/v1/desk/agents'),
    };
    await Promise.all(Object.entries(tasks).map(async ([k, f]) => { try { S[k] = await f(); } catch (e) { /* keep last */ } }));
    if (S.rep2) { S.rep = S.rep2.agents; S.news2 = S.rep2.news; }
    if (S.auto) S.events = S.auto.recent_logs || [];
    renderTop(); renderAgents(); renderKpis(); drawEquity(); renderLog(); renderAnalysis(); renderPositions();
  }
  async function slow() {
    try { S.trades = await get('/trades/history'); } catch (e) { /* ignore */ }
    try { S.news = await get('/api/v1/news/feed'); } catch (e) { /* ignore */ }
    try { S.sup = await get('/supervisor/status'); } catch (e) { /* ignore */ }
    try { S.equity = (await get('/api/v1/desk/equity')).points.map((q) => q[1]); drawEquity(); $('#eqSub').textContent = S.equity.length + ' samples · last ' + Math.round(S.equity.length / 120) + 'h'; } catch (e) { /* ignore */ }
    try {
      const ps = ((S.pos || {}).positions || []); const inst = ps.length ? ps[0].instrument_id : 'XAU-USD';
      const r = await get('/market/candles?instrument_id=' + encodeURIComponent(inst) + '&timeframe=15m'); S.wall = { inst, candles: (r.candles || []).slice(-48) };
    } catch (e) { /* ignore */ }
  }
  setInterval(() => { $('#clock').textContent = new Date().toUTCString().slice(17, 25) + ' UTC'; }, 1000);

  // ---------------------------------------------------------------- modals
  function ask(msg, okLabel) {
    return new Promise((res) => {
      modal(`<h2>Confirm</h2><p>${esc(msg)}</p><div class="foot"><button class="btn" id="ask_no">Cancel</button><button class="btn primary" id="ask_yes">${esc(okLabel || 'Confirm')}</button></div>`);
      $('#ask_no').onclick = () => { $('#modal').hidden = true; res(false); };
      $('#ask_yes').onclick = () => { $('#modal').hidden = true; res(true); };
    });
  }
  const tell = (msg) => modal(`<h2>Notice</h2><p>${esc(msg)}</p><div class="foot"><button class="btn primary" id="tell_ok">OK</button></div>`) || ($('#tell_ok').onclick = () => { $('#modal').hidden = true; });
  const modal = (html) => { $('#modalBody').innerHTML = html; $('#modal').hidden = false; };
  $('#modalX').onclick = () => { $('#modal').hidden = true; };
  window.addEventListener('keydown', (e) => { if (e.key === 'Escape') $('#modal').hidden = true; });

  $('#btnSetup').onclick = () => {
    const c = S.cfg || {};
    modal(`<h2>Set up your AI desk</h2><p>These limits are enforced by the RISK agent on every order. Paper mode only.</p>
      <div class="row"><span>Risk per trade (%) <small>0.1-5</small></span><input id="f_risk" type="number" step="0.1" min="0.1" max="5" value="${c.risk_per_trade_pct}"></div>
      <div class="row"><span>Max open positions <small>1-6</small></span><input id="f_max" type="number" min="1" max="6" value="${c.max_concurrent_positions}"></div>
      <div class="row"><span>Daily loss limit ($)</span><input id="f_dl" type="number" min="1" value="${c.max_daily_loss_usd}"></div>
      <div class="row"><span>Max total exposure ($)</span><input id="f_exp" type="number" min="1" value="${c.max_total_exposure_usd}"></div>
      <div class="row"><span>Min conviction (%)</span><input id="f_conv" type="number" min="0" max="100" value="${c.min_conviction_percent}"></div>
      <div class="row"><span>Max hold (minutes)</span><input id="f_hold" type="number" min="1" value="${c.max_position_hold_minutes}"></div>
      <div class="row chk"><label><input type="checkbox" id="f_crypto" ${c.trade_crypto ? 'checked' : ''}> Crypto</label>&nbsp;&nbsp;<label><input type="checkbox" id="f_fx" ${c.trade_forex ? 'checked' : ''}> Forex</label>&nbsp;&nbsp;<label><input type="checkbox" id="f_com" ${c.trade_commodities ? 'checked' : ''}> Commodities</label>&nbsp;&nbsp;<label><input type="checkbox" id="f_gs" ${c.trade_gold_silver ? 'checked' : ''}> Gold/Silver</label></div>
      <div class="note">Stops sit at the strategy's ATR distance; profit is protected by the 80% giveback trailing stop.</div>
      <div class="foot"><button class="btn" id="f_cancel">Cancel</button><button class="btn primary" id="f_save">Save desk settings</button></div>`);
    $('#f_cancel').onclick = () => { $('#modal').hidden = true; };
    $('#f_save').onclick = async () => {
      const n = (id) => parseFloat($(id).value);
      const body = Object.assign({}, S.cfg, { risk_per_trade_pct: n('#f_risk'), max_concurrent_positions: Math.round(n('#f_max')), max_daily_loss_usd: n('#f_dl'), max_total_exposure_usd: n('#f_exp'), min_conviction_percent: n('#f_conv'), max_position_hold_minutes: n('#f_hold'), trade_crypto: $('#f_crypto').checked, trade_forex: $('#f_fx').checked, trade_commodities: $('#f_com').checked, trade_gold_silver: $('#f_gs').checked });
      try { await post('/settings/trading', body); $('#modal').hidden = true; refresh(); } catch (e) { tell('Save failed: ' + e.message); }
    };
  };

  $('#btnStrategies').onclick = () => {
    const stats = ((S.sup || {}).stats) || {}; const rows = Object.entries(stats).filter(([k]) => k.startsWith('setup::')).map(([k, v]) => ({ k: k.replace('setup::', ''), ...v })).sort((a, b) => b.n - a.n).slice(0, 25);
    modal(`<h2>Strategies</h2><p>Live results per setup, judged by the supervisor. Negative expectancy setups get auto-disabled.</p>
      <table><thead><tr><th>Setup</th><th>Trades</th><th>Win rate</th><th>Expectancy (R)</th></tr></thead><tbody>${rows.map((r) => `<tr><td>${esc(r.k)}</td><td>${r.n}</td><td>${Math.round((r.win_rate_bayes || 0) * 100)}%</td><td class="${cls(r.expectancy_r_shrunk)}">${(r.expectancy_r_shrunk || 0).toFixed(3)}</td></tr>`).join('') || '<tr><td colspan="4">No data yet</td></tr>'}</tbody></table>
      <div class="foot"><a class="btn" href="/strategy-lab">Open Strategy Lab</a><a class="btn" href="/backtest">Backtests</a></div>`);
  };

  $('#btnAuto').onclick = async () => { try { await post('/autonomous/toggle', { enabled: !(S.auto && S.auto.enabled) }); refresh(); } catch (e) { tell(e.message); } };
  $('#btnKill').onclick = async () => {
    const on = S.sys && S.sys.kill_switch_active;
    if (!(await ask(on ? 'Release the kill switch?' : 'Engage the kill switch? New trades stop immediately.', on ? 'Release' : 'Engage kill switch'))) return;
    try { await post(on ? '/risk/kill-switch/deactivate' : '/risk/kill-switch', on ? {} : { reason: 'Desk operator' }); refresh(); } catch (e) { tell(e.message); }
  };
  $('#btnRecord').onclick = () => document.body.classList.toggle('record');
  window.addEventListener('keydown', (e) => { if (e.key === 'Escape') document.body.classList.remove('record'); });

  refresh(); slow(); setInterval(refresh, 3000); setInterval(slow, 30000);
})();
