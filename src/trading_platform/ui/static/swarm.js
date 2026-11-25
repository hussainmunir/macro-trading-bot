/* Agent swarm: live canvas of the bot's agents passing real messages to each other, plus an X-style chatter feed.
 * Data: GET /api/v1/dashboard/swarm (agent states + messages).  Informational only; never touches trading. */
(function () {
  'use strict';
  const $ = (s, r) => (r || document).querySelector(s);
  const esc = (s) => String(s == null ? '' : s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const TONE = { ok: '#4fae84', warn: '#c9a45c', bad: '#de6b62', dim: '#6b7280', gold: '#e9c46a' };
  const REDUCED = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // id: [label, handle, initials, accent, x, y]
  const AG = {
    feeds: ['Market Feeds', 'feeds', 'MF', '#5aa9e6', 0.07, 0.50],
    scanner: ['Scanner', 'scanner', 'SC', '#c9a45c', 0.27, 0.50],
    setups: ['Setup Engine', 'setups', 'SE', '#9b8cd6', 0.50, 0.14],
    policy: ['Setup Policy', 'policy', 'SP', '#4fae84', 0.50, 0.38],
    risk: ['Risk Engine', 'risk', 'RK', '#de6b62', 0.50, 0.62],
    aigate: ['AI Trade Gate', 'aigate', 'AI', '#d68fc0', 0.50, 0.86],
    venue: ['Paper Venue', 'venue', 'PV', '#4fae84', 0.74, 0.50],
    guardian: ['Trade Guardian', 'guardian', 'TG', '#5aa9e6', 0.74, 0.82],
    operator: ['You', 'operator', 'OP', '#a19e96', 0.93, 0.28],
    research: ['Research Lab', 'research', 'RL', '#9b8cd6', 0.27, 0.86],
    health: ['Health Watchdog', 'health', 'HW', '#4fae84', 0.07, 0.86],
  };
  const EDGES = [['feeds', 'scanner'], ['scanner', 'setups'], ['scanner', 'policy'], ['scanner', 'risk'], ['scanner', 'aigate'],
    ['setups', 'venue'], ['policy', 'venue'], ['risk', 'venue'], ['aigate', 'venue'], ['venue', 'guardian'], ['venue', 'operator'],
    ['research', 'policy'], ['health', 'feeds'], ['health', 'research'], ['health', 'scanner'], ['guardian', 'operator']];
  const CHAIN = ['scanner', 'setups', 'policy', 'risk', 'aigate', 'venue'];

  const S = { agents: {}, nodes: {}, packets: [], bubbles: [], rings: [], queue: [], seen: new Set(), last: '',
    feed: [], quiet: false, w: 0, h: 0, dpr: 1, raf: 0, hover: null, stats: { msgs: 0, pass: 0, block: 0 }, first: true };

  function css() { return getComputedStyle(document.documentElement); }

  // ------------------------------------------------------------------ mount
  function mount() {
    const host = $('#view-overview');
    if (!host || $('#swarm-panel')) return;
    const el = document.createElement('div');
    el.className = 'panel swarm-panel'; el.id = 'swarm-panel';
    el.innerHTML = `
      <div class="panel-header">
        <h2 class="panel-title">Agent swarm <span class="swarm-live" id="swarm-live">LIVE</span></h2>
        <div class="swarm-ctl">
          <span class="swarm-stat" id="swarm-stat"></span>
          <label class="swarm-quiet"><input type="checkbox" id="swarm-quiet" checked> show routine checks</label>
        </div>
      </div>
      <div class="swarm-body">
        <div class="swarm-stage" id="swarm-stage"><canvas id="swarm-canvas"></canvas>
          <div class="swarm-tip" id="swarm-tip" hidden></div></div>
        <div class="swarm-feed" id="swarm-feed"><div class="swarm-empty">Waiting for the agents to talk...</div></div>
      </div>
      <div class="swarm-legend"><span><i style="background:${TONE.ok}"></i>passed / filled</span><span><i style="background:${TONE.warn}"></i>blocked by a gate</span><span><i style="background:${TONE.bad}"></i>failure / healing</span><span><i style="background:${TONE.dim}"></i>routine check</span><span><i style="background:${TONE.gold}"></i>trade chain</span></div>`;
    // Place it right below the ticker chart (the trading workspace). Walk up to the direct child of the overview.
    let anchor = $(':scope > .trading-workspace', host) || $('.metrics-grid', host);
    while (anchor && anchor.parentElement !== host) anchor = anchor.parentElement;
    if (anchor) host.insertBefore(el, anchor.nextElementSibling); else host.appendChild(el);
    S.quiet = true;
    $('#swarm-quiet').addEventListener('change', (e) => { S.quiet = e.target.checked; renderFeed(); });
    const cv = $('#swarm-canvas');
    new ResizeObserver(resize).observe($('#swarm-stage'));
    cv.addEventListener('mousemove', (e) => { const r = cv.getBoundingClientRect(); S.hover = hit(e.clientX - r.left, e.clientY - r.top); tip(e.clientX - r.left, e.clientY - r.top); });
    cv.addEventListener('mouseleave', () => { S.hover = null; tip(); });
    for (const [id, a] of Object.entries(AG)) S.nodes[id] = { id, label: a[0], handle: a[1], ini: a[2], col: a[3], ax: a[4], ay: a[5], x: 0, y: 0, ph: Math.random() * 6.28, pulse: 0, msgs: 0 };
    resize();
  }

  function resize() {
    const st = $('#swarm-stage'), cv = $('#swarm-canvas'); if (!st || !cv) return;
    S.dpr = Math.min(window.devicePixelRatio || 1, 2);
    S.w = st.clientWidth; S.h = Math.max(400, Math.min(480, Math.round(S.w * 0.6)));
    st.style.height = S.h + 'px';
    cv.width = Math.round(S.w * S.dpr); cv.height = Math.round(S.h * S.dpr);
    cv.style.width = S.w + 'px'; cv.style.height = S.h + 'px';
  }

  const visible = () => { const p = $('#swarm-panel'); return !!(p && p.offsetParent !== null && !document.hidden); };
  const pos = (n) => ({ x: n.x, y: n.y });
  function hit(mx, my) { for (const n of Object.values(S.nodes)) if ((mx - n.x) ** 2 + (my - n.y) ** 2 < 28 * 28) return n.id; return null; }

  function tip(mx, my) {
    const t = $('#swarm-tip'); if (!t) return;
    if (!S.hover) { t.hidden = true; return; }
    const n = S.nodes[S.hover], a = S.agents[S.hover] || {};
    const bits = Object.entries(a).filter(([, v]) => v !== null && v !== undefined).map(([k, v]) => `${k.replace('_', ' ')}: ${v}`);
    t.innerHTML = `<b>${esc(n.label)}</b> <span>@${esc(n.handle)}</span><br>${esc(bits.join(' · ') || 'no telemetry')}<br>${n.msgs} messages this session`;
    t.style.left = Math.min(S.w - 210, mx + 14) + 'px'; t.style.top = Math.max(4, my - 10) + 'px'; t.hidden = false;
  }

  // ------------------------------------------------------------------ events -> motion
  function send(from, to, tone, text, opts) {
    const a = S.nodes[from], b = S.nodes[to]; if (!a || !b) return;
    const o = opts || {};
    S.packets.push({ a, b, tone, t: 0, speed: o.speed || (0.55 + Math.random() * 0.25), bend: (Math.random() - 0.5) * 0.35, text: o.bubble === false ? '' : text, trail: [], big: !!o.big, col: o.col || TONE[tone] || TONE.dim });
    a.pulse = Math.max(a.pulse, 0.6);
  }

  function dispatch(m) {
    const n = S.nodes[m.from]; const t = S.nodes[m.to];
    if (n) n.msgs++; if (t) t.msgs++;
    S.stats.msgs++;
    if (m.tone === 'warn') S.stats.block++;
    if (m.kind === 'SIGNAL_TAKEN') {
      S.stats.pass++;
      CHAIN.forEach((id, i) => { if (i) setTimeout(() => send(CHAIN[i - 1], id, 'ok', '', { speed: 1.1, col: TONE.gold, big: true, bubble: false }), i * 260); });
      setTimeout(() => send('scanner', 'venue', 'ok', m.text, { speed: 0.9, col: TONE.gold, big: true }), CHAIN.length * 260);
    } else send(m.from, m.to, m.tone, m.text);
  }

  function enqueue(msgs) {
    for (const m of msgs) {
      if (S.seen.has(m.id)) continue;
      S.seen.add(m.id); S.last = m.id;
      S.feed.unshift(m);
    }
    if (S.feed.length > 80) S.feed.length = 80;
    const fresh = msgs.filter((m) => !S.first || true);
    // on first load only animate the last few; afterwards animate all (routine ones are thinned out)
    const todo = S.first ? fresh.slice(-6) : fresh;
    let dimN = 0;
    for (const m of todo) { if (m.tone === 'dim' && (dimN++ % 4)) continue; S.queue.push(m); }
    if (S.queue.length > 60) S.queue = S.queue.filter((m) => m.tone !== 'dim').slice(-60);
    S.first = false;
  }

  // ------------------------------------------------------------------ feed (X style)
  const ago = (iso) => { const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000); return s < 60 ? `${Math.floor(s)}s` : s < 3600 ? `${Math.floor(s / 60)}m` : `${Math.floor(s / 3600)}h`; };
  function renderFeed() {
    const el = $('#swarm-feed'); if (!el) return;
    const list = S.feed.filter((m) => S.quiet || m.tone !== 'dim').slice(0, 40);
    if (!list.length) { el.innerHTML = '<div class="swarm-empty">Agents are quiet. Routine checks are hidden.</div>'; return; }
    el.innerHTML = list.map((m) => {
      const f = AG[m.from] || ['?', '?', '?', '#888'], t = AG[m.to];
      return `<div class="swarm-post tone-${esc(m.tone)}"><div class="swarm-ava" style="background:${f[3]}22;color:${f[3]};border-color:${f[3]}">${f[2]}</div>
        <div class="swarm-pbody"><div class="swarm-phead"><b>${esc(f[0])}</b> <span>@${esc(f[1])} · ${ago(m.time)}</span></div>
        <div class="swarm-ptext">${t ? `<em>@${esc(t[1])}</em> ` : ''}${esc(m.text)}</div></div></div>`;
    }).join('');
  }

  // ------------------------------------------------------------------ data
  async function poll() {
    if (!visible()) return;
    try {
      const r = await fetch('/api/v1/dashboard/swarm' + (S.last ? `?since=${encodeURIComponent(S.last)}` : ''));
      if (!r.ok) throw new Error(r.status);
      const d = await r.json();
      S.agents = d.agents || {};
      if (d.domain_agents) updateDomainAgents(d.domain_agents);
      if (d.messages && d.messages.length) enqueue(d.messages);
      renderFeed(); status();
      const lv = $('#swarm-live'); if (lv) { lv.textContent = 'LIVE'; lv.classList.remove('off'); }
    } catch (e) { const lv = $('#swarm-live'); if (lv) { lv.textContent = 'OFFLINE'; lv.classList.add('off'); } }
  }

  function status() {
    const el = $('#swarm-stat'); if (!el) return;
    const sc = S.agents.scanner || {}, v = S.agents.venue || {};
    el.textContent = `${sc.paused ? 'autopilot paused' : 'autopilot on'} · ${v.positions ?? 0} open · ${S.stats.msgs} msgs · ${S.stats.block} blocked · ${S.stats.pass} trades`;
  }

  function updateDomainAgents(da) {
    const m = da.metals_agent || {}, c = da.crypto_agent || {};
    const setTxt = (id, val) => { const el = $(id); if (el) el.textContent = val; };
    setTxt('#metals-agent-scans', m.scans_total ?? 0);
    setTxt('#metals-agent-signals', m.signals_triggered ?? 0);
    setTxt('#metals-agent-trades', m.trades_opened ?? 0);
    setTxt('#metals-agent-last', m.last_setup ? `${m.last_instrument || ''} (${m.last_setup})` : (m.last_instrument || '-'));
    setTxt('#crypto-agent-scans', c.scans_total ?? 0);
    setTxt('#crypto-agent-signals', c.signals_triggered ?? 0);
    setTxt('#crypto-agent-trades', c.trades_opened ?? 0);
    setTxt('#crypto-agent-last', c.last_setup ? `${c.last_instrument || ''} (${c.last_setup})` : (c.last_instrument || '-'));
  }

  // ------------------------------------------------------------------ drawing
  const bez = (a, b, bend, t) => {
    const mx = (a.x + b.x) / 2 - (b.y - a.y) * bend, my = (a.y + b.y) / 2 + (b.x - a.x) * bend;
    const u = 1 - t; return { x: u * u * a.x + 2 * u * t * mx + t * t * b.x, y: u * u * a.y + 2 * u * t * my + t * t * b.y };
  };
  function stateCol(id) {
    const a = S.agents[id]; if (!a) return TONE.ok;
    if (a.paused) return TONE.dim;
    return a.state === 'failing' || a.state === 'halted' ? TONE.bad : a.state === 'degraded' || a.state === 'restarting' ? TONE.warn : TONE.ok;
  }
  function wrap(ctx, text, maxW) {
    const words = String(text).split(' '), lines = []; let cur = '';
    for (const w of words) { const t = cur ? cur + ' ' + w : w; if (ctx.measureText(t).width > maxW && cur) { lines.push(cur); cur = w; } else cur = t; if (lines.length >= 3) break; }
    if (cur && lines.length < 3) lines.push(cur); return lines;
  }

  let lastT = 0, lastDrain = 0, amb = 0;
  function frame(ts) {
    S.raf = requestAnimationFrame(frame);
    if (!visible()) return;
    const dt = Math.min(0.05, (ts - lastT) / 1000 || 0.016); lastT = ts;
    const cv = $('#swarm-canvas'); if (!cv) return;
    const ctx = cv.getContext('2d'); ctx.setTransform(S.dpr, 0, 0, S.dpr, 0, 0);
    ctx.clearRect(0, 0, S.w, S.h);
    const W = S.w, H = S.h, padX = 46, padY = 34;
    // nodes drift gently around their anchors (swarm feel)
    for (const n of Object.values(S.nodes)) {
      n.ph += dt * 0.6;
      const dx = REDUCED ? 0 : Math.sin(n.ph) * 6, dy = REDUCED ? 0 : Math.cos(n.ph * 0.83) * 6;
      n.x = padX + n.ax * (W - 2 * padX) + dx; n.y = padY + n.ay * (H - 2 * padY) + dy; n.pulse = Math.max(0, n.pulse - dt * 1.4);
    }
    // links
    ctx.lineWidth = 1;
    for (const [a, b] of EDGES) {
      const A = S.nodes[a], B = S.nodes[b];
      ctx.strokeStyle = 'rgba(161,158,150,0.13)'; ctx.setLineDash(a === 'health' ? [3, 5] : []);
      ctx.beginPath(); ctx.moveTo(A.x, A.y); ctx.lineTo(B.x, B.y); ctx.stroke();
    }
    ctx.setLineDash([]);
    // ambient heartbeat particles so the swarm never looks dead
    amb += dt; if (amb > 0.9 && !REDUCED) { amb = 0; const e = EDGES[Math.floor(Math.random() * EDGES.length)]; send(e[0], e[1], 'dim', '', { speed: 0.35, bubble: false, col: 'rgba(161,158,150,0.55)' }); S.nodes[e[0]].pulse = 0; }
    // drain the message queue at a readable pace
    if (ts - lastDrain > 170 && S.queue.length) { lastDrain = ts; dispatch(S.queue.shift()); }
    // packets
    for (let i = S.packets.length - 1; i >= 0; i--) {
      const p = S.packets[i]; p.t += dt * p.speed;
      const pt = bez(p.a, p.b, p.bend, Math.min(1, p.t)); p.trail.push(pt); if (p.trail.length > 14) p.trail.shift();
      if (p.t >= 1) {
        p.b.pulse = 1; S.rings.push({ x: p.b.x, y: p.b.y, r: 18, a: 0.6, col: p.col });
        if (p.text) { S.bubbles.push({ n: p.b, text: p.text, col: p.col, t: 0 }); if (S.bubbles.length > 4) S.bubbles.shift(); }
        S.packets.splice(i, 1); continue;
      }
      for (let k = 0; k < p.trail.length; k++) {
        const q = p.trail[k], f = k / p.trail.length; ctx.globalAlpha = f * 0.55; ctx.fillStyle = p.col;
        ctx.beginPath(); ctx.arc(q.x, q.y, (p.big ? 3.6 : 2.4) * f + 0.4, 0, 6.283); ctx.fill();
      }
      ctx.globalAlpha = 1; ctx.shadowColor = p.col; ctx.shadowBlur = p.big ? 14 : 8; ctx.fillStyle = p.col;
      ctx.beginPath(); ctx.arc(pt.x, pt.y, p.big ? 4.2 : 3, 0, 6.283); ctx.fill(); ctx.shadowBlur = 0;
    }
    // ripple rings
    for (let i = S.rings.length - 1; i >= 0; i--) {
      const r = S.rings[i]; r.r += dt * 55; r.a -= dt * 1.2; if (r.a <= 0) { S.rings.splice(i, 1); continue; }
      ctx.globalAlpha = r.a; ctx.strokeStyle = r.col; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.arc(r.x, r.y, r.r, 0, 6.283); ctx.stroke();
    }
    ctx.globalAlpha = 1;
    // nodes
    const bg = css().getPropertyValue('--bg-panel').trim() || '#121417';
    for (const n of Object.values(S.nodes)) {
      const R = 19 + n.pulse * 3, sc = stateCol(n.id), hov = S.hover === n.id;
      ctx.shadowColor = n.col; ctx.shadowBlur = 6 + n.pulse * 18;
      ctx.fillStyle = bg; ctx.beginPath(); ctx.arc(n.x, n.y, R, 0, 6.283); ctx.fill(); ctx.shadowBlur = 0;
      ctx.lineWidth = hov ? 3 : 2; ctx.strokeStyle = n.col; ctx.beginPath(); ctx.arc(n.x, n.y, R, 0, 6.283); ctx.stroke();
      ctx.fillStyle = n.col + '26'; ctx.beginPath(); ctx.arc(n.x, n.y, R - 2, 0, 6.283); ctx.fill();
      ctx.fillStyle = n.col; ctx.font = '700 12px system-ui, sans-serif'; ctx.textAlign = 'center'; ctx.textBaseline = 'middle'; ctx.fillText(n.ini, n.x, n.y + 0.5);
      ctx.fillStyle = sc; ctx.strokeStyle = bg; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(n.x + R * 0.72, n.y - R * 0.72, 4.5, 0, 6.283); ctx.fill(); ctx.stroke();
      ctx.fillStyle = 'rgba(214,211,203,0.85)'; ctx.font = '500 11px system-ui, sans-serif'; ctx.textBaseline = 'top'; ctx.fillText(n.label, n.x, n.y + R + 5);
    }
    // speech bubbles (like replies on X)
    ctx.font = '11px system-ui, sans-serif'; ctx.textAlign = 'left'; ctx.textBaseline = 'top';
    for (let i = S.bubbles.length - 1; i >= 0; i--) {
      const b = S.bubbles[i]; b.t += dt; if (b.t > 4.2) { S.bubbles.splice(i, 1); continue; }
      const alpha = b.t < 0.25 ? b.t / 0.25 : b.t > 3.5 ? Math.max(0, (4.2 - b.t) / 0.7) : 1;
      const lines = wrap(ctx, b.text, 168), bw = 180, bh = lines.length * 14 + 10;
      let bx = b.n.x - bw / 2, by = b.n.y - 30 - bh - b.t * 2;
      bx = Math.max(4, Math.min(W - bw - 4, bx)); by = Math.max(4, by);
      ctx.globalAlpha = alpha * 0.96; ctx.fillStyle = '#1b1e23'; ctx.strokeStyle = b.col; ctx.lineWidth = 1;
      ctx.beginPath(); ctx.roundRect(bx, by, bw, bh, 8); ctx.fill(); ctx.stroke();
      ctx.fillStyle = '#d6d3cb'; lines.forEach((l, k) => ctx.fillText(l, bx + 6, by + 5 + k * 14));
    }
    ctx.globalAlpha = 1;
  }

  function init() {
    mount();
    if (!$('#swarm-panel')) return;
    poll(); setInterval(poll, 2500); setInterval(renderFeed, 15000);
    S.raf = requestAnimationFrame(frame);
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
