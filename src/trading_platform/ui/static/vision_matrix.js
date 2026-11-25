/**
 * AI Vision & Kronos Multi-Chart Matrix.
 * Fresh charts every minute; per-card vision analysis (NVIDIA VL -> Omni -> Claude fallback) cross-checked with Kronos.
 * Trades only open when the server-side rules pass (confidence, R:R, Kronos agreement, risk engine).
 */
(function () {
  'use strict';

  let currentTf = '15m';
  let isScanningAll = false;
  let autoTimer = null;
  const busy = new Set();
  const lastTrade = {};
  const TICKERS = 'BTC-USDT,ETH-USDT,SOL-USDT,BNB-USDT,XRP-USDT,DOGE-USDT,XAU-USD,EUR-USD';

  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const toast = (m) => { if (typeof window.showToast === 'function') window.showToast(m); };
  const fmtP = (p) => (!p ? '--' : p >= 100 ? `$${p.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` : `$${Number(p.toPrecision(6))}`);
  const fmtAge = (s) => (s == null ? '?' : s < 90 ? `${s}s ago` : s < 5400 ? `${Math.round(s / 60)}m ago` : `${(s / 3600).toFixed(1)}h ago`);
  const shortModel = (m) => String(m || '').replace('nvidia/', '').replace('claude:', 'Claude ');

  function init() {
    const tabBtn = document.querySelector('[data-target="view-vision-matrix"]');
    if (tabBtn) tabBtn.addEventListener('click', () => { loadMatrixData(); startAutoRefresh(); });
    document.getElementById('vm-tf-15m')?.addEventListener('click', () => switchTimeframe('15m'));
    document.getElementById('vm-tf-5m')?.addEventListener('click', () => switchTimeframe('5m'));
    document.getElementById('vm-btn-refresh')?.addEventListener('click', () => loadMatrixData(true));
    document.getElementById('vm-btn-scan-all')?.addEventListener('click', runBatchVisionAnalysis);
    // One delegated listener survives every re-render.
    document.getElementById('vm-charts-grid')?.addEventListener('click', (e) => {
      const b = e.target.closest('button[data-vm-action]');
      if (!b || b.disabled) return;
      triggerSingleAnalysis(b.dataset.inst, b.dataset.vmAction === 'trade');
    });
    paintTfButtons();
    document.getElementById('vm-auto-enabled')?.addEventListener('change', (e) => saveAuto({ enabled: e.target.checked }));
    document.querySelectorAll('.vm-auto-tf').forEach((cb) => cb.addEventListener('change', () => {
      const tfs = [...document.querySelectorAll('.vm-auto-tf')].filter((x) => x.checked).map((x) => x.value);
      if (!tfs.length) { cb.checked = true; toast('Keep at least one timeframe'); return; }
      saveAuto({ timeframes: tfs });
    }));
    loadAuto();
    setInterval(() => {
      const active = document.querySelector('.tab-content.active');
      if (active && active.id === 'view-vision-matrix' && !document.hidden) loadAuto();
    }, 15000);
  }

  async function saveAuto(body) {
    try {
      const r = await fetch('/api/v1/vision/auto', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      renderAuto(await r.json());
    } catch (e) { toast(`Auto-trade update failed: ${e.message}`); }
  }

  async function loadAuto() {
    try {
      const r = await fetch('/api/v1/vision/auto');
      if (r.ok) renderAuto(await r.json());
    } catch (e) { /* next poll */ }
  }

  function renderAuto(a) {
    const en = document.getElementById('vm-auto-enabled');
    if (en) en.checked = !!a.enabled;
    document.querySelectorAll('.vm-auto-tf').forEach((cb) => { cb.checked = (a.timeframes || []).includes(cb.value); });
    const badge = document.getElementById('vm-status-badge');
    let state;
    if (!a.enabled) state = 'AUTO OFF';
    else if (a.kill_switch) state = 'KILL SWITCH';
    else if (!a.autopilot_on) state = 'AUTOPILOT PAUSED';
    else state = a.running ? 'SCANNING' : 'AUTO ON';
    if (badge && !isScanningAll) badge.innerText = state;
    const nxt = (a.timeframes || []).map((tf) => a.next_scan && a.next_scan[tf] ? `${tf} ${new Date(a.next_scan[tf]).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}` : '').filter(Boolean).join(', ');
    const st = document.getElementById('vm-auto-status');
    if (st) st.innerHTML = `${esc(state)} &middot; scans ~25s after each candle closes &middot; next: ${esc(nxt || '--')} &middot; auto trades today: ${a.trades_today || 0} &middot; free vision models only (no Claude credits)`;
    const log = document.getElementById('vm-auto-log');
    if (log) {
      log.innerHTML = (a.log || []).map((x) => `<div>${esc(new Date(x.at).toLocaleTimeString())} ${esc(x.instrument_id || '')} ${esc(x.timeframe || '')} ${esc(x.signal || '')}${x.confidence_pct != null ? ' ' + Math.round(x.confidence_pct) + '%' : ''} &rarr; ${esc(x.result || '')}</div>`).join('') || '<div>No scans yet.</div>';
    }
  }

  function paintTfButtons() {
    for (const tf of ['15m', '5m']) {
      const b = document.getElementById(`vm-tf-${tf}`);
      if (!b) continue;
      const on = tf === currentTf;
      b.style.background = on ? 'var(--accent-cyan)' : 'transparent';
      b.style.color = on ? '#000' : 'var(--text-muted)';
      b.style.fontWeight = on ? '600' : '500';
    }
  }

  function switchTimeframe(tf) {
    if (currentTf === tf || isScanningAll) return;
    currentTf = tf;
    paintTfButtons();
    loadMatrixData(true);
  }

  function startAutoRefresh() {
    if (autoTimer) clearInterval(autoTimer);
    autoTimer = setInterval(() => {
      const active = document.querySelector('.tab-content.active');
      if (active && active.id === 'view-vision-matrix' && !document.hidden) loadMatrixData(false);
    }, 60000);
  }

  async function loadMatrixData(showToast = false) {
    const grid = document.getElementById('vm-charts-grid');
    if (!grid) return;
    if (showToast) toast(`Refreshing ${currentTf} charts...`);
    const tf = currentTf;
    try {
      const res = await fetch(`/api/v1/vision/matrix?timeframe=${tf}&tickers=${TICKERS}`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      if (tf !== currentTf) return; // user switched timeframe while loading
      renderMatrixCards(data.cards || []);
    } catch (err) {
      console.error('[VisionMatrix] matrix load failed:', err);
      if (!grid.querySelector('.vm-chart-card')) {
        grid.innerHTML = `<div style="color: var(--accent-red); padding: 30px; grid-column: 1 / -1;">Failed to load charts: ${esc(err.message)}</div>`;
      }
    }
  }

  function renderMatrixCards(cards) {
    const grid = document.getElementById('vm-charts-grid');
    if (!grid) return;
    if (!cards.length) {
      grid.innerHTML = '<div style="color: var(--text-muted); padding: 30px; grid-column: 1 / -1;">No tickers.</div>';
      return;
    }
    grid.innerHTML = cards.map(createCardHtml).join('');
  }

  function verdictHtml(ev) {
    if (!ev) return '<span style="color: var(--text-muted);">Not analysed yet</span>';
    if (ev.available === false) return '<span style="color: var(--accent-amber); font-weight: 600;">Vision model unavailable</span>';
    const conf = Math.round(ev.confidence_pct || 0);
    const col = ev.signal === 'BUY' ? 'var(--accent-emerald)' : ev.signal === 'SELL' ? 'var(--accent-red)' : 'var(--text-muted)';
    const tag = ev.meets_threshold
      ? `<span style="background:${col};color:#000;font-size:10px;font-weight:700;padding:2px 5px;border-radius:3px;margin-left:4px;">TRADEABLE</span>`
      : '';
    return `<span style="color:${col};font-weight:700;">${esc(ev.signal)} &bull; ${conf}%</span>${tag}`;
  }

  function createCardHtml(card) {
    const id = card.instrument_id;
    const ev = card.evaluation;
    const pos = card.position || 'NONE';
    const posBadge = pos === 'LONG'
      ? '<span style="background: rgba(16,185,129,.2); color: var(--accent-emerald); padding: 2px 6px; border-radius: 4px; font-size: 11px; font-weight: 600;">OPEN LONG</span>'
      : pos === 'SHORT'
        ? '<span style="background: rgba(239,68,68,.2); color: var(--accent-red); padding: 2px 6px; border-radius: 4px; font-size: 11px; font-weight: 600;">OPEN SHORT</span>'
        : '<span style="color: var(--text-muted); font-size: 11px;">FLAT</span>';
    const closed = card.market_open === false ? '<span style="color: var(--accent-amber); font-size: 11px;">MARKET CLOSED</span>' : '';

    let kronos = '--';
    let details = 'Press "Analyze" to have the vision model read this chart.';
    let meta = '';
    if (ev) {
      const kCol = ev.kronos_signal === 'BULLISH' ? 'var(--accent-emerald)' : ev.kronos_signal === 'BEARISH' ? 'var(--accent-red)' : 'var(--text-muted)';
      const km = Number(ev.kronos_move_pct || 0);
      kronos = `<span style="color:${kCol};font-weight:600;">${esc(ev.kronos_signal || 'NEUTRAL')} (${km > 0 ? '+' : ''}${km.toFixed(2)}%)</span>`;
      details = esc(ev.reason || '');
      const kl = ev.key_levels || {};
      const levels = ev.available !== false && ev.signal !== 'HOLD'
        ? `<div style="font-family: var(--font-mono); font-size: 11px; color: var(--text-secondary);">SL ${fmtP(kl.stop)} &middot; TP ${fmtP(kl.target)} &middot; R:R ${ev.rr != null ? Number(ev.rr).toFixed(2) : '--'}</div>`
        : '';
      const why = (ev.blockers || []).length && ev.available !== false
        ? `<div style="font-size: 11px; color: var(--accent-amber);">Not tradeable: ${esc(ev.blockers.join('; '))}</div>` : '';
      const warn = (ev.warnings || []).length ? `<div style="font-size: 10.5px; color: var(--text-muted);">${esc(ev.warnings.join('; '))}</div>` : '';
      const stale = ev.stale ? '<span style="color: var(--accent-amber);"> &middot; STALE, re-analyse</span>' : '';
      const drift = ev.drift_pct != null ? ` &middot; price ${ev.drift_pct > 0 ? '+' : ''}${ev.drift_pct.toFixed(2)}% since` : '';
      meta = `${levels}${why}${warn}<div style="font-size: 10.5px; color: var(--text-muted);">${esc(shortModel(ev.model_used))} &middot; ${Math.round((ev.latency_ms || 0) / 100) / 10}s &middot; ${fmtAge(ev.age_s)}${drift}${stale}</div>`;
    }
    const tradeMsg = lastTrade[`${id}:${currentTf}`];
    const tradeLine = tradeMsg ? `<div style="font-size: 11px; color: ${tradeMsg.ok ? 'var(--accent-emerald)' : 'var(--text-muted)'};">${esc(tradeMsg.text)}</div>` : '';

    const isBusy = busy.has(id);
    const chartImg = card.chart_b64
      ? `<img src="${card.chart_b64}" alt="${esc(id)} chart" style="width:100%;height:auto;border-radius:4px;display:block;border:1px solid var(--border-subtle);background:#0d1117;${isBusy ? 'opacity:.55;' : ''}" />`
      : `<div style="background:#0d1117;height:260px;display:flex;align-items:center;justify-content:center;color:var(--text-muted);border-radius:4px;">No ${esc(currentTf)} candles yet</div>`;
    const canTrade = pos === 'NONE' && card.market_open !== false && card.candles >= 30;
    const btn = 'flex:1;padding:6px 10px;font-size:12px;border-radius:4px;cursor:pointer;';

    return `
      <div class="vm-chart-card" id="vm-card-${esc(id)}" style="background: var(--surface-2); border: 1px solid ${isBusy ? 'var(--accent-cyan)' : 'var(--border-color)'}; border-radius: 8px; padding: 14px; display: flex; flex-direction: column; gap: 10px;">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <div style="display:flex;align-items:baseline;gap:8px;">
            <span style="font-weight:700;font-size:15px;color:var(--text-primary);font-family:var(--font-mono);">${esc(id)}</span>
            <span style="font-size:11px;background:var(--surface-3);padding:2px 5px;border-radius:3px;color:var(--text-muted);">${esc(currentTf)}</span>
            ${posBadge} ${closed}
          </div>
          <div style="font-family:var(--font-mono);font-size:14px;font-weight:600;color:var(--text-primary);">${fmtP(card.current_price)}</div>
        </div>
        <div>${chartImg}</div>
        <div style="background:var(--surface-3);border-radius:6px;padding:10px;font-size:12px;display:flex;flex-direction:column;gap:6px;">
          <div style="display:flex;justify-content:space-between;align-items:center;gap:8px;flex-wrap:wrap;">
            <div><span style="color:var(--text-muted);">Vision:</span> ${isBusy ? '<span style="color:var(--accent-cyan);">analysing... (up to ~45s)</span>' : verdictHtml(ev)}</div>
            <div><span style="color:var(--text-muted);">Kronos:</span> ${kronos}</div>
          </div>
          <div style="font-size:11.5px;color:var(--text-secondary);line-height:1.4;border-top:1px solid var(--border-subtle);padding-top:6px;">${details}</div>
          ${meta}${tradeLine}
        </div>
        <div style="display:flex;gap:8px;margin-top:auto;">
          <button data-vm-action="analyze" data-inst="${esc(id)}" ${isBusy ? 'disabled' : ''} style="${btn}border:1px solid var(--border-color);background:var(--surface-3);color:var(--text-primary);">Analyze</button>
          <button data-vm-action="trade" data-inst="${esc(id)}" ${isBusy || !canTrade ? 'disabled' : ''} title="${canTrade ? 'Analyse now and open the trade only if every rule passes' : 'Position open, market closed or not enough candles'}" style="${btn}border:none;background:var(--accent-emerald);color:#000;font-weight:600;${isBusy || !canTrade ? 'opacity:.45;cursor:not-allowed;' : ''}">Analyze &amp; trade if qualified</button>
        </div>
      </div>`;
  }

  async function triggerSingleAnalysis(instrumentId, executeTrade = false) {
    if (busy.has(instrumentId)) return null;
    busy.add(instrumentId);
    const tf = currentTf;
    loadMatrixData(false);
    try {
      const res = await fetch('/api/v1/vision/analyze', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ instrument_id: instrumentId, timeframe: tf, min_confidence: 65.0, execute_trade: executeTrade }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      const r = data.result || {};
      const t = data.trade_action || {};
      if (executeTrade) lastTrade[`${instrumentId}:${tf}`] = { ok: !!t.opened, text: t.detail || '' };
      toast(t.opened ? `Trade opened: ${t.detail}` : r.available === false
        ? `${instrumentId}: vision model unavailable`
        : `${instrumentId}: ${r.signal} ${Math.round(r.confidence_pct || 0)}%${executeTrade ? ` (${t.detail})` : ''}`);
      return data;
    } catch (err) {
      console.error(`[VisionMatrix] analyse ${instrumentId} failed:`, err);
      toast(`Analysis error on ${instrumentId}: ${err.message}`);
      return null;
    } finally {
      busy.delete(instrumentId);
      loadMatrixData(false);
    }
  }

  async function runBatchVisionAnalysis() {
    if (isScanningAll) return;
    isScanningAll = true;
    const btn = document.getElementById('vm-btn-scan-all');
    const badge = document.getElementById('vm-status-badge');
    const queue = TICKERS.split(',');
    let done = 0;
    let opened = 0;
    const total = queue.length;
    const setLabel = () => { if (btn) btn.innerText = `Analysing ${done}/${total}...`; };
    if (btn) { btn.disabled = true; btn.style.opacity = '0.7'; }
    if (badge) badge.innerText = 'SCANNING';
    setLabel();
    // 3 at a time: the vision model takes ~20-40s per chart.
    const worker = async () => {
      while (queue.length) {
        const sym = queue.shift();
        const d = await triggerSingleAnalysis(sym, true);
        if (d && d.trade_action && d.trade_action.opened) opened += 1;
        done += 1;
        setLabel();
      }
    };
    await Promise.all([worker(), worker(), worker()]);
    toast(`Vision scan finished: ${total} charts, ${opened} trade(s) opened`);
    if (btn) { btn.innerText = 'Analyze all & trade qualifying'; btn.disabled = false; btn.style.opacity = '1'; }
    loadAuto();
    isScanningAll = false;
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
