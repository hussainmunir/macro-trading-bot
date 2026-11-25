/* ProChart: TradingView-style chart for the operator cockpit.
 *
 * - Multi-style rendering via TradingView Lightweight Charts (Candles, Hollow, Heikin Ashi, OHLC Bars, Line, Area, Baseline).
 * - Client-side indicators: SMA(9/21), EMA(50/200), Bollinger(20,2), VWAP, SuperTrend(10,3), Pivot High/Low, Volume, RSI(14), MACD(12,26,9), ATR(14), Strategy BUY/SELL markers.
 * - Full TradingView drawing suite on canvas overlay (Trend line, Horizontal Ray, Horizontal Line, Vertical Line, Parallel Channel, Rectangle, Fib Retracement, Long/Short Position R:R tool, Text Callout, Measure) with Magnet snap, Lock, Undo (Ctrl+Z), localStorage + server sync.
 * - Deep historical pagination on scroll-back, quick range presets (1H..1Y..ALL), Go-to-Date, Log/%/Auto price scale modes, Fullscreen, PNG Screenshot, Jump-to-Live, and Bot analysis overlay.
 *
 * Exposes the API app.js uses: setData, setPositions, setTradeMarkers, tick, draw, setupResize.
 */
(function () {
  'use strict';

  const LS = window.LightweightCharts;
  const COLORS = {
    up: '#4fae84', down: '#de6b62', text: '#a19e96', grid: 'rgba(255,255,255,0.045)', bg: '#121417',
    sma: '#8aa9c9', sma2: '#d8a548', ema: '#a9a1c4', ema200: '#e07a9a', bb: 'rgba(138,169,201,0.7)', vwap: '#c9a45c',
    draw: '#5aa9e6', bot: '#c9a45c', support: '#4fae84', resistance: '#de6b62',
  };
  const INDICATORS = [
    { id: 'sma9', label: 'SMA 9', on: true },
    { id: 'sma21', label: 'SMA 21', on: true },
    { id: 'ema50', label: 'EMA 50', on: false },
    { id: 'ema200', label: 'EMA 200', on: false },
    { id: 'bb', label: 'Bollinger (20, 2)', on: false },
    { id: 'vwap', label: 'VWAP', on: false },
    { id: 'supertrend', label: 'SuperTrend (10, 3)', on: false },
    { id: 'pivots', label: 'Pivot High / Low', on: false },
    { id: 'volume', label: 'Volume', on: true },
    { id: 'rsi', label: 'RSI (14)', on: false },
    { id: 'macd', label: 'MACD (12, 26, 9)', on: false },
    { id: 'atr', label: 'ATR (14)', on: false },
    { id: 'signals', label: 'Strategy BUY/SELL Signals', on: true },
  ];
  const TOOLS = [
    { id: 'cursor', title: 'Cursor (select / move drawings)', icon: '↖' },
    { id: 'trend', title: 'Trend line', icon: '╱' },
    { id: 'ray', title: 'Horizontal ray', icon: '⇢' },
    { id: 'hline', title: 'Horizontal line', icon: '─' },
    { id: 'vline', title: 'Vertical time line', icon: '│' },
    { id: 'channel', title: 'Parallel channel', icon: '∥' },
    { id: 'rect', title: 'Rectangle (zone)', icon: '▭' },
    { id: 'fib', title: 'Fibonacci retracement', icon: 'Fib' },
    { id: 'longpos', title: 'Long Position (Entry / TP / SL)', icon: '▲R' },
    { id: 'shortpos', title: 'Short Position (Entry / TP / SL)', icon: '▼R' },
    { id: 'text', title: 'Text annotation', icon: 'T' },
    { id: 'measure', title: 'Measure (price / % / bars)', icon: '⇔' },
  ];
  const FIB = [0, 0.236, 0.382, 0.5, 0.618, 0.786, 1];
  const RANGE_SECONDS = {
    '1H': 3600, '4H': 14400, '1D': 86400, '3D': 3 * 86400, '7D': 7 * 86400,
    '1M': 30 * 86400, '3M': 90 * 86400, '1Y': 365 * 86400,
  };

  // ---------------------------------------------------------------- indicator math
  const sma = (v, n) => v.map((_, i) => (i < n - 1 ? null : v.slice(i - n + 1, i + 1).reduce((a, b) => a + b, 0) / n));
  function ema(v, n) {
    const k = 2 / (n + 1); const out = []; let prev = null;
    v.forEach((x, i) => {
      if (i < n - 1) { out.push(null); return; }
      prev = prev === null ? v.slice(0, n).reduce((a, b) => a + b, 0) / n : x * k + prev * (1 - k);
      out.push(prev);
    });
    return out;
  }
  function rsi(close, n = 14) {
    const out = close.map(() => null); let ag = 0; let al = 0;
    for (let i = 1; i < close.length; i++) {
      const d = close[i] - close[i - 1]; const g = Math.max(d, 0); const l = Math.max(-d, 0);
      if (i <= n) { ag += g / n; al += l / n; if (i < n) continue; } else { ag = (ag * (n - 1) + g) / n; al = (al * (n - 1) + l) / n; }
      out[i] = al === 0 ? 100 : 100 - 100 / (1 + ag / al);
    }
    return out;
  }
  function atrSeries(c, n = 14) {
    const out = c.map(() => null);
    if (c.length < 2) return out;
    const tr = [c[0].high - c[0].low];
    for (let i = 1; i < c.length; i++) {
      tr.push(Math.max(c[i].high - c[i].low, Math.abs(c[i].high - c[i - 1].close), Math.abs(c[i].low - c[i - 1].close)));
    }
    let avg = 0;
    for (let i = 0; i < c.length; i++) {
      if (i < n - 1) { avg += tr[i]; }
      else if (i === n - 1) { avg = (avg + tr[i]) / n; out[i] = avg; }
      else { avg = (avg * (n - 1) + tr[i]) / n; out[i] = avg; }
    }
    return out;
  }
  function supertrendSeries(c, n = 10, mult = 3) {
    const atr = atrSeries(c, n);
    const out = c.map(() => null);
    let upper = 0; let lower = 0; let dir = 1;
    for (let i = 0; i < c.length; i++) {
      if (atr[i] === null) continue;
      const hl2 = (c[i].high + c[i].low) / 2;
      let bu = hl2 + mult * atr[i];
      let bl = hl2 - mult * atr[i];
      if (i > 0 && out[i - 1] !== null) {
        const pc = c[i - 1].close;
        upper = (bu < upper || pc > upper) ? bu : upper;
        lower = (bl > lower || pc < lower) ? bl : lower;
        if (dir === 1 && c[i].close < lower) dir = -1;
        else if (dir === -1 && c[i].close > upper) dir = 1;
      } else { upper = bu; lower = bl; }
      out[i] = { value: dir === 1 ? lower : upper, dir };
    }
    return out;
  }
  function bollinger(close, n = 20, m = 2) {
    const mid = sma(close, n);
    return close.map((_, i) => {
      if (mid[i] === null) return null;
      const w = close.slice(i - n + 1, i + 1); const sd = Math.sqrt(w.reduce((a, b) => a + (b - mid[i]) ** 2, 0) / n);
      return { mid: mid[i], up: mid[i] + m * sd, lo: mid[i] - m * sd };
    });
  }
  function vwap(c) {
    let pv = 0; let vv = 0;
    return c.map((x) => { const tp = (x.high + x.low + x.close) / 3; pv += tp * (x.volume || 0); vv += x.volume || 0; return vv > 0 ? pv / vv : null; });
  }
  function macd(close) {
    const f = ema(close, 12); const s = ema(close, 26);
    const line = close.map((_, i) => (f[i] === null || s[i] === null ? null : f[i] - s[i]));
    const valid = line.map((x) => (x === null ? 0 : x));
    const first = line.findIndex((x) => x !== null);
    const sig = first < 0 ? line.map(() => null) : ema(valid.slice(first), 9).map((x) => x);
    const signal = line.map((_, i) => (first < 0 || i < first ? null : sig[i - first]));
    return { line, signal, hist: line.map((x, i) => (x === null || signal[i] === null ? null : x - signal[i])) };
  }
  function toHeikinAshi(bars) {
    const out = [];
    bars.forEach((b, i) => {
      const haClose = (b.open + b.high + b.low + b.close) / 4;
      const haOpen = i === 0 ? (b.open + b.close) / 2 : (out[i - 1].open + out[i - 1].close) / 2;
      const haHigh = Math.max(b.high, haOpen, haClose);
      const haLow = Math.min(b.low, haOpen, haClose);
      out.push(Object.assign({}, b, { open: haOpen, high: haHigh, low: haLow, close: haClose }));
    });
    return out;
  }

  // ------------------------------------------------------------------ ProChart
  class ProChart {
    constructor(opts) {
      this.el = document.getElementById(opts.containerId);
      this.symbol = ''; this.tf = ''; this.candles = []; this.positions = []; this.priceLines = [];
      this.enabled = {}; INDICATORS.forEach((i) => { this.enabled[i.id] = i.on; });
      try { Object.assign(this.enabled, JSON.parse(localStorage.getItem('pc:indicators') || '{}')); } catch (e) { /* ignore */ }
      try { this.chartType = localStorage.getItem('pc:chartType') || 'candles'; } catch (e) { this.chartType = 'candles'; }
      this.tool = 'cursor'; this.drawings = []; this.undoStack = []; this.selected = null; this.pending = null; this.drag = null;
      this.magnet = false; this.locked = false; this.scaleMode = 0; this.autoScale = true;
      this.analysis = null; this.analysisMode = 'off'; this.entrySnapshot = null; this.lastAnalysisAt = 0;
      this.series = {}; this.subCharts = {};
      if (!this.el || !LS) return;
      this._build();
    }

    // ---------------- construction
    _build() {
      const base = {
        layout: { background: { type: 'solid', color: COLORS.bg }, textColor: COLORS.text, fontFamily: 'IBM Plex Mono, monospace', fontSize: 11 },
        grid: { vertLines: { color: COLORS.grid }, horzLines: { color: COLORS.grid } },
        rightPriceScale: { borderColor: '#262a2f', autoScale: true, mode: 0 },
        timeScale: { borderColor: '#262a2f', timeVisible: true, secondsVisible: false, rightOffset: 10 },
        crosshair: { mode: LS.CrosshairMode.Normal },
        localization: { timeFormatter: (t) => new Date(t * 1000).toISOString().replace('T', ' ').slice(5, 16) + ' UTC' },
      };
      this.chart = LS.createChart(this.el, Object.assign({ autoSize: true }, base));
      this._createMainSeries();
      this.canvas = document.createElement('canvas');
      this.canvas.className = 'pc-overlay';
      this.el.appendChild(this.canvas);
      this.ctx = this.canvas.getContext('2d');
      this.legend = document.createElement('div');
      this.legend.className = 'pc-legend';
      this.el.appendChild(this.legend);
      this._base = base;

      this.chart.subscribeCrosshairMove((p) => this._onCrosshair(p));
      this.chart.subscribeClick((p) => {
        if (p && p.hoveredObjectId && /:(in|out)$/.test(String(p.hoveredObjectId))) {
          window.dispatchEvent(new CustomEvent('pc:marker-click', { detail: String(p.hoveredObjectId).split(':')[0] }));
        }
      });
      this.chart.timeScale().subscribeVisibleLogicalRangeChange((r) => {
        this._syncSubs(r);
        this._updateJumpLive(r);
        this._maybeLoadOlderForView(r);
      });
      new ResizeObserver(() => this.setupResize()).observe(this.el);
      this._bindPointer();
      this._bindKeys();
      this._loop = () => { this._paint(); requestAnimationFrame(this._loop); };
      requestAnimationFrame(this._loop);
      this._wireUi();
      this._startUtcClock();
    }

    _createMainSeries() {
      if (this.candleSeries) {
        this.priceLines.forEach((l) => { try { this.candleSeries.removePriceLine(l); } catch (e) { /* ignore */ } });
        this.priceLines = [];
        try { this.chart.removeSeries(this.candleSeries); } catch (e) { /* ignore */ }
      }
      const t = this.chartType;
      if (t === 'bars' && typeof this.chart.addBarSeries === 'function') {
        this.candleSeries = this.chart.addBarSeries({ upColor: COLORS.up, downColor: COLORS.down, thinBars: false });
      } else if (t === 'line') {
        this.candleSeries = this.chart.addLineSeries({ color: '#5aa9e6', lineWidth: 2 });
      } else if (t === 'area' && typeof this.chart.addAreaSeries === 'function') {
        this.candleSeries = this.chart.addAreaSeries({ lineColor: '#5aa9e6', topColor: 'rgba(90,169,230,0.32)', bottomColor: 'rgba(90,169,230,0.02)', lineWidth: 2 });
      } else if (t === 'baseline' && typeof this.chart.addBaselineSeries === 'function') {
        const baseVal = this.candles.length ? this.candles[Math.max(0, this.candles.length - 60)].close : 0;
        this.candleSeries = this.chart.addBaselineSeries({
          baseValue: { type: 'price', price: baseVal },
          topLineColor: COLORS.up, topFillColor1: 'rgba(79,174,132,0.28)', topFillColor2: 'rgba(79,174,132,0.02)',
          bottomLineColor: COLORS.down, bottomFillColor1: 'rgba(222,107,98,0.02)', bottomFillColor2: 'rgba(222,107,98,0.28)',
          lineWidth: 2,
        });
      } else if (t === 'hollow') {
        this.candleSeries = this.chart.addCandlestickSeries({
          upColor: 'transparent', downColor: COLORS.down, borderUpColor: COLORS.up, borderDownColor: COLORS.down, wickUpColor: COLORS.up, wickDownColor: COLORS.down,
        });
      } else {
        this.candleSeries = this.chart.addCandlestickSeries({
          upColor: COLORS.up, downColor: COLORS.down, borderVisible: false, wickUpColor: COLORS.up, wickDownColor: COLORS.down,
        });
      }
    }

    setChartType(type) {
      if (!type || type === this.chartType) return;
      this.chartType = type;
      try { localStorage.setItem('pc:chartType', type); } catch (e) { /* ignore */ }
      const keep = this.chart.timeScale().getVisibleRange();
      this._createMainSeries();
      this._pushMainSeriesData();
      this._drawPositionLines();
      this._renderAllMarkers();
      if (keep) { try { this.chart.timeScale().setVisibleRange(keep); } catch (e) { /* ignore */ } }
    }

    _wireUi() {
      const tools = document.getElementById('pc-draw-tools');
      if (tools) {
        tools.innerHTML = TOOLS.map((t) => `<button class="pc-tool${t.id === this.tool ? ' active' : ''}" data-tool="${t.id}" title="${t.title}">${t.icon}</button>`).join('')
          + '<button class="pc-tool" data-act="lock" title="Lock / Unlock drawings">🔓</button>'
          + '<button class="pc-tool" data-act="undo" title="Undo drawing change (Ctrl+Z)">↩</button>'
          + '<button class="pc-tool" data-act="delete" title="Delete selected (Del)">🗑</button>'
          + '<button class="pc-tool" data-act="clear" title="Remove all drawings on this symbol">✕</button>';
        tools.addEventListener('click', (e) => {
          const b = e.target.closest('button'); if (!b) return;
          if (b.dataset.tool) this.setTool(b.dataset.tool);
          if (b.dataset.act === 'lock') {
            this.locked = !this.locked;
            b.classList.toggle('active', this.locked);
            b.textContent = this.locked ? '🔒' : '🔓';
          }
          if (b.dataset.act === 'undo') this.undoDrawing();
          if (b.dataset.act === 'delete') this.deleteSelected();
          if (b.dataset.act === 'clear') { this._pushUndo(); this.drawings = []; this.selected = null; this._save(); }
        });
      }
      const ctype = document.getElementById('pc-chart-type');
      if (ctype) {
        ctype.value = this.chartType;
        ctype.addEventListener('change', () => this.setChartType(ctype.value));
      }
      const menu = document.getElementById('pc-ind-menu');
      if (menu) {
        menu.innerHTML = INDICATORS.map((i) => `<label><input type="checkbox" data-ind="${i.id}" ${this.enabled[i.id] ? 'checked' : ''}> ${i.label}</label>`).join('');
        menu.addEventListener('change', (e) => {
          const id = e.target.dataset.ind; if (!id) return;
          this.enabled[id] = e.target.checked;
          try { localStorage.setItem('pc:indicators', JSON.stringify(this.enabled)); } catch (er) { /* ignore */ }
          this._applyIndicators();
        });
      }
      const btn = document.getElementById('pc-ind-btn');
      if (btn && menu) {
        btn.addEventListener('click', (e) => { e.stopPropagation(); menu.classList.toggle('open'); });
        document.addEventListener('click', (e) => { if (!menu.contains(e.target) && e.target !== btn) menu.classList.remove('open'); });
      }
      const sel = document.getElementById('pc-bot-mode');
      if (sel) sel.addEventListener('change', () => { this.analysisMode = sel.value; this.refreshAnalysis(true); });

      const magBtn = document.getElementById('pc-magnet-btn');
      if (magBtn) magBtn.addEventListener('click', () => { this.magnet = !this.magnet; magBtn.classList.toggle('active', this.magnet); });

      const loadHistBtn = document.getElementById('pc-load-history-btn');
      if (loadHistBtn) loadHistBtn.addEventListener('click', () => { if (typeof window.loadMoreChartHistory === 'function') window.loadMoreChartHistory(2); });

      const shotBtn = document.getElementById('pc-screenshot-btn');
      if (shotBtn) shotBtn.addEventListener('click', () => this.takeScreenshot());

      const fsBtn = document.getElementById('pc-fullscreen-btn');
      if (fsBtn) fsBtn.addEventListener('click', () => this.toggleFullscreen());

      const jumpBtn = document.getElementById('pc-jump-live');
      if (jumpBtn) jumpBtn.addEventListener('click', () => this.chart.timeScale().scrollToRealTime());

      document.querySelectorAll('#pc-range-presets .pc-range-btn').forEach((rb) => {
        rb.addEventListener('click', () => this.setRangePreset(rb.dataset.range));
      });

      const gotoBtn = document.getElementById('pc-goto-btn');
      const gotoInp = document.getElementById('pc-goto-date');
      if (gotoBtn && gotoInp) {
        gotoBtn.addEventListener('click', () => {
          if (!gotoInp.value) return;
          const ts = Math.floor(new Date(gotoInp.value).getTime() / 1000);
          if (!Number.isNaN(ts) && ts > 0) this.goToDate(ts);
        });
      }

      const pctBtn = document.getElementById('pc-scale-pct');
      const logBtn = document.getElementById('pc-scale-log');
      const autoBtn = document.getElementById('pc-scale-auto');
      const applyScale = () => {
        this.chart.priceScale('right').applyOptions({ mode: this.scaleMode, autoScale: this.autoScale });
        if (pctBtn) pctBtn.classList.toggle('active', this.scaleMode === 2);
        if (logBtn) logBtn.classList.toggle('active', this.scaleMode === 1);
        if (autoBtn) autoBtn.classList.toggle('active', this.autoScale);
      };
      if (pctBtn) pctBtn.addEventListener('click', () => { this.scaleMode = this.scaleMode === 2 ? 0 : 2; applyScale(); });
      if (logBtn) logBtn.addEventListener('click', () => { this.scaleMode = this.scaleMode === 1 ? 0 : 1; applyScale(); });
      if (autoBtn) autoBtn.addEventListener('click', () => { this.autoScale = !this.autoScale; applyScale(); });

      const bind = (id, fn) => { const x = document.getElementById(id); if (x) x.addEventListener('click', fn); };
      bind('btn-chart-zoom-in', () => this._zoom(0.75));
      bind('btn-chart-zoom-out', () => this._zoom(1.35));
      bind('btn-chart-reset-view', () => { this.chart.timeScale().scrollToRealTime(); this.chart.timeScale().fitContent(); });
      bind('pc-reset-all-btn', () => {
        this.scaleMode = 0; this.autoScale = true; applyScale();
        this.chart.timeScale().scrollToRealTime(); this.chart.timeScale().fitContent();
      });
    }

    _startUtcClock() {
      const el = document.getElementById('pc-utc-clock');
      if (!el) return;
      const upd = () => { el.textContent = new Date().toISOString().slice(11, 19) + ' UTC'; };
      upd();
      setInterval(upd, 1000);
    }

    _updateJumpLive(r) {
      const jb = document.getElementById('pc-jump-live');
      if (!jb) return;
      jb.style.display = (r && this.candles.length && r.to < this.candles.length - 6) ? 'block' : 'none';
    }

    _updateBarCounter() {
      const el = document.getElementById('pc-bar-count');
      if (!el) return;
      if (!this.candles.length) { el.textContent = '-- bars'; return; }
      const d = new Date(this.candles[0].time * 1000).toISOString().replace('T', ' ').slice(5, 16);
      el.textContent = `${this.candles.length.toLocaleString()} bars · ${d}`;
    }

    toggleFullscreen() {
      const panel = this.el ? this.el.closest('.chart-panel') : null;
      if (!panel) return;
      const fs = panel.classList.toggle('pc-fullscreen');
      const fsBtn = document.getElementById('pc-fullscreen-btn');
      if (fsBtn) fsBtn.classList.toggle('active', fs);
      setTimeout(() => this.setupResize(), 60);
    }

    takeScreenshot() {
      try {
        const baseCanvas = typeof this.chart.takeScreenshot === 'function' ? this.chart.takeScreenshot() : null;
        if (!baseCanvas) return;
        const out = document.createElement('canvas');
        out.width = baseCanvas.width; out.height = baseCanvas.height;
        const ctx = out.getContext('2d');
        ctx.drawImage(baseCanvas, 0, 0);
        if (this.canvas) ctx.drawImage(this.canvas, 0, 0, baseCanvas.width, baseCanvas.height);
        const link = document.createElement('a');
        link.download = `${this.symbol || 'chart'}_${this.tf || '1m'}_${Date.now()}.png`;
        link.href = out.toDataURL('image/png');
        link.click();
      } catch (e) { /* ignore screenshot failure */ }
    }

    async setRangePreset(preset) {
      document.querySelectorAll('#pc-range-presets .pc-range-btn').forEach((b) => b.classList.toggle('active', b.dataset.range === preset));
      if (!this.candles.length) return;
      if (preset === 'ALL') {
        if (typeof window.loadOlderCandles === 'function') await window.loadOlderCandles(2000);
        this.chart.timeScale().fitContent();
        return;
      }
      const span = RANGE_SECONDS[preset];
      if (!span) return;
      const iv = this.interval || 60;
      // If requested span exceeds ~3,500 bars at current granularity, promote timeframe automatically like TradingView.
      const neededBars = span / iv;
      if (neededBars > 3500) {
        const promoTf = span >= 90 * 86400 ? '1d' : span >= 14 * 86400 ? '4h' : '1h';
        const tfBtn = document.querySelector(`#chart-timeframe-controls .btn-timeframe[data-tf="${promoTf}"]`);
        if (tfBtn && this.tf !== promoTf) {
          tfBtn.click();
          setTimeout(() => this.setRangePreset(preset), 700);
          return;
        }
      }
      const lastT = this.candles[this.candles.length - 1].time;
      const targetFrom = lastT - span;
      if (this.candles[0].time > targetFrom && typeof window.loadOlderCandles === 'function') {
        for (let i = 0; i < 3; i++) {
          if (this.candles[0].time <= targetFrom) break;
          const ok = await window.loadOlderCandles(1500);
          if (!ok) break;
        }
      }
      const latestT = this.candles[this.candles.length - 1].time;
      const fromT = Math.max(this.candles[0].time, latestT - span);
      try { this.chart.timeScale().setVisibleRange({ from: fromT, to: latestT }); } catch (e) { this.chart.timeScale().fitContent(); }
    }

    async goToDate(unixTime) {
      if (!this.candles.length) return;
      if (unixTime < this.candles[0].time && typeof window.loadOlderCandles === 'function') {
        for (let i = 0; i < 4; i++) {
          if (this.candles[0].time <= unixTime) break;
          const ok = await window.loadOlderCandles(2000);
          if (!ok) break;
        }
      }
      const firstT = this.candles[0].time;
      const lastT = this.candles[this.candles.length - 1].time;
      const clamped = Math.max(firstT, Math.min(lastT, unixTime));
      const halfSpan = Math.max((this.interval || 60) * 45, 1800);
      try {
        this.chart.timeScale().setVisibleRange({
          from: Math.max(firstT, clamped - halfSpan),
          to: Math.min(lastT, clamped + halfSpan),
        });
      } catch (e) { /* ignore */ }
    }

    async _maybeLoadOlderForView(r) {
      if (!r || r.from >= 60 || this._loadingOlder || typeof window.loadOlderCandles !== 'function') return;
      if (typeof window.isHistoryExhausted === 'function' && window.isHistoryExhausted(this.symbol, this.tf)) return;
      this._loadingOlder = true;
      const barCountEl = document.getElementById('pc-bar-count');
      try {
        for (let page = 0; page < 4; page++) {
          const curR = this.chart.timeScale().getVisibleLogicalRange();
          if (!curR || curR.from >= 60) break;
          if (typeof window.isHistoryExhausted === 'function' && window.isHistoryExhausted(this.symbol, this.tf)) break;
          const deficit = Math.max(0, Math.ceil(60 - curR.from));
          const batch = Math.min(1000, Math.max(500, deficit + 300));
          if (barCountEl) barCountEl.textContent = `⟳ Loading history… (${this.candles.length.toLocaleString()} bars)`;
          const ok = await window.loadOlderCandles(batch);
          if (!ok) break;
        }
      } finally {
        this._updateBarCounter();
        setTimeout(() => { this._loadingOlder = false; }, 120);
      }
    }

    // ---------------- public API used by app.js
    setupResize() { if (this.chart) { this.chart.timeScale(); this._resizeCanvas(); } }
    draw() { this._paint(); }
    set panOffset(_v) { if (this.chart) this.chart.timeScale().scrollToRealTime(); }
    get panOffset() { return 0; }

    _pushMainSeriesData() {
      if (!this.candleSeries || !this.candles.length) return;
      const t = this.chartType;
      const src = t === 'heikin' ? toHeikinAshi(this.candles) : this.candles;
      if (t === 'line' || t === 'area' || t === 'baseline') {
        if (t === 'baseline' && typeof this.candleSeries.applyOptions === 'function') {
          const baseVal = src[Math.max(0, src.length - 60)].close;
          this.candleSeries.applyOptions({ baseValue: { type: 'price', price: baseVal } });
        }
        this.candleSeries.setData(src.map((c) => ({ time: c.time, value: c.close })));
        return;
      }
      const toBar = (c) => (c.is_prediction
        ? { time: c.time, open: c.open, high: c.high, low: c.low, close: c.close, color: 'rgba(201,164,92,0.35)', wickColor: 'rgba(201,164,92,0.5)', borderColor: 'rgba(201,164,92,0.5)' }
        : { time: c.time, open: c.open, high: c.high, low: c.low, close: c.close });
      this.candleSeries.setData(src.map(toBar));
    }

    setData(candles, indicators, currentPrice) {
      if (!this.chart) return;
      const sym = (document.getElementById('chart-symbol-label') || {}).textContent || '';
      const tf = (typeof currentTimeframe !== 'undefined') ? currentTimeframe : '';
      const clean = []; let last = -1;
      (candles || []).forEach((c) => { const t = Math.floor(c.time); if (t > last) { clean.push(Object.assign({}, c, { time: t })); last = t; } });
      const keyChanged = sym !== this.symbol || tf !== this.tf;
      if (keyChanged) { this.symbol = sym; this.tf = tf; this._loadDrawings(); this.analysis = null; this.entrySnapshot = null; }
      const prev = this.candles;
      this.candles = clean;
      this.interval = this._interval();
      const sameShape = !keyChanged && prev.length === clean.length && prev.length > 0 && prev[0].time === clean[0].time;
      const canFastUpdate = sameShape && this.chartType !== 'heikin';
      if (canFastUpdate && clean.length) {
        const lastC = clean[clean.length - 1];
        if (this.chartType === 'line' || this.chartType === 'area' || this.chartType === 'baseline') {
          this.candleSeries.update({ time: lastC.time, value: lastC.close });
        } else {
          const bar = lastC.is_prediction
            ? { time: lastC.time, open: lastC.open, high: lastC.high, low: lastC.low, close: lastC.close, color: 'rgba(201,164,92,0.35)', wickColor: 'rgba(201,164,92,0.5)', borderColor: 'rgba(201,164,92,0.5)' }
            : { time: lastC.time, open: lastC.open, high: lastC.high, low: lastC.low, close: lastC.close };
          this.candleSeries.update(bar);
        }
        this._applyIndicators(sameShape);
      } else {
        // Capture logical range (including negative indices when scrolled past left edge) BEFORE mutating series.
        const oldLogical = this.chart.timeScale().getVisibleLogicalRange();
        let targetLogical = null;
        if (keyChanged) {
          targetLogical = clean.length > 130 ? { from: clean.length - 120, to: clean.length + 6 } : null;
        } else if (oldLogical && prev.length && clean.length) {
          if (clean[0].time < prev[0].time) {
            let addedLeft = clean.findIndex((c) => c.time >= prev[0].time);
            if (addedLeft < 0) addedLeft = Math.max(0, clean.length - prev.length);
            targetLogical = { from: oldLogical.from + addedLeft, to: oldLogical.to + addedLeft };
          } else if (clean[0].time === prev[0].time) {
            const addedRight = clean.length - prev.length;
            if (oldLogical.to < prev.length - 5) {
              targetLogical = oldLogical;
            } else {
              targetLogical = { from: oldLogical.from + addedRight, to: oldLogical.to + addedRight };
            }
          }
        }
        const prevSync = this._syncing;
        this._syncing = true;
        try {
          this._pushMainSeriesData();
          this._applyIndicators(sameShape);
          if (targetLogical) {
            this.chart.timeScale().setVisibleLogicalRange(targetLogical);
          } else if (keyChanged) {
            this.chart.timeScale().fitContent();
          }
        } finally {
          this._syncing = prevSync;
        }
        if (targetLogical) this._syncSubs(targetLogical);
      }
      this._updateLegend(clean[clean.length - 1]);
      this._updateBarCounter();
      if (keyChanged) this._drawPositionLines();
      if (keyChanged) this.refreshAnalysis(true); else this.refreshAnalysis(false);
    }

    setPositions(list) {
      this.positions = Array.isArray(list) ? list : [];
      this._drawPositionLines();
    }

    // ---------------- indicators
    _line(id, color, width = 1, style = 0) {
      if (!this.series[id]) this.series[id] = this.chart.addLineSeries({ color, lineWidth: width, lineStyle: style, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false });
      return this.series[id];
    }
    _setLine(id, color, vals, width, style) {
      const s = this._line(id, color, width, style);
      s.setData(this.candles.map((c, i) => ({ time: c.time, value: vals[i] })).filter((p) => p.value !== null && p.value !== undefined));
      s.applyOptions({ visible: true });
    }
    _hide(...ids) { ids.forEach((id) => { if (this.series[id]) this.series[id].applyOptions({ visible: false }); }); }

    _applyIndicators() {
      if (!this.chart || !this.candles.length) return;
      const close = this.candles.map((c) => c.close); const e = this.enabled;
      if (e.sma9) this._setLine('sma9', COLORS.sma, sma(close, 9)); else this._hide('sma9');
      if (e.sma21) this._setLine('sma21', COLORS.sma2, sma(close, 21)); else this._hide('sma21');
      if (e.ema50) this._setLine('ema50', COLORS.ema, ema(close, 50)); else this._hide('ema50');
      if (e.ema200) this._setLine('ema200', COLORS.ema200, ema(close, 200), 1.5); else this._hide('ema200');
      if (e.vwap) this._setLine('vwap', COLORS.vwap, vwap(this.candles), 1, 2); else this._hide('vwap');
      if (e.bb) {
        const b = bollinger(close);
        this._setLine('bbu', COLORS.bb, b.map((x) => x && x.up)); this._setLine('bbm', COLORS.bb, b.map((x) => x && x.mid), 1, 2); this._setLine('bbl', COLORS.bb, b.map((x) => x && x.lo));
      } else this._hide('bbu', 'bbm', 'bbl');
      if (e.supertrend) {
        const st = supertrendSeries(this.candles, 10, 3);
        const s = this._line('supertrend', COLORS.up, 2, 0);
        s.setData(this.candles.map((c, i) => (st[i] ? { time: c.time, value: st[i].value, color: st[i].dir === 1 ? COLORS.up : COLORS.down } : null)).filter(Boolean));
        s.applyOptions({ visible: true });
      } else this._hide('supertrend');
      if (e.volume) {
        if (!this.series.vol) {
          this.series.vol = this.chart.addHistogramSeries({ priceFormat: { type: 'volume' }, priceScaleId: 'vol', priceLineVisible: false, lastValueVisible: false });
          this.chart.priceScale('vol').applyOptions({ scaleMargins: { top: 0.82, bottom: 0 } });
        }
        this.series.vol.setData(this.candles.map((c) => ({ time: c.time, value: c.volume || 0, color: c.close >= c.open ? 'rgba(79,174,132,0.35)' : 'rgba(222,107,98,0.35)' })));
        this.series.vol.applyOptions({ visible: true });
      } else this._hide('vol');
      this._applySub('rsi', e.rsi, () => {
        const v = rsi(close); const s = this._subSeries('rsi', 'line', '#a9a1c4');
        s.setData(this.candles.map((c, i) => ({ time: c.time, value: v[i] })).filter((p) => p.value !== null));
        if (!s._guides) { s._guides = [70, 30].map((p) => s.createPriceLine({ price: p, color: 'rgba(255,255,255,0.25)', lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: '' })); }
      });
      this._applySub('macd', e.macd, () => {
        const m = macd(close);
        this._subSeries('macd', 'hist', '').setData(this.candles.map((c, i) => ({ time: c.time, value: m.hist[i], color: (m.hist[i] || 0) >= 0 ? 'rgba(79,174,132,0.6)' : 'rgba(222,107,98,0.6)' })).filter((p) => p.value !== null));
        this._subSeries('macd', 'line', COLORS.sma).setData(this.candles.map((c, i) => ({ time: c.time, value: m.line[i] })).filter((p) => p.value !== null));
        this._subSeries('macd', 'sig', COLORS.sma2).setData(this.candles.map((c, i) => ({ time: c.time, value: m.signal[i] })).filter((p) => p.value !== null));
      });
      this._applySub('atr', e.atr, () => {
        const v = atrSeries(this.candles, 14);
        const s = this._subSeries('atr', 'line', '#5aa9e6');
        s.setData(this.candles.map((c, i) => ({ time: c.time, value: v[i] })).filter((p) => p.value !== null));
      });
      this._renderAllMarkers();
    }

    _applySub(name, on, fill) {
      const host = document.getElementById(`pc-${name}`);
      if (!host) return;
      host.style.display = on ? 'block' : 'none';
      if (!on) return;
      if (!this.subCharts[name]) {
        this.subCharts[name] = { chart: LS.createChart(host, Object.assign({ autoSize: true }, this._base, { timeScale: Object.assign({}, this._base.timeScale, { visible: false }) })), series: {} };
        this.subCharts[name].chart.timeScale().subscribeVisibleLogicalRangeChange((r) => {
          if (r && !this._syncing) { this._syncing = true; this.chart.timeScale().setVisibleLogicalRange(r); this._syncing = false; }
        });
        const lblText = name === 'rsi' ? 'RSI (14)' : name === 'macd' ? 'MACD (12, 26, 9)' : 'ATR (14)';
        const lbl = document.createElement('div'); lbl.className = 'pc-sub-label'; lbl.textContent = lblText; host.appendChild(lbl);
      }
      fill();
      const r = this.chart.timeScale().getVisibleLogicalRange();
      if (r) this.subCharts[name].chart.timeScale().setVisibleLogicalRange(r);
    }
    _subSeries(name, kind, color) {
      const sc = this.subCharts[name];
      if (!sc.series[kind]) {
        sc.series[kind] = kind === 'hist' ? sc.chart.addHistogramSeries({ priceLineVisible: false, lastValueVisible: false })
          : sc.chart.addLineSeries({ color, lineWidth: 1, priceLineVisible: false, lastValueVisible: kind === 'line' && (name === 'rsi' || name === 'atr') });
      }
      return sc.series[kind];
    }
    _syncSubs(r) {
      if (!r || this._syncing) return;
      this._syncing = true;
      Object.values(this.subCharts).forEach((sc) => sc.chart.timeScale().setVisibleLogicalRange(r));
      this._syncing = false;
    }
    _zoom(f) {
      const r = this.chart.timeScale().getVisibleLogicalRange(); if (!r) return;
      const mid = (r.from + r.to) / 2; const half = ((r.to - r.from) / 2) * f;
      this.chart.timeScale().setVisibleLogicalRange({ from: mid - half, to: mid + half });
    }

    // ---------------- position / entry price lines
    _drawPositionLines() {
      if (!this.candleSeries) return;
      this.priceLines.forEach((l) => { try { this.candleSeries.removePriceLine(l); } catch (e) { /* ignore */ } });
      this.priceLines = [];
      const mine = this.positions.filter((p) => p.instrument_id === this.symbol);
      mine.forEach((p) => {
        const add = (price, color, title) => { if (price) this.priceLines.push(this.candleSeries.createPriceLine({ price, color, lineWidth: 1, lineStyle: title === 'Entry' ? 0 : 2, axisLabelVisible: true, title })); };
        add(p.entry_price, '#5aa9e6', 'Entry'); add(p.stop_loss, COLORS.down, 'SL'); add(p.take_profit, COLORS.up, 'TP');
      });
    }

    // ---------------- coordinates (time/price <-> pixels), valid beyond the data range
    _interval() {
      const t = this.candles.map((c) => c.time); if (t.length < 2) return 60;
      const d = t.slice(1).map((x, i) => x - t[i]).sort((a, b) => a - b); return d[Math.floor(d.length / 2)] || 60;
    }
    _timeToIdx(t) {
      const c = this.candles; if (!c.length) return null;
      if (t <= c[0].time) return (t - c[0].time) / this.interval;
      if (t >= c[c.length - 1].time) return c.length - 1 + (t - c[c.length - 1].time) / this.interval;
      let lo = 0; let hi = c.length - 1;
      while (hi - lo > 1) { const m = (lo + hi) >> 1; if (c[m].time <= t) lo = m; else hi = m; }
      return lo + (t - c[lo].time) / Math.max(1, c[hi].time - c[lo].time);
    }
    _idxToTime(i) {
      const c = this.candles; if (!c.length) return 0;
      if (i <= 0) return c[0].time + i * this.interval;
      if (i >= c.length - 1) return c[c.length - 1].time + (i - (c.length - 1)) * this.interval;
      const lo = Math.floor(i); return c[lo].time + (i - lo) * (c[lo + 1].time - c[lo].time);
    }
    _x(t) { const i = this._timeToIdx(t); return i === null ? null : this.chart.timeScale().logicalToCoordinate(i); }
    _y(p) { return this.candleSeries.priceToCoordinate(p); }
    _toTime(x) { const i = this.chart.timeScale().coordinateToLogical(x); return i === null ? null : Math.round(this._idxToTime(i)); }
    _toPrice(y) { return this.candleSeries.coordinateToPrice(y); }
    _snapPoint(x, y) {
      let t = this._toTime(x); let pr = this._toPrice(y);
      if (t === null || pr === null) return null;
      if (!this.magnet || !this.candles.length) return { time: t, price: pr };
      const idx = Math.max(0, Math.min(this.candles.length - 1, Math.round(this._timeToIdx(t) || 0)));
      const bar = this.candles[idx];
      if (!bar) return { time: t, price: pr };
      const ohlc = [bar.open, bar.high, bar.low, bar.close];
      let best = pr; let bestDist = Infinity;
      ohlc.forEach((v) => {
        const py = this._y(v);
        if (py !== null && Math.abs(py - y) < bestDist) { bestDist = Math.abs(py - y); best = v; }
      });
      return { time: bar.time, price: best };
    }

    // ---------------- drawings: storage + undo
    _key() { return `pc:drawings:${this.symbol}`; }
    _pushUndo() {
      this.undoStack.push(JSON.stringify(this.drawings));
      if (this.undoStack.length > 30) this.undoStack.shift();
    }
    undoDrawing() {
      if (!this.undoStack.length) return;
      try {
        this.drawings = JSON.parse(this.undoStack.pop());
        this.selected = null;
        this._save();
      } catch (e) { /* ignore */ }
    }
    _loadDrawings() {
      try { this.drawings = JSON.parse(localStorage.getItem(this._key()) || '[]'); } catch (e) { this.drawings = []; }
      this.undoStack = [];
      this.selected = null;
      this._pullServerDrawings();
    }
    _save() {
      try { localStorage.setItem(this._key(), JSON.stringify(this.drawings)); } catch (e) { /* ignore */ }
      clearTimeout(this._pushT);
      const sym = this.symbol;
      this._pushT = setTimeout(() => this._pushDrawings(sym), 600);
    }
    _pullServerDrawings() {
      const sym = this.symbol; if (!sym) return;
      fetch(`/api/v1/dashboard/drawings/${encodeURIComponent(sym)}`).then((r) => (r.ok ? r.json() : null)).then((j) => {
        if (!j || sym !== this.symbol || this.drag || this.pending) return;
        if (j.drawings && j.drawings.length) {
          this.drawings = j.drawings;
          try { localStorage.setItem(this._key(), JSON.stringify(this.drawings)); } catch (e) { /* ignore */ }
        } else if (this.drawings.length) this._pushDrawings(sym);
      }).catch(() => { /* offline: keep local */ });
    }
    _pushDrawings(sym) {
      fetch(`/api/v1/dashboard/drawings/${encodeURIComponent(sym || this.symbol)}`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ drawings: this.drawings }),
      }).catch(() => { /* keep local copy */ });
    }

    // ---------------- strategy BUY/SELL signals + pivots + executed trade markers
    _computeStrategySignals() {
      if (this.enabled && this.enabled.signals === false) return [];
      const bars = (this.candles || []).filter((c) => !c.is_prediction);
      if (bars.length < 25) return [];
      const closes = bars.map((b) => b.close);
      const e9 = ema(closes, 9);
      const e21 = ema(closes, 21);
      const r14 = rsi(closes, 14);
      const bands = bollinger(closes, 20, 2);
      const sigs = [];
      let lastIdx = -10;

      for (let i = 21; i < bars.length; i++) {
        if (i - lastIdx < 5) continue;
        const b = bars[i], prev = bars[i - 1];
        const rv = r14[i];
        const band = bands[i];
        const up = band ? band.up : null;
        const lo = band ? band.lo : null;
        let dir = null;

        if (e9[i - 1] !== null && e21[i - 1] !== null && e9[i] !== null && e21[i] !== null) {
          if (e9[i - 1] <= e21[i - 1] && e9[i] > e21[i] && (rv === null || (rv >= 46 && rv <= 70))) dir = 'BUY';
          else if (e9[i - 1] >= e21[i - 1] && e9[i] < e21[i] && (rv === null || (rv >= 30 && rv <= 54))) dir = 'SELL';
        }
        if (!dir && up !== null && lo !== null && rv !== null) {
          if (b.low <= lo * 1.001 && b.close > b.open && rv <= 38) dir = 'BUY';
          else if (b.high >= up * 0.999 && b.close < b.open && rv >= 62) dir = 'SELL';
        }
        if (!dir && rv !== null) {
          const body = Math.abs(b.close - b.open), prevBody = Math.abs(prev.close - prev.open);
          if (prev.close < prev.open && b.close > b.open && b.close > prev.open && b.open <= prev.close && body > prevBody * 1.15 && rv <= 45) {
            dir = 'BUY';
          } else if (prev.close > prev.open && b.close < b.open && b.close < prev.open && b.open >= prev.close && body > prevBody * 1.15 && rv >= 55) {
            dir = 'SELL';
          }
        }
        if (dir) {
          lastIdx = i;
          sigs.push({
            time: b.time,
            position: dir === 'BUY' ? 'belowBar' : 'aboveBar',
            color: dir === 'BUY' ? COLORS.up : COLORS.down,
            shape: dir === 'BUY' ? 'arrowUp' : 'arrowDown',
            text: dir,
            id: `sig:${b.time}:${dir}`,
          });
        }
      }
      return sigs;
    }

    _computePivotMarkers() {
      if (!this.enabled || !this.enabled.pivots) return [];
      const bars = (this.candles || []).filter((c) => !c.is_prediction);
      const w = 5;
      if (bars.length < w * 2 + 1) return [];
      const out = [];
      for (let i = w; i < bars.length - w; i++) {
        let isHigh = true; let isLow = true;
        for (let k = i - w; k <= i + w; k++) {
          if (k === i) continue;
          if (bars[k].high >= bars[i].high) isHigh = false;
          if (bars[k].low <= bars[i].low) isLow = false;
        }
        if (isHigh) out.push({ time: bars[i].time, position: 'aboveBar', color: '#d8a548', shape: 'circle', text: `H ${this._fmt(bars[i].high)}` });
        if (isLow) out.push({ time: bars[i].time, position: 'belowBar', color: '#8aa9c9', shape: 'circle', text: `L ${this._fmt(bars[i].low)}` });
      }
      return out;
    }

    _renderAllMarkers() {
      if (!this.candleSeries) return;
      const first = this.candles.length ? this.candles[0].time : 0;
      const out = this._computeStrategySignals().concat(this._computePivotMarkers());
      (this.tradeMarkers || []).forEach((m) => {
        if (!m.time || m.time < first) return;
        const long = m.direction === 'LONG';
        if (m.kind === 'entry') {
          out.push({ time: m.time, position: long ? 'belowBar' : 'aboveBar', color: long ? '#5aa9e6' : '#d8a548', shape: long ? 'arrowUp' : 'arrowDown', text: long ? 'L' : 'S', id: `${m.trade_id || 'open'}:in` });
        } else {
          const win = (m.pnl || 0) >= 0;
          out.push({ time: m.time, position: long ? 'aboveBar' : 'belowBar', color: win ? COLORS.up : COLORS.down, shape: 'circle', text: m.r !== null && m.r !== undefined ? `${m.r >= 0 ? '+' : ''}${m.r}R` : `${win ? '+' : ''}$${(m.pnl || 0).toFixed(2)}`, id: `${m.trade_id}:out` });
        }
      });
      out.sort((a, b) => a.time - b.time);
      try { this.candleSeries.setMarkers(out); } catch (e) { /* markers are decoration */ }
    }

    setTradeMarkers(markers) {
      this.tradeMarkers = markers || [];
      this._renderAllMarkers();
    }
    tick(price) {
      if (!this.candles.length || !price) return;
      const c = this.candles[this.candles.length - 1];
      c.close = price; c.high = Math.max(c.high, price); c.low = Math.min(c.low, price);
      if (this.chartType === 'line' || this.chartType === 'area' || this.chartType === 'baseline') {
        this.candleSeries.update({ time: c.time, value: c.close });
      } else if (this.chartType !== 'heikin') {
        this.candleSeries.update({ time: c.time, open: c.open, high: c.high, low: c.low, close: c.close });
      } else {
        this._pushMainSeriesData();
      }
      this._updateLegend(c);
    }
    setTool(id) {
      this.tool = id; this.pending = null;
      document.querySelectorAll('#pc-draw-tools .pc-tool[data-tool]').forEach((b) => b.classList.toggle('active', b.dataset.tool === id));
      if (this.canvas) this.canvas.style.cursor = id === 'cursor' ? '' : 'crosshair';
    }
    deleteSelected() {
      if (this.locked || !this.selected) return;
      this._pushUndo();
      this.drawings = this.drawings.filter((d) => d.id !== this.selected);
      this.selected = null;
      this._save();
    }

    _anchors(d) {
      return (d.points || []).map((p) => ({ x: this._x(p.time), y: this._y(p.price) }));
    }

    // ---------------- drawings: pointer handling
    _bindPointer() {
      const el = this.el;
      const pos = (e) => { const r = el.getBoundingClientRect(); return { x: e.clientX - r.left, y: e.clientY - r.top }; };
      el.addEventListener('mousedown', (e) => {
        if (e.button !== 0) return;
        const p = pos(e);
        if (this.tool !== 'cursor') {
          e.stopPropagation(); e.preventDefault();
          const pt = this._snapPoint(p.x, p.y);
          if (!pt) return;
          if (this.tool === 'hline' || this.tool === 'vline' || this.tool === 'ray') {
            this._add({ type: this.tool, points: [pt] });
            this.setTool('cursor');
            return;
          }
          if (this.tool === 'text') {
            const label = window.prompt('Chart annotation text:', 'Key Level');
            if (label && label.trim()) this._add({ type: 'text', text: label.trim().slice(0, 64), points: [pt] });
            this.setTool('cursor');
            return;
          }
          if (this.tool === 'longpos' || this.tool === 'shortpos') {
            const isLong = this.tool === 'longpos';
            const pr = pt.price;
            const spanT = (this.interval || 60) * 24;
            const step = Math.max(pr * 0.006, 1e-6);
            const tpPrice = isLong ? pr + step * 2 : pr - step * 2;
            const slPrice = isLong ? pr - step : pr + step;
            this._add({
              type: this.tool,
              points: [
                { time: pt.time, price: pr },
                { time: pt.time + spanT, price: tpPrice },
                { time: pt.time + spanT, price: slPrice },
              ],
            });
            this.setTool('cursor');
            return;
          }
          if (!this.pending) {
            if (this.tool === 'channel') {
              const stepP = Math.max(pt.price * 0.005, 1e-6);
              this.pending = { type: 'channel', points: [pt, Object.assign({}, pt), { time: pt.time, price: pt.price + stepP }] };
            } else {
              this.pending = { type: this.tool, points: [pt, Object.assign({}, pt)] };
            }
            return;
          }
          this.pending.points[1] = pt;
          if (this.tool === 'channel') {
            const p0 = this.pending.points[0];
            const span = Math.abs(pt.price - p0.price);
            const offset = Math.max(span * 0.35, pt.price * 0.004);
            this.pending.points[2] = { time: p0.time, price: p0.price + offset };
          }
          if (this.tool === 'measure') { this.measure = this.pending; this.pending = null; this.setTool('cursor'); return; }
          this._add(this.pending); this.pending = null; this.setTool('cursor');
          return;
        }
        if (this.locked) { this.selected = null; this.measure = null; return; }
        const hit = this._hit(p.x, p.y);
        if (hit) {
          e.stopPropagation(); e.preventDefault();
          this.selected = hit.d.id;
          this._pushUndo();
          this.drag = { d: hit.d, handle: hit.handle, start: { time: this._toTime(p.x), price: this._toPrice(p.y) }, orig: JSON.parse(JSON.stringify(hit.d.points)) };
        } else { this.selected = null; this.measure = null; }
      }, true);
      window.addEventListener('mousemove', (e) => {
        const p = pos(e);
        if (this.pending) {
          const snap = this._snapPoint(p.x, p.y);
          if (snap) {
            this.pending.points[1] = snap;
            if (this.pending.type === 'channel' && this.pending.points[2]) {
              const p0 = this.pending.points[0];
              const off = Math.max(Math.abs(snap.price - p0.price) * 0.35, snap.price * 0.004);
              this.pending.points[2] = { time: p0.time, price: p0.price + off };
            }
          }
        }
        if (this.drag) {
          const snap = this._snapPoint(p.x, p.y);
          const t = snap ? snap.time : this._toTime(p.x);
          const pr = snap ? snap.price : this._toPrice(p.y);
          if (t === null || pr === null) return;
          const dt = t - this.drag.start.time; const dp = pr - this.drag.start.price;
          if ((this.drag.d.type === 'longpos' || this.drag.d.type === 'shortpos') && this.drag.handle !== 'body') {
            const hi = this.drag.handle;
            if (hi === 0) {
              this.drag.d.points[0].time = this.drag.orig[0].time + dt;
              this.drag.d.points[0].price = this.drag.orig[0].price + dp;
            } else {
              this.drag.d.points[hi].price = this.drag.orig[hi].price + dp;
              this.drag.d.points[1].time = this.drag.orig[1].time + dt;
              this.drag.d.points[2].time = this.drag.orig[2].time + dt;
            }
          } else {
            this.drag.d.points.forEach((pt, i) => {
              if (this.drag.handle === 'body' || this.drag.handle === i) { pt.time = this.drag.orig[i].time + dt; pt.price = this.drag.orig[i].price + dp; }
            });
          }
        }
      });
      window.addEventListener('mouseup', () => { if (this.drag) { this._save(); this.drag = null; } });
      el.addEventListener('dblclick', (e) => {
        if (this.locked) return;
        const p = pos(e); const hit = this._hit(p.x, p.y);
        if (hit) { this.selected = hit.d.id; this.deleteSelected(); e.stopPropagation(); }
      }, true);
    }
    _bindKeys() {
      window.addEventListener('keydown', (e) => {
        if (/INPUT|TEXTAREA|SELECT/.test((e.target || {}).tagName || '')) return;
        if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') { e.preventDefault(); this.undoDrawing(); return; }
        if (e.key === 'Delete' || e.key === 'Backspace') this.deleteSelected();
        if (e.key === 'Escape') {
          const panel = this.el ? this.el.closest('.chart-panel') : null;
          if (panel && panel.classList.contains('pc-fullscreen')) { this.toggleFullscreen(); return; }
          this.pending = null; this.measure = null; this.setTool('cursor');
        }
      });
    }
    _add(d) {
      this._pushUndo();
      d.id = `d${Date.now()}${Math.floor(Math.random() * 1000)}`;
      this.drawings.push(d); this.selected = d.id; this._save();
    }

    _hit(x, y) {
      const near = (a, b) => a && a.x !== null && a.y !== null && Math.hypot(a.x - b.x, a.y - b.y) < 10;
      for (let k = this.drawings.length - 1; k >= 0; k--) {
        const d = this.drawings[k]; const a = this._anchors(d);
        if (!a.length) continue;
        if (d.type === 'hline') { if (a[0].y !== null && Math.abs(a[0].y - y) < 6) return { d, handle: 'body' }; continue; }
        if (d.type === 'vline') { if (a[0].x !== null && Math.abs(a[0].x - x) < 6) return { d, handle: 'body' }; continue; }
        if (d.type === 'ray') { if (a[0].x !== null && a[0].y !== null && x >= a[0].x - 6 && Math.abs(a[0].y - y) < 6) return { d, handle: 'body' }; continue; }
        if (d.type === 'text') { if (a[0].x !== null && a[0].y !== null && Math.abs(a[0].x - x) < 60 && Math.abs(a[0].y - y) < 18) return { d, handle: 'body' }; continue; }
        for (let i = 0; i < a.length; i++) if (near(a[i], { x, y })) return { d, handle: i };
        if (a.some((q) => q.x === null || q.y === null)) continue;
        if (d.type === 'trend') { if (this._distSeg({ x, y }, a[0], a[1]) < 6) return { d, handle: 'body' }; }
        else if (d.type === 'channel' && a.length >= 3) {
          const dy = a[2].y - a[0].y;
          if (this._distSeg({ x, y }, a[0], a[1]) < 6 || this._distSeg({ x, y }, { x: a[0].x, y: a[0].y + dy }, { x: a[1].x, y: a[1].y + dy }) < 6) {
            return { d, handle: 'body' };
          }
        } else if (d.type === 'longpos' || d.type === 'shortpos') {
          const x1 = Math.min(a[0].x, a[1].x); const x2 = Math.max(a[0].x, a[1].x);
          const ys = a.map((q) => q.y);
          if (x >= x1 && x <= x2 && y >= Math.min(...ys) && y <= Math.max(...ys)) return { d, handle: 'body' };
        } else {
          const x1 = Math.min(a[0].x, a[1].x); const x2 = Math.max(a[0].x, a[1].x); const y1 = Math.min(a[0].y, a[1].y); const y2 = Math.max(a[0].y, a[1].y);
          if (x >= x1 && x <= x2 && y >= y1 && y <= y2) return { d, handle: 'body' };
        }
      }
      return null;
    }
    _distSeg(p, a, b) {
      const dx = b.x - a.x; const dy = b.y - a.y; const l2 = dx * dx + dy * dy;
      const t = l2 ? Math.max(0, Math.min(1, ((p.x - a.x) * dx + (p.y - a.y) * dy) / l2)) : 0;
      return Math.hypot(p.x - (a.x + t * dx), p.y - (a.y + t * dy));
    }

    // ---------------- bot analysis
    async refreshAnalysis(force) {
      if (this.analysisMode === 'off' || !this.symbol) { this._renderAnalysisPanel(); return; }
      if (this.analysisMode === 'entry') {
        try {
          const r = await fetch('/autonomous/status'); const j = await r.json();
          const t = (j.active_targets || {})[this.symbol];
          this.entrySnapshot = t && t.entry_analysis ? Object.assign({ _entry: t }, t.entry_analysis) : null;
        } catch (e) { this.entrySnapshot = null; }
        this._renderAnalysisPanel(); return;
      }
      if (!force && Date.now() - this.lastAnalysisAt < 20000) return;
      this.lastAnalysisAt = Date.now();
      try {
        const r = await fetch(`/api/v1/analysis/chart?instrument_id=${encodeURIComponent(this.symbol)}&timeframe=${encodeURIComponent(this.tf || '1m')}`);
        if (r.ok) this.analysis = await r.json();
      } catch (e) { /* keep previous */ }
      this._renderAnalysisPanel();
    }
    _active() { return this.analysisMode === 'entry' ? this.entrySnapshot : (this.analysisMode === 'live' ? this.analysis : null); }

    _renderAnalysisPanel() {
      const host = document.getElementById('pc-analysis-panel'); if (!host) return;
      const a = this._active();
      if (this.analysisMode === 'off') { host.innerHTML = '<span class="pc-muted">Bot analysis is off. Choose “Live” to see the lines the bot draws, or “At entry” to see what it drew before opening the current position.</span>'; return; }
      if (!a) { host.innerHTML = `<span class="pc-muted">${this.analysisMode === 'entry' ? 'No open position with a saved entry analysis for this symbol.' : 'Analysing…'}</span>`; return; }
      const badge = a.bias === 'BULLISH' ? 'up' : a.bias === 'BEARISH' ? 'down' : 'flat';
      const plan = a.plan ? `<div class="pc-plan">Idea: <b>${a.plan.side}</b> entry ${this._fmt(a.plan.entry)} · stop ${this._fmt(a.plan.stop)} · target ${this._fmt(a.plan.target)} · R:R <b>${a.plan.rr}</b> ${a.plan.worth_taking ? '' : '<span class="pc-muted">(below 1.8 minimum)</span>'}</div>` : '';
      const when = a.captured_at ? ` <span class="pc-muted">captured ${a.captured_at.slice(0, 19).replace('T', ' ')} UTC</span>` : '';
      host.innerHTML = `<div class="pc-head"><span class="pc-badge ${badge}">${a.bias}</span> <span>${a.structure}</span>${when}</div><ul>${(a.reasons || []).map((r) => `<li>${r}</li>`).join('')}</ul>${plan}<div class="pc-muted">Informational only — these lines do not gate or size trades.</div>`;
    }
    _fmt(p) { return Math.abs(p) >= 100 ? p.toFixed(2) : p.toFixed(4); }

    // ---------------- painting
    _resizeCanvas() {
      if (!this.canvas) return;
      const r = this.el.getBoundingClientRect(); const dpr = window.devicePixelRatio || 1;
      this.canvas.width = Math.max(1, Math.floor(r.width * dpr)); this.canvas.height = Math.max(1, Math.floor(r.height * dpr));
      this.canvas.style.width = `${r.width}px`; this.canvas.style.height = `${r.height}px`; this._dpr = dpr;
    }
    _paint() {
      if (!this.ctx || !this.candles.length) return;
      if (!this._dpr || this.canvas.width < 2) this._resizeCanvas();
      const ctx = this.ctx; const w = this.canvas.width / this._dpr; const h = this.canvas.height / this._dpr;
      ctx.setTransform(this._dpr, 0, 0, this._dpr, 0, 0); ctx.clearRect(0, 0, w, h);
      const plotRight = w - (this.chart.priceScale('right').width() || 56);
      const plotBottom = h - 26;
      ctx.save(); ctx.beginPath(); ctx.rect(0, 0, plotRight, plotBottom); ctx.clip();
      this._paintBot(ctx, plotRight);
      this.drawings.forEach((d) => this._paintDrawing(ctx, d, d.id === this.selected, plotRight, plotBottom));
      if (this.pending) this._paintDrawing(ctx, this.pending, true, plotRight, plotBottom);
      if (this.measure) this._paintMeasure(ctx, this.measure);
      ctx.restore();
    }
    _paintDrawing(ctx, d, selected, plotRight, plotBottom) {
      const a = this._anchors(d); const col = COLORS.draw;
      ctx.lineWidth = selected ? 2 : 1.5; ctx.strokeStyle = col; ctx.fillStyle = col; ctx.setLineDash([]);
      if (d.type === 'hline') {
        if (a[0].y === null) return;
        ctx.beginPath(); ctx.moveTo(0, a[0].y); ctx.lineTo(plotRight, a[0].y); ctx.stroke();
        ctx.font = '11px IBM Plex Mono, monospace'; ctx.fillText(this._fmt(d.points[0].price), 6, a[0].y - 4);
        if (selected) this._handle(ctx, plotRight - 14, a[0].y);
        return;
      }
      if (d.type === 'ray') {
        if (a[0].x === null || a[0].y === null) return;
        ctx.beginPath(); ctx.moveTo(a[0].x, a[0].y); ctx.lineTo(plotRight, a[0].y); ctx.stroke();
        ctx.font = '11px IBM Plex Mono, monospace'; ctx.fillText(this._fmt(d.points[0].price), Math.max(6, a[0].x + 6), a[0].y - 4);
        if (selected) this._handle(ctx, a[0].x, a[0].y);
        return;
      }
      if (d.type === 'vline') {
        if (a[0].x === null) return;
        ctx.setLineDash([4, 4]); ctx.beginPath(); ctx.moveTo(a[0].x, 0); ctx.lineTo(a[0].x, plotBottom); ctx.stroke(); ctx.setLineDash([]);
        ctx.font = '10.5px IBM Plex Mono, monospace';
        const tsStr = new Date(d.points[0].time * 1000).toISOString().replace('T', ' ').slice(5, 16);
        this._label(ctx, tsStr, a[0].x + 4, 18, col, 'left');
        if (selected) this._handle(ctx, a[0].x, plotBottom / 2);
        return;
      }
      if (d.type === 'text') {
        if (a[0].x === null || a[0].y === null) return;
        const txt = d.text || 'Note';
        ctx.font = '11.5px IBM Plex Mono, monospace';
        const tw = ctx.measureText(txt).width + 14;
        ctx.fillStyle = 'rgba(18, 20, 23, 0.9)'; ctx.fillRect(a[0].x, a[0].y - 12, tw, 22);
        ctx.strokeStyle = col; ctx.strokeRect(a[0].x, a[0].y - 12, tw, 22);
        ctx.fillStyle = '#e8e6df'; ctx.fillText(txt, a[0].x + 7, a[0].y + 3);
        if (selected) this._handle(ctx, a[0].x, a[0].y);
        return;
      }
      if (a.some((p) => p.x === null || p.y === null)) return;
      if (d.type === 'trend') {
        const [p, q] = a; ctx.beginPath(); ctx.moveTo(p.x, p.y); ctx.lineTo(q.x, q.y); ctx.stroke();
      } else if (d.type === 'channel' && a.length >= 3) {
        const dy = a[2].y - a[0].y;
        ctx.beginPath(); ctx.moveTo(a[0].x, a[0].y); ctx.lineTo(a[1].x, a[1].y); ctx.stroke();
        ctx.beginPath(); ctx.moveTo(a[0].x, a[0].y + dy); ctx.lineTo(a[1].x, a[1].y + dy); ctx.stroke();
        ctx.save(); ctx.globalAlpha = 0.08; ctx.beginPath();
        ctx.moveTo(a[0].x, a[0].y); ctx.lineTo(a[1].x, a[1].y); ctx.lineTo(a[1].x, a[1].y + dy); ctx.lineTo(a[0].x, a[0].y + dy);
        ctx.closePath(); ctx.fill(); ctx.restore();
      } else if (d.type === 'longpos' || d.type === 'shortpos') {
        const [en, tp, sl] = a;
        const pEn = d.points[0].price; const pTp = d.points[1].price; const pSl = d.points[2].price;
        const x1 = Math.min(en.x, tp.x); const wBox = Math.max(40, Math.abs(tp.x - en.x));
        // Profit zone
        ctx.save(); ctx.fillStyle = COLORS.up; ctx.globalAlpha = 0.16;
        ctx.fillRect(x1, Math.min(en.y, tp.y), wBox, Math.abs(tp.y - en.y));
        // Stop zone
        ctx.fillStyle = COLORS.down; ctx.globalAlpha = 0.16;
        ctx.fillRect(x1, Math.min(en.y, sl.y), wBox, Math.abs(sl.y - en.y));
        ctx.globalAlpha = 1;
        // Entry line
        ctx.strokeStyle = '#d8d6cf'; ctx.beginPath(); ctx.moveTo(x1, en.y); ctx.lineTo(x1 + wBox, en.y); ctx.stroke();
        const rewPct = (Math.abs(pTp - pEn) / pEn) * 100;
        const riskPct = (Math.abs(pEn - pSl) / pEn) * 100;
        const rr = riskPct > 0 ? (rewPct / riskPct).toFixed(2) : '0.00';
        ctx.font = '10.5px IBM Plex Mono, monospace';
        this._label(ctx, `${d.type === 'longpos' ? 'LONG' : 'SHORT'} R:R ${rr}`, x1 + 4, en.y - 4, '#e8e6df', 'left');
        this._label(ctx, `TP ${this._fmt(pTp)} (+${rewPct.toFixed(2)}%)`, x1 + 4, tp.y + (tp.y < en.y ? 12 : -4), COLORS.up, 'left');
        this._label(ctx, `SL ${this._fmt(pSl)} (-${riskPct.toFixed(2)}%)`, x1 + 4, sl.y + (sl.y > en.y ? -4 : 12), COLORS.down, 'left');
        ctx.restore();
      } else if (d.type === 'rect') {
        ctx.globalAlpha = 0.12; ctx.fillRect(Math.min(a[0].x, a[1].x), Math.min(a[0].y, a[1].y), Math.abs(a[1].x - a[0].x), Math.abs(a[1].y - a[0].y)); ctx.globalAlpha = 1;
        ctx.strokeRect(Math.min(a[0].x, a[1].x), Math.min(a[0].y, a[1].y), Math.abs(a[1].x - a[0].x), Math.abs(a[1].y - a[0].y));
      } else if (d.type === 'fib') {
        const p0 = d.points[0].price; const p1 = d.points[1].price; const xl = Math.min(a[0].x, a[1].x);
        ctx.font = '11px IBM Plex Mono, monospace';
        FIB.forEach((r) => {
          const price = p1 - (p1 - p0) * r; const y = this._y(price); if (y === null) return;
          ctx.globalAlpha = 0.85; ctx.beginPath(); ctx.moveTo(xl, y); ctx.lineTo(plotRight, y); ctx.stroke(); ctx.globalAlpha = 1;
          ctx.fillText(`${(r * 100).toFixed(1)}%  ${this._fmt(price)}`, xl + 4, y - 3);
        });
        ctx.setLineDash([4, 4]); ctx.beginPath(); ctx.moveTo(a[0].x, a[0].y); ctx.lineTo(a[1].x, a[1].y); ctx.stroke(); ctx.setLineDash([]);
      }
      if (selected) a.forEach((p) => this._handle(ctx, p.x, p.y));
    }
    _handle(ctx, x, y) { ctx.save(); ctx.fillStyle = '#121417'; ctx.lineWidth = 2; ctx.beginPath(); ctx.arc(x, y, 5, 0, Math.PI * 2); ctx.fill(); ctx.stroke(); ctx.restore(); }
    _paintMeasure(ctx, m) {
      const a = this._anchors(m); if (a.some((p) => p.x === null || p.y === null)) return;
      const dp = m.points[1].price - m.points[0].price; const pct = (dp / m.points[0].price) * 100;
      const bars = Math.round((m.points[1].time - m.points[0].time) / this.interval);
      const col = dp >= 0 ? COLORS.up : COLORS.down;
      ctx.save(); ctx.fillStyle = col; ctx.strokeStyle = col; ctx.globalAlpha = 0.15;
      ctx.fillRect(Math.min(a[0].x, a[1].x), Math.min(a[0].y, a[1].y), Math.abs(a[1].x - a[0].x), Math.abs(a[1].y - a[0].y)); ctx.globalAlpha = 1;
      ctx.font = '12px IBM Plex Mono, monospace'; const txt = `${dp >= 0 ? '+' : ''}${this._fmt(dp)} (${pct.toFixed(2)}%)  ${bars} bars`;
      ctx.fillStyle = '#121417'; ctx.fillRect(a[1].x + 6, a[1].y - 16, ctx.measureText(txt).width + 10, 20); ctx.fillStyle = col; ctx.fillText(txt, a[1].x + 11, a[1].y - 2);
      ctx.restore();
    }
    _label(ctx, text, x, y, color, align) {
      ctx.save(); const wd = ctx.measureText(text).width + 8; const lx = align === 'right' ? x - wd : x;
      ctx.globalAlpha = 0.82; ctx.fillStyle = '#121417'; ctx.fillRect(lx, y - 10, wd, 14);
      ctx.globalAlpha = 1; ctx.fillStyle = color; ctx.fillText(text, lx + 4, y + 1); ctx.restore();
    }
    _paintBot(ctx, plotRight) {
      const a = this._active(); if (!a || !a.ok) return;
      ctx.save(); ctx.font = '10.5px IBM Plex Mono, monospace';
      (a.levels || []).forEach((z) => {
        const y1 = this._y(z.high); const y2 = this._y(z.low); if (y1 === null || y2 === null) return;
        const c = z.kind === 'support' ? COLORS.support : COLORS.resistance;
        ctx.fillStyle = c; ctx.globalAlpha = 0.1; ctx.fillRect(0, Math.min(y1, y2), plotRight, Math.max(2, Math.abs(y2 - y1))); ctx.globalAlpha = 0.75;
        ctx.strokeStyle = c; ctx.setLineDash([6, 4]); ctx.beginPath(); ctx.moveTo(0, this._y(z.price)); ctx.lineTo(plotRight, this._y(z.price)); ctx.stroke(); ctx.setLineDash([]);
        ctx.globalAlpha = 1; this._label(ctx, `${z.kind === 'support' ? 'S' : 'R'} ${this._fmt(z.price)} ×${z.touches}`, 6, this._y(z.price) - 3, c, 'left');
      });
      (a.trendlines || []).forEach((t) => {
        const x1 = this._x(t.x1); const x2 = this._x(t.x2); const y1 = this._y(t.y1); const y2 = this._y(t.y2); if ([x1, x2, y1, y2].some((v) => v === null)) return;
        const c = t.kind === 'support' ? COLORS.support : COLORS.resistance; const k = (y2 - y1) / (x2 - x1 || 1);
        ctx.strokeStyle = c; ctx.lineWidth = 2; ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(plotRight, y2 + k * (plotRight - x2)); ctx.stroke();
        ctx.fillStyle = c; ctx.fillText(`${t.kind} trendline ×${t.touches}`, x1 + 4, y1 - 6);
      });
      const top = (a.patterns || []).slice().sort((p, q) => (q.breakout_confirmed - p.breakout_confirmed) || (q.confidence_pct - p.confidence_pct)).slice(0, 2);
      top.forEach((p, k) => {
        const c = p.direction === 'BULLISH' ? COLORS.support : COLORS.resistance;
        [['neckline', p.neckline, [2, 3]], ['target', p.target, [1, 4]]].forEach(([nm, price, dash]) => {
          const y = this._y(price); if (y === null) return;
          ctx.strokeStyle = c; ctx.lineWidth = 1.5; ctx.setLineDash(dash); ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(plotRight, y); ctx.stroke(); ctx.setLineDash([]);
          this._label(ctx, `${p.name} ${nm} ${this._fmt(price)}${nm === 'neckline' && p.breakout_confirmed ? ' ✓' : ''}`, plotRight - 6, y - 8 - k * 13, c, 'right');
        });
      });
      if (a.fib) {
        const xl = this._x(a.fib.from_time);
        ctx.strokeStyle = COLORS.bot; ctx.fillStyle = COLORS.bot; ctx.lineWidth = 1; ctx.globalAlpha = 0.6;
        (a.fib.levels || []).forEach((l) => {
          const y = this._y(l.price); if (y === null || xl === null) return;
          ctx.setLineDash([2, 4]); ctx.beginPath(); ctx.moveTo(Math.max(0, xl), y); ctx.lineTo(plotRight, y); ctx.stroke(); ctx.setLineDash([]);
          ctx.fillText(`${(l.ratio * 100).toFixed(1)}%`, plotRight - 40, y - 2);
        });
      }
      if (a.plan && a._entry === undefined) {
        [['plan entry', a.plan.entry, '#5aa9e6'], ['plan stop', a.plan.stop, COLORS.down], ['plan target', a.plan.target, COLORS.up]].forEach(([nm, price, c]) => {
          const y = this._y(price); if (y === null) return;
          ctx.globalAlpha = 0.9; ctx.strokeStyle = c; ctx.lineWidth = 1; ctx.setLineDash([8, 3]); ctx.beginPath(); ctx.moveTo(plotRight * 0.55, y); ctx.lineTo(plotRight, y); ctx.stroke(); ctx.setLineDash([]);
          ctx.fillStyle = c; ctx.fillText(`${nm} ${this._fmt(price)}`, plotRight * 0.55 + 4, y - 3);
        });
      }
      ctx.restore();
    }

    // ---------------- legend / crosshair
    _onCrosshair(p) {
      if (!p || !p.time) { this._updateLegend(this.candles[this.candles.length - 1]); return; }
      const bar = this.candles.find((c) => c.time === p.time); if (bar) this._updateLegend(bar);
    }
    _updateLegend(c) {
      if (!c || !this.legend) return;
      const up = c.close >= c.open; const chg = ((c.close - c.open) / c.open) * 100;
      this.legend.innerHTML = `<span>${this.symbol} · ${this.tf}</span> <span>O ${this._fmt(c.open)}</span> <span>H ${this._fmt(c.high)}</span> <span>L ${this._fmt(c.low)}</span> <span style="color:${up ? COLORS.up : COLORS.down}">C ${this._fmt(c.close)} (${chg >= 0 ? '+' : ''}${chg.toFixed(2)}%)</span>`;
    }
  }

  window.ProChart = ProChart;
  window.createCockpitChart = function (legacyCanvasId) {
    if (LS && document.getElementById('pc-chart')) return new ProChart({ containerId: 'pc-chart' });
    return null;
  };
})();
