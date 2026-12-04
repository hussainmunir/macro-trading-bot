/* Desk extras: watchlist, desk-intelligence tabs (why no trades / setup health / performance),
 * alerts bell, live stream, trade markers + replay, position click-through, collapsible panels. */
(function () {
  'use strict';
  const LS = window.LightweightCharts;
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const fmtP = (p) => (p == null ? '--' : p >= 1000 ? p.toFixed(2) : p >= 1 ? p.toFixed(3) : p.toFixed(5));
  const money = (v) => `${v >= 0 ? '+' : '-'}$${Math.abs(v).toFixed(2)}`;
  const getJSON = async (url, opts) => { const r = await fetch(url, opts); if (!r.ok) throw new Error(`${url} ${r.status}`); return r.json(); };
  const store = {
    get(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
    set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) { /* ignore */ } },
  };
  const COL = { up: '#4fae84', down: '#de6b62', text: '#a19e96', grid: 'rgba(255,255,255,0.045)', bg: '#121417', accent: '#c9a45c', blue: '#5aa9e6' };

  // ------------------------------------------------------------------ navigation helpers
  function selectInstrument(id) {
    const chip = $(`.instrument-chip[data-inst="${id}"]`);
    if (chip) chip.click();
  }
  function showOverview() { const n = $('.nav-link[data-target="view-overview"]'); if (n) n.click(); }

  // ------------------------------------------------------------------ 6. watchlist strip
  const watch = { items: [], byId: {} };
  function sparkSvg(vals, up) {
    if (!vals || vals.length < 2) return '<svg class="pc-spark" viewBox="0 0 60 18"></svg>';
    const mn = Math.min(...vals); const mx = Math.max(...vals); const rng = mx - mn || 1;
    const pts = vals.map((v, i) => `${(i / (vals.length - 1) * 60).toFixed(1)},${(16 - ((v - mn) / rng) * 14).toFixed(1)}`).join(' ');
    return `<svg class="pc-spark" viewBox="0 0 60 18" preserveAspectRatio="none"><polyline fill="none" stroke="${up ? COL.up : COL.down}" stroke-width="1.4" points="${pts}"/></svg>`;
  }
  const CAT_LABEL = { crypto_spot: 'Crypto', fx: 'Forex', futures: 'Commodities', equity: 'Equities' };
  function renderWatchlist() {
    const host = $('#pc-watch'); if (!host) return;
    const groups = {};
    watch.items.forEach((i) => { (groups[i.category] = groups[i.category] || []).push(i); });
    host.innerHTML = Object.keys(groups).map((cat) => `
      <div class="pc-wgroup"><span class="pc-wcat">${esc(CAT_LABEL[cat] || cat)}</span>
      ${groups[cat].map((i) => {
        const up = (i.change_24h_pct || 0) >= 0; const dim = !i.enabled || !i.market_open;
        const pos = i.position ? `<span class="pc-wpos ${i.position === 'LONG' ? 'long' : 'short'}" title="Open ${i.position}">${i.position === 'LONG' ? '▲' : '▼'}</span>` : '';
        return `<button class="pc-wtile${dim ? ' dim' : ''}${i.instrument_id === (typeof currentInstrument !== 'undefined' ? currentInstrument : '') ? ' active' : ''}" data-inst="${i.instrument_id}" title="${dim ? (i.enabled ? 'Market closed' : 'Asset class switched off') : ''}">
          <span class="pc-wsym">${esc(i.instrument_id)}${pos}</span>
          <span class="pc-wpx" data-px="${i.instrument_id}">${fmtP(i.price)}</span>
          <span class="pc-wchg ${up ? 'up' : 'down'}" data-chg="${i.instrument_id}" title="Change basis: ${esc(i.change_basis || '24h')}">${i.change_24h_pct == null ? '--' : `${up ? '+' : ''}${i.change_24h_pct.toFixed(2)}%`}</span>
          ${sparkSvg(i.spark, up)}</button>`;
      }).join('')}</div>`).join('');
  }
  async function loadWatchlist() {
    try {
      const j = await getJSON('/api/v1/dashboard/watchlist');
      watch.items = j.items; watch.byId = Object.fromEntries(j.items.map((i) => [i.instrument_id, i]));
      renderWatchlist();
    } catch (e) { /* keep last */ }
  }
  function initWatchlist() {
    const strip = $('.market-header-strip'); const group = $('.market-selector-group');
    if (!strip || !group || $('#pc-watch')) return;
    const host = document.createElement('div'); host.id = 'pc-watch'; host.className = 'pc-watch';
    strip.insertBefore(host, group); group.classList.add('pc-hidden');
    host.addEventListener('click', (e) => { const t = e.target.closest('.pc-wtile'); if (t) { selectInstrument(t.dataset.inst); setTimeout(renderWatchlist, 50); } });
    loadWatchlist(); setInterval(loadWatchlist, 30000);
  }

  // ------------------------------------------------------------------ desk intelligence
  const intel = { tab: store.get('pc:intelTab', 'why'), timer: null, charts: [] };
  const CODE_CLASS = { SIGNAL_TAKEN: 'ok', POSITION_OPEN: 'ok', NO_SETUP: 'mute', NOT_SCANNED: 'mute', CATEGORY_OFF: 'mute', MARKET_CLOSED: 'mute', COOLDOWN: 'warn' };
  function initIntel() {
    const ws = $('.trading-workspace'); if (!ws || $('#pc-intel')) return;
    const card = document.createElement('div'); card.className = 'panel pc-intel'; card.id = 'pc-intel';
    card.innerHTML = `<div class="panel-header"><h2 class="panel-title">Desk intelligence</h2>
      <div class="pc-tabs" id="pc-intel-tabs"><button data-tab="why">Why no trades?</button><button data-tab="health">Setup health</button><button data-tab="perf">Performance</button></div></div>
      <div id="pc-intel-body" class="pc-intel-body"></div>`;
    const sw = document.getElementById('swarm-panel');  // the agent swarm sits directly under the chart; this card goes below it
    const after = sw && sw.parentNode === ws.parentNode ? sw : ws;
    ws.parentNode.insertBefore(card, after.nextSibling);
    $('#pc-intel-tabs').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) setTab(b.dataset.tab); });
    $('#pc-intel-body').addEventListener('click', (e) => {
      const row = e.target.closest('[data-goto]'); if (row) selectInstrument(row.dataset.goto);
      if (e.target.id === 'pc-run-research') runResearch(e.target);
    });
    setTab(intel.tab);
    intel.timer = setInterval(() => { if (!document.hidden && $('#view-overview.active')) refreshTab(); }, 10000);
  }
  function setTab(t) {
    intel.tab = t; store.set('pc:intelTab', t);
    $$('#pc-intel-tabs button').forEach((b) => b.classList.toggle('active', b.dataset.tab === t));
    refreshTab();
  }
  function refreshTab() { ({ why: renderWhy, health: renderHealth, perf: renderPerf }[intel.tab] || renderWhy)(); }

  async function renderWhy() {
    const body = $('#pc-intel-body'); if (!body) return;
    try {
      const j = await getJSON('/api/v1/dashboard/why-no-trades');
      if (intel.tab !== 'why') return;
      const order = (c) => ({ SIGNAL_TAKEN: 0, POSITION_OPEN: 1 }[c] ?? (CODE_CLASS[c] === 'mute' ? 9 : 5));
      const rows = j.rows.slice().sort((a, b) => order(a.code) - order(b.code));
      body.innerHTML = `${j.global_block ? `<div class="pc-banner warn">Global block: ${esc(j.global_block)}</div>` : ''}
        <div class="pc-chips">${Object.entries(j.counts).sort((a, b) => b[1] - a[1]).map(([c, n]) => `<span class="pc-chip ${CODE_CLASS[c] || 'warn'}">${esc(c.replace(/_/g, ' '))} · ${n}</span>`).join('')}</div>
        <table class="data-table pc-table"><thead><tr><th>Instrument</th><th>Status</th><th>Reason</th><th>Checked</th></tr></thead><tbody>
        ${rows.map((r) => `<tr data-goto="${r.instrument_id}" class="clickable"><td><strong>${esc(r.instrument_id)}</strong></td><td><span class="pc-chip ${CODE_CLASS[r.code] || 'warn'}">${esc(r.code.replace(/_/g, ' '))}</span></td><td>${esc(r.reason)}</td><td class="pc-muted">${r.age_seconds == null ? '—' : `${r.age_seconds}s ago`}</td></tr>`).join('')}</tbody></table>
        <div class="pc-muted">Refreshes every 10s. Gates that matter: setup policy, regime veto, ≥1.8 reward/risk, supervisor, cooldown, fresh price.</div>`;
    } catch (e) { body.innerHTML = '<span class="pc-muted">Could not load scan status.</span>'; }
  }

  async function runResearch(btn) {
    btn.disabled = true; btn.textContent = 'Starting…';
    try { await getJSON('/api/v1/research/service-run-now', { method: 'POST' }); btn.textContent = 'Started'; } catch (e) { btn.textContent = 'Failed'; }
    setTimeout(renderHealth, 1500);
  }
  async function renderHealth() {
    const body = $('#pc-intel-body'); if (!body) return;
    try {
      const j = await getJSON('/api/v1/dashboard/setup-health');
      if (intel.tab !== 'health') return;
      const lr = (j.research && j.research.last_run) || {};
      body.innerHTML = `<div class="pc-chips"><span class="pc-chip ok">${j.enabled} enabled</span><span class="pc-chip warn">${j.disabled} disabled by evidence</span>
        <span class="pc-chip mute">Research: ${esc((j.research || {}).status || '?')}${lr.finished_at ? ` · last ${esc(String(lr.finished_at).slice(0, 16).replace('T', ' '))} UTC` : ''}${(lr.changes || []).length ? ` · ${(lr.changes || []).length} change(s)` : ''}</span>
        <button class="btn-timeframe" id="pc-run-research">Run research now</button></div>
        <table class="data-table pc-table"><thead><tr><th>Setup</th><th>Status</th><th>Trades</th><th>Win rate</th><th>Profit factor</th><th>Avg R</th><th>Verdict</th></tr></thead><tbody>
        ${j.rows.map((r) => `<tr><td>${esc(r.setup)}</td><td><span class="pc-chip ${r.status === 'ENABLE' ? 'ok' : 'warn'}">${r.status}</span></td><td>${r.trades ?? '—'}</td><td>${r.win_rate == null ? '—' : `${(r.win_rate * 100).toFixed(1)}%`}</td><td class="${(r.profit_factor || 0) >= 1.2 ? 'up' : 'down'}">${r.profit_factor == null ? '—' : r.profit_factor.toFixed(2)}</td><td>${r.avg_r == null ? '—' : r.avg_r.toFixed(3)}</td><td>${esc(r.flag || '')}</td></tr>`).join('')}</tbody></table>
        <div class="pc-muted">A setup stays enabled only if profit factor &gt; 1.2, expectancy &gt; 0 in both halves and ≥ 30 trades — win rate alone is never the test.</div>`;
    } catch (e) { body.innerHTML = '<span class="pc-muted">Could not load setup health.</span>'; }
  }

  function makeChart(el, height) {
    const c = LS.createChart(el, { autoSize: true, height, layout: { background: { type: 'solid', color: COL.bg }, textColor: COL.text, fontFamily: 'IBM Plex Mono, monospace', fontSize: 11 }, grid: { vertLines: { color: COL.grid }, horzLines: { color: COL.grid } }, rightPriceScale: { borderColor: '#262a2f' }, timeScale: { borderColor: '#262a2f', timeVisible: true, secondsVisible: false } });
    intel.charts.push(c); return c;
  }
  async function renderPerf() {
    const body = $('#pc-intel-body'); if (!body) return;
    try {
      const j = await getJSON('/api/v1/dashboard/performance');
      if (intel.tab !== 'perf') return;
      intel.charts.forEach((c) => { try { c.remove(); } catch (e) { /* ignore */ } }); intel.charts = [];
      const t = j.totals;
      const kpi = (l, v, cls) => `<div class="pc-kpi"><span>${l}</span><b class="${cls || ''}">${v}</b></div>`;
      body.innerHTML = `<div class="pc-kpis">${kpi('Net P&L', money(t.net), t.net >= 0 ? 'up' : 'down')}${kpi('Trades', t.trades)}${kpi('Win rate', `${t.win_rate}%`)}${kpi('Profit factor', t.profit_factor == null ? '—' : t.profit_factor, (t.profit_factor || 0) >= 1 ? 'up' : 'down')}${kpi('Avg win / loss', `${money(t.avg_win)} / ${money(t.avg_loss)}`)}${kpi('Expectancy', money(t.expectancy), t.expectancy >= 0 ? 'up' : 'down')}${kpi('Max drawdown', `${j.max_drawdown_pct}%`, 'down')}${kpi('Live equity', `$${j.live_equity}`)}</div>
        <div class="pc-perf-charts"><div><div class="pc-muted">Equity (closed trades)</div><div id="pc-eq" class="pc-mini"></div></div><div><div class="pc-muted">Drawdown %</div><div id="pc-dd" class="pc-mini"></div></div></div>
        <div class="pc-two"><div><div class="pc-muted">By setup (worst first)</div>${breakdown(j.by_setup, 'setup')}</div><div><div class="pc-muted">By instrument</div>${breakdown(j.by_instrument, 'instrument_id')}</div></div>
        <div class="pc-muted">Win rate alone misleads — read it with profit factor and expectancy. Closed trades since the v2 overhaul only.</div>`;
      if (!j.curve.length) { $('#pc-eq').innerHTML = '<span class="pc-muted">No closed trades yet.</span>'; return; }
      const eq = makeChart($('#pc-eq'), 170); const area = eq.addAreaSeries({ lineColor: COL.accent, topColor: 'rgba(201,164,92,0.25)', bottomColor: 'rgba(201,164,92,0.02)', lineWidth: 2 });
      const dedupe = (arr, f) => { const out = []; let last = -1; arr.forEach((p) => { let tt = p.time; if (tt <= last) tt = last + 1; last = tt; out.push(f({ ...p, time: tt })); }); return out; };
      area.setData(dedupe(j.curve, (p) => ({ time: p.time, value: p.equity }))); area.createPriceLine({ price: j.start_equity, color: '#6f6d68', lineStyle: 2, lineWidth: 1, title: 'start' });
      eq.timeScale().fitContent();
      const dd = makeChart($('#pc-dd'), 170); const h = dd.addHistogramSeries({ color: 'rgba(222,107,98,0.7)' });
      h.setData(dedupe(j.curve, (p) => ({ time: p.time, value: -p.drawdown_pct }))); dd.timeScale().fitContent();
    } catch (e) { body.innerHTML = '<span class="pc-muted">Could not load performance.</span>'; }
  }
  function breakdown(rows, key) {
    if (!rows.length) return '<div class="pc-muted">—</div>';
    return `<table class="data-table pc-table"><thead><tr><th>${key === 'setup' ? 'Setup' : 'Instrument'}</th><th>N</th><th>Win%</th><th>PF</th><th>Net</th></tr></thead><tbody>${rows.map((r) => `<tr><td>${esc(r[key])}</td><td>${r.trades}</td><td>${r.win_rate}%</td><td>${r.profit_factor == null ? '—' : r.profit_factor}</td><td class="${r.net >= 0 ? 'up' : 'down'}">${money(r.net)}</td></tr>`).join('')}</tbody></table>`;
  }

  // ------------------------------------------------------------------ 11. alerts
  const al = { unread: 0, open: false, notified: Number(store.get('pc:notifiedSeq', 0)) };
  function initAlerts() {
    const clock = $('#clock-display'); if (!clock || $('#pc-bell')) return;
    const wrap = document.createElement('div'); wrap.className = 'pc-bell-wrap';
    wrap.innerHTML = `<button id="pc-bell" class="pc-bell" title="Alerts">🔔<span id="pc-bell-n" class="pc-bell-n" hidden>0</span></button>
      <div id="pc-alert-panel" class="pc-alert-panel"><div class="pc-alert-head"><b>Alerts</b><span><button id="pc-alert-notify" class="btn-timeframe">Desktop alerts</button> <button id="pc-alert-read" class="btn-timeframe">Mark all read</button></span></div><div id="pc-alert-list"></div></div>
      <span id="pc-conn" class="pc-conn" title="Live stream"></span>`;
    clock.parentNode.insertBefore(wrap, clock);
    $('#pc-bell').addEventListener('click', () => { al.open = !al.open; $('#pc-alert-panel').classList.toggle('open', al.open); if (al.open) loadAlerts(); });
    $('#pc-alert-read').addEventListener('click', async () => { await getJSON('/api/v1/alerts/read', { method: 'POST' }); loadAlerts(); });
    $('#pc-alert-notify').addEventListener('click', () => { if ('Notification' in window) Notification.requestPermission().then((p) => { $('#pc-alert-notify').textContent = p === 'granted' ? 'Desktop alerts on' : 'Desktop alerts blocked'; }); });
    document.addEventListener('click', (e) => { if (al.open && !e.target.closest('.pc-bell-wrap')) { al.open = false; $('#pc-alert-panel').classList.remove('open'); } });
    loadAlerts();
  }
  function setBell(n) {
    al.unread = n; const b = $('#pc-bell-n'); if (!b) return;
    b.textContent = n > 99 ? '99+' : n; b.hidden = !n;
  }
  async function loadAlerts() {
    try {
      const j = await getJSON('/api/v1/alerts?limit=60'); setBell(j.unread);
      const list = $('#pc-alert-list'); if (!list) return;
      list.innerHTML = j.alerts.length ? j.alerts.map((a) => `<div class="pc-alert ${a.severity}${a.unread ? ' unread' : ''}"><div class="pc-alert-t">${esc(a.title)}</div><div class="pc-alert-d">${esc(a.detail || '')}</div><div class="pc-muted">${new Date(a.time).toLocaleString()}</div></div>`).join('') : '<div class="pc-muted" style="padding:12px">No alerts yet.</div>';
      const fresh = j.alerts.filter((a) => a.seq > al.notified);
      if (fresh.length && 'Notification' in window && Notification.permission === 'granted' && document.hidden) {
        fresh.slice(0, 3).forEach((a) => new Notification(a.title, { body: a.detail || '' }));
      }
      if (j.alerts.length) { al.notified = Math.max(al.notified, ...j.alerts.map((a) => a.seq)); store.set('pc:notifiedSeq', al.notified); }
    } catch (e) { /* ignore */ }
  }


  // ------------------------------------------------------------------ 14. daily trend (swing) lane
  const agoIso = (iso) => ago(Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000));
  function initSwing() {
    const host = $('#view-agents'); if (!host || $('#swing-panel')) return;
    const el = document.createElement('div'); el.className = 'panel'; el.id = 'swing-panel'; el.style.marginBottom = '24px';
    el.innerHTML = `<div class="panel-header"><h2 class="panel-title">Daily trend lane <span class="pc-swing-state" id="swing-state"></span></h2><span class="pc-swing-meta" id="swing-meta"></span></div>
      <div class="pc-swing-evidence" id="swing-evidence"></div><div id="swing-table"><div class="swarm-empty">Waiting for today's daily signals...</div></div>`;
    const anchor = $('#swarm-panel'); if (anchor && anchor.parentNode) anchor.parentNode.insertBefore(el, anchor.nextSibling); else host.appendChild(el);
    // the panel lives on a hidden tab: load as soon as that tab is opened, then keep it fresh
    $$('.nav-link[data-target="view-agents"]').forEach((b) => b.addEventListener('click', () => setTimeout(loadSwing, 60)));
    loadSwing(); setInterval(loadSwing, 15000);
  }
  async function loadSwing() {
    const p = $('#swing-panel'); if (!p || p.offsetParent === null) return;
    try {
      const d = await getJSON('/api/v1/dashboard/swing');
      const st = $('#swing-state'); st.textContent = d.disabled ? 'OFF (policy)' : 'ON'; st.className = `pc-swing-state ${d.disabled ? 'off' : 'on'}`;
      $('#swing-meta').textContent = `${d.rule} · max ${d.max_positions} positions · disaster stop ${d.disaster_stop_pct}% · last run ${d.ran_at ? agoIso(d.ran_at) + ' ago' : 'never'}`;
      $('#swing-evidence').textContent = `Evidence: ${d.evidence}`;
      if (!d.rows.length) { $('#swing-table').innerHTML = '<div class="swarm-empty">No daily signals yet (computed once per UTC day).</div>'; return; }
      $('#swing-table').innerHTML = `<table class="pc-table"><thead><tr><th>Coin</th><th>Daily signal</th><th>Strength</th><th>Held</th><th>Entry</th><th>Price</th><th>P&amp;L</th><th>Since</th></tr></thead><tbody>${d.rows.map((r) => `<tr class="${r.held ? 'held' : ''}">
        <td>${esc(r.instrument_id)}</td><td class="${r.signal === 'LONG' ? 'pos' : 'neg'}">${esc(r.signal)}</td><td>${r.strength_pct.toFixed(2)}%</td>
        <td>${r.held ? `${esc(r.position)} <span class="pc-muted">${esc((r.setup || '').replace('DailyTrend_', ''))}${r.lane === 'swing' ? '' : ' (intraday)'}</span>` : r.wait_for_cross ? '<span class="pc-muted">stopped · waiting for next cross</span>' : '—'}</td>
        <td>${r.entry ? fmtP(r.entry) : '—'}</td><td>${r.price ? fmtP(r.price) : '—'}</td><td class="${r.pnl_pct == null ? '' : r.pnl_pct >= 0 ? 'pos' : 'neg'}">${r.pnl_pct == null ? '—' : (r.pnl_pct >= 0 ? '+' : '') + r.pnl_pct.toFixed(2) + '%'}</td>
        <td>${r.opened_at ? agoIso(r.opened_at) : '—'}</td></tr>`).join('')}</tbody></table>`;
    } catch (e) { const st = $('#swing-state'); if (st) { st.textContent = 'unavailable'; st.className = 'pc-swing-state off'; } }
  }

  // ------------------------------------------------------------------ 15. prediction model audit
  function initPredAudit() {
    const host = $('#view-agents'); if (!host || $('#pred-panel')) return;
    const el = document.createElement('div'); el.className = 'panel'; el.id = 'pred-panel'; el.style.marginBottom = '24px';
    el.innerHTML = `<div class="panel-header"><h2 class="panel-title">Prediction model audit <span class="pc-swing-state" id="pred-state"></span></h2><span class="pc-swing-meta" id="pred-meta"></span></div>
      <div class="pc-swing-evidence" id="pred-note"></div><div id="pred-table"></div>`;
    const anchor = $('#swing-panel'); if (anchor && anchor.parentNode) anchor.parentNode.insertBefore(el, anchor.nextSibling); else host.appendChild(el);
    $$('.nav-link[data-target="view-agents"]').forEach((b) => b.addEventListener('click', () => setTimeout(loadPredAudit, 80)));
    loadPredAudit(); setInterval(loadPredAudit, 60000);
  }
  async function loadPredAudit() {
    const p = $('#pred-panel'); if (!p || p.offsetParent === null) return;
    try {
      const d = await getJSON('/api/v1/dashboard/prediction-audit');
      const label = { no_data: 'collecting', insufficient: 'collecting', neutral_only: 'model silent', usable: 'has skill', no_skill: 'no skill' }[d.verdict] || d.verdict;
      const st = $('#pred-state'); st.textContent = label; st.className = `pc-swing-state ${d.verdict === 'usable' ? 'on' : 'off'}`;
      $('#pred-meta').textContent = `${d.scored} of ${d.min_scored} scored trades needed · ML vote ${d.ml_vote_enabled ? 'enabled' : 'muted'}`;
      $('#pred-note').textContent = d.scored
        ? `Brier ${d.brier_model} vs base rate ${d.brier_baseline} (skill ${d.skill}; above 0 means the model beats guessing the win rate).`
        : 'New trades record what the model believed at entry; scoring starts as they close. Below: fields recorded on older trades, by how well they separated wins from losses (r near 0 = no signal).';
      const feats = d.scored ? d.features : d.legacy_features;
      const rel = (d.reliability || []).map((b) => `<tr><td>${esc(b.bin)}</td><td>${b.n}</td><td>${b.predicted}%</td><td>${b.observed}%</td></tr>`).join('');
      $('#pred-table').innerHTML = (rel ? `<table class="pc-table"><thead><tr><th>Stated probability</th><th>Trades</th><th>Predicted</th><th>Observed</th></tr></thead><tbody>${rel}</tbody></table>` : '')
        + (feats && feats.length ? `<table class="pc-table"><thead><tr><th>Feature</th><th>Trades</th><th>Mean (wins)</th><th>Mean (losses)</th><th>r</th></tr></thead><tbody>${feats.map((f) => `<tr><td>${esc(f.feature)}</td><td>${f.n}</td><td>${f.mean_win}</td><td>${f.mean_loss}</td><td class="${Math.abs(f.r) >= 0.2 ? 'pos' : ''}">${f.r.toFixed(3)}</td></tr>`).join('')}</tbody></table>` : '<div class="swarm-empty">No scored trades yet.</div>');
    } catch (e) { const st = $('#pred-state'); if (st) { st.textContent = 'unavailable'; st.className = 'pc-swing-state off'; } }
  }

  // ------------------------------------------------------------------ 13. system health (self-healing service)
  const hl = { open: false };
  function ago(s) { s = Math.round(s); return s < 90 ? `${s}s` : s < 5400 ? `${Math.round(s / 60)}m` : `${(s / 3600).toFixed(1)}h`; }
  function initHealth() {
    const wrap = $('.pc-bell-wrap'); if (!wrap || $('#pc-health')) return;
    const btn = document.createElement('button'); btn.id = 'pc-health'; btn.className = 'pc-health ok'; btn.title = 'System health'; btn.textContent = '⛨';
    wrap.insertBefore(btn, $('#pc-conn'));
    const panel = document.createElement('div'); panel.id = 'pc-health-panel'; panel.className = 'pc-alert-panel pc-health-panel';
    wrap.appendChild(panel);
    btn.addEventListener('click', () => { hl.open = !hl.open; panel.classList.toggle('open', hl.open); if (hl.open) loadHealth(); });
    document.addEventListener('click', (e) => { if (hl.open && !e.target.closest('.pc-bell-wrap')) { hl.open = false; panel.classList.remove('open'); } });
    loadHealth(); setInterval(loadHealth, 10000);
  }
  async function loadHealth() {
    try {
      const h = await getJSON('/api/v1/health');
      const btn = $('#pc-health'); if (btn) { btn.className = `pc-health ${h.status}`; btn.title = `System health: ${h.status} · ${h.restarts_total} auto-restarts · ${h.heals_total} self-heals`; }
      const p = $('#pc-health-panel'); if (!p || !hl.open) return;
      const comp = h.components.map((c) => `<tr><td>${esc(c.name)}</td><td><span class="pc-chip ${c.state === 'ok' ? 'ok' : 'warn'}">${c.running ? esc(c.state) : 'down'}</span></td><td>${ago(c.heartbeat_age_s)}</td><td>${c.cycle_s}s</td><td>${c.restarts}</td></tr>`).join('');
      const chk = h.checks.map((c) => `<tr><td>${esc(c.name)}</td><td>${c.problem ? `<span class="pc-chip warn">${esc(c.problem)}</span>` : '<span class="pc-chip ok">ok</span>'}</td><td>${c.heals}</td></tr>`).join('');
      const ev = h.events.slice(0, 8).map((e) => `<div class="pc-alert ${e.severity === 'critical' ? 'critical' : e.severity === 'warning' ? 'warning' : ''}"><div class="pc-alert-t">${esc(e.kind)} · ${esc(e.component)}</div><div class="pc-alert-d">${esc(e.detail)}</div><div class="pc-muted">${new Date(e.time).toLocaleTimeString()}</div></div>`).join('') || '<div class="pc-muted" style="padding:10px 12px">No incidents since start.</div>';
      p.innerHTML = `<div class="pc-alert-head"><b>Self-healing: ${esc(h.status.toUpperCase())}</b><span class="pc-muted">up ${ago(h.uptime_s)} · loop lag ${h.max_loop_lag_ms}ms max</span></div>
        <table class="data-table pc-table"><thead><tr><th>Agent</th><th>State</th><th>Beat</th><th>Cycle</th><th>Restarts</th></tr></thead><tbody>${comp}</tbody></table>
        <table class="data-table pc-table"><thead><tr><th>Check</th><th>Status</th><th>Heals</th></tr></thead><tbody>${chk}</tbody></table>${ev}`;
    } catch (e) { const b = $('#pc-health'); if (b) { b.className = 'pc-health failing'; b.title = 'Health endpoint unreachable'; } }
  }

  // ------------------------------------------------------------------ 12. live stream
  const stream = { last: 0, es: null };
  function setConn(state) { const c = $('#pc-conn'); if (c) { c.className = `pc-conn ${state}`; c.title = state === 'live' ? 'Live stream connected' : 'Reconnecting…'; } }
  function onSnap(s) {
    stream.last = Date.now(); setConn('live');
    if (s.unread_alerts !== al.unread) { setBell(s.unread_alerts); if (s.unread_alerts > al.unread || al.open) loadAlerts(); }
    Object.entries(s.prices || {}).forEach(([id, v]) => {
      const px = $(`[data-px="${id}"]`); if (px) px.textContent = fmtP(v.p);
      const ch = $(`[data-chg="${id}"]`); if (ch && v.c) { ch.textContent = `${v.c >= 0 ? '+' : ''}${v.c.toFixed(2)}%`; ch.className = `pc-wchg ${v.c >= 0 ? 'up' : 'down'}`; }
    });
    const cur = typeof currentInstrument !== 'undefined' ? currentInstrument : null;
    const p = cur && s.prices && s.prices[cur];
    if (p && window.chartInstance && window.chartInstance.tick) window.chartInstance.tick(p.p);
    else if (p && typeof chartInstance !== 'undefined' && chartInstance && chartInstance.tick) chartInstance.tick(p.p);
  }
  function initStream() {
    if (!('EventSource' in window)) return;
    const open = () => {
      stream.es = new EventSource('/api/v1/stream');
      stream.es.onmessage = (e) => { try { onSnap(JSON.parse(e.data)); } catch (er) { /* ignore */ } };
      stream.es.onerror = () => setConn('down');
    };
    open();
    setInterval(() => { if (Date.now() - stream.last > 12000) { setConn('down'); try { stream.es.close(); } catch (e) { /* ignore */ } open(); } }, 6000);
  }

  // ------------------------------------------------------------------ 1. trade markers on the chart
  const mk = { key: '', data: [], on: store.get('pc:showTrades', true), t: 0 };
  function curChart() { return typeof chartInstance !== 'undefined' ? chartInstance : null; }
  function initMarkers() {
    const bar = $('.pc-bar'); if (bar && !$('#pc-show-trades')) {
      const l = document.createElement('label'); l.className = 'pc-bot-label'; l.innerHTML = `<input type="checkbox" id="pc-show-trades" ${mk.on ? 'checked' : ''}> Trades`;
      bar.insertBefore(l, $('.pc-hint', bar));
      l.querySelector('input').addEventListener('change', (e) => { mk.on = e.target.checked; store.set('pc:showTrades', mk.on); applyMarkers(true); });
    }
    setInterval(() => { const c = curChart(); if (!c || !c.symbol) return; const k = `${c.symbol}|${c.tf}|${c.candles.length ? c.candles[0].time : 0}`; if (k !== mk.key) { mk.key = k; applyMarkers(true); } else if (Date.now() - mk.t > 15000) applyMarkers(true); }, 1000);
    window.addEventListener('pc:marker-click', (e) => openReplay(e.detail));
  }
  async function applyMarkers(fetchNew) {
    const c = curChart(); if (!c || !c.setTradeMarkers) return;
    if (!mk.on) { c.setTradeMarkers([]); return; }
    if (fetchNew) { mk.t = Date.now(); try { mk.data = (await getJSON(`/api/v1/dashboard/trade-markers?instrument_id=${encodeURIComponent(c.symbol)}`)).markers; } catch (e) { return; } }
    c.setTradeMarkers(mk.data);
  }

  // ------------------------------------------------------------------ 2. trade replay
  const rp = { chart: null, tradeId: null, tf: '5m' };
  function ensureReplay() {
    if ($('#pc-replay')) return;
    const m = document.createElement('div'); m.id = 'pc-replay'; m.className = 'pc-modal'; m.hidden = true;
    m.innerHTML = `<div class="pc-modal-card"><div class="pc-modal-head"><div><b id="pc-r-title"></b> <span id="pc-r-sub" class="pc-muted"></span></div>
      <div class="pc-modal-tools"><span id="pc-r-tfs"><button data-tf="1m" class="btn-timeframe">1m</button><button data-tf="5m" class="btn-timeframe">5m</button><button data-tf="15m" class="btn-timeframe">15m</button></span><button id="pc-r-close" class="btn-timeframe">✕ Close</button></div></div>
      <div id="pc-r-chart" class="pc-r-chart"></div><div id="pc-r-info" class="pc-analysis"></div></div>`;
    document.body.appendChild(m);
    $('#pc-r-close').addEventListener('click', closeReplay);
    m.addEventListener('click', (e) => { if (e.target === m) closeReplay(); });
    $('#pc-r-tfs').addEventListener('click', (e) => { const b = e.target.closest('button'); if (b) { rp.tf = b.dataset.tf; openReplay(rp.tradeId); } });
    window.addEventListener('keydown', (e) => { if (e.key === 'Escape' && !m.hidden) closeReplay(); });
  }
  function closeReplay() { const m = $('#pc-replay'); if (m) m.hidden = true; if (rp.chart) { try { rp.chart.remove(); } catch (e) { /* ignore */ } rp.chart = null; } }
  async function openReplay(tradeId) {
    if (!tradeId || tradeId === 'open') return;
    ensureReplay(); rp.tradeId = tradeId;
    const m = $('#pc-replay'); m.hidden = false;
    $$('#pc-r-tfs button').forEach((b) => b.classList.toggle('active', b.dataset.tf === rp.tf));
    $('#pc-r-info').innerHTML = '<span class="pc-muted">Loading replay…</span>';
    let j;
    try { j = await getJSON(`/api/v1/dashboard/trade-replay/${encodeURIComponent(tradeId)}?tf=${rp.tf}`); } catch (e) { $('#pc-r-info').innerHTML = '<span class="pc-muted">Could not load this trade.</span>'; return; }
    const t = j.trade; const win = (t.realized_pnl || 0) >= 0;
    $('#pc-r-title').textContent = `${t.instrument_id} · ${t.action.replace('CLOSED_', '')} · ${(t.setup || '').replace('ChartPattern_', '')}`;
    $('#pc-r-sub').innerHTML = `<span class="${win ? 'up' : 'down'}">${money(t.realized_pnl || 0)}${t.r_multiple != null ? ` · ${t.r_multiple.toFixed(2)}R` : ''}</span> · ${esc(String(t.trigger || '').slice(0, 90))}`;
    if (rp.chart) { try { rp.chart.remove(); } catch (e) { /* ignore */ } }
    const host = $('#pc-r-chart'); host.innerHTML = '';
    if (!j.candles.length) { host.innerHTML = '<div class="pc-muted" style="padding:20px">Candle history for this window is unavailable (non-crypto instruments have no free historical feed here).</div>'; }
    else drawReplay(host, j);
    const a = j.analysis; const dur = Math.round((j.exit_time - j.entry_time) / 60);
    $('#pc-r-info').innerHTML = `<div class="pc-head"><span>Entry ${fmtP(t.entry_price)} → exit ${fmtP(t.exit_price)}</span><span class="pc-muted">held ${dur} min · regime ${esc(t.regime || '?')} · fees $${(t.fees_usd || 0).toFixed(2)}</span></div>
      ${a && a.ok ? `<div class="pc-head" style="margin-top:6px"><span class="pc-badge ${a.bias === 'BULLISH' ? 'up' : a.bias === 'BEARISH' ? 'down' : 'flat'}">${a.bias}</span><span>${a.structure}</span><span class="pc-muted">Bot's lines — ${esc(j.analysis_source)}</span></div><ul>${(a.reasons || []).map((r) => `<li>${esc(r)}</li>`).join('')}</ul>` : '<div class="pc-muted" style="margin-top:6px">No analysis available for this trade.</div>'}`;
  }
  function drawReplay(host, j) {
    const c = LS.createChart(host, { autoSize: true, layout: { background: { type: 'solid', color: COL.bg }, textColor: COL.text, fontFamily: 'IBM Plex Mono, monospace', fontSize: 11 }, grid: { vertLines: { color: COL.grid }, horzLines: { color: COL.grid } }, rightPriceScale: { borderColor: '#262a2f' }, timeScale: { borderColor: '#262a2f', timeVisible: true, secondsVisible: false }, crosshair: { mode: LS.CrosshairMode.Normal } });
    rp.chart = c;
    const s = c.addCandlestickSeries({ upColor: COL.up, downColor: COL.down, borderVisible: false, wickUpColor: COL.up, wickDownColor: COL.down });
    s.setData(j.candles);
    const times = j.candles.map((x) => x.time);
    const snap = (tt) => times.reduce((b, x) => (Math.abs(x - tt) < Math.abs(b - tt) ? x : b), times[0]);
    const t = j.trade; const long = t.action === 'CLOSED_LONG'; const win = (t.realized_pnl || 0) >= 0;
    s.setMarkers([
      { time: snap(j.entry_time), position: long ? 'belowBar' : 'aboveBar', color: COL.blue, shape: long ? 'arrowUp' : 'arrowDown', text: `entry ${fmtP(t.entry_price)}` },
      { time: snap(j.exit_time), position: long ? 'aboveBar' : 'belowBar', color: win ? COL.up : COL.down, shape: 'circle', text: `exit ${fmtP(t.exit_price)}` },
    ].sort((a, b) => a.time - b.time));
    const line = (price, color, title, style) => { if (price) s.createPriceLine({ price, color, lineWidth: 1, lineStyle: style, axisLabelVisible: true, title }); };
    line(t.entry_price, COL.blue, 'Entry', 0); line(t.stop_loss, COL.down, 'SL', 2); line(t.take_profit, COL.up, 'TP', 2); line(t.exit_price, '#e8e4dc', 'Exit', 3);
    const a = j.analysis;
    if (a && a.ok) {
      (a.levels || []).forEach((z) => line(z.price, z.kind === 'support' ? COL.up : COL.down, `${z.kind === 'support' ? 'S' : 'R'} ×${z.touches}`, 1));
      (a.trendlines || []).forEach((tl) => {
        const slope = (tl.y2 - tl.y1) / ((tl.x2 - tl.x1) || 1); const a1 = Math.max(tl.x1, times[0]); const a2 = Math.min(tl.x2, times[times.length - 1]);
        const t1 = snap(a1); const t2 = snap(a2); if (t1 >= t2) return;
        const ls = c.addLineSeries({ color: tl.kind === 'support' ? COL.up : COL.down, lineWidth: 2, priceLineVisible: false, lastValueVisible: false });
        ls.setData([{ time: t1, value: tl.y1 + slope * (t1 - tl.x1) }, { time: t2, value: tl.y1 + slope * (t2 - tl.x1) }]);
      });
      (a.patterns || []).slice().sort((p, q) => (q.breakout_confirmed - p.breakout_confirmed) || (q.confidence_pct - p.confidence_pct)).slice(0, 2).forEach((p) => {
        line(p.neckline, p.direction === 'BULLISH' ? COL.up : COL.down, `${p.name} neckline`, 2); line(p.target, p.direction === 'BULLISH' ? COL.up : COL.down, `${p.name} target`, 1);
      });
      if (a.fib) (a.fib.levels || []).filter((l) => [0.382, 0.5, 0.618].includes(l.ratio)).forEach((l) => line(l.price, COL.accent, `fib ${(l.ratio * 100).toFixed(1)}%`, 1));
    }
    c.timeScale().fitContent();
  }

  // ------------------------------------------------------------------ 7. positions click-through + replay buttons
  function initClicks() {
    document.addEventListener('click', (e) => {
      const rb = e.target.closest('.pc-replay-btn'); if (rb) { e.stopPropagation(); openReplay(rb.dataset.tradeId); return; }
      const tr = e.target.closest('#positions-body tr, #positions-mgmt-body tr');
      if (!tr || e.target.closest('button,a,input')) return;
      const id = ((tr.cells[0] || {}).textContent || '').trim().split(/\s+/)[0];
      if (!$(`.instrument-chip[data-inst="${id}"]`)) return;
      showOverview(); selectInstrument(id);
      const sel = $('#pc-bot-mode'); if (sel) { sel.value = 'entry'; sel.dispatchEvent(new Event('change')); }
      setTimeout(() => { const cp = $('.chart-panel'); if (cp) cp.scrollIntoView({ behavior: 'smooth', block: 'start' }); }, 120);
    });
    ['#positions-body', '#positions-mgmt-body'].forEach((s) => { const b = $(s); if (b) b.classList.add('pc-clickrows'); });
  }

  // ------------------------------------------------------------------ 9. collapsible panels
  function initCollapsible() {
    const targets = [];
    $$('#view-overview .panel').forEach((p) => targets.push([p, ':scope > .panel-header']));
    $$('#view-overview .chart-panel').forEach((p) => targets.push([p, ':scope > .chart-toolbar']));
    targets.forEach(([panel, sel]) => {
      const head = panel.querySelector(sel); if (!head || head.querySelector('.pc-collapse')) return;
      const title = ((head.querySelector('.panel-title, .chart-symbol-title') || head).textContent || 'panel').trim().slice(0, 40);
      const key = `pc:collapsed:${title}`; head.classList.add('pc-collapse-head');
      const b = document.createElement('button'); b.className = 'pc-collapse'; b.title = 'Collapse / expand';
      const apply = (c) => { panel.classList.toggle('pc-collapsed', c); b.textContent = c ? '▸' : '▾'; if (!c) window.dispatchEvent(new Event('resize')); };
      apply(store.get(key, false));
      b.addEventListener('click', (e) => { e.stopPropagation(); const c = !panel.classList.contains('pc-collapsed'); store.set(key, c); apply(c); });
      head.appendChild(b);
    });
  }

  // ------------------------------------------------------------------ boot
  function boot() {
    initWatchlist(); initIntel(); initAlerts(); initHealth(); initSwing(); initPredAudit(); initMarkers(); initClicks(); initStream();
    ensureReplay(); initCollapsible();
    setInterval(() => { const c = curChart(); if (c && $('#pc-watch')) { $$('.pc-wtile').forEach((t) => t.classList.toggle('active', t.dataset.inst === c.symbol)); } }, 1500);
  }
  window.deskExtras = { openReplay, selectInstrument };
  if (!LS) { console.warn('Lightweight Charts unavailable; desk extras limited'); }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', () => setTimeout(boot, 0)); else setTimeout(boot, 0);
})();
