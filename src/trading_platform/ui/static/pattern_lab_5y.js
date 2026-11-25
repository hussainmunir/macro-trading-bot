/**
 * 5Y Pattern Lab & Historical Analog Time-Machine Controller
 * Displays walk-forward auto-promoted 2018-2026 strategies, enables live setup toggles,
 * triggers on-demand 5Y pattern discovery, and lets operators query the 5Y Analog Matcher.
 */
(function () {
  'use strict';

  let _lastStatusData = null;

  function init() {
    const mineBtn = document.getElementById('pl5y-btn-discover');
    if (mineBtn) mineBtn.addEventListener('click', runDiscoveryNow);

    const analogBtn = document.getElementById('pl5y-btn-analog');
    if (analogBtn) analogBtn.addEventListener('click', loadAnalogs);

    const filterSel = document.getElementById('pl5y-market-filter');
    if (filterSel) {
      filterSel.addEventListener('change', () => {
        if (_lastStatusData) renderStatus(_lastStatusData);
      });
    }

    const tabBtn = document.querySelector('[data-target="view-pattern-lab-5y"]');
    if (tabBtn) {
      tabBtn.addEventListener('click', () => {
        refreshPatternLab5Y();
      });
    }
  }

  async function refreshPatternLab5Y() {
    try {
      const res = await fetch('/api/v1/patterns-5y/status');
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data = await res.json();
      renderStatus(data);
    } catch (err) {
      console.error('[PatternLab5Y] Failed to load status:', err);
    }
    loadAnalogs();
  }

  window.refreshPatternLab5Y = refreshPatternLab5Y;

  function renderStatus(data) {
    _lastStatusData = data;
    const barsEl = document.getElementById('pl5y-bars-count');
    const candEl = document.getElementById('pl5y-candidates-count');
    const promEl = document.getElementById('pl5y-promoted-count');
    const breakdownEl = document.getElementById('pl5y-promoted-breakdown');
    const metaEl = document.getElementById('pl5y-last-run');

    const allStrats = data.strategies || [];
    const xauCnt = data.xau_promoted_count ?? allStrats.filter((s) => (s.asset_scope === 'XAU-USD') || String(s.setup_name || '').startsWith('Hist5Y_XAU_')).length;
    const cryptoCnt = data.crypto_promoted_count ?? (allStrats.length - xauCnt);

    if (barsEl) barsEl.textContent = (data.total_raw_bars_scanned || 0).toLocaleString();
    if (candEl) candEl.textContent = (data.candidates_tested || 0).toLocaleString();
    if (promEl) promEl.textContent = String(data.promoted_count || 0);
    if (breakdownEl) breakdownEl.textContent = `XAU-USD: ${xauCnt} · Crypto: ${cryptoCnt} → Swarm Gate`;
    if (metaEl) {
      const ts = data.generated_at ? data.generated_at.slice(0, 19).replace('T', ' ') + ' UTC' : 'Never';
      metaEl.textContent = data.running
        ? 'Discovery scan running across historical archives...'
        : `Last run: ${ts} (${data.runtime_seconds || 0}s) · XAU ${data.xau_cost_round_trip_pct || 0.08}% / Crypto ${data.cost_round_trip_pct || 0.26}%`;
    }

    const tbody = document.getElementById('pl5y-strategies-tbody');
    if (!tbody) return;
    const filterVal = document.getElementById('pl5y-market-filter')?.value || 'ALL';
    const strats = allStrats.filter((s) => {
      const scope = s.asset_scope || (String(s.setup_name || '').startsWith('Hist5Y_XAU_') ? 'XAU-USD' : 'CRYPTO');
      if (filterVal === 'XAU-USD') return scope === 'XAU-USD';
      if (filterVal === 'CRYPTO') return scope !== 'XAU-USD';
      return true;
    });
    if (!strats.length) {
      tbody.innerHTML = '<tr><td colspan="9" style="text-align:center;color:var(--text-muted);padding:18px;">No matching promoted strategies. Click "Re-Mine 5Y History Now" or switch market filter.</td></tr>';
      return;
    }

    tbody.innerHTML = strats.map((s) => {
      const d = s.discover || {};
      const v = s.validate || {};
      const f = s.final || {};
      const isXau = s.asset_scope === 'XAU-USD' || String(s.setup_name || '').startsWith('Hist5Y_XAU_');
      const scopeBadge = isXau
        ? '<span style="background:rgba(245,158,11,0.18);color:#fbbf24;border:1px solid rgba(245,158,11,0.45);padding:1px 6px;border-radius:4px;font-size:10px;font-weight:700;margin-right:6px;">XAU-USD</span>'
        : '<span style="background:rgba(56,189,248,0.15);color:#38bdf8;border:1px solid rgba(56,189,248,0.4);padding:1px 6px;border-radius:4px;font-size:10px;font-weight:700;margin-right:6px;">CRYPTO</span>';
      const scopeCell = isXau
        ? `<div style="font-size:11px;font-weight:600;color:#fbbf24;">XAU-USD</div><div style="font-size:10px;color:var(--text-muted);">${s.periods_label || 'Gold'}</div>`
        : `${s.coins_profitable || 0}/${s.coins_traded || 0} coins`;
      const dirBadge = s.direction === 'LONG'
        ? '<span style="color:var(--accent-emerald);font-weight:700;">LONG</span>'
        : '<span style="color:var(--accent-red);font-weight:700;">SHORT</span>';
      const stateBadge = s.enabled
        ? '<span class="badge-status badge-approved">ACTIVE</span>'
        : '<span class="badge-status badge-rejected">DISABLED</span>';
      const btnLabel = s.enabled ? 'Disable' : 'Enable';

      return `
        <tr>
          <td>
            <div style="font-weight:600;color:var(--text-primary);font-family:var(--font-mono);font-size:12px;">${scopeBadge}${s.setup_name}</div>
            <div style="font-size:11px;color:var(--text-muted);max-width:340px;white-space:normal;line-height:1.35;margin-top:3px;">${s.ai_rationale || ''}</div>
          </td>
          <td><span style="background:var(--surface-3);padding:2px 6px;border-radius:4px;font-family:var(--font-mono);font-size:11px;">${s.timeframe}</span></td>
          <td>${dirBadge}</td>
          <td style="font-family:var(--font-mono);font-size:12px;">${s.sl_atr}x / ${s.tp_atr}x<br><span style="color:var(--text-muted);font-size:11px;">R:R ${s.rr} · ${s.hold_bars}b</span></td>
          <td style="font-family:var(--font-mono);font-size:12px;">PF <b>${d.pf || 0}</b><br><span style="color:var(--text-muted);font-size:11px;">n=${d.n || 0} · ${d.wr || 0}%</span></td>
          <td style="font-family:var(--font-mono);font-size:12px;">PF <b>${v.pf || 0}</b><br><span style="color:var(--text-muted);font-size:11px;">n=${v.n || 0} · ${v.wr || 0}%</span></td>
          <td style="font-family:var(--font-mono);font-size:12px;color:var(--accent-emerald);">PF <b>${f.pf || 0}</b><br><span style="color:var(--text-muted);font-size:11px;">n=${f.n || 0} · ${f.wr || 0}%</span></td>
          <td style="font-family:var(--font-mono);font-size:12px;">${scopeCell}</td>
          <td>
            ${stateBadge}
            <button class="btn-secondary pl5y-toggle-btn" data-setup="${s.setup_name}" data-next="${!s.enabled}" style="margin-left:6px;padding:3px 8px;font-size:11px;">${btnLabel}</button>
          </td>
        </tr>
      `;
    }).join('');

    tbody.querySelectorAll('.pl5y-toggle-btn').forEach((btn) => {
      btn.addEventListener('click', async () => {
        const setupName = btn.getAttribute('data-setup');
        const nextEnabled = btn.getAttribute('data-next') === 'true';
        try {
          const r = await fetch('/api/v1/patterns-5y/toggle', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ setup_name: setupName, enabled: nextEnabled }),
          });
          if (r.ok) {
            if (typeof window.showToast === 'function') window.showToast(`${setupName} ${nextEnabled ? 'enabled' : 'disabled'}.`);
            refreshPatternLab5Y();
          }
        } catch (e) {
          console.error('[PatternLab5Y] Toggle error:', e);
        }
      });
    });
  }

  async function runDiscoveryNow() {
    const btn = document.getElementById('pl5y-btn-discover');
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Mining 5Y History...';
    }
    if (typeof window.showToast === 'function') {
      window.showToast('Mining 2018-2026 historical bars for walk-forward strategies...');
    }
    try {
      const res = await fetch('/api/v1/patterns-5y/discover', { method: 'POST' });
      const data = await res.json();
      renderStatus(data);
      if (typeof window.showToast === 'function') {
        window.showToast(`5Y Pattern Discovery finished: ${data.promoted_count || 0} walk-forward strategies active.`);
      }
    } catch (err) {
      console.error('[PatternLab5Y] Discovery error:', err);
    } finally {
      if (btn) {
        btn.disabled = false;
        btn.textContent = 'Re-Mine 5Y History Now';
      }
    }
  }

  async function loadAnalogs() {
    const sym = document.getElementById('pl5y-analog-sym')?.value || 'BTC-USDT';
    const tf = document.getElementById('pl5y-analog-tf')?.value || '1h';
    const dir = document.getElementById('pl5y-analog-dir')?.value || 'LONG';
    const summaryEl = document.getElementById('pl5y-analog-summary');
    const tbody = document.getElementById('pl5y-analog-tbody');
    if (summaryEl) summaryEl.textContent = `Searching 2018-2026 archive for ${sym} (${tf} ${dir}) historical twins...`;

    try {
      const res = await fetch(`/api/v1/patterns-5y/analogs?instrument_id=${encodeURIComponent(sym)}&timeframe=${encodeURIComponent(tf)}&direction=${encodeURIComponent(dir)}`);
      const d = await res.json();
      if (summaryEl) {
        const pfCol = (d.profit_factor || 1) >= 1.25 ? 'var(--accent-emerald)' : ((d.profit_factor || 1) < 0.85 ? 'var(--accent-red)' : 'var(--accent-amber)');
        summaryEl.innerHTML = d.empirical
          ? `<span style="color:${pfCol};font-weight:700;">${d.summary}</span>`
          : `<span style="color:var(--text-muted);">${d.summary || 'No historical matches available.'}</span>`;
      }
      if (tbody) {
        const twins = d.top_analogs || [];
        if (!twins.length) {
          tbody.innerHTML = '<tr><td colspan="5" style="text-align:center;color:var(--text-muted);padding:12px;">No analog matches found.</td></tr>';
        } else {
          tbody.innerHTML = twins.map((t) => {
            const oCol = t.outcome_r > 0 ? 'var(--accent-emerald)' : 'var(--accent-red)';
            return `
              <tr>
                <td style="font-family:var(--font-mono);font-weight:600;">${t.symbol}</td>
                <td style="font-family:var(--font-mono);color:var(--text-muted);">${t.timestamp} UTC</td>
                <td style="font-family:var(--font-mono);">${t.similarity_pct}%</td>
                <td style="font-family:var(--font-mono);color:${oCol};font-weight:700;">${t.outcome_r > 0 ? '+' : ''}${t.outcome_r}R</td>
                <td><span style="background:var(--surface-3);padding:2px 6px;border-radius:4px;font-size:11px;">${t.hit}</span></td>
              </tr>
            `;
          }).join('');
        }
      }
    } catch (err) {
      if (summaryEl) summaryEl.textContent = `Analog search error: ${err.message}`;
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
