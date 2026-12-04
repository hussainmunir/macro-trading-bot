let isKillActive = false;
let currentInstrument = 'BTC-USDT';
let currentOrderSide = 'buy';
let currentTimeframe = '1m';
let currentMarketPrice = 67450.0;
let cachedCandles = [];
let cachedIndicators = {};

// -----------------------------------------------------------------------------
// Interactive High-Performance Canvas Chart Engine
// -----------------------------------------------------------------------------
class CandlestickChart {
  constructor(canvasId) {
    this.canvas = document.getElementById(canvasId);
    if (!this.canvas) return;
    this.ctx = this.canvas.getContext('2d');
    this.candles = [];
    this.indicators = {};
    this.hoverIndex = -1;
    this.dpr = window.devicePixelRatio || 1;

    // Viewport Zoom & Pan State (TradingView-style interactive inspection)
    this.visibleCount = 60;      // Number of candles visible at once
    this.panOffset = 0;          // Offset in candles from right (0 = pinned to latest)
    this.minVisible = 10;        // Max zoom in
    this.maxVisible = 200;       // Max zoom out
    this.isDragging = false;
    this.dragStartX = 0;
    this.dragStartPanOffset = 0;

    this.setupResize();
    this.setupInteractivity();
    this.setupZoomControls();
  }

  setupResize() {
    const resize = () => {
      if (!this.canvas) return;
      const parent = this.canvas.parentElement;
      const rect = parent ? parent.getBoundingClientRect() : null;
      let displayWidth = rect && rect.width > 50 ? rect.width : (parent ? parent.clientWidth : 0);
      let displayHeight = rect && rect.height > 50 ? rect.height : (parent ? parent.clientHeight : 0);

      // Robust fallback if container measurement hasn't finalized yet
      if (!displayWidth || displayWidth < 200) displayWidth = 800;
      if (!displayHeight || displayHeight < 200) displayHeight = 380;

      this.dpr = window.devicePixelRatio || 1;
      this.canvas.width = Math.floor(displayWidth * this.dpr);
      this.canvas.height = Math.floor(displayHeight * this.dpr);

      this.draw();
    };

    window.addEventListener('resize', resize);
    if (this.canvas.parentElement && window.ResizeObserver) {
      this.resizeObserver = new ResizeObserver(() => resize());
      this.resizeObserver.observe(this.canvas.parentElement);
    }
    resize();
    setTimeout(resize, 60);
    setTimeout(resize, 250);
  }

  setupInteractivity() {
    if (!this.canvas) return;

    // Mouse Move: Crosshair & Drag Pan
    this.canvas.addEventListener('mousemove', (e) => {
      const rect = this.canvas.getBoundingClientRect();
      const x = e.clientX - rect.left;
      this.mouseY = e.clientY - rect.top;

      if (this.isDragging) {
        const dx = x - this.dragStartX;
        const displayWidth = rect.width || (this.canvas.width / this.dpr);
        const chartWidth = Math.max(10, displayWidth - 70);
        const candleWidth = chartWidth / Math.max(1, this.visibleCount);
        const deltaCandles = Math.round(dx / candleWidth);
        const maxOffset = Math.max(0, this.candles.length - this.visibleCount);
        this.panOffset = Math.max(0, Math.min(maxOffset, this.dragStartPanOffset + deltaCandles));
        this.draw();
        return;
      }

      // Hover Crosshair
      const { visibleCandles, startIndex } = this.getVisibleRange();
      const displayWidth = rect.width || (this.canvas.width / this.dpr);
      const chartWidth = Math.max(10, displayWidth - 70);
      const candleSlot = chartWidth / Math.max(1, visibleCandles.length);
      const localIdx = Math.floor(x / candleSlot);
      if (localIdx >= 0 && localIdx < visibleCandles.length) {
        this.hoverIndex = startIndex + localIdx;
        this.draw();
      }
    });

    // Mouse Drag Pan Start
    this.canvas.addEventListener('mousedown', (e) => {
      if (e.button !== 0) return; // Left click only
      this.isDragging = true;
      const rect = this.canvas.getBoundingClientRect();
      this.dragStartX = e.clientX - rect.left;
      this.dragStartPanOffset = this.panOffset;
      this.canvas.style.cursor = 'grabbing';
    });

    // Drag Pan End
    window.addEventListener('mouseup', () => {
      if (this.isDragging) {
        this.isDragging = false;
        if (this.canvas) this.canvas.style.cursor = 'crosshair';
      }
    });

    this.canvas.addEventListener('mouseleave', () => {
      this.hoverIndex = -1;
      this.draw();
    });

    // Mouse Wheel Zoom (Scroll Up = Zoom In, Scroll Down = Zoom Out)
    this.canvas.addEventListener('wheel', (e) => {
      e.preventDefault();
      const zoomStep = Math.max(2, Math.round(this.visibleCount * 0.12));
      if (e.deltaY < 0) {
        // Zoom In
        this.zoom(-zoomStep);
      } else {
        // Zoom Out
        this.zoom(zoomStep);
      }
    }, { passive: false });
  }

  setupZoomControls() {
    document.getElementById('btn-chart-zoom-in')?.addEventListener('click', () => {
      this.zoom(-Math.max(3, Math.round(this.visibleCount * 0.15)));
    });
    document.getElementById('btn-chart-zoom-out')?.addEventListener('click', () => {
      this.zoom(Math.max(3, Math.round(this.visibleCount * 0.15)));
    });
    document.getElementById('btn-chart-reset-view')?.addEventListener('click', () => {
      this.resetView();
    });
  }

  zoom(delta) {
    const prevCount = this.visibleCount;
    this.visibleCount = Math.max(this.minVisible, Math.min(this.maxVisible, this.visibleCount + delta));
    const maxOffset = Math.max(0, this.candles.length - this.visibleCount);
    this.panOffset = Math.min(this.panOffset, maxOffset);
    if (this.visibleCount !== prevCount) {
      this.draw();
    }
  }

  resetView() {
    this.visibleCount = Math.min(60, Math.max(20, this.candles.length));
    this.panOffset = 0;
    this.draw();
    showToast('Chart view reset to latest candles');
  }

  getVisibleRange() {
    const total = this.candles.length;
    if (total === 0) return { visibleCandles: [], startIndex: 0, endIndex: 0 };
    const count = Math.min(total, this.visibleCount);
    const endIndex = Math.max(count, total - this.panOffset);
    const startIndex = Math.max(0, endIndex - count);
    const visibleCandles = this.candles.slice(startIndex, endIndex);
    return { visibleCandles, startIndex, endIndex };
  }

  setData(candles, indicators, currentPrice = null) {
    this.candles = candles || [];
    this.indicators = indicators || {};
    this.currentPrice = currentPrice || (this.candles.length ? this.candles[this.candles.length - 1].close : null);

    // Automatically keep viewport bounds sane
    const maxOffset = Math.max(0, this.candles.length - this.visibleCount);
    this.panOffset = Math.min(this.panOffset, maxOffset);

    this.draw();
    requestAnimationFrame(() => this.draw());
    setTimeout(() => this.draw(), 50);
  }

  setPositions(list) {
    this.positions = Array.isArray(list) ? list : [];
    this.draw();
  }

  draw() {
    if (!this.canvas || !this.ctx) return;
    const ctx = this.ctx;
    const dpr = this.dpr || 1;

    if (this.canvas.width === 0 || this.canvas.height === 0) {
      const parent = this.canvas.parentElement;
      const w = (parent && parent.clientWidth > 50) ? parent.clientWidth : 800;
      const h = (parent && parent.clientHeight > 50) ? parent.clientHeight : 380;
      this.canvas.width = Math.floor(w * dpr);
      this.canvas.height = Math.floor(h * dpr);
    }

    const T = {
      bg: '#121417', grid: 'rgba(255,255,255,0.045)', axis: '#6f6d68', text: '#e8e4dc',
      up: '#4fae84', down: '#de6b62', accent: '#c9a45c', sma1: '#8aa9c9', sma2: '#d8a548',
      tagBg: '#2a2e34', tagText: '#e8e4dc'
    };
    const MONO = '"IBM Plex Mono", monospace';
    const fmt = (p) => (p < 5.0 ? p.toFixed(4) : p.toFixed(2));

    const width = this.canvas.width / dpr;
    const height = this.canvas.height / dpr;

    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = T.bg;
    ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);
    ctx.scale(dpr, dpr);

    if (!this.candles || !this.candles.length) {
      ctx.fillStyle = T.axis;
      ctx.font = `13px ${MONO}`;
      ctx.textAlign = 'center';
      ctx.fillText('Waiting for candles...', width / 2, height / 2);
      ctx.restore();
      return;
    }

    const { visibleCandles, startIndex, endIndex } = this.getVisibleRange();
    const n = visibleCandles.length;
    if (n === 0) {
      ctx.restore();
      return;
    }

    const paddingRight = 86;
    const paddingBottom = 26;
    const paddingTop = 30;
    const plotWidth = width - paddingRight;
    const plotHeight = height - paddingBottom - paddingTop;
    const volBand = plotHeight * 0.16;

    let minPrice = Infinity;
    let maxPrice = -Infinity;
    let maxVol = 0;
    for (const c of visibleCandles) {
      if (c.low < minPrice) minPrice = c.low;
      if (c.high > maxPrice) maxPrice = c.high;
      if ((c.volume || 0) > maxVol) maxVol = c.volume || 0;
    }

    // Keep open-position levels in view so entry/stop/target are never off-screen
    const levels = [];
    for (const pos of (this.positions || [])) {
      if (pos.instrument_id !== currentInstrument) continue;
      if (pos.entry_price) levels.push({ v: pos.entry_price, label: 'Entry', color: T.text });
      if (pos.stop_loss) levels.push({ v: pos.stop_loss, label: 'Stop', color: T.down });
      if (pos.take_profit) levels.push({ v: pos.take_profit, label: 'Target', color: T.up });
    }
    for (const lv of levels) {
      const span = (maxPrice - minPrice) || 1;
      if (lv.v > maxPrice && lv.v < maxPrice + span * 1.5) maxPrice = lv.v;
      if (lv.v < minPrice && lv.v > minPrice - span * 1.5) minPrice = lv.v;
    }

    const priceMargin = (maxPrice - minPrice) * 0.08 || 1.0;
    minPrice -= priceMargin;
    maxPrice += priceMargin;
    const priceRange = maxPrice - minPrice;

    const getY = (val) => paddingTop + plotHeight - ((val - minPrice) / priceRange) * plotHeight;
    const candleSlot = plotWidth / n;
    const candleWidth = Math.max(2, candleSlot * 0.68);

    // Price tag helper (rounded label on the right axis)
    const axisTag = (y, text, bg, fg) => {
      const w = paddingRight - 8;
      const h = 18;
      const x = plotWidth + 4;
      ctx.fillStyle = bg;
      ctx.beginPath();
      ctx.roundRect(x, y - h / 2, w, h, 3);
      ctx.fill();
      ctx.fillStyle = fg;
      ctx.font = `600 11px ${MONO}`;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(text, x + w / 2, y + 0.5);
      ctx.textBaseline = 'alphabetic';
    };

    // Grid + price axis
    ctx.lineWidth = 1;
    ctx.strokeStyle = T.grid;
    ctx.fillStyle = T.axis;
    ctx.font = `10px ${MONO}`;
    ctx.textAlign = 'left';
    const gridSteps = 5;
    for (let i = 0; i <= gridSteps; i++) {
      const pr = minPrice + (priceRange / gridSteps) * i;
      const y = Math.round(getY(pr)) + 0.5;
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(plotWidth, y);
      ctx.stroke();
      ctx.fillText(fmt(pr), plotWidth + 8, y + 3);
    }

    // Time axis with light vertical guides
    ctx.textAlign = 'center';
    const timeStep = Math.max(1, Math.floor(n / 6));
    for (let i = 0; i < n; i += timeStep) {
      const c = visibleCandles[i];
      const x = Math.round(i * candleSlot + candleSlot / 2) + 0.5;
      ctx.strokeStyle = T.grid;
      ctx.beginPath();
      ctx.moveTo(x, paddingTop);
      ctx.lineTo(x, paddingTop + plotHeight);
      ctx.stroke();
      ctx.fillStyle = T.axis;
      ctx.font = `10px ${MONO}`;
      ctx.fillText(c.time_str || '', x, height - 8);
    }

    // Volume histogram behind candles
    if (maxVol > 0) {
      for (let i = 0; i < n; i++) {
        const c = visibleCandles[i];
        const h = ((c.volume || 0) / maxVol) * volBand;
        const x = i * candleSlot + candleSlot / 2;
        ctx.fillStyle = c.close >= c.open ? 'rgba(79,174,132,0.22)' : 'rgba(222,107,98,0.22)';
        ctx.fillRect(x - candleWidth / 2, paddingTop + plotHeight - h, candleWidth, h);
      }
    }

    // Moving averages
    const allCloses = this.candles.map(c => c.close);
    this.drawSMA(ctx, allCloses, 9, startIndex, n, candleSlot, getY, T.sma1, 1.5);
    this.drawSMA(ctx, allCloses, 21, startIndex, n, candleSlot, getY, T.sma2, 1.5);

    // Candles
    for (let i = 0; i < n; i++) {
      const c = visibleCandles[i];
      const isUp = c.close >= c.open;
      const isPred = Boolean(c.is_prediction);
      const color = isPred ? T.accent : (isUp ? T.up : T.down);
      const x = i * candleSlot + candleSlot / 2;
      const xw = Math.round(x) + 0.5;

      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(xw, getY(c.high));
      ctx.lineTo(xw, getY(c.low));
      ctx.stroke();

      const bodyTop = getY(Math.max(c.open, c.close));
      const bodyH = Math.max(1.5, getY(Math.min(c.open, c.close)) - bodyTop);
      const bx = Math.round(x - candleWidth / 2);
      const bw = Math.max(1, Math.round(candleWidth));
      if (isPred) {
        ctx.fillStyle = 'rgba(201,164,92,0.16)';
        ctx.fillRect(bx, bodyTop, bw, bodyH);
        ctx.strokeStyle = T.accent;
        ctx.setLineDash([3, 2]);
        ctx.strokeRect(bx + 0.5, bodyTop + 0.5, bw - 1, bodyH - 1);
        ctx.setLineDash([]);
        ctx.fillStyle = T.accent;
        ctx.font = `600 9px ${MONO}`;
        ctx.textAlign = 'center';
        ctx.fillText('proj.', x, Math.max(paddingTop - 2, getY(c.high) - 6));
      } else {
        ctx.fillStyle = color;
        ctx.fillRect(bx, bodyTop, bw, bodyH);
      }
    }

    // Open position levels: entry / stop / target
    for (const lv of levels) {
      const y = getY(lv.v);
      if (y < paddingTop || y > paddingTop + plotHeight) continue;
      ctx.strokeStyle = lv.color;
      ctx.globalAlpha = 0.75;
      ctx.lineWidth = 1;
      ctx.setLineDash(lv.label === 'Entry' ? [1, 3] : [6, 4]);
      ctx.beginPath();
      ctx.moveTo(0, Math.round(y) + 0.5);
      ctx.lineTo(plotWidth, Math.round(y) + 0.5);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.globalAlpha = 1;
      ctx.fillStyle = lv.color;
      ctx.font = `600 10px ${MONO}`;
      ctx.textAlign = 'left';
      ctx.fillText(`${lv.label} ${fmt(lv.v)}`, 8, y - 4);
    }

    // Last price line + tag
    const latestPrice = (this.currentPrice !== null && this.currentPrice !== undefined)
      ? this.currentPrice
      : this.candles[this.candles.length - 1].close;
    const lastCandle = this.candles[this.candles.length - 1];
    const lastUp = lastCandle.close >= lastCandle.open;
    const latestY = getY(latestPrice);
    if (latestY >= paddingTop && latestY <= paddingTop + plotHeight) {
      ctx.strokeStyle = lastUp ? T.up : T.down;
      ctx.globalAlpha = 0.7;
      ctx.lineWidth = 1;
      ctx.setLineDash([2, 3]);
      ctx.beginPath();
      ctx.moveTo(0, Math.round(latestY) + 0.5);
      ctx.lineTo(plotWidth, Math.round(latestY) + 0.5);
      ctx.stroke();
      ctx.setLineDash([]);
      ctx.globalAlpha = 1;
      axisTag(latestY, fmt(latestPrice), lastUp ? '#2f6f53' : '#8a3f39', '#ffffff');
    }

    // Header readout: hovered bar, otherwise the latest bar
    const hovering = this.hoverIndex >= startIndex && this.hoverIndex < endIndex;
    const rc = hovering ? visibleCandles[this.hoverIndex - startIndex] : visibleCandles[n - 1];
    const prevIdx = (hovering ? this.hoverIndex : endIndex - 1) - 1;
    const prevClose = prevIdx >= 0 ? this.candles[prevIdx].close : rc.open;
    const chg = prevClose ? ((rc.close - prevClose) / prevClose) * 100 : 0;
    const parts = [
      ['O', fmt(rc.open), T.text], ['H', fmt(rc.high), T.text], ['L', fmt(rc.low), T.text],
      ['C', fmt(rc.close), rc.close >= rc.open ? T.up : T.down],
      [`${chg >= 0 ? '+' : ''}${chg.toFixed(2)}%`, '', chg >= 0 ? T.up : T.down],
      ['Vol', (rc.volume || 0).toFixed(2), T.text]
    ];
    ctx.font = `11px ${MONO}`;
    ctx.textAlign = 'left';
    let hx = 12;
    if (rc.time_str) {
      ctx.fillStyle = T.axis;
      ctx.fillText(rc.time_str + (rc.is_prediction ? ' (projected)' : ''), hx, 16);
      hx += ctx.measureText(rc.time_str + (rc.is_prediction ? ' (projected)' : '')).width + 16;
    }
    for (const [k, v, col] of parts) {
      ctx.fillStyle = T.axis;
      ctx.fillText(k, hx, 16);
      hx += ctx.measureText(k).width + (v ? 4 : 12);
      if (v) {
        ctx.fillStyle = col;
        ctx.fillText(v, hx, 16);
        hx += ctx.measureText(v).width + 12;
      }
    }

    // Crosshair with axis tags
    if (hovering && this.mouseY !== undefined && !this.isDragging) {
      const hX = (this.hoverIndex - startIndex) * candleSlot + candleSlot / 2;
      const my = Math.max(paddingTop, Math.min(paddingTop + plotHeight, this.mouseY));
      ctx.strokeStyle = 'rgba(232,228,220,0.35)';
      ctx.lineWidth = 1;
      ctx.setLineDash([3, 3]);
      ctx.beginPath();
      ctx.moveTo(Math.round(hX) + 0.5, paddingTop);
      ctx.lineTo(Math.round(hX) + 0.5, paddingTop + plotHeight);
      ctx.moveTo(0, Math.round(my) + 0.5);
      ctx.lineTo(plotWidth, Math.round(my) + 0.5);
      ctx.stroke();
      ctx.setLineDash([]);
      const priceAtY = maxPrice - ((my - paddingTop) / plotHeight) * priceRange;
      axisTag(my, fmt(priceAtY), T.tagBg, T.tagText);
      if (rc.time_str) {
        ctx.font = `600 10px ${MONO}`;
        const tw = ctx.measureText(rc.time_str).width + 12;
        const tx = Math.max(0, Math.min(plotWidth - tw, hX - tw / 2));
        ctx.fillStyle = T.tagBg;
        ctx.beginPath();
        ctx.roundRect(tx, height - paddingBottom + 2, tw, 16, 3);
        ctx.fill();
        ctx.fillStyle = T.tagText;
        ctx.textAlign = 'center';
        ctx.fillText(rc.time_str, tx + tw / 2, height - paddingBottom + 13);
      }
    }

    // Viewport hint (only when zoomed or panned)
    if (this.panOffset > 0 || this.visibleCount !== 60) {
      ctx.fillStyle = T.accent;
      ctx.font = `10px ${MONO}`;
      ctx.textAlign = 'right';
      ctx.fillText(`${this.visibleCount} bars${this.panOffset ? `, ${this.panOffset} back` : ''}`, plotWidth - 8, paddingTop + 12);
    }

    ctx.restore();
  }

  drawSMA(ctx, allCloses, period, startIndex, count, candleSlot, getY, color, lineWidth = 2) {
    if (allCloses.length < period) return;
    ctx.strokeStyle = color;
    ctx.lineWidth = lineWidth;
    ctx.beginPath();

    let started = false;
    for (let i = 0; i < count; i++) {
      const globalIdx = startIndex + i;
      if (globalIdx < period - 1) continue;

      let sum = 0;
      for (let j = 0; j < period; j++) {
        sum += allCloses[globalIdx - j];
      }
      const sma = sum / period;
      const x = i * candleSlot + candleSlot / 2;
      const y = getY(sma);

      if (!started) {
        ctx.moveTo(x, y);
        started = true;
      } else {
        ctx.lineTo(x, y);
      }
    }
    ctx.stroke();
  }
}

let chartInstance = null;

// -----------------------------------------------------------------------------
// Toast Feedback Notifications
// -----------------------------------------------------------------------------
function showToast(message, isError = false) {
  const toast = document.getElementById('toast-msg');
  if (!toast) return;
  toast.textContent = message;
  toast.style.borderColor = isError ? 'var(--accent-red)' : 'var(--accent-cyan)';
  toast.style.color = isError ? '#fca5a5' : '#a7f3d0';
  toast.style.display = 'block';
  setTimeout(() => {
    toast.style.display = 'none';
  }, 3500);
}

// -----------------------------------------------------------------------------
// Market Data & Interactive Chart Fetcher
// -----------------------------------------------------------------------------
// Older history (scroll-back) is kept per symbol+timeframe and prepended to every fresh candle fetch.
const olderHistory = {};
function withOlderHistory(symbol, tf, fresh) {
  const h = olderHistory[`${symbol}:${tf}`];
  if (!h || !h.candles.length || !fresh.length) return fresh;
  const first = fresh[0].time;
  return h.candles.filter((c) => c.time < first).concat(fresh);
}
window.isHistoryExhausted = function (symbol = currentInstrument, tf = currentTimeframe) {
  const h = olderHistory[`${symbol}:${tf}`];
  return Boolean(h && h.exhausted);
};
window.loadOlderCandles = async function (batchLimit = 500) {
  const symbol = currentInstrument, tf = currentTimeframe, key = `${symbol}:${tf}`;
  const h = olderHistory[key] || (olderHistory[key] = { candles: [], exhausted: false, loading: false });
  if (h.loading || h.exhausted || !cachedCandles.length) return false;
  h.loading = true;
  try {
    const oldest = cachedCandles[0].time;
    const res = await fetch(`/market/candles/history?instrument_id=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(tf)}&before=${oldest}&limit=${batchLimit}`);
    if (!res.ok) return false;
    const j = await res.json();
    if (j.exhausted) h.exhausted = true;
    const strictlyOlder = (j.candles || []).filter((c) => c.time < oldest);
    if (!strictlyOlder.length) {
      h.exhausted = true;
      return false;
    }
    const mergedMap = new Map();
    strictlyOlder.forEach((c) => mergedMap.set(c.time, c));
    h.candles.forEach((c) => mergedMap.set(c.time, c));
    h.candles = Array.from(mergedMap.values()).sort((a, b) => a.time - b.time);
    if (symbol !== currentInstrument || tf !== currentTimeframe) return false;
    const lastOlder = h.candles[h.candles.length - 1].time;
    cachedCandles = h.candles.concat(cachedCandles.filter((c) => c.time > lastOlder));
    if (chartInstance) chartInstance.setData(cachedCandles, cachedIndicators, currentMarketPrice);
    return true;
  } catch (e) {
    return false;
  } finally {
    h.loading = false;
  }
};

window.loadMoreChartHistory = async function (pages = 2) {
  const btn = document.getElementById('pc-load-history-btn');
  const prevLen = cachedCandles.length;
  if (btn) { btn.disabled = true; btn.textContent = 'Loading...'; }
  try {
    for (let i = 0; i < pages; i++) {
      const ok = await window.loadOlderCandles(1000);
      if (!ok) break;
    }
    const added = Math.max(0, cachedCandles.length - prevLen);
    if (typeof showToast === 'function') {
      showToast(added > 0 ? `+${added.toLocaleString()} past bars loaded (Total: ${cachedCandles.length.toLocaleString()})` : 'All available past history loaded');
    }
    return added;
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = '⏪ +2k Bars'; }
  }
};

async function fetchMarketData(symbol = currentInstrument, tf = currentTimeframe) {
  try {
    const res = await fetch(`/market/candles?instrument_id=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(tf)}&force_live=true`);
    if (!res.ok) return;
    const data = await res.json();

    cachedCandles = withOlderHistory(symbol, tf, data.candles || []);
    cachedIndicators = data.indicators || {};
    currentMarketPrice = data.current_price || currentMarketPrice;

    // Update Header Strip Stats
    const priceEl = document.getElementById('live-price-val');
    if (priceEl) priceEl.textContent = `$${currentMarketPrice >= 100 ? currentMarketPrice.toFixed(2) : currentMarketPrice.toFixed(4)}`;

    const changeEl = document.getElementById('live-change-val');
    if (changeEl && typeof data.change_24h_pct === 'number') {
      const sign = data.change_24h_pct >= 0 ? '+' : '';
      changeEl.textContent = `${sign}${data.change_24h_pct.toFixed(2)}%`;
      changeEl.className = data.change_24h_pct >= 0 ? 'stat-val up' : 'stat-val down';
    }

    const chartSym = document.getElementById('chart-symbol-label');
    if (chartSym) chartSym.textContent = symbol;

    const ticketSym = document.getElementById('ticket-selected-sym');
    if (ticketSym) ticketSym.textContent = symbol;

    // Update Live Indicator Displays
    const smaFast = cachedIndicators.sma_9;
    const smaSlow = cachedIndicators.sma_21;
    document.getElementById('live-sma-fast').textContent = smaFast ? smaFast.toFixed(2) : '--';
    document.getElementById('live-sma-slow').textContent = smaSlow ? smaSlow.toFixed(2) : '--';

    updateTicketEstimatedQty();

    // Render on Canvas Chart
    if (!chartInstance) {
      chartInstance = (window.createCockpitChart && window.createCockpitChart()) || new CandlestickChart('market-chart');
    }
    chartInstance.setData(cachedCandles, cachedIndicators, currentMarketPrice);
  } catch (err) {
    console.error('Failed to load market data:', err);
  }
}

// Advance market tick (Replay/Next candle simulation)
async function advanceMarketTick() {
  const btn = document.getElementById('btn-next-tick');
  try {
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Generating...';
    }
    const res = await fetch(`/market/tick?instrument_id=${encodeURIComponent(currentInstrument)}`, { method: 'POST' });
    if (res.ok) {
      const tickData = await res.json();
      // Instantly push simulated candle to local cache for butter-smooth chart rendering
      if (tickData.candle) {
        cachedCandles.push(tickData.candle);
        if (cachedCandles.length > 5000) cachedCandles.shift();
      }
      currentMarketPrice = tickData.new_price;
      if (chartInstance) {
        chartInstance.setData(cachedCandles, cachedIndicators, currentMarketPrice);
      }
      // Refresh market status and positions
      await fetchMarketData(currentInstrument, currentTimeframe);
      await fetchBalancesAndPositions();
      showToast(`Next bar projected ($${tickData.new_price.toFixed(2)})`);
    } else {
      const err = await res.json();
      showToast(`Tick error: ${err.detail || 'Could not advance candle'}`, true);
    }
  } catch (err) {
    console.error('Tick error:', err);
    showToast('Failed to project next candle', true);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = 'Project next bar';
    }
  }
}

// Force sync real-time market data from exchange APIs
async function forceLiveSync() {
  const btn = document.getElementById('btn-live-sync');
  try {
    if (btn) {
      btn.disabled = true;
      btn.textContent = 'Syncing...';
    }
    const res = await fetch(`/market/candles?instrument_id=${encodeURIComponent(currentInstrument)}&timeframe=${encodeURIComponent(currentTimeframe)}&force_live=true`);
    if (res.ok) {
      const data = await res.json();
      cachedCandles = withOlderHistory(currentInstrument, currentTimeframe, data.candles || []);
      cachedIndicators = data.indicators || {};
      currentMarketPrice = data.current_price || currentMarketPrice;
      if (chartInstance) {
        chartInstance.setData(cachedCandles, cachedIndicators, currentMarketPrice);
      }
      showToast(`Live [${currentTimeframe.toUpperCase()}] feed synced for ${currentInstrument} ($${currentMarketPrice.toFixed(2)})`);
      await fetchBalancesAndPositions();
    }
  } catch (err) {
    console.error('Sync error:', err);
    showToast('Failed to force sync live data', true);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = 'Live sync';
    }
  }
}

// -----------------------------------------------------------------------------
// System Status & Kill Switch & Autonomous Quant Engine
// -----------------------------------------------------------------------------
let isAutoPilotActive = false;

async function fetchStatus() {
  try {
    const res = await fetch('/system/status');
    if (!res.ok) return;
    const data = await res.json();

    const modeDisplay = document.getElementById('mode-display');
    if (modeDisplay) modeDisplay.textContent = data.trading_mode.toUpperCase();

    const killBtn = document.getElementById('kill-btn');
    isKillActive = data.kill_switch_active;

    if (isKillActive) {
      killBtn.textContent = 'Release kill switch';
      killBtn.className = 'btn-kill active-kill';
    } else {
      killBtn.textContent = 'Kill switch';
      killBtn.className = 'btn-kill';
    }

    // Fetch Autonomous Status
    const autoRes = await fetch('/autonomous/status');
    if (autoRes.ok) {
      const autoData = await autoRes.json();
      isAutoPilotActive = autoData.enabled;
      const autoBtn = document.getElementById('auto-pilot-btn');
      const autoLabel = document.getElementById('auto-pilot-state');
      if (autoBtn && autoLabel) {
        if (isAutoPilotActive) {
          autoBtn.className = 'btn-autopilot active';
          autoLabel.textContent = 'on';
        } else {
          autoBtn.className = 'btn-autopilot';
          autoLabel.textContent = 'off';
        }
      }

      // Update header Pause button state
      const pauseBtn = document.getElementById('btn-service-pause');
      if (pauseBtn) {
        if (isAutoPilotActive) {
          pauseBtn.innerHTML = 'Pause';
          pauseBtn.classList.remove('is-paused');
          pauseBtn.title = 'Pause autonomous trade scanning';
        } else {
          pauseBtn.innerHTML = 'Resume';
          pauseBtn.classList.add('is-paused');
          pauseBtn.title = 'Resume autonomous trade scanning';
        }
      }
      renderAgentTerminalLogs(autoData.recent_logs);

      // Update Adaptive Learning Engine Cockpit (Tab 6)
      if (autoData.learning_memory) {
        renderLearningMemory(autoData.learning_memory);
      }
    }
  } catch (err) {
    console.error('Failed to fetch status:', err);
  }
}

function renderLearningMemory(mem) {
  const trackedEl = document.getElementById('tracked-setups-count');
  const totalTradesEl = document.getElementById('learning-total-trades');
  const cooldownsEl = document.getElementById('active-cooldowns-count');
  const tbody = document.getElementById('learning-stats-tbody');

  if (trackedEl) trackedEl.textContent = mem.tracked_setups_count || 0;
  if (totalTradesEl) totalTradesEl.textContent = mem.total_recorded_trades || 0;

  let activeCooldowns = 0;
  const stats = mem.setup_stats || {};
  const rows = [];

  for (const [key, data] of Object.entries(stats)) {
    const total = (data.wins || 0) + (data.losses || 0);
    const winRate = total > 0 ? ((data.wins / total) * 100).toFixed(0) + '%' : '--';
    const isCooldown = (data.cooldown_cycles || 0) > 0 || (data.consecutive_losses || 0) >= 2;
    if (isCooldown) activeCooldowns++;

    const stateBadge = isCooldown
      ? `<span class="badge badge-danger">COOLDOWN (${data.cooldown_cycles || 15}c)</span>`
      : (data.consecutive_losses === 1
        ? `<span class="badge badge-warning">CAUTION (-0.6)</span>`
        : `<span class="badge badge-success">ACTIVE EDGE</span>`);

    const pnlColor = (data.total_pnl || 0) >= 0 ? 'var(--accent-emerald)' : 'var(--accent-rose)';

    rows.push(`
      <tr>
        <td style="font-weight: 600;">${key.replace('::', ' in ')}</td>
        <td>${total}</td>
        <td>${winRate}</td>
        <td style="color: ${data.consecutive_losses > 0 ? 'var(--accent-rose)' : 'var(--text-muted)'};">${data.consecutive_losses || 0}</td>
        <td style="color: ${pnlColor}; font-weight: 600;">${(data.total_pnl || 0) >= 0 ? '+' : ''}$${(data.total_pnl || 0).toFixed(2)}</td>
        <td>${stateBadge}</td>
      </tr>
    `);
  }

  if (cooldownsEl) cooldownsEl.textContent = activeCooldowns;

  if (tbody) {
    if (rows.length > 0) {
      tbody.innerHTML = rows.join('');
    } else {
      tbody.innerHTML = `
        <tr>
          <td colspan="6" style="text-align: center; color: var(--text-muted); padding: 16px;">
            Active baseline established across universe. Live trades are monitored to adjust setup weights.
          </td>
        </tr>
      `;
    }
  }
}

function renderAgentTerminalLogs(logs) {
  const container = document.getElementById('agent-terminal-logs');
  if (!container) return;

  if (!logs || logs.length === 0) {
    container.innerHTML = `
      <div class="log-entry-row">
        <span class="log-time">${new Date().toTimeString().slice(0, 8)}</span>
        <span class="log-event scan">SWARM_POLL</span>
        <span class="log-detail">Agents scanning multi-asset universe (BTC, ETH, SOL, EUR, GBP, XAU)... All risk limits healthy.</span>
      </div>
    `;
    return;
  }

  container.innerHTML = '';
  logs.forEach((log) => {
    const row = document.createElement('div');
    row.className = 'log-entry-row';

    let evClass = 'scan';
    if (log.event.includes('EXECUTED') || log.event.includes('BUY')) evClass = 'executed';
    else if (log.event.includes('EXIT') || log.event.includes('HIT')) evClass = 'exit';
    else if (log.event.includes('ACTIVATED') || log.event.includes('PAUSED')) evClass = 'alert';

    const detailText = log.detail || `${log.instrument_id || ''} ${log.side || ''} @ $${log.price || ''} (SL: $${log.sl ? log.sl.toFixed(2) : '--'} | TP: $${log.tp ? log.tp.toFixed(2) : '--'}) ${log.reason || ''}`;

    row.innerHTML = `
      <span class="log-time">${log.time || '--:--:--'}</span>
      <span class="log-event ${evClass}">${log.event}</span>
      <span class="log-detail">${detailText}</span>
    `;
    container.appendChild(row);
  });
}

async function fetchAutonomousStatus() {
  await fetchStatus();
  showToast('Polled real-time agent execution stream');
}

async function toggleAutoPilot() {
  try {
    const res = await fetch('/autonomous/toggle', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({}),
    });
    if (res.ok) {
      const data = await res.json();
      showToast(data.autonomous_enabled ? 'Autopilot on. Scanning markets.' : 'Autopilot paused. Manual control only.');
      await fetchStatus();
    }
  } catch (err) {
    console.error('Auto-pilot toggle error:', err);
    showToast('Failed to toggle auto-pilot', true);
  }
}

// -----------------------------------------------------------------------------
// Direct Bot Service Control Actions: Restart, Pause/Resume, Stop
// -----------------------------------------------------------------------------
async function restartBotServices() {
  try {
    showToast('Restarting services and reconnecting feeds…');
    const res = await fetch('/system/service/restart', { method: 'POST' });
    if (res.ok) {
      const data = await res.json();
      showToast('' + data.message);
      await fetchStatus();
      await fetchBalancesAndPositions();
    } else {
      showToast('Failed to restart bot services', true);
    }
  } catch (err) {
    console.error('Bot restart error:', err);
    showToast('Network error during bot restart', true);
  }
}

async function pauseOrResumeBotServices() {
  try {
    const endpoint = isAutoPilotActive ? '/system/service/pause' : '/system/service/resume';
    const res = await fetch(endpoint, { method: 'POST' });
    if (res.ok) {
      const data = await res.json();
      showToast(isAutoPilotActive ? '' + data.message : '' + data.message);
      await fetchStatus();
    } else {
      showToast('Failed to change bot pause status', true);
    }
  } catch (err) {
    console.error('Bot pause/resume error:', err);
    showToast('Error sending pause/resume command', true);
  }
}

async function stopBotServices() {
  if (!confirm('Are you sure you want to STOP the trading bot? This will immediately halt the engine and engage the global risk kill switch.')) {
    return;
  }
  try {
    const res = await fetch('/system/service/stop', { method: 'POST' });
    if (res.ok) {
      const data = await res.json();
      showToast('' + data.message, true);
      await fetchStatus();
    } else {
      showToast('Failed to stop bot services', true);
    }
  } catch (err) {
    console.error('Bot stop error:', err);
    showToast('Error sending stop command', true);
  }
}

// -----------------------------------------------------------------------------
// Portfolio Balances & Detailed Position Management
// -----------------------------------------------------------------------------
async function fetchBalancesAndPositions() {
  try {
    const res = await fetch('/positions');
    if (!res.ok) return;
    const data = await res.json();

    // Summary Metrics
    document.getElementById('cash-display').textContent = `$${data.cash_usdt.toFixed(2)}`;
    document.getElementById('equity-display').textContent = `$${data.total_equity_usd.toFixed(2)}`;
    document.getElementById('exposure-display').textContent = `$${data.total_exposure_usd.toFixed(2)}`;

    // Invested Money Capital Metric
    const investedEl = document.getElementById('invested-display');
    if (investedEl) {
      investedEl.textContent = `$${(data.total_invested_usd || 0.0).toFixed(2)}`;
    }

    // Profit Money Value Metric (Realized + Open)
    const profitEl = document.getElementById('profit-display');
    const profitSubEl = document.getElementById('profit-sub');
    const netProfit = data.total_net_profit_usd !== undefined ? data.total_net_profit_usd : (data.total_unrealized_pnl || 0.0);
    const signProfit = netProfit >= 0 ? '+' : '';
    if (profitEl) {
      profitEl.textContent = `${signProfit}$${netProfit.toFixed(2)}`;
      profitEl.style.color = netProfit >= 0 ? 'var(--accent-emerald)' : 'var(--accent-red)';
    }
    if (profitSubEl) {
      profitSubEl.textContent = `Realized: $${(data.total_realized_profit_usd || 0.0).toFixed(2)} | Open: $${(data.total_unrealized_pnl || 0.0).toFixed(2)}`;
    }

    // Live Open PnL metrics
    const totalPnl = data.total_unrealized_pnl || 0.0;
    const totalPnlPct = data.total_unrealized_pnl_pct || 0.0;
    const sign = totalPnl >= 0 ? '+' : '';
    const pnlColor = totalPnl >= 0 ? 'var(--accent-emerald)' : 'var(--accent-red)';
    const pnlBadgeClass = totalPnl >= 0 ? 'status-approved' : 'status-rejected';

    const pnlOpenEl = document.getElementById('pnl-open-display');
    if (pnlOpenEl) {
      pnlOpenEl.textContent = `${sign}$${totalPnl.toFixed(2)} (${sign}${totalPnlPct.toFixed(2)}%)`;
      pnlOpenEl.style.color = pnlColor;
    }

    const pnlOverviewBadge = document.getElementById('overview-pnl-badge');
    if (pnlOverviewBadge) {
      pnlOverviewBadge.textContent = `Live P&L: ${sign}$${totalPnl.toFixed(2)} (${sign}${totalPnlPct.toFixed(2)}%)`;
      pnlOverviewBadge.className = `status-badge ${pnlBadgeClass}`;
    }

    const pnlUnrealizedVal = document.getElementById('pnl-unrealized-val');
    if (pnlUnrealizedVal) {
      pnlUnrealizedVal.textContent = `${sign}$${totalPnl.toFixed(2)} (${sign}${totalPnlPct.toFixed(2)}%)`;
      pnlUnrealizedVal.style.color = pnlColor;
    }

    // Render in Overview Table
    const posTable = document.getElementById('positions-body');
    const posMgmtTable = document.getElementById('positions-mgmt-body');

    if (chartInstance && chartInstance.setPositions) chartInstance.setPositions(data.positions);

    if (data.positions.length === 0) {
      const emptyRow = '<tr><td colspan="10" style="text-align:center;color:var(--text-muted);padding:18px;">No open positions (Flat Portfolio)</td></tr>';
      posTable.innerHTML = emptyRow;
      posMgmtTable.innerHTML = emptyRow;
    } else {
      posTable.innerHTML = '';
      posMgmtTable.innerHTML = '';

      data.positions.forEach((pos) => {
        const pnl = pos.unrealized_pnl || 0.0;
        const pnlPct = pos.unrealized_pnl_pct || 0.0;
        const posSign = pnl >= 0 ? '+' : '';
        const isProfit = pnl >= 0;
        const pnlBadge = `<span class="status-badge ${isProfit ? 'status-approved' : 'status-rejected'}" style="font-family:var(--font-mono);font-weight:700;">${posSign}$${pnl.toFixed(2)} (${posSign}${pnlPct.toFixed(2)}%)</span>`;

        const fmtSmartPrice = (v) => {
          const n = Number(v);
          if (!Number.isFinite(n) || n <= 0) return '--';
          const dec = n >= 100 ? 2 : (n >= 1 ? 4 : (n >= 0.01 ? 5 : 6));
          return `$${n.toFixed(dec)}`;
        };
        const slText = pos.stop_loss ? fmtSmartPrice(pos.stop_loss) : '--';
        const tpText = pos.take_profit ? fmtSmartPrice(pos.take_profit) : '--';
        const lockHtml = (pos.locked_profit_usd && pos.locked_profit_usd > 0)
          ? `<br><span style="color:var(--accent-emerald);font-weight:700;">🔒 +$${Number(pos.locked_profit_usd).toFixed(2)} locked</span>`
          : '';
        const targetsHtml = `<div style="font-family:var(--font-mono);font-size:11px;line-height:1.4;"><span style="color:var(--accent-red);">SL: ${slText}</span><br><span style="color:var(--accent-emerald);">TP: ${tpText}</span>${lockHtml}</div>`;

        const entryTxt = fmtSmartPrice(pos.entry_price);
        const curTxt = fmtSmartPrice(pos.current_price);

        let openedHtml = '<span style="color:var(--text-muted);">--</span>';
        if (pos.opened_at) {
          const od = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(pos.opened_at) ? pos.opened_at : pos.opened_at.replace(' ', 'T') + 'Z');
          if (!isNaN(od)) {
            const mins = Math.max(0, Math.round((Date.now() - od) / 60000));
            const ago = mins < 60 ? `${mins}m ago` : mins < 1440 ? `${Math.floor(mins / 60)}h ${mins % 60}m ago` : `${Math.floor(mins / 1440)}d ${Math.floor((mins % 1440) / 60)}h ago`;
            openedHtml = `<div style="font-family:var(--font-mono);font-size:11px;line-height:1.4;">${od.toLocaleString([], { month: 'short', day: '2-digit', hour: '2-digit', minute: '2-digit' })}<br><span style="color:var(--text-muted);">${ago}</span></div>`;
          }
        }

        // Overview Row
        const row = document.createElement('tr');
        row.innerHTML = `
          <td><strong>${pos.instrument_id}</strong></td>
          <td>${openedHtml}</td>
          <td><span class="status-badge status-approved">${pos.side}</span></td>
          <td style="font-family:var(--font-mono);">${pos.quantity}</td>
          <td style="font-family:var(--font-mono);color:var(--text-muted);">${entryTxt}</td>
          <td style="font-family:var(--font-mono);font-weight:700;color:var(--accent-cyan);">${curTxt}</td>
          <td>${pnlBadge}</td>
          <td>${targetsHtml}</td>
          <td style="font-family:var(--font-mono);font-weight:700;">$${pos.market_value_usd.toFixed(2)}</td>
          <td>
            <button class="btn-close-pos" onclick="closePosition('${pos.instrument_id}')">Close Position</button>
          </td>
        `;
        posTable.appendChild(row);

        // Management Tab Row
        const mgmtRow = document.createElement('tr');
        mgmtRow.innerHTML = `
          <td><strong>${pos.instrument_id}</strong></td>
          <td>${openedHtml}</td>
          <td><span class="status-badge status-approved">${pos.side}</span></td>
          <td style="font-family:var(--font-mono);font-weight:600;">${pos.quantity}</td>
          <td style="font-family:var(--font-mono);color:var(--text-muted);">${entryTxt}</td>
          <td style="font-family:var(--font-mono);font-weight:700;color:var(--accent-cyan);">${curTxt}</td>
          <td>${pnlBadge}</td>
          <td>${targetsHtml}</td>
          <td style="font-family:var(--font-mono);font-weight:700;color:var(--accent-cyan);">$${pos.market_value_usd.toFixed(2)}</td>
          <td>
            <button class="btn-close-pos" onclick="closePosition('${pos.instrument_id}')">Market Close</button>
          </td>
        `;
        posMgmtTable.appendChild(mgmtRow);
      });
    }

    // Refresh Orders Audit Trail
    fetchOrderHistory();
    fetchTradeHistory();
  } catch (err) {
    console.error('Failed to fetch positions:', err);
  }
}

// Fetch Realized Trade History & PnL Performance
// Helper function to format UTC date/time strings to local system time in 12-hour format
function formatLocal12Hour(utcStr) {
  if (!utcStr || utcStr === '--:--:--') return '--:--:--';
  let d;
  if (typeof utcStr === 'string' && /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(utcStr)) {
    d = new Date(utcStr.replace(' ', 'T') + 'Z');
  } else if (typeof utcStr === 'string' && /^\d{2}:\d{2}:\d{2}$/.test(utcStr)) {
    const todayUtc = new Date().toISOString().slice(0, 10);
    d = new Date(todayUtc + 'T' + utcStr + 'Z');
  } else {
    d = new Date(utcStr);
  }
  if (isNaN(d.getTime())) return utcStr;

  const pad = (n) => String(n).padStart(2, '0');
  const yr = d.getFullYear();
  const mo = pad(d.getMonth() + 1);
  const day = pad(d.getDate());
  let hr = d.getHours();
  const min = pad(d.getMinutes());
  const sec = pad(d.getSeconds());
  const ampm = hr >= 12 ? 'PM' : 'AM';
  hr = hr % 12;
  hr = hr ? hr : 12;
  return `${yr}-${mo}-${day} ${pad(hr)}:${min}:${sec} ${ampm}`;
}

// Format time-only for compact records in 12-hour format
function formatLocalTimeOnly12Hour(utcStr) {
  if (!utcStr || utcStr === '--:--:--') return '--:--:--';
  let d;
  if (typeof utcStr === 'string' && /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(utcStr)) {
    d = new Date(utcStr.replace(' ', 'T') + 'Z');
  } else if (typeof utcStr === 'string' && /^\d{2}:\d{2}:\d{2}$/.test(utcStr)) {
    const todayUtc = new Date().toISOString().slice(0, 10);
    d = new Date(todayUtc + 'T' + utcStr + 'Z');
  } else {
    d = new Date(utcStr);
  }
  if (isNaN(d.getTime())) return utcStr;

  const pad = (n) => String(n).padStart(2, '0');
  let hr = d.getHours();
  const min = pad(d.getMinutes());
  const sec = pad(d.getSeconds());
  const ampm = hr >= 12 ? 'PM' : 'AM';
  hr = hr % 12;
  hr = hr ? hr : 12;
  return `${pad(hr)}:${min}:${sec} ${ampm}`;
}

async function fetchTradeHistory() {
  try {
    const res = await fetch('/trades/history');
    if (!res.ok) {
      // Offline / fallback to localStorage cached trades if fetch temporarily fails
      const cached = localStorage.getItem('bot_trades_cache');
      if (cached) {
        renderTradeHistoryData(JSON.parse(cached));
      }
      return;
    }
    const data = await res.json();
    if (data && data.trades) {
      try {
        localStorage.setItem('bot_trades_cache', JSON.stringify(data));
      } catch (e) { }
    }
    renderTradeHistoryData(data);
  } catch (err) {
    console.error('Trades history fetch error:', err);
    const cached = localStorage.getItem('bot_trades_cache');
    if (cached) {
      try {
        renderTradeHistoryData(JSON.parse(cached));
      } catch (e) { }
    }
  }
}

function renderTradeHistoryData(data) {
  if (!data) return;

  // Summary metric cards
  const totalPnlEl = document.getElementById('pnl-total-val');
  const totalPnlSub = document.getElementById('pnl-total-sub');
  const winrateEl = document.getElementById('pnl-winrate-val');
  const winrateSub = document.getElementById('pnl-winrate-sub');
  const countEl = document.getElementById('pnl-trades-count');

  window.__winRateWindows = data.win_rate_windows || null;
  window.__lastTradeHistoryData = data;
  const _WINDOW_DAYS = { '1d': 1, '3d': 3, '1w': 7, '2w': 14, '1m': 30, 'all': null };
  const rerender = () => { if (window.__lastTradeHistoryData) renderTradeHistoryData(window.__lastTradeHistoryData); };
  const pnlSel = document.getElementById('pnl-window');
  if (pnlSel && !pnlSel.dataset.bound) {
    pnlSel.dataset.bound = '1';
    try { pnlSel.value = localStorage.getItem('pnl:window') || 'all'; } catch (e) { /* ignore */ }
    pnlSel.addEventListener('change', () => {
      try { localStorage.setItem('pnl:window', pnlSel.value); } catch (e) { /* ignore */ }
      rerender();
    });
  }
  const activePnlWin = (pnlSel && pnlSel.value) || 'all';
  const pw = (window.__winRateWindows || {})[activePnlWin];
  if (pw) {
    const pnl = pw.net || 0.0;
    if (totalPnlEl) {
      totalPnlEl.textContent = `${pnl >= 0 ? '+' : ''}$${pnl.toFixed(2)}`;
      totalPnlEl.style.color = pnl >= 0 ? 'var(--accent-emerald)' : 'var(--accent-red)';
    }
    if (totalPnlSub) {
      totalPnlSub.textContent = pw.trades === 0
        ? 'No closed trades in window'
        : `${pw.trades} trades (${pw.wins}W / ${pw.losses}L) · ${pnl >= 0 ? 'Net Positive' : 'Net Drawdown'}`;
    }
    if (countEl) countEl.textContent = pw.trades;
  } else {
    const pnl = data.total_realized_pnl || 0.0;
    if (totalPnlEl) {
      totalPnlEl.textContent = `${pnl >= 0 ? '+' : ''}$${pnl.toFixed(2)}`;
      totalPnlEl.style.color = pnl >= 0 ? 'var(--accent-emerald)' : 'var(--accent-red)';
    }
    if (totalPnlSub) totalPnlSub.textContent = pnl >= 0 ? 'Net Positive Alpha' : 'Net Drawdown Guarded';
    if (countEl) countEl.textContent = data.total_trades || 0;
  }

  const wrSel = document.getElementById('winrate-window');
  if (wrSel && !wrSel.dataset.bound) {
    wrSel.dataset.bound = '1';
    try { wrSel.value = localStorage.getItem('winrate:window') || 'all'; } catch (e) { /* ignore */ }
    wrSel.addEventListener('change', () => {
      try { localStorage.setItem('winrate:window', wrSel.value); } catch (e) { /* ignore */ }
      rerender();
    });
  }
  const ww = (window.__winRateWindows || {})[(wrSel && wrSel.value) || 'all'];
  if (ww) {
    if (winrateEl) {
      winrateEl.textContent = `${ww.win_rate_pct.toFixed(1)}%`;
      winrateEl.style.color = ww.trades === 0 ? 'var(--text-muted)' : (ww.win_rate_pct >= 50 ? 'var(--accent-emerald)' : 'var(--accent-amber)');
    }
    if (winrateSub) winrateSub.textContent = `${ww.wins} Wins / ${ww.losses} Losses · net ${ww.net >= 0 ? '+' : ''}$${ww.net.toFixed(2)}`;
  } else {
    if (winrateEl && data.win_rate_pct !== undefined) {
      winrateEl.textContent = `${data.win_rate_pct.toFixed(1)}%`;
      winrateEl.style.color = data.win_rate_pct >= 50 ? 'var(--accent-emerald)' : 'var(--accent-amber)';
    }
    if (winrateSub) winrateSub.textContent = `${data.winning_trades || 0} Wins / ${data.losing_trades || 0} Losses`;
  }

  // Trades PnL Table (in Tab 2) and Quick Overview Table (in Tab 1)
  const tbody = document.getElementById('trades-pnl-body');
  const overviewTbody = document.getElementById('trades-pnl-overview-body');
  if (!tbody && !overviewTbody) return;

  // server sends local 12-hr time "YYYY-MM-DD hh:mm:ss AM"; Date.parse can't read the AM/PM form
  const parseLocal = (raw) => {
    const m = String(raw || '').match(/^(\d{4})-(\d{2})-(\d{2})[ T](\d{1,2}):(\d{2}):(\d{2})\s*(AM|PM)?/i);
    if (!m) return NaN;
    let h = +m[4];
    if (m[7]) h = (h % 12) + (m[7].toUpperCase() === 'PM' ? 12 : 0);
    return new Date(+m[1], +m[2] - 1, +m[3], h, +m[5], +m[6]).getTime();
  };
  const allTrades = data.trades || [];
  const winDays = _WINDOW_DAYS[activePnlWin];
  const nowMs = Date.now();
  const trades = winDays == null ? allTrades : allTrades.filter((t) => {
    const ms = parseLocal(t.close_time || t.open_time || t.time);
    return !Number.isNaN(ms) && (nowMs - ms) <= winDays * 86400 * 1000;
  });
      if (trades.length === 0) {
        const emptyRow = '<tr><td colspan="10" style="text-align:center;color:var(--text-muted);padding:18px;">No completed round-trip trades yet.</td></tr>';
        if (tbody) tbody.innerHTML = emptyRow;
        if (overviewTbody) overviewTbody.innerHTML = emptyRow;
        return;
      }

      if (tbody) tbody.innerHTML = '';
      if (overviewTbody) overviewTbody.innerHTML = '';

      trades.forEach((t, idx) => {
        const isWin = (t.realized_pnl || 0) >= 0;
        const sign = isWin ? '+' : '';
        const entryP = t.entry_price || 0.0;
        const exitP = t.exit_price || 0.0;
        const fmtEntryPrice = entryP < 5.0 ? `$${entryP.toFixed(4)}` : `$${entryP.toFixed(2)}`;
        const fmtExitPrice = exitP < 5.0 ? `$${exitP.toFixed(4)}` : `$${exitP.toFixed(2)}`;
        const qty = t.quantity || 0.0;
        const fmtQty = qty < 0.01 ? qty.toFixed(6) : (qty < 1.0 ? qty.toFixed(4) : qty.toFixed(2));
        const rawOpenTime = t.open_time || t.time || '--:--:--';
        const rawCloseTime = t.close_time || t.time || '--:--:--';
        const openTime = formatLocal12Hour(rawOpenTime);
        const closeTime = formatLocal12Hour(rawCloseTime);
        const exitReason = (t.trigger || t.status || 'CLOSED') + (t.legacy ? ' · legacy' : '');

        const buildRow = () => {
          const row = document.createElement('tr');
          row.innerHTML = `
        <td style="font-family:var(--font-mono);font-size:12px;color:var(--text-subtle);">${openTime}</td>
        <td style="font-family:var(--font-mono);font-size:12px;font-weight:600;">${closeTime}</td>
        <td><strong>${t.instrument_id}</strong>${(t.trade_id && !t.legacy) ? ` <button class="pc-replay-btn" data-trade-id="${t.trade_id}" title="Replay this trade on the chart">&#9654; replay</button>` : ""}</td>
        <td><span class="chart-timeframe-badge">${t.action}</span></td>
        <td style="font-family:var(--font-mono);">${fmtQty}</td>
        <td style="font-family:var(--font-mono);color:var(--text-muted);">${fmtEntryPrice}</td>
        <td style="font-family:var(--font-mono);font-weight:600;">${fmtExitPrice}</td>
        <td style="font-family:var(--font-mono);font-weight:700;color:${isWin ? 'var(--accent-emerald)' : 'var(--accent-red)'};">
          ${sign}$${(t.realized_pnl || 0).toFixed(2)}
        </td>
        <td style="font-family:var(--font-mono);color:${isWin ? 'var(--accent-emerald)' : 'var(--accent-red)'};">
          ${sign}${(t.pnl_pct || 0).toFixed(2)}%
        </td>
        <td><span class="status-badge ${isWin ? 'status-approved' : 'status-rejected'}" style="font-size:10px;">${exitReason}</span></td>
      `;
          return row;
        };

        if (tbody) tbody.appendChild(buildRow());
        if (overviewTbody && idx < 25) overviewTbody.appendChild(buildRow());
      });
    }

    // Close/Liquidate specific open position
    async function closePosition(instrumentId) {
      if (!confirm(`Are you sure you want to close and liquidate your entire position in ${instrumentId}?`)) {
        return;
      }
      try {
        const res = await fetch('/positions/close', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ instrument_id: instrumentId }),
        });

        const data = await res.json();
        if (res.ok) {
          showToast(`Position in ${instrumentId} closed.`);
          await fetchBalancesAndPositions();
          await fetchMarketData(currentInstrument);
          await fetchTradeHistory();
        } else {
          showToast(`Error: ${data.detail || 'Failed to close position'}`, true);
        }
      } catch (err) {
        console.error('Close error:', err);
        showToast('Failed to close position', true);
      }
    }

    // Fetch Order Audit History
    async function fetchOrderHistory() {
      try {
        const res = await fetch('/orders/history');
        if (!res.ok) return;
        const logs = await res.json();
        const tbody = document.getElementById('orders-audit-body');
        if (!tbody) return;

        if (logs.length === 0) {
          tbody.innerHTML = '<tr><td colspan="8" style="text-align:center;color:var(--text-muted);padding:18px;">No recent orders placed in this session.</td></tr>';
          return;
        }

        tbody.innerHTML = '';
        logs.forEach(ord => {
          const isBuy = ord.side === 'BUY';
          const orderTime = formatLocal12Hour(ord.date_time || ord.time);
          const row = document.createElement('tr');
          row.innerHTML = `
        <td style="font-family:var(--font-mono);font-size:12px;">${orderTime}</td>
        <td style="font-family:var(--font-mono);font-size:11px;color:var(--text-subtle);">${ord.client_order_id}</td>
        <td><strong>${ord.instrument_id}</strong></td>
        <td><span class="status-badge ${isBuy ? 'status-approved' : 'status-rejected'}">${ord.side}</span></td>
        <td style="font-family:var(--font-mono);">${ord.quantity}</td>
        <td style="font-family:var(--font-mono);">$${ord.price.toFixed(2)}</td>
        <td style="font-family:var(--font-mono);font-weight:700;">$${ord.notional_usd.toFixed(2)}</td>
        <td><span class="status-badge status-approved">${ord.state.toUpperCase()}</span></td>
      `;
          tbody.appendChild(row);
        });
      } catch (err) {
        console.error('History fetch error:', err);
      }
    }

    // -----------------------------------------------------------------------------
    // Order Placement Ticket Logic
    // -----------------------------------------------------------------------------
    function updateTicketEstimatedQty() {
      const usdInput = document.getElementById('input-order-usd');
      const usdVal = parseFloat(usdInput?.value || 50);
      const qty = usdVal / Math.max(1.0, currentMarketPrice);
      const baseAsset = currentInstrument.split('-')[0];
      const estEl = document.getElementById('ticket-est-qty');
      if (estEl) {
        estEl.textContent = `${qty.toFixed(6)} ${baseAsset} (~$${usdVal.toFixed(2)})`;
      }
    }

    async function placeOrderFromTicket() {
      const usdInput = document.getElementById('input-order-usd');
      const usdVal = parseFloat(usdInput?.value || 50);

      if (isNaN(usdVal) || usdVal < 10) {
        showToast('Minimum order slot size is $10 USDT', true);
        return;
      }

      const btn = document.getElementById('btn-submit-order');
      btn.disabled = true;
      btn.textContent = 'TRANSMITTING TO RISK ENGINE...';

      try {
        const res = await fetch('/orders', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            instrument_id: currentInstrument,
            side: currentOrderSide,
            amount_usd: usdVal,
            order_type: 'market',
          }),
        });

        const data = await res.json();
        if (res.ok) {
          showToast(`${currentOrderSide.toUpperCase()} ${data.order.quantity} ${currentInstrument} executed at $${data.order.price.toFixed(2)}!`);
          await fetchBalancesAndPositions();
        } else {
          showToast(`Risk Gate Reject: ${data.detail || 'Execution Failed'}`, true);
        }
      } catch (err) {
        console.error('Order submit error:', err);
        showToast('Failed to submit order', true);
      } finally {
        btn.disabled = false;
        btn.textContent = `PLACE ${currentOrderSide.toUpperCase()} ORDER`;
      }
    }

    // -----------------------------------------------------------------------------
    // Trading & Risk Settings Configuration Sync
    // -----------------------------------------------------------------------------
    async function loadTradingSettings() {
      try {
        const res = await fetch('/settings/trading');
        if (!res.ok) return;
        const cfg = await res.json();

        const lotModeEl = document.getElementById('cfg-lot-mode');
        const defaultLotEl = document.getElementById('cfg-default-lot');
        const minLotEl = document.getElementById('cfg-min-lot');
        const lotStepEl = document.getElementById('cfg-lot-step');

        if (lotModeEl) lotModeEl.value = cfg.lot_sizing_mode || 'mt_lot';
        if (defaultLotEl) defaultLotEl.value = cfg.default_lot_size !== undefined ? cfg.default_lot_size : 0.20;
        if (minLotEl) minLotEl.value = cfg.min_lot_size !== undefined ? cfg.min_lot_size : 0.01;
        if (lotStepEl) lotStepEl.value = cfg.lot_step !== undefined ? cfg.lot_step : 0.01;
        const minConvEl = document.getElementById('cfg-min-conviction');
        if (minConvEl) minConvEl.value = cfg.min_conviction_percent !== undefined ? cfg.min_conviction_percent : 58.0;

        // Market category switches
        const chkCrypto = document.getElementById('cfg-trade-crypto');
        const chkForex = document.getElementById('cfg-trade-forex');
        const chkCommodities = document.getElementById('cfg-trade-commodities');
        const chkGoldSilver = document.getElementById('cfg-trade-gold-silver');
        const chkEquities = document.getElementById('cfg-trade-equities');
        const chkWeekdayFocus = document.getElementById('cfg-weekday-metals-focus');
        if (chkCrypto) chkCrypto.checked = cfg.trade_crypto !== undefined ? cfg.trade_crypto : true;
        if (chkForex) chkForex.checked = cfg.trade_forex !== undefined ? cfg.trade_forex : false;
        if (chkCommodities) chkCommodities.checked = cfg.trade_commodities !== undefined ? cfg.trade_commodities : true;
        if (chkGoldSilver) chkGoldSilver.checked = cfg.trade_gold_silver !== undefined ? cfg.trade_gold_silver : true;
        if (chkEquities) chkEquities.checked = cfg.trade_equities !== undefined ? cfg.trade_equities : false;
        if (chkWeekdayFocus) chkWeekdayFocus.checked = cfg.weekday_metals_focus !== undefined ? cfg.weekday_metals_focus : true;

        // Update Quick Market Routing Bar in header strip
        updateQuickRoutingUI(cfg);

        window.__tradingCfg = cfg;
        const sm = document.getElementById('cfg-size-mult'); if (sm) sm.value = cfg.position_size_multiplier ?? 1;
        const rp = document.getElementById('cfg-risk-pct'); if (rp) rp.value = cfg.risk_per_trade_pct ?? 0.5;
        const hb = document.getElementById('cfg-hc-boost'); if (hb) hb.checked = cfg.high_conviction_boost ?? true;
        const hr = document.getElementById('cfg-hc-risk'); if (hr) hr.value = cfg.high_conviction_max_risk_pct ?? 2;
        document.getElementById('cfg-slot-size').value = cfg.trading_slot_size_usd;
        document.getElementById('cfg-stop-loss').value = cfg.default_stop_loss_pct;
        document.getElementById('cfg-take-profit').value = cfg.default_take_profit_pct;
        document.getElementById('cfg-max-notional').value = cfg.max_position_notional_usd;
        document.getElementById('cfg-max-exposure').value = cfg.max_total_exposure_usd;
        document.getElementById('cfg-max-daily-loss').value = cfg.max_daily_loss_usd;
        document.getElementById('cfg-max-drawdown').value = cfg.max_drawdown_percent;

        // Update hints & rules displays
        document.getElementById('input-order-usd').value = cfg.trading_slot_size_usd;
        document.getElementById('ticket-slot-hint').textContent = cfg.lot_sizing_mode === 'mt_lot'
          ? `MT Lot: ${cfg.default_lot_size} (Min: ${cfg.min_lot_size})`
          : `Config: $${cfg.trading_slot_size_usd}`;
        document.getElementById('exposure-sub').textContent = `Limit: $${cfg.max_total_exposure_usd.toFixed(2)} Max`;

        document.getElementById('rule-max-pos').textContent = `$${cfg.max_position_notional_usd.toFixed(2)} USD`;
        document.getElementById('rule-max-exp').textContent = `$${cfg.max_total_exposure_usd.toFixed(2)} USD`;
        document.getElementById('rule-max-loss').textContent = `$${cfg.max_daily_loss_usd.toFixed(2)} USD`;

        updateTicketEstimatedQty();
      } catch (err) {
        console.error('Failed to load settings:', err);
      }
    }

    async function saveTradingSettings(e) {
      e.preventDefault();
      // Start from the loaded config so fields this form doesn't show (max positions, hold time...) are not reset.
      const payload = {
        ...(window.__tradingCfg || {}),
        position_size_multiplier: parseFloat(document.getElementById('cfg-size-mult')?.value || 1),
        risk_per_trade_pct: parseFloat(document.getElementById('cfg-risk-pct')?.value || 0.5),
        high_conviction_boost: document.getElementById('cfg-hc-boost')?.checked ?? true,
        high_conviction_max_risk_pct: parseFloat(document.getElementById('cfg-hc-risk')?.value || 2),
        trading_slot_size_usd: parseFloat(document.getElementById('cfg-slot-size').value),
        default_stop_loss_pct: parseFloat(document.getElementById('cfg-stop-loss').value),
        default_take_profit_pct: parseFloat(document.getElementById('cfg-take-profit').value),
        max_position_notional_usd: parseFloat(document.getElementById('cfg-max-notional').value),
        max_total_exposure_usd: parseFloat(document.getElementById('cfg-max-exposure').value),
        max_daily_loss_usd: parseFloat(document.getElementById('cfg-max-daily-loss').value),
        max_drawdown_percent: parseFloat(document.getElementById('cfg-max-drawdown').value),
        lot_sizing_mode: document.getElementById('cfg-lot-mode')?.value || 'mt_lot',
        default_lot_size: parseFloat(document.getElementById('cfg-default-lot')?.value || 0.20),
        min_lot_size: parseFloat(document.getElementById('cfg-min-lot')?.value || 0.01),
        lot_step: parseFloat(document.getElementById('cfg-lot-step')?.value || 0.01),
        min_conviction_percent: parseFloat(document.getElementById('cfg-min-conviction')?.value || 58.0),
        trade_crypto: document.getElementById('cfg-trade-crypto')?.checked ?? true,
        trade_forex: document.getElementById('cfg-trade-forex')?.checked ?? false,
        trade_commodities: document.getElementById('cfg-trade-commodities')?.checked ?? true,
        trade_gold_silver: document.getElementById('cfg-trade-gold-silver')?.checked ?? true,
        trade_equities: document.getElementById('cfg-trade-equities')?.checked ?? false,
        weekday_metals_focus: document.getElementById('cfg-weekday-metals-focus')?.checked ?? true,
        max_lot_size: 50.0,
      };

      try {
        const res = await fetch('/settings/trading', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });

        if (res.ok) {
          showToast('Settings saved.');
          const feedback = document.getElementById('settings-saved-feedback');
          if (feedback) {
            feedback.style.display = 'inline';
            setTimeout(() => { feedback.style.display = 'none'; }, 2500);
          }
          loadTradingSettings();
        } else {
          const err = await res.json();
          showToast(`Error saving settings: ${err.detail || 'Validation failed'}`, true);
        }
      } catch (err) {
        console.error('Settings save error:', err);
        showToast('Failed to save settings', true);
      }
    }

    // -----------------------------------------------------------------------------
    // Quick Market Routing Bar Helpers
    // -----------------------------------------------------------------------------
    function updateQuickRoutingUI(cfg) {
      const btnGoldSilver = document.getElementById('quick-toggle-gold-silver');
      const txtGoldSilver = document.getElementById('quick-state-gold-silver');
      const btnCrypto = document.getElementById('quick-toggle-crypto');
      const txtCrypto = document.getElementById('quick-state-crypto');
      const btnForex = document.getElementById('quick-toggle-forex');
      const txtForex = document.getElementById('quick-state-forex');
      const btnWeekday = document.getElementById('quick-toggle-weekday-focus');
      const txtWeekday = document.getElementById('quick-state-weekday-focus');

      const isGoldOn = (cfg.trade_gold_silver !== false) && (cfg.trade_commodities !== false);
      if (btnGoldSilver && txtGoldSilver) {
        btnGoldSilver.classList.toggle('active', isGoldOn);
        txtGoldSilver.textContent = isGoldOn ? 'ON' : 'OFF';
        btnGoldSilver.style.background = isGoldOn ? 'rgba(216, 165, 72, 0.18)' : 'rgba(255, 255, 255, 0.04)';
        btnGoldSilver.style.borderColor = isGoldOn ? '#d8a548' : 'var(--border-color)';
        btnGoldSilver.style.color = isGoldOn ? '#fef08a' : 'var(--text-muted)';
        const dot = btnGoldSilver.querySelector('.pulse-dot');
        if (dot) dot.style.background = isGoldOn ? '#d8a548' : 'var(--text-subtle)';
      }

      const isCryptoOn = cfg.trade_crypto !== false;
      if (btnCrypto && txtCrypto) {
        btnCrypto.classList.toggle('active', isCryptoOn);
        txtCrypto.textContent = isCryptoOn ? 'ON' : 'OFF';
        btnCrypto.style.background = isCryptoOn ? 'rgba(138, 169, 201, 0.18)' : 'rgba(255, 255, 255, 0.04)';
        btnCrypto.style.borderColor = isCryptoOn ? 'var(--accent-cyan)' : 'var(--border-color)';
        btnCrypto.style.color = isCryptoOn ? 'var(--accent-cyan)' : 'var(--text-muted)';
        const dot = btnCrypto.querySelector('.pulse-dot');
        if (dot) dot.style.background = isCryptoOn ? 'var(--accent-cyan)' : 'var(--text-subtle)';
      }

      const isForexOn = !!cfg.trade_forex;
      if (btnForex && txtForex) {
        btnForex.classList.toggle('active', isForexOn);
        txtForex.textContent = isForexOn ? 'ON' : 'OFF';
        btnForex.style.background = isForexOn ? 'rgba(79, 174, 132, 0.18)' : 'rgba(255, 255, 255, 0.04)';
        btnForex.style.borderColor = isForexOn ? 'var(--accent-emerald)' : 'var(--border-color)';
        btnForex.style.color = isForexOn ? 'var(--accent-emerald)' : 'var(--text-muted)';
        const dot = btnForex.querySelector('.pulse-dot');
        if (dot) dot.style.background = isForexOn ? 'var(--accent-emerald)' : 'var(--text-subtle)';
      }

      const isWeekdayOn = cfg.weekday_metals_focus !== false;
      if (btnWeekday && txtWeekday) {
        btnWeekday.classList.toggle('active', isWeekdayOn);
        txtWeekday.textContent = isWeekdayOn ? 'ACTIVE' : 'OFF';
        btnWeekday.style.background = isWeekdayOn ? 'rgba(79, 174, 132, 0.18)' : 'rgba(255, 255, 255, 0.04)';
        btnWeekday.style.borderColor = isWeekdayOn ? 'var(--accent-emerald)' : 'var(--border-color)';
        btnWeekday.style.color = isWeekdayOn ? 'var(--accent-emerald)' : 'var(--text-muted)';
      }
    }

    async function quickToggleMarketSetting(fieldKey, labelName) {
      try {
        const getRes = await fetch('/settings/trading');
        if (!getRes.ok) return;
        const currentCfg = await getRes.json();
        const currentVal = currentCfg[fieldKey] !== undefined ? currentCfg[fieldKey] : (fieldKey === 'trade_forex' ? false : true);
        const newVal = !currentVal;

        const payload = { ...currentCfg, [fieldKey]: newVal };
        const postRes = await fetch('/settings/trading', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(payload),
        });

        if (postRes.ok) {
          showToast(`${labelName} ${newVal ? 'ENABLED' : 'DISABLED'}`);
          loadTradingSettings();
        } else {
          showToast(`Failed to update ${labelName}`, true);
        }
      } catch (err) {
        console.error('quickToggleMarketSetting error:', err);
        showToast(`Error updating ${labelName}`, true);
      }
    }

    // -----------------------------------------------------------------------------
    // Kill Switch Toggle
    // -----------------------------------------------------------------------------
    async function toggleKillSwitch() {
      try {
        if (isKillActive) {
          await fetch('/risk/kill-switch/deactivate', { method: 'POST' });
          showToast('Kill switch released. Trading resumed.');
        } else {
          await fetch('/risk/kill-switch', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ reason: 'Manual operator emergency stop via Cockpit UI' }),
          });
          showToast('Kill switch on. New orders are blocked.', true);
        }
        await fetchStatus();
      } catch (err) {
        console.error('Failed to toggle kill switch:', err);
      }
    }

    // -----------------------------------------------------------------------------
    // Integrated Day Trading Skills Loaders
    // -----------------------------------------------------------------------------
    async function loadSkillsCatalog() {
      try {
        const res = await fetch('/skills/catalog');
        if (!res.ok) return;
        const skills = await res.json();
        const tbody = document.getElementById('skills-catalog-body');
        if (!tbody) return;

        tbody.innerHTML = '';
        skills.forEach(s => {
          const tr = document.createElement('tr');
          tr.innerHTML = `
        <td><code style="color: var(--accent-cyan);">${s.id}</code></td>
        <td><strong>${s.name}</strong></td>
        <td><span class="chart-timeframe-badge">${s.category}</span></td>
        <td><span class="status-badge status-approved">ACTIVE</span></td>
        <td style="color: var(--text-muted); font-size: 12px;">${s.description}</td>
      `;
          tbody.appendChild(tr);
        });
      } catch (err) {
        console.error('Failed to load skills catalog:', err);
      }
    }

    async function loadSkillsAnalysis() {
      try {
        const instEl = document.getElementById('skill-target-inst');
        if (instEl) instEl.textContent = currentInstrument;

        const res = await fetch(`/skills/analyze?instrument_id=${encodeURIComponent(currentInstrument)}`);
        if (!res.ok) return;
        const data = await res.json();

        // Entry Setup
        const entryEl = document.getElementById('skill-entry-setup');
        const entryReasonEl = document.getElementById('skill-entry-reason');
        if (entryEl) {
          entryEl.textContent = data.entry.triggered ? `${data.entry.setup}` : 'Awaiting Setup';
          entryEl.style.color = data.entry.triggered ? 'var(--accent-emerald)' : 'var(--accent-amber)';
        }
        if (entryReasonEl) entryReasonEl.textContent = data.entry.reason;

        // Exit Levels
        const fmtSkillPx = (v) => {
          const n = Number(v);
          if (!Number.isFinite(n) || n <= 0) return '--';
          const dec = n >= 100 ? 2 : (n >= 1 ? 4 : (n >= 0.01 ? 5 : 6));
          return `$${n.toFixed(dec)}`;
        };
        const exitTargetEl = document.getElementById('skill-exit-target');
        const exitStopEl = document.getElementById('skill-exit-stop');
        if (exitTargetEl && data.exit_plan) {
          exitTargetEl.textContent = `TP: ${fmtSkillPx(data.exit_plan.take_profit)}`;
        }
        if (exitStopEl && data.exit_plan) {
          exitStopEl.textContent = `SL: ${fmtSkillPx(data.exit_plan.stop_loss)} (${data.exit_plan.stop_distance_pct}% risk)`;
        }

        // Time Machine Monte Carlo
        const winRateEl = document.getElementById('skill-win-rate');
        const evREl = document.getElementById('skill-ev-r');
        if (winRateEl && data.time_machine) {
          winRateEl.textContent = `${data.time_machine.win_rate_pct}% Odds`;
          winRateEl.style.color = data.time_machine.edge_confirmed ? 'var(--accent-emerald)' : 'var(--accent-red)';
        }
        if (evREl && data.time_machine) {
          evREl.textContent = `EV: +${data.time_machine.expected_value_r}R (R:R ${data.time_machine.risk_reward_ratio}:1)`;
        }

        // News Sentiment
        const newsEl = document.getElementById('skill-news-sentiment');
        if (newsEl && data.news_sentiment) {
          newsEl.textContent = data.news_sentiment.sentiment;
          newsEl.style.color = data.news_sentiment.sentiment === 'BULLISH' ? 'var(--accent-emerald)' : (data.news_sentiment.sentiment === 'BEARISH' ? 'var(--accent-red)' : 'var(--accent-cyan)');
        }

        // Market Regime & Turbulence
        const regimeEl = document.getElementById('skill-regime');
        const regimeSubEl = document.getElementById('skill-regime-sub');
        const dashRegimeEl = document.getElementById('dash-regime-text');
        const dashRegimeSubEl = document.getElementById('dash-regime-sub');
        if (data.market_regime) {
          const reg = data.market_regime;
          const text = `${reg.regime} (${reg.turbulence_level})`;
          if (regimeEl) regimeEl.textContent = text;
          if (regimeSubEl) regimeSubEl.textContent = `Vol Ratio: ${Number(reg.volatility_ratio ?? 0).toFixed(2)}x | Risk Mult: ${reg.risk_multiplier ?? '--'}x`;
          if (dashRegimeEl) dashRegimeEl.textContent = reg.regime;
          if (dashRegimeSubEl) dashRegimeSubEl.textContent = `Turbulence: ${Number(reg.volatility_ratio ?? 0).toFixed(2)}x (${reg.turbulence_level ?? '--'})`;
        }

        // Order Book Toxicity (VPIN)
        const toxEl = document.getElementById('skill-toxicity');
        const toxSubEl = document.getElementById('skill-toxicity-sub');
        const dashToxEl = document.getElementById('dash-toxicity-text');
        const dashToxSubEl = document.getElementById('dash-toxicity-sub');
        if (data.order_book_toxicity) {
          const tox = data.order_book_toxicity;
          if (toxEl) toxEl.textContent = `${tox.toxicity_regime} (VPIN ${tox.vpin_proxy.toFixed(2)})`;
          if (toxSubEl) toxSubEl.textContent = `Imbalance: ${tox.flow_imbalance_ratio.toFixed(2)} | Adverse Sel: ${tox.adverse_selection_risk}`;
          if (dashToxEl) {
            dashToxEl.textContent = tox.toxicity_regime;
            dashToxEl.style.color = tox.toxicity_regime === 'TOXIC_IMBALANCE' ? 'var(--accent-red)' : 'var(--accent-emerald)';
          }
          if (dashToxSubEl) dashToxSubEl.textContent = `VPIN: ${tox.vpin_proxy.toFixed(2)} (${tox.adverse_selection_risk})`;
        }

        // Fractional Kelly Sizing
        const kellyEl = document.getElementById('skill-kelly');
        const kellySubEl = document.getElementById('skill-kelly-sub');
        if (data.fractional_kelly) {
          const kel = data.fractional_kelly;
          if (kellyEl) kellyEl.textContent = `$${kel.allocated_usd.toFixed(2)} (${kel.half_kelly_pct}% Kelly)`;
          if (kellySubEl) kellySubEl.textContent = kel.recommendation;
        }

        // Multi-Agent Consensus
        const dashConsensusEl = document.getElementById('dash-consensus-action');
        const dashConsensusSubEl = document.getElementById('dash-consensus-sub');
        if (data.multi_agent_consensus) {
          const con = data.multi_agent_consensus;
          if (dashConsensusEl) {
            dashConsensusEl.textContent = con.consensus_action;
            dashConsensusEl.style.color = con.consensus_action === 'EXECUTE_BUY' ? 'var(--accent-emerald)' : (con.consensus_action === 'REDUCE_EXPOSURE' ? 'var(--accent-red)' : 'var(--accent-amber)');
          }
          if (dashConsensusSubEl) {
            dashConsensusSubEl.textContent = `Conviction: ${con.conviction_score.toFixed(1)} | ${con.rationale}`;
          }
        }

        // Render Dedicated Multi-Agent Signal Pipeline
        if (data.signal_pipeline) {
          renderSignalPipeline(data.signal_pipeline);
        }

        // Update Macro Economic Calendar & CVD Real-Time Stream Banner
        if (data.economic_calendar) {
          const cal = data.economic_calendar;
          const calStatusEl = document.getElementById('macro-calendar-status');
          const nextEvEl = document.getElementById('macro-next-event-text');
          if (calStatusEl) {
            calStatusEl.textContent = cal.blackout_reason || 'Economic calendar clear.';
            calStatusEl.style.color = cal.is_blackout_active ? '#ef4444' : '#34d399';
          }
          if (nextEvEl && cal.next_high_impact_event) {
            nextEvEl.textContent = cal.next_high_impact_event;
          }
        }

        if (data.cvd_analysis) {
          const cvd = data.cvd_analysis;
          const cvdEl = document.getElementById('macro-cvd-flow-text');
          if (cvdEl) {
            const absText = cvd.absorption_signal !== 'NONE' ? ` &bull; ${cvd.absorption_signal}` : '';
            cvdEl.innerHTML = `${cvd.buy_ratio_pct}% Buy / ${cvd.sell_ratio_pct}% Sell (${cvd.cvd_trend}${absText})`;
            cvdEl.style.color = cvd.cvd_trend === 'BUYER_AGGRESSION' ? '#34d399' : (cvd.cvd_trend === 'SELLER_AGGRESSION' ? '#f87171' : '#38bdf8');
          }
        }

        if (data.kalman_trend) {
          const kt = data.kalman_trend;
          const kalmanEl = document.getElementById('macro-kalman-text');
          if (kalmanEl) {
            kalmanEl.textContent = `${kt.trend_state} (${kt.kalman_slope >= 0 ? '+' : ''}${kt.kalman_slope.toFixed(2)}%)`;
            kalmanEl.style.color = kt.trend_state.includes('BULLISH') ? '#34d399' : (kt.trend_state.includes('BEARISH') ? '#f87171' : '#a78bfa');
          }
        }

        if (data.whale_intelligence) {
          const wh = data.whale_intelligence;
          const whaleEl = document.getElementById('macro-whale-text');
          if (whaleEl) {
            const supStr = wh.nearest_support_block ? ` | Sup $${(wh.nearest_support_block / 1e3).toFixed(1)}k` : '';
            const resStr = wh.nearest_resistance_block ? ` | Res $${(wh.nearest_resistance_block / 1e3).toFixed(1)}k` : '';
            whaleEl.textContent = `${wh.top_long_account_pct}% Long (${wh.top_position_ratio.toFixed(2)}x)${supStr}${resStr}`;
            whaleEl.style.color = wh.top_position_ratio >= 1.3 ? '#34d399' : (wh.top_position_ratio <= 0.8 ? '#f87171' : '#38bdf8');
          }
        }
      } catch (err) {
        console.error('Failed to load skills analysis:', err);
      }
    }

    // -----------------------------------------------------------------------------
    // Dedicated Multi-Agent Research & Signal Pipeline Renderer & Realtime Animation
    // -----------------------------------------------------------------------------
    let activeSignalData = null;
    let isPipelineAnimating = false;

    async function fetchSignalPipeline() {
      const btn = document.getElementById('btn-pipeline-rescan');
      const streamStateEl = document.getElementById('pipeline-stream-state');
      if (btn) {
        btn.disabled = true;
        btn.textContent = 'Scanning Agents...';
      }
      if (streamStateEl) {
        streamStateEl.textContent = 'Pipeline Stream: AGENTS EVALUATING...';
        streamStateEl.style.color = 'var(--accent-cyan)';
      }

      // Trigger real-time sequential scanning beam animation across the 6 pipeline cards
      triggerPipelineWaveAnimation();

      try {
        const res = await fetch(`/signals/pipeline?instrument_id=${encodeURIComponent(currentInstrument)}`);
        if (!res.ok) return;
        const data = await res.json();
        activeSignalData = data;
        renderSignalPipeline(data);
        if (streamStateEl) {
          streamStateEl.textContent = 'Pipeline Stream: CONSENSUS SYNCHRONIZED';
          streamStateEl.style.color = 'var(--accent-emerald)';
        }
      } catch (err) {
        console.error('Failed to fetch signal pipeline:', err);
        if (streamStateEl) {
          streamStateEl.textContent = 'Pipeline Stream: LIVE CACHE ACTIVE';
        }
      } finally {
        if (btn) {
          btn.disabled = false;
          btn.textContent = 'Run research again';
        }
      }
    }

    // Sequential wave scan highlighting each agent node and avatar in real time
    function triggerPipelineWaveAnimation() {
      if (isPipelineAnimating) return;
      isPipelineAnimating = true;

      const totalSteps = 6;
      const stageDelay = 200; // ms per agent stage

      for (let i = 1; i <= totalSteps; i++) {
        setTimeout(() => {
          const card = document.getElementById(`pipe-card-${i}`);
          const badge = document.getElementById(`pipe-badge-${i}`);
          const avatarNode = document.getElementById(`node-agent-${i}`);
          const statusEl = document.getElementById(`node-status-${i}`);

          if (card) {
            card.classList.add('stage-scanning');
          }
          if (avatarNode) {
            avatarNode.classList.add('active-broadcasting');
          }
          if (statusEl) {
            statusEl.textContent = 'COMMUNICATING';
            statusEl.style.color = '#10b981';
          }
          if (badge && i !== 4 && i !== 6) {
            badge.className = 'pipeline-live-scanner-tag scanning';
            badge.innerHTML = '<span class="scanner-spinner"></span> SCANNING';
          }

          // Revert from scanning state after short pulse
          setTimeout(() => {
            if (card) {
              card.classList.remove('stage-scanning');
              card.classList.add('stage-passed');
            }
            if (avatarNode) {
              avatarNode.classList.remove('active-broadcasting');
            }
            if (statusEl) {
              const defaultStatuses = ['ANALYZING', 'SCANNING', 'MEASURING', '5/5 PASSED', 'SIZED', 'VERIFIED'];
              statusEl.textContent = defaultStatuses[i - 1] || 'SYNCHRONIZED';
              statusEl.style.color = '';
            }
            if (badge && i !== 4 && i !== 6) {
              badge.className = 'pipeline-live-scanner-tag verified';
              badge.textContent = 'Approved';
            }
            if (i === totalSteps) {
              isPipelineAnimating = false;
            }
          }, 600);
        }, (i - 1) * stageDelay);
      }
    }

    function renderSignalPipeline(sig) {
      if (!sig) return;
      activeSignalData = sig;

      // Header Instrument and Timestamp
      const instBadge = document.getElementById('sig-pipeline-inst');
      if (instBadge) instBadge.textContent = sig.instrument_id || currentInstrument;
      const timeEl = document.getElementById('sig-pipeline-time');
      if (timeEl) timeEl.textContent = `Scanned: ${sig.timestamp || new Date().toTimeString().slice(0, 8) + ' UTC'}`;

      // Executive Signal Badges
      const typeBadge = document.getElementById('sig-type-badge');
      const actionBadge = document.getElementById('sig-action-badge');
      const execBtn = document.getElementById('btn-quick-execute');
      const type = sig.signal_type || 'NEUTRAL';
      const action = sig.action || 'HOLD_AND_MONITOR';

      if (typeBadge) {
        if (type === 'BUY') {
          typeBadge.textContent = 'Buy signal';
          typeBadge.className = 'sig-type-pill buy';
        } else if (type === 'SELL') {
          typeBadge.textContent = 'Sell / reduce';
          typeBadge.className = 'sig-type-pill sell';
        } else {
          typeBadge.textContent = 'Hold';
          typeBadge.className = 'sig-type-pill neutral';
        }
      }

      if (actionBadge) {
        actionBadge.textContent = action;
      }

      // Conviction Score & Animated Meter
      const conv = sig.conviction !== undefined ? sig.conviction : 0.0;
      const convPct = Math.min(100, Math.max(10, Math.round((conv / 5.0) * 100)));
      const convValEl = document.getElementById('sig-conviction-val');
      const convBarEl = document.getElementById('sig-conviction-bar');

      if (convValEl) {
        convValEl.textContent = `${conv.toFixed(1)} / 5.0 (${convPct}%)`;
        convValEl.style.color = conv >= 2.0 ? 'var(--accent-emerald)' : 'var(--accent-cyan)';
      }
      if (convBarEl) {
        convBarEl.style.width = `${convPct}%`;
        convBarEl.style.background = conv >= 2.0
          ? 'linear-gradient(90deg, #06b6d4, #10b981)'
          : 'linear-gradient(90deg, #64748b, #06b6d4)';
      }

      // Quick Action Button State
      if (execBtn) {
        const sizeUsd = sig.position_size_usd || 50.0;
        if (type === 'BUY') {
          execBtn.className = 'btn-quick-execute buy';
          execBtn.textContent = `Buy ($${sizeUsd.toFixed(2)} USDT)`;
          execBtn.disabled = false;
        } else if (type === 'SELL') {
          execBtn.className = 'btn-quick-execute sell';
          execBtn.textContent = `Sell ($${sizeUsd.toFixed(2)} USDT)`;
          execBtn.disabled = false;
        } else {
          execBtn.className = 'btn-quick-execute neutral';
          execBtn.textContent = `Stand Aside / Awaiting Setup`;
          execBtn.disabled = true;
        }
      }

      // Format Prices Matrix
      const fmtP = (p) => p !== undefined && p !== null ? (p < 5.0 ? `$${p.toFixed(4)}` : `$${p.toFixed(2)}`) : '$--';

      const entryEl = document.getElementById('sig-entry-val');
      if (entryEl) entryEl.textContent = fmtP(sig.suggested_entry);

      const slEl = document.getElementById('sig-sl-val');
      if (slEl) slEl.textContent = fmtP(sig.suggested_stop_loss);

      const tpEl = document.getElementById('sig-tp-val');
      if (tpEl) tpEl.textContent = fmtP(sig.suggested_take_profit);

      const rrEl = document.getElementById('sig-rr-val');
      if (rrEl) rrEl.textContent = sig.risk_reward_ratio ? `${sig.risk_reward_ratio.toFixed(1)}:1` : '2.0:1';

      const sizeEl = document.getElementById('sig-size-val');
      if (sizeEl) sizeEl.textContent = sig.position_size_usd ? `$${sig.position_size_usd.toFixed(2)}` : '$50.00';

      const ratEl = document.getElementById('sig-rationale-text');
      if (ratEl) ratEl.textContent = sig.rationale || 'Synthesizing multi-agent research inputs across sentiment, order flow, regime, and risk.';

      // Hydrate the 6 Operational Step Cards
      if (sig.stages && Array.isArray(sig.stages)) {
        sig.stages.forEach(st => {
          const stepNum = st.step;
          const findingsEl = document.getElementById(`pipe-find-${stepNum}`);
          if (findingsEl) findingsEl.textContent = st.findings;

          // Update specific step tags
          if (stepNum === 1 && st.metrics) {
            const sentEl = document.getElementById('pipe-tag-sentiment');
            const scoreEl = document.getElementById('pipe-tag-score');
            if (sentEl) sentEl.textContent = st.metrics.sentiment || 'NEUTRAL';
            if (scoreEl) scoreEl.textContent = (st.metrics.sentiment_score !== undefined ? `${st.metrics.sentiment_score >= 0 ? '+' : ''}${st.metrics.sentiment_score.toFixed(2)}` : '+0.00');
          } else if (stepNum === 2 && st.metrics) {
            const patternEl = document.getElementById('pipe-tag-pattern');
            const targetEl = document.getElementById('pipe-tag-pattern-target');
            const rsiEl = document.getElementById('pipe-tag-rsi');
            if (patternEl) {
              const pName = st.metrics.primary_pattern || 'None';
              const pDir = st.metrics.pattern_direction || '';
              patternEl.textContent = pName !== 'None' ? `${pName} (${pDir})` : 'Consolidation';
              patternEl.style.color = pDir === 'BULLISH' ? 'var(--accent-emerald)' : (pDir === 'BEARISH' ? 'var(--accent-red)' : 'var(--accent-cyan)');
            }
            if (targetEl) {
              targetEl.textContent = st.metrics.pattern_target ? fmtP(st.metrics.pattern_target) : '--';
            }
            if (rsiEl) rsiEl.textContent = st.metrics.rsi_14 !== undefined ? st.metrics.rsi_14.toFixed(1) : '50.0';
          } else if (stepNum === 3 && st.metrics) {
            const regEl = document.getElementById('pipe-tag-regime');
            const vpinEl = document.getElementById('pipe-tag-vpin');
            const toxEl = document.getElementById('pipe-tag-tox');
            const vpinValEl = document.getElementById('sig-vpin-val');
            if (regEl) regEl.textContent = st.metrics.regime || 'NORMAL';
            if (vpinEl) vpinEl.textContent = st.metrics.vpin !== undefined ? st.metrics.vpin.toFixed(2) : '0.14';
            if (toxEl) toxEl.textContent = st.metrics.adverse_risk || 'LOW';
            if (vpinValEl && st.metrics.vpin !== undefined) vpinValEl.textContent = st.metrics.vpin.toFixed(2);
          } else if (stepNum === 4 && st.metrics) {
            const countEl = document.getElementById('pipe-tag-hb-count');
            const pctEl = document.getElementById('pipe-tag-hb-pct');
            const gateEl = document.getElementById('pipe-tag-hb-gate');
            const badgeEl = document.getElementById('pipe-badge-4');
            if (countEl) countEl.textContent = `${st.metrics.passed_count}/${st.metrics.total_count} Passed`;
            if (pctEl) pctEl.textContent = `${st.metrics.confluence_score_pct}%`;
            if (gateEl) {
              gateEl.textContent = st.metrics.authorized ? 'AUTHORIZED' : 'VETOED';
              gateEl.style.color = st.metrics.authorized ? 'var(--accent-emerald)' : 'var(--accent-red)';
            }
            if (badgeEl) {
              badgeEl.textContent = st.metrics.authorized ? 'Approved' : 'Vetoed';
              badgeEl.className = st.metrics.authorized ? 'status-badge status-approved' : 'status-badge status-rejected';
            }
          } else if (stepNum === 5 && st.metrics) {
            const slotEl = document.getElementById('pipe-tag-slot');
            const limitEl = document.getElementById('pipe-tag-timelimit');
            const rrTagEl = document.getElementById('pipe-tag-rr');
            if (slotEl) slotEl.textContent = `$${st.metrics.allocated_usd ? st.metrics.allocated_usd.toFixed(2) : '50.00'}`;
            if (limitEl) limitEl.textContent = `${Math.round((st.metrics.time_limit_sec || 2700) / 60)} min`;
            if (rrTagEl) rrTagEl.textContent = `${st.metrics.risk_reward ? st.metrics.risk_reward.toFixed(1) : '2.0'}:1`;
          } else if (stepNum === 6 && st.metrics) {
            const actEl = document.getElementById('pipe-tag-action');
            const convEl2 = document.getElementById('pipe-tag-conv');
            if (actEl) actEl.textContent = st.metrics.action || action;
            if (convEl2) convEl2.textContent = st.metrics.conviction !== undefined ? st.metrics.conviction.toFixed(1) : '0.0';
          }
        });

        // Update real-time Inter-Agent communication narrative ticker
        const commTickerEl = document.getElementById('agent-comm-stream-text');
        if (commTickerEl && sig.stages) {
          const s1 = sig.stages[0]?.metrics?.sentiment || 'NEUTRAL';
          const s2 = sig.stages[1]?.metrics?.setup || 'ORB Breakout';
          const s3 = sig.stages[2]?.metrics?.vpin || 0.14;
          const s4 = sig.stages[3]?.metrics?.authorized ? '5/5 Authorized' : 'Vetoed';
          const s5 = `$${sig.stages[4]?.metrics?.allocated_usd || 50.0} (2.0:1 R:R)`;
          const s6 = sig.action || 'HOLD_AND_MONITOR';
          const aiMod = sig.stages[5]?.metrics?.ai_engine || 'Groq Qwen 27B';
          commTickerEl.textContent = `[Macro Intel ➔ Tech Scout]: Sentiment ${s1} | [Tech Scout ➔ Regime]: ${s2} | [Regime ➔ HB Guard]: Microstructure VPIN ${s3} | [HB Guard ➔ Kelly]: ${s4} | [Kelly ➔ ${aiMod}]: ${s5} | [${aiMod}]: Directive ${s6}.`;
        }
      }
    }

    // Quick 1-Click Execution of the active agent signal
    async function quickExecuteCurrentSignal() {
      if (!activeSignalData) {
        showToast('No active signal loaded yet. Please wait for the scan to finish.', true);
        return;
      }

      const act = activeSignalData.action || '';
      const type = activeSignalData.signal_type || 'NEUTRAL';
      let side = 'buy';

      if (type === 'BUY' || act === 'EXECUTE_LONG' || act === 'EXECUTE_BUY' || act === 'ACCUMULATE_ON_DIP') {
        side = 'buy';
      } else if (type === 'SELL' || act === 'EXECUTE_SHORT' || act === 'REDUCE_EXPOSURE' || act === 'TAKE_PROFIT') {
        side = 'sell';
      } else {
        showToast('AI Consensus is currently MONITORING. Market conditions do not warrant entering a new position.', true);
        return;
      }

      const sizeUsd = activeSignalData.position_size_usd || 50.0;
      const inputUsd = document.getElementById('input-order-usd');
      if (inputUsd) {
        inputUsd.value = sizeUsd;
        updateTicketEstimatedQty();
      }

      // Switch Order Ticket Tab
      const tabBuy = document.getElementById('tab-order-buy');
      const tabSell = document.getElementById('tab-order-sell');
      const btnSubmit = document.getElementById('btn-submit-order');

      if (side === 'buy' && tabBuy && btnSubmit) {
        currentOrderSide = 'buy';
        tabBuy.classList.add('active');
        tabSell?.classList.remove('active');
        btnSubmit.className = 'btn-submit-order buy';
        btnSubmit.textContent = 'PLACE BUY / LONG ORDER';
      } else if (side === 'sell' && tabSell && btnSubmit) {
        currentOrderSide = 'sell';
        tabSell.classList.add('active');
        tabBuy?.classList.remove('active');
        btnSubmit.className = 'btn-submit-order sell';
        btnSubmit.textContent = 'PLACE SELL / SHORT ORDER';
      }

      showToast(`Submitting ${side.toUpperCase()} order for $${sizeUsd.toFixed(2)} from signal…`);
      await placeOrderFromTicket();
      await fetchSignalPipeline();
    }

    // -----------------------------------------------------------------------------
    // Navigation & Event Wiring
    // -----------------------------------------------------------------------------
    function setupNavigation() {
      const tabs = document.querySelectorAll('.nav-link');
      tabs.forEach((tab) => {
        tab.addEventListener('click', () => {
          tabs.forEach((t) => t.classList.remove('active'));
          document.querySelectorAll('.tab-content').forEach((c) => c.classList.remove('active'));

          tab.classList.add('active');
          const targetId = tab.getAttribute('data-target');
          const targetEl = document.getElementById(targetId);
          if (targetEl) targetEl.classList.add('active');

          if (targetId === 'view-overview') {
            setTimeout(() => {
              if (chartInstance) {
                chartInstance.setupResize();
                chartInstance.draw();
              }
            }, 50);
          } else if (targetId === 'view-positions') {
            fetchTradeHistory();
            fetchBalancesAndPositions();
          } else if (targetId === 'view-agents') {
            loadSkillsCatalog();
            loadSkillsAnalysis();
          } else if (targetId === 'view-ai-models') {
            refreshAiModels();
          } else if (targetId === 'view-architecture') {
            if (typeof window.refreshSystemFlow === 'function') window.refreshSystemFlow();
          } else if (targetId === 'view-pattern-lab-5y') {
            if (typeof window.refreshPatternLab5Y === 'function') window.refreshPatternLab5Y();
          }
        });
      });
    }

    function updateClock() {
      const now = new Date();
      const el = document.getElementById('clock-display');
      if (el) el.textContent = now.toUTCString().slice(17, 25) + ' UTC';
    }

    document.addEventListener('DOMContentLoaded', () => {
      setupNavigation();
      if (!chartInstance) {
        chartInstance = (window.createCockpitChart && window.createCockpitChart()) || new CandlestickChart('market-chart');
      }
      fetchStatus();
      loadTradingSettings();
      fetchMarketData(currentInstrument);
      fetchBalancesAndPositions();
      fetchTradeHistory();
      loadSkillsCatalog();
      loadSkillsAnalysis();
      fetchSignalPipeline();

      // Clock & Polling
      setInterval(updateClock, 1000);
      setInterval(fetchStatus, 3000);
      setInterval(() => fetchMarketData(currentInstrument, currentTimeframe), 4000);
      setInterval(fetchBalancesAndPositions, 3500);
      setInterval(fetchTradeHistory, 4000);
      setInterval(fetchSignalPipeline, 4500);

      // Bot Service Controls: Restart, Pause/Resume, Stop
      document.getElementById('btn-service-restart')?.addEventListener('click', restartBotServices);
      document.getElementById('btn-service-pause')?.addEventListener('click', pauseOrResumeBotServices);
      document.getElementById('btn-service-stop')?.addEventListener('click', stopBotServices);

      // Auto-Pilot Autonomous Engine
      document.getElementById('auto-pilot-btn')?.addEventListener('click', toggleAutoPilot);

      // Kill Switch
      document.getElementById('kill-btn')?.addEventListener('click', toggleKillSwitch);

      // Quick Market Routing Toggles (Cockpit Header)
      document.getElementById('quick-toggle-gold-silver')?.addEventListener('click', () => {
        quickToggleMarketSetting('trade_gold_silver', 'Gold & Silver Scalping');
      });
      document.getElementById('quick-toggle-crypto')?.addEventListener('click', () => {
        quickToggleMarketSetting('trade_crypto', 'Crypto Markets');
      });
      document.getElementById('quick-toggle-forex')?.addEventListener('click', () => {
        quickToggleMarketSetting('trade_forex', 'Forex Currencies');
      });
      document.getElementById('quick-toggle-weekday-focus')?.addEventListener('click', () => {
        quickToggleMarketSetting('weekday_metals_focus', 'Weekday Metals Priority Focus');
      });

      // Next Candle simulation button
      document.getElementById('btn-next-tick')?.addEventListener('click', advanceMarketTick);

      // Live Sync button
      document.getElementById('btn-live-sync')?.addEventListener('click', forceLiveSync);

      // Market Chip Switchers
      document.querySelectorAll('.instrument-chip').forEach((chip) => {
        chip.addEventListener('click', () => {
          document.querySelectorAll('.instrument-chip').forEach((c) => c.classList.remove('active'));
          chip.classList.add('active');
          currentInstrument = chip.getAttribute('data-inst');
          fetchMarketData(currentInstrument, currentTimeframe);
          loadSkillsAnalysis();
          fetchSignalPipeline();
          updateLiquidationHeatmap();
        });
      });

      // TradingView-Style Timeframe Switchers (1m, 5m, 15m, 1h, 4h, 1D)
      document.querySelectorAll('#chart-timeframe-controls .btn-timeframe').forEach((btn) => {
        btn.addEventListener('click', async (e) => {
          e.preventDefault();
          const tf = btn.getAttribute('data-tf');
          if (!tf) return;
          document.querySelectorAll('#chart-timeframe-controls .btn-timeframe').forEach((b) => b.classList.remove('active'));
          btn.classList.add('active');
          currentTimeframe = tf;
          if (chartInstance) {
            chartInstance.panOffset = 0; // Snap to latest candles when switching timeframe
          }
          showToast(`Loading ${currentTimeframe.toUpperCase()} chart for ${currentInstrument}...`);
          await fetchMarketData(currentInstrument, currentTimeframe);
        });
      });

      // Order Ticket Buy / Sell Tabs
      const tabBuy = document.getElementById('tab-order-buy');
      const tabSell = document.getElementById('tab-order-sell');
      const btnSubmit = document.getElementById('btn-submit-order');

      tabBuy?.addEventListener('click', () => {
        currentOrderSide = 'buy';
        tabBuy.classList.add('active');
        tabSell.classList.remove('active');
        btnSubmit.className = 'btn-submit-order buy';
        btnSubmit.textContent = 'PLACE BUY ORDER';
      });

      tabSell?.addEventListener('click', () => {
        currentOrderSide = 'sell';
        tabSell.classList.add('active');
        tabBuy.classList.remove('active');
        btnSubmit.className = 'btn-submit-order sell';
        btnSubmit.textContent = 'PLACE SELL / SHORT ORDER';
      });

      // USD Amount Input change
      document.getElementById('input-order-usd')?.addEventListener('input', updateTicketEstimatedQty);

      // Quick Slot Preset Buttons
      document.querySelectorAll('.btn-slot').forEach((btn) => {
        btn.addEventListener('click', () => {
          const amt = btn.getAttribute('data-amount');
          const input = document.getElementById('input-order-usd');
          if (input) {
            input.value = amt;
            updateTicketEstimatedQty();
          }
        });
      });

      // Place Order Submit
      document.getElementById('btn-submit-order')?.addEventListener('click', placeOrderFromTicket);

      // Trading Settings Form
      document.getElementById('trading-settings-form')?.addEventListener('submit', saveTradingSettings);

      // Section 25 Telemetry & Feed Refresh
      document.getElementById('refresh-feeds-btn')?.addEventListener('click', () => {
        fetchSection25Telemetry();
        showToast('Feeds refreshed');
      });

      // Polling Section 25 Feeds Telemetry
      setInterval(fetchSection25Telemetry, 3500);

      // Initial fetch and continuous polling of Liquidation Heatmap & Sweep Radar
      updateLiquidationHeatmap();
      setInterval(updateLiquidationHeatmap, 5000);
    });

    async function fetchSection25Telemetry() {
      try {
        // 1. Providers Health
        const healthRes = await fetch('/api/v1/providers/health');
        if (healthRes.ok) {
          const providers = await healthRes.json();
          const tbody = document.getElementById('providers-health-tbody');
          if (tbody) {
            tbody.innerHTML = Object.values(providers).map((p) => {
              const isHealthy = p.status === 'healthy';
              const badgeClass = isHealthy ? 'badge-approved' : (p.status === 'degraded' ? 'badge-warning' : 'badge-rejected');
              const p50 = p.latency ? p.latency.p50_ms.toFixed(1) : '0.0';
              const p95 = p.latency ? p.latency.p95_ms.toFixed(1) : '0.0';
              const hb = p.last_heartbeat_at ? new Date(p.last_heartbeat_at).toLocaleTimeString() : '--';
              return `
            <tr>
              <td><strong style="color: var(--text-primary);">${p.provider_id}</strong></td>
              <td><span class="badge-status ${badgeClass}">${p.status.toUpperCase()}</span></td>
              <td>${p.is_connected ? '<span style="color:var(--accent-emerald);">● Online</span>' : '<span style="color:var(--accent-rose);">○ Offline</span>'}</td>
              <td>${p.message_count.toLocaleString()}</td>
              <td>${p50} ms / ${p95} ms</td>
              <td>${p.error_count} / ${p.disconnect_count}</td>
              <td style="color: var(--text-muted); font-size: 11px;">${hb}</td>
            </tr>
          `;
            }).join('');
          }
        }

        // 2. Order Book (Current selected crypto or default BTC-USDT)
        const obInst = currentInstrument.includes('USDT') ? currentInstrument : 'BTC-USDT';
        const obElem = document.getElementById('ob-instrument');
        if (obElem) obElem.textContent = obInst;

        const obRes = await fetch(`/api/v1/market/orderbook?instrument_id=${obInst}&depth=10`);
        if (obRes.ok) {
          const ob = await obRes.json();
          const spreadElem = document.getElementById('ob-spread');
          const midElem = document.getElementById('ob-mid');
          const microElem = document.getElementById('ob-micro');
          const badge = document.getElementById('ob-status-badge');

          if (badge) {
            if (ob.is_valid) {
              badge.className = 'badge-status badge-approved';
              badge.textContent = 'SYNCHRONIZED';
            } else {
              badge.className = 'badge-status badge-rejected';
              badge.textContent = ob.sequence_gap_detected ? 'SEQUENCE GAP' : 'DISCONNECTED';
            }
          }

          if (ob.state) {
            if (spreadElem) spreadElem.textContent = `${ob.state.spread_bps ? Number(ob.state.spread_bps).toFixed(2) : '--'} bps`;
            if (midElem) midElem.textContent = `$${Number(ob.state.mid_price || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
            if (microElem) microElem.textContent = `$${Number(ob.state.micro_price || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
          }

          const rowsTbody = document.getElementById('orderbook-rows-tbody');
          if (rowsTbody && ob.bids && ob.asks) {
            const rows = [];
            const maxLen = Math.min(8, Math.max(ob.bids.length, ob.asks.length));
            for (let i = 0; i < maxLen; i++) {
              const bid = ob.bids[i] || [0, 0];
              const ask = ob.asks[i] || [0, 0];
              rows.push(`
            <tr>
              <td style="color: var(--accent-emerald); font-weight: 600;">$${bid[0].toFixed(2)}</td>
              <td>${bid[1].toFixed(4)}</td>
              <td style="color: var(--accent-rose); font-weight: 600;">$${ask[0].toFixed(2)}</td>
              <td>${ask[1].toFixed(4)}</td>
            </tr>
          `);
            }
            rowsTbody.innerHTML = rows.join('');
          }
        }

        // 3. Cross-Check
        const ccRes = await fetch(`/api/v1/market/crosscheck?instrument_id=${obInst}`);
        if (ccRes.ok) {
          const cc = await ccRes.json();
          const bMid = document.getElementById('cc-binance-mid');
          const cMid = document.getElementById('cc-coinbase-mid');
          const disp = document.getElementById('cc-dispersion');
          const statusBadge = document.getElementById('cc-status');

          if (bMid) bMid.textContent = cc.binance_mid ? `$${cc.binance_mid.toFixed(2)}` : '--';
          // The API returns the venue mids under other_venues (coinbase, bybit, ...), not a flat coinbase_mid.
          const cbMid = cc.coinbase_mid ?? (cc.other_venues ? cc.other_venues.coinbase : null);
          if (cMid) cMid.textContent = cbMid ? `$${Number(cbMid).toFixed(2)}` : '--';
          if (disp) disp.textContent = `${cc.dispersion_bps ? cc.dispersion_bps.toFixed(2) : '--'} bps`;
          if (statusBadge) {
            if (cc.is_divergent) {
              statusBadge.className = 'badge-status badge-rejected';
              statusBadge.textContent = 'DIVERGENT (>35 bps)';
            } else {
              statusBadge.className = 'badge-status badge-approved';
              statusBadge.textContent = 'CONVERGENT';
            }
          }
        }

        // 4. Derivatives
        const derivRes = await fetch(`/api/v1/market/derivatives?instrument_id=${obInst}`);
        if (derivRes.ok) {
          const d = await derivRes.json();
          const oiElem = document.getElementById('deriv-oi');
          const oiUsdElem = document.getElementById('deriv-oi-usd');
          const fundingElem = document.getElementById('deriv-funding');
          const nextTimeElem = document.getElementById('deriv-next-time');

          if (oiElem) oiElem.textContent = d.open_interest ? Number(d.open_interest).toLocaleString(undefined, { maximumFractionDigits: 2 }) : '--';
          if (oiUsdElem) oiUsdElem.textContent = d.open_interest_usd ? `$${(d.open_interest_usd / 1e6).toFixed(1)}M` : '--';
          if (fundingElem) {
            const ratePct = (d.funding_rate || 0) * 100.0;
            fundingElem.textContent = `${ratePct >= 0 ? '+' : ''}${ratePct.toFixed(4)}%`;
          }
          if (nextTimeElem) nextTimeElem.textContent = d.next_funding_time ? new Date(d.next_funding_time).toLocaleTimeString() : '--';
        }
      } catch (err) {
        console.debug('Section 25 telemetry update error:', err);
      }
    }

    // -----------------------------------------------------------------------------
    // Liquidation Heatmap & Sweep Radar Renderer
    // -----------------------------------------------------------------------------
    async function updateLiquidationHeatmap() {
      const symbol = currentInstrument || 'BTC-USDT';
      try {
        const res = await fetch(`/api/v1/market/liquidation_heatmap?instrument_id=${encodeURIComponent(symbol)}`);
        if (!res.ok) return;
        const data = await res.json();

        const oiEl = document.getElementById('liq-metric-oi');
        const lsEl = document.getElementById('liq-metric-ls');
        const targetEl = document.getElementById('liq-metric-target');
        const distEl = document.getElementById('liq-metric-dist');
        const actEl = document.getElementById('liq-metric-action');
        const radarBadge = document.getElementById('liq-radar-badge');
        const dominantBadge = document.getElementById('liq-dominant-badge');

        if (oiEl) {
          const oiVal = data.open_interest_usd || 0;
          oiEl.textContent = oiVal > 1e9 ? `$${(oiVal / 1e9).toFixed(2)}B` : `$${(oiVal / 1e6).toFixed(1)}M`;
        }

        if (lsEl) {
          lsEl.textContent = `${(data.global_account_ls_ratio || 1.0).toFixed(2)}x (${data.long_account_pct || 50}% L)`;
        }

        if (targetEl) {
          targetEl.textContent = `$${(data.liquidity_magnet_target_price || 0).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
        }

        if (distEl) {
          const d = data.distance_to_nearest_pool_pct || 0;
          distEl.textContent = `${data.dominant_liquidity_side === 'LONG_POOLS_DOWNSIDE' ? '-' : '+'}${d.toFixed(2)}% away (${data.liquidity_magnet_target_type})`;
        }

        if (actEl) {
          actEl.textContent = data.sweep_recommendation || 'CLEAR';
          if (data.sweep_recommendation.includes('IMMINENT') || data.sweep_recommendation.includes('STAND_ASIDE')) {
            actEl.style.color = '#ef4444';
          } else {
            actEl.style.color = '#10b981';
          }
        }

        if (dominantBadge) {
          if (data.dominant_liquidity_side === 'LONG_POOLS_DOWNSIDE') {
            dominantBadge.textContent = 'MAGNET: DOWNSIDE LONG SWEEP';
            dominantBadge.style.color = '#f87171';
            dominantBadge.style.borderColor = 'rgba(239, 68, 68, 0.4)';
            dominantBadge.style.background = 'rgba(239, 68, 68, 0.15)';
          } else if (data.dominant_liquidity_side === 'SHORT_POOLS_UPSIDE') {
            dominantBadge.textContent = 'MAGNET: UPSIDE SHORT SQUEEZE';
            dominantBadge.style.color = '#34d399';
            dominantBadge.style.borderColor = 'rgba(16, 185, 129, 0.4)';
            dominantBadge.style.background = 'rgba(16, 185, 129, 0.15)';
          } else {
            dominantBadge.textContent = 'MAGNET: BALANCED';
            dominantBadge.style.color = '#38bdf8';
            dominantBadge.style.borderColor = 'rgba(56, 189, 248, 0.4)';
            dominantBadge.style.background = 'rgba(56, 189, 248, 0.15)';
          }
        }

        if (radarBadge) {
          if (data.sweep_imminent) {
            radarBadge.textContent = 'Sweep likely';
            radarBadge.style.color = '#f59e0b';
            radarBadge.style.borderColor = 'rgba(245, 158, 11, 0.5)';
            radarBadge.style.background = 'rgba(245, 158, 11, 0.2)';
          } else {
            radarBadge.textContent = 'RADAR MONITORING ●';
            radarBadge.style.color = '#38bdf8';
            radarBadge.style.borderColor = 'rgba(56, 189, 248, 0.4)';
            radarBadge.style.background = 'rgba(14, 165, 233, 0.15)';
          }
        }

        // Render Short Liquidation Pools (Above Price)
        const shortCont = document.getElementById('liq-short-pools-container');
        const shortTotEl = document.getElementById('liq-short-total-vol');
        if (shortCont && data.short_liquidation_pools) {
          let totalShortVol = 0;
          const html = data.short_liquidation_pools.map(p => {
            totalShortVol += p.estimated_volume_usd;
            const volM = (p.estimated_volume_usd / 1e6).toFixed(1);
            const barWidth = Math.min(100, Math.max(15, (p.estimated_volume_usd / (data.open_interest_usd * 0.4)) * 100));
            return `
          <div style="background: rgba(30, 41, 59, 0.5); padding: 8px 10px; border-radius: 6px; border: 1px solid rgba(16, 185, 129, 0.15);">
            <div style="display: flex; justify-content: space-between; font-size: 11px; font-family: var(--font-mono); margin-bottom: 4px;">
              <span style="font-weight: 700; color: #34d399;">${p.leverage}x Lev &bull; $${p.price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
              <span style="color: var(--text-muted);">+${p.distance_pct.toFixed(2)}% | <strong style="color: #f8fafc;">$${volM}M</strong></span>
            </div>
            <div style="background: rgba(15, 23, 42, 0.8); height: 6px; border-radius: 3px; overflow: hidden;">
              <div style="background: linear-gradient(90deg, #10b981, #06b6d4); width: ${barWidth}%; height: 100%;"></div>
            </div>
          </div>
        `;
          }).join('');
          shortCont.innerHTML = html;
          if (shortTotEl) shortTotEl.textContent = `$${(totalShortVol / 1e9).toFixed(2)}B Total`;
        }

        // Render Long Liquidation Pools (Below Price)
        const longCont = document.getElementById('liq-long-pools-container');
        const longTotEl = document.getElementById('liq-long-total-vol');
        if (longCont && data.long_liquidation_pools) {
          let totalLongVol = 0;
          const html = data.long_liquidation_pools.map(p => {
            totalLongVol += p.estimated_volume_usd;
            const volM = (p.estimated_volume_usd / 1e6).toFixed(1);
            const barWidth = Math.min(100, Math.max(15, (p.estimated_volume_usd / (data.open_interest_usd * 0.4)) * 100));
            return `
          <div style="background: rgba(30, 41, 59, 0.5); padding: 8px 10px; border-radius: 6px; border: 1px solid rgba(239, 68, 68, 0.15);">
            <div style="display: flex; justify-content: space-between; font-size: 11px; font-family: var(--font-mono); margin-bottom: 4px;">
              <span style="font-weight: 700; color: #f87171;">${p.leverage}x Lev &bull; $${p.price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>
              <span style="color: var(--text-muted);">${p.distance_pct.toFixed(2)}% | <strong style="color: #f8fafc;">$${volM}M</strong></span>
            </div>
            <div style="background: rgba(15, 23, 42, 0.8); height: 6px; border-radius: 3px; overflow: hidden;">
              <div style="background: linear-gradient(90deg, #ef4444, #f59e0b); width: ${barWidth}%; height: 100%;"></div>
            </div>
          </div>
        `;
          }).join('');
          longCont.innerHTML = html;
          if (longTotEl) longTotEl.textContent = `$${(totalLongVol / 1e9).toFixed(2)}B Total`;
        }

      } catch (err) {
        console.debug('Liquidation heatmap error:', err);
      }
    }

    // ---------------------------------------------------------------- AI models status
    function aiAge(sec) { return sec == null ? '--' : sec < 90 ? sec + 's ago' : sec < 5400 ? Math.round(sec / 60) + 'm ago' : Math.round(sec / 3600) + 'h ago'; }
    function aiEsc(t) { return String(t == null ? '' : t).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c])); }
    async function toggleAiModel(key, enable) {
      try {
        const res = await fetch('/api/v1/ai/toggle', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ model_key: key, enabled: enable })
        });
        if (res.ok) {
          if (typeof showToast === 'function') {
            showToast(`Model ${key} ${enable ? 'enabled' : 'disabled'}`);
          }
          await refreshAiModels();
        }
      } catch (err) {
        console.error('Failed to toggle AI model:', err);
      }
    }
    window.toggleAiModel = toggleAiModel;

    async function refreshAiModels() {
      const body = document.getElementById('ai-models-tbody');
      if (!body) return;
      try {
        const r = await fetch('/api/v1/ai/status');
        if (!r.ok) return;
        const d = await r.json();
        const cls = (st) => (st === 'AVAILABLE' ? 'badge-approved' : st === 'DOWN' ? 'badge-rejected' : st === 'DISABLED' ? 'badge-rejected' : 'badge-warning');
        const ov = document.getElementById('ai-overall');
        if (ov) { ov.textContent = d.overall; ov.className = 'badge-status ' + cls(d.overall); }
        body.innerHTML = d.models.length ? d.models.map((m) => {
          const isEn = m.enabled !== false;
          const toggleBtn = `<button class="btn-secondary" style="padding:2px 8px;font-size:11px;background:${isEn ? 'rgba(222,107,98,0.15)' : 'rgba(79,174,132,0.15)'};color:${isEn ? '#de6b62' : '#4fae84'};border:1px solid ${isEn ? '#de6b62' : '#4fae84'};border-radius:4px;cursor:pointer;" onclick="toggleAiModel('${aiEsc(m.key)}', ${!isEn})">${isEn ? 'Disable' : 'Enable'}</button>`;
          return `<tr>
        <td><strong style="color:var(--text-primary);">${aiEsc(m.provider)}</strong></td><td>${aiEsc(m.model)}</td>
        <td><span class="badge-status ${cls(m.state)}">${m.state}</span></td>
        <td>${m.success_rate == null ? '--' : m.success_rate + '%'}</td><td>${m.calls} (${m.ok} / ${m.fail})</td>
        <td>${m.p50_ms == null ? '--' : m.p50_ms + ' / ' + m.p95_ms + ' ms'}</td>
        <td style="color:var(--text-muted);">${aiAge(m.last_ok_age_s)}</td>
        <td style="color:var(--accent-rose);font-size:11px;">${m.last_error ? aiEsc(m.last_error) + ' (' + aiAge(m.last_fail_age_s) + ')' : ''}</td>
        <td>${toggleBtn}</td></tr>`;
        }).join('')
          : '<tr><td colspan="9" style="text-align:center;padding:16px;color:var(--text-muted);">No model calls yet. Press "Test all now".</td></tr>';
        const c = d.configured || {};
        const line = document.getElementById('ai-config-line');
        if (line) line.textContent = `Claude: key ${c.claude && c.claude.key_set ? 'set' : 'MISSING'} via ${(c.claude && c.claude.base_url) || 'default'} (${((c.claude && c.claude.models) || []).join(', ')}) · Groq: key ${c.groq && c.groq.key_set ? 'set' : 'MISSING'} (${((c.groq && c.groq.models) || []).join(', ')})`;
        const rv = d.review || {}, t = rv.totals || {};
        const badge = document.getElementById('ai-review-badge');
        if (badge) { badge.textContent = rv.enabled ? 'ON' : 'OFF'; badge.className = 'badge-status ' + (rv.enabled ? 'badge-approved' : 'badge-warning'); }
        const sum = document.getElementById('ai-review-summary');
        if (sum) sum.textContent = `Every ${rv.interval_s}s per open trade · hold ${t.HOLD || 0} · stop moves ${t.SET_STOP || 0} · closes ${t.CLOSE || 0} · blocked by safety rules ${t.blocked || 0} · errors ${rv.errors || 0}`;
        const rb = document.getElementById('ai-review-tbody');
        if (rb && (rv.last || []).length) rb.innerHTML = rv.last.map((x) => `<tr><td>${aiEsc(x.time)}</td><td>${aiEsc(x.instrument_id)}</td><td>${aiEsc(x.model)}</td><td>${aiEsc(x.asked)}</td><td>${aiEsc(x.action)}${x.new_stop ? ' @ ' + x.new_stop : ''}</td><td>${Math.round((x.confidence || 0) * 100)}%</td><td>${x.unreal_r}R</td><td style="color:var(--text-muted);">${aiEsc(String(x.reason).slice(0, 110))}</td></tr>`).join('');
      } catch (e) { /* dashboard must keep working if the endpoint is briefly unavailable */ }
    }
    document.addEventListener('DOMContentLoaded', () => {
      refreshAiModels();
      setInterval(refreshAiModels, 10000);
      const btn = document.getElementById('ai-probe-btn');
      if (btn) btn.addEventListener('click', async () => {
        btn.disabled = true; btn.textContent = 'Testing...';
        try { await fetch('/api/v1/ai/probe', { method: 'POST' }); } catch (e) { /* ignore */ }
        await refreshAiModels();
        btn.disabled = false; btn.textContent = 'Test all now';
      });
    });
