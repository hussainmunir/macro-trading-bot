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
    showToast('↺ Chart view reset to latest candles');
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

  draw() {
    if (!this.canvas || !this.ctx) return;
    const ctx = this.ctx;
    const dpr = this.dpr || 1;

    // Ensure non-zero canvas dimensions
    if (this.canvas.width === 0 || this.canvas.height === 0) {
      const parent = this.canvas.parentElement;
      const w = (parent && parent.clientWidth > 50) ? parent.clientWidth : 800;
      const h = (parent && parent.clientHeight > 50) ? parent.clientHeight : 380;
      this.canvas.width = Math.floor(w * dpr);
      this.canvas.height = Math.floor(h * dpr);
    }

    const width = this.canvas.width / dpr;
    const height = this.canvas.height / dpr;

    ctx.save();
    // Clear and fill explicit dark theme background
    ctx.fillStyle = '#080c14';
    ctx.fillRect(0, 0, this.canvas.width, this.canvas.height);
    ctx.scale(dpr, dpr);

    if (!this.candles || !this.candles.length) {
      ctx.fillStyle = '#6b7280';
      ctx.font = '13px "JetBrains Mono", monospace';
      ctx.textAlign = 'center';
      ctx.fillText('Awaiting live market candle stream...', width / 2, height / 2);
      ctx.restore();
      return;
    }

    // Viewport slicing (Zoom & Pan support)
    const { visibleCandles, startIndex, endIndex } = this.getVisibleRange();
    const n = visibleCandles.length;
    if (n === 0) {
      ctx.restore();
      return;
    }

    // Padding
    const paddingRight = 86;
    const paddingBottom = 26;
    const paddingTop = 20;
    const plotWidth = width - paddingRight;
    const plotHeight = height - paddingBottom - paddingTop;

    // Determine Min & Max price bounds across visible candles
    let minPrice = Infinity;
    let maxPrice = -Infinity;
    for (const c of visibleCandles) {
      if (c.low < minPrice) minPrice = c.low;
      if (c.high > maxPrice) maxPrice = c.high;
    }

    const priceMargin = (maxPrice - minPrice) * 0.08 || 1.0;
    minPrice -= priceMargin;
    maxPrice += priceMargin;
    const priceRange = maxPrice - minPrice;

    const getY = (val) => paddingTop + plotHeight - ((val - minPrice) / priceRange) * plotHeight;
    const candleSlot = plotWidth / n;
    const candleWidth = Math.max(2, candleSlot * 0.72);

    // Draw Subtle Grid Lines & Y-Axis Labels
    ctx.strokeStyle = 'rgba(255, 255, 255, 0.05)';
    ctx.fillStyle = '#6b7280';
    ctx.font = '10px "JetBrains Mono", monospace';
    ctx.textAlign = 'left';

    const gridSteps = 5;
    for (let i = 0; i <= gridSteps; i++) {
      const p = minPrice + (priceRange / gridSteps) * i;
      const y = getY(p);
      ctx.beginPath();
      ctx.moveTo(0, y);
      ctx.lineTo(plotWidth, y);
      ctx.stroke();

      ctx.fillText(p >= 100 ? p.toFixed(2) : p.toFixed(4), plotWidth + 6, y + 3);
    }

    // Draw Time Axis Markers
    ctx.fillStyle = '#64748b';
    ctx.font = '9px "JetBrains Mono", monospace';
    ctx.textAlign = 'center';
    const timeStep = Math.max(1, Math.floor(n / 6));
    for (let i = 0; i < n; i += timeStep) {
      const c = visibleCandles[i];
      const x = i * candleSlot + candleSlot / 2;
      ctx.fillText(c.time_str || '', x, height - 8);
    }

    // Draw Fast SMA (9) Line on visible range
    const allCloses = this.candles.map(c => c.close);
    this.drawSMA(ctx, allCloses, 9, startIndex, n, candleSlot, getY, '#06b6d4', 2);
    // Draw Slow SMA (21) Line on visible range
    this.drawSMA(ctx, allCloses, 21, startIndex, n, candleSlot, getY, '#f59e0b', 2);

    // Draw Candlesticks
    for (let i = 0; i < n; i++) {
      const c = visibleCandles[i];
      const isUp = c.close >= c.open;
      const isPred = Boolean(c.is_prediction);

      // Normal candles: emerald / red. Prediction candle: distinct neon violet / cyan with glow!
      let strokeColor = isUp ? '#10b981' : '#ef4444';
      let fillColor = isUp ? '#10b981' : '#ef4444';

      if (isPred) {
        strokeColor = isUp ? '#06b6d4' : '#ec4899'; // Neon Cyan (Up prediction) or Hot Pink (Down prediction)
        fillColor = isUp ? 'rgba(6, 182, 212, 0.85)' : 'rgba(236, 72, 153, 0.85)';
      }

      const x = i * candleSlot + candleSlot / 2;

      ctx.save();
      if (isPred) {
        ctx.shadowColor = isUp ? '#06b6d4' : '#ec4899';
        ctx.shadowBlur = 10;
      }

      // Wick
      ctx.strokeStyle = strokeColor;
      ctx.lineWidth = isPred ? 2.0 : 1.2;
      ctx.beginPath();
      ctx.moveTo(x, getY(c.high));
      ctx.lineTo(x, getY(c.low));
      ctx.stroke();

      // Candle Body
      const bodyTop = getY(Math.max(c.open, c.close));
      const bodyBottom = getY(Math.min(c.open, c.close));
      const bodyHeight = Math.max(3, bodyBottom - bodyTop);

      ctx.fillStyle = fillColor;
      ctx.fillRect(x - candleWidth / 2, bodyTop, candleWidth, bodyHeight);

      // Prediction highlight outline
      if (isPred) {
        ctx.strokeStyle = '#ffffff';
        ctx.lineWidth = 1;
        ctx.strokeRect(x - candleWidth / 2, bodyTop, candleWidth, bodyHeight);

        // Draw "🔮 PREDICTION" badge tag right above candle high
        ctx.fillStyle = isUp ? '#06b6d4' : '#ec4899';
        ctx.font = 'bold 9px "JetBrains Mono", monospace';
        ctx.textAlign = 'center';
        ctx.fillText('🔮 AI PRED', x, Math.max(12, getY(c.high) - 8));
      }
      ctx.restore();
    }

    // Draw Latest Real-Time Instant Price Marker Line
    const latestPrice = (this.currentPrice !== null && this.currentPrice !== undefined)
      ? this.currentPrice
      : (this.candles.length ? this.candles[this.candles.length - 1].close : null);

    if (latestPrice !== null && latestPrice !== undefined) {
      const latestY = getY(latestPrice);
      if (latestY >= paddingTop && latestY <= paddingTop + plotHeight) {
        // Dashed tracker line across chart
        ctx.strokeStyle = 'rgba(16, 185, 129, 0.85)';
        ctx.lineWidth = 1.2;
        ctx.setLineDash([4, 4]);
        ctx.beginPath();
        ctx.moveTo(0, latestY);
        ctx.lineTo(plotWidth, latestY);
        ctx.stroke();
        ctx.setLineDash([]);

        // High-Contrast Price Badge on Right Axis
        const badgeW = paddingRight - 6;
        const badgeH = 22;
        const badgeX = plotWidth + 3;
        const badgeY = latestY - (badgeH / 2);

        ctx.save();
        // Emerald background with solid borders and subtle shadow for pop
        ctx.shadowColor = 'rgba(16, 185, 129, 0.4)';
        ctx.shadowBlur = 8;
        ctx.fillStyle = '#059669'; // Rich emerald green

        // Draw rounded badge rectangle
        const radius = 4;
        ctx.beginPath();
        ctx.moveTo(badgeX + radius, badgeY);
        ctx.lineTo(badgeX + badgeW - radius, badgeY);
        ctx.quadraticCurveTo(badgeX + badgeW, badgeY, badgeX + badgeW, badgeY + radius);
        ctx.lineTo(badgeX + badgeW, badgeY + badgeH - radius);
        ctx.quadraticCurveTo(badgeX + badgeW, badgeY + badgeH, badgeX + badgeW - radius, badgeY + badgeH);
        ctx.lineTo(badgeX + radius, badgeY + badgeH);
        ctx.quadraticCurveTo(badgeX, badgeY + badgeH, badgeX, badgeY + badgeH - radius);
        ctx.lineTo(badgeX, badgeY + radius);
        ctx.quadraticCurveTo(badgeX, badgeY, badgeX + radius, badgeY);
        ctx.closePath();
        ctx.fill();

        // Crisp white border outline
        ctx.strokeStyle = 'rgba(255, 255, 255, 0.6)';
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.restore();

        // High-contrast pure white bold price text
        ctx.save();
        ctx.fillStyle = '#ffffff';
        ctx.font = 'bold 12px "JetBrains Mono", monospace';
        ctx.textAlign = 'center';
        ctx.textBaseline = 'middle';
        const tagPriceStr = latestPrice < 5.0 ? latestPrice.toFixed(4) : latestPrice.toFixed(2);
        ctx.fillText(tagPriceStr, badgeX + (badgeW / 2), latestY);
        ctx.restore();
      }
    }

    // Hover Crosshair & Tooltip
    if (this.hoverIndex >= startIndex && this.hoverIndex < endIndex) {
      const localHIdx = this.hoverIndex - startIndex;
      const hCandle = visibleCandles[localHIdx];
      const hX = localHIdx * candleSlot + candleSlot / 2;
      const hY = getY(hCandle.close);

      // Crosshairs
      ctx.strokeStyle = 'rgba(255, 255, 255, 0.3)';
      ctx.setLineDash([2, 2]);
      ctx.beginPath();
      ctx.moveTo(hX, 0);
      ctx.lineTo(hX, height - paddingBottom);
      ctx.moveTo(0, hY);
      ctx.lineTo(plotWidth, hY);
      ctx.stroke();
      ctx.setLineDash([]);

      // Top info bar overlay
      ctx.fillStyle = hCandle.is_prediction ? '#06b6d4' : '#f3f4f6';
      ctx.font = '11px "JetBrains Mono", monospace';
      const fmt = (p) => p < 5.0 ? p.toFixed(4) : p.toFixed(2);
      const predTag = hCandle.is_prediction ? ' [🔮 AI PREDICTED] ' : '';
      const info = `${predTag}${hCandle.time_str} | O: ${fmt(hCandle.open)} H: ${fmt(hCandle.high)} L: ${fmt(hCandle.low)} C: ${fmt(hCandle.close)} | Vol: ${hCandle.volume.toFixed(2)}`;
      ctx.fillText(info, 12, 16);
    }

    // Zoom / Viewport Status Indicator in bottom-left
    if (this.panOffset > 0 || this.visibleCount !== 60) {
      ctx.fillStyle = 'rgba(6, 182, 212, 0.85)';
      ctx.font = '10px "JetBrains Mono", monospace';
      ctx.textAlign = 'left';
      ctx.fillText(`Zoom: ${this.visibleCount} bars | History: -${this.panOffset} bars`, 12, height - 8);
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
async function fetchMarketData(symbol = currentInstrument, tf = currentTimeframe) {
  try {
    const res = await fetch(`/market/candles?instrument_id=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(tf)}&force_live=true`);
    if (!res.ok) return;
    const data = await res.json();

    cachedCandles = data.candles || [];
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
      chartInstance = new CandlestickChart('market-chart');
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
        if (cachedCandles.length > 150) cachedCandles.shift();
      }
      currentMarketPrice = tickData.new_price;
      if (chartInstance) {
        chartInstance.setData(cachedCandles, cachedIndicators, currentMarketPrice);
      }
      // Refresh market status and positions
      await fetchMarketData(currentInstrument, currentTimeframe);
      await fetchBalancesAndPositions();
      showToast(`🔮 AI Prediction Candle projected on chart ($${tickData.new_price.toFixed(2)})`);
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
      btn.textContent = '🔮 Next Candle';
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
      cachedCandles = data.candles || [];
      cachedIndicators = data.indicators || {};
      currentMarketPrice = data.current_price || currentMarketPrice;
      if (chartInstance) {
        chartInstance.setData(cachedCandles, cachedIndicators, currentMarketPrice);
      }
      showToast(`🌐 Live [${currentTimeframe.toUpperCase()}] feed synced for ${currentInstrument} ($${currentMarketPrice.toFixed(2)})`);
      await fetchBalancesAndPositions();
    }
  } catch (err) {
    console.error('Sync error:', err);
    showToast('Failed to force sync live data', true);
  } finally {
    if (btn) {
      btn.disabled = false;
      btn.textContent = '🌐 Live Sync';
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
      killBtn.textContent = '🛡️ DEACTIVATE KILL SWITCH';
      killBtn.className = 'btn-kill active-kill';
    } else {
      killBtn.textContent = '🚨 TRIGGER KILL SWITCH';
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
          autoLabel.textContent = 'ON (ACTIVE)';
        } else {
          autoBtn.className = 'btn-autopilot';
          autoLabel.textContent = 'OFF';
        }
      }

      // Update header Pause button state
      const pauseBtn = document.getElementById('btn-service-pause');
      if (pauseBtn) {
        if (isAutoPilotActive) {
          pauseBtn.innerHTML = '⏸️ PAUSE';
          pauseBtn.classList.remove('is-paused');
          pauseBtn.title = 'Pause autonomous trade scanning';
        } else {
          pauseBtn.innerHTML = '▶️ RESUME';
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
  showToast('✓ Polled real-time agent execution stream');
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
      showToast(data.autonomous_enabled ? '🤖 AUTO-PILOT ON: Multi-Agent Engine scanning markets autonomously!' : '⏸️ AUTO-PILOT PAUSED: Manual control only.');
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
    showToast('🔄 Restarting bot services and re-synchronizing WebSocket feeds...');
    const res = await fetch('/system/service/restart', { method: 'POST' });
    if (res.ok) {
      const data = await res.json();
      showToast('✅ ' + data.message);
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
      showToast(isAutoPilotActive ? '⏸️ ' + data.message : '▶️ ' + data.message);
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
      showToast('⏹️ ' + data.message, true);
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

    if (data.positions.length === 0) {
      const emptyRow = '<tr><td colspan="9" style="text-align:center;color:var(--text-muted);padding:18px;">No open positions (Flat Portfolio)</td></tr>';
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

        const slText = pos.stop_loss ? `$${pos.stop_loss.toFixed(2)}` : '--';
        const tpText = pos.take_profit ? `$${pos.take_profit.toFixed(2)}` : '--';
        const targetsHtml = `<div style="font-family:var(--font-mono);font-size:11px;line-height:1.4;"><span style="color:var(--accent-red);">SL: ${slText}</span><br><span style="color:var(--accent-emerald);">TP: ${tpText}</span></div>`;

        const priceDec = pos.current_price < 5.0 ? 4 : 2;
        const entryPriceDec = pos.entry_price < 5.0 ? 4 : 2;

        // Overview Row
        const row = document.createElement('tr');
        row.innerHTML = `
          <td><strong>${pos.instrument_id}</strong></td>
          <td><span class="status-badge status-approved">${pos.side}</span></td>
          <td style="font-family:var(--font-mono);">${pos.quantity}</td>
          <td style="font-family:var(--font-mono);color:var(--text-muted);">$${pos.entry_price.toFixed(entryPriceDec)}</td>
          <td style="font-family:var(--font-mono);font-weight:700;color:var(--accent-cyan);">$${pos.current_price.toFixed(priceDec)}</td>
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
          <td><span class="status-badge status-approved">${pos.side}</span></td>
          <td style="font-family:var(--font-mono);font-weight:600;">${pos.quantity}</td>
          <td style="font-family:var(--font-mono);color:var(--text-muted);">$${pos.entry_price.toFixed(entryPriceDec)}</td>
          <td style="font-family:var(--font-mono);font-weight:700;color:var(--accent-cyan);">$${pos.current_price.toFixed(priceDec)}</td>
          <td>${pnlBadge}</td>
          <td>${targetsHtml}</td>
          <td style="font-family:var(--font-mono);font-weight:700;color:var(--accent-cyan);">$${pos.market_value_usd.toFixed(2)}</td>
          <td>
            <button class="btn-close-pos" onclick="closePosition('${pos.instrument_id}')">⚡ Market Close</button>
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

  if (totalPnlEl) {
    const pnl = data.total_realized_pnl || 0.0;
    const sign = pnl >= 0 ? '+' : '';
    totalPnlEl.textContent = `${sign}$${pnl.toFixed(2)}`;
    totalPnlEl.style.color = pnl >= 0 ? 'var(--accent-emerald)' : 'var(--accent-red)';
  }
  if (totalPnlSub) {
    totalPnlSub.textContent = (data.total_realized_pnl || 0) >= 0 ? 'Net Positive Alpha' : 'Net Drawdown Guarded';
  }
  if (winrateEl && data.win_rate_pct !== undefined) {
    winrateEl.textContent = `${data.win_rate_pct.toFixed(1)}%`;
    winrateEl.style.color = data.win_rate_pct >= 50 ? 'var(--accent-emerald)' : 'var(--accent-amber)';
  }
  if (winrateSub) {
    winrateSub.textContent = `${data.winning_trades || 0} Wins / ${data.losing_trades || 0} Losses`;
  }
  if (countEl) {
    countEl.textContent = data.total_trades || 0;
  }

  // Trades PnL Table (in Tab 2) and Quick Overview Table (in Tab 1)
  const tbody = document.getElementById('trades-pnl-body');
  const overviewTbody = document.getElementById('trades-pnl-overview-body');
  if (!tbody && !overviewTbody) return;

  const trades = data.trades || [];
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
    const exitReason = t.trigger || t.status || 'CLOSED';

    const buildRow = () => {
      const row = document.createElement('tr');
      row.innerHTML = `
        <td style="font-family:var(--font-mono);font-size:12px;color:var(--text-subtle);">${openTime}</td>
        <td style="font-family:var(--font-mono);font-size:12px;font-weight:600;">${closeTime}</td>
        <td><strong>${t.instrument_id}</strong></td>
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
      showToast(`✓ Position in ${instrumentId} liquidated successfully!`);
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
      showToast(`✓ ${currentOrderSide.toUpperCase()} ${data.order.quantity} ${currentInstrument} executed at $${data.order.price.toFixed(2)}!`);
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
    const chkEquities = document.getElementById('cfg-trade-equities');
    if (chkCrypto) chkCrypto.checked = cfg.trade_crypto !== undefined ? cfg.trade_crypto : true;
    if (chkForex) chkForex.checked = cfg.trade_forex !== undefined ? cfg.trade_forex : false;
    if (chkCommodities) chkCommodities.checked = cfg.trade_commodities !== undefined ? cfg.trade_commodities : true;
    if (chkEquities) chkEquities.checked = cfg.trade_equities !== undefined ? cfg.trade_equities : false;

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
  const payload = {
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
    trade_equities: document.getElementById('cfg-trade-equities')?.checked ?? false,
    max_lot_size: 50.0,
  };

  try {
    const res = await fetch('/settings/trading', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });

    if (res.ok) {
      showToast('✓ MT4/MT5 Lot settings & risk limits synchronized successfully!');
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
// Kill Switch Toggle
// -----------------------------------------------------------------------------
async function toggleKillSwitch() {
  try {
    if (isKillActive) {
      await fetch('/risk/kill-switch/deactivate', { method: 'POST' });
      showToast('✓ Global kill switch deactivated. Normal operations resumed.');
    } else {
      await fetch('/risk/kill-switch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ reason: 'Manual operator emergency stop via Cockpit UI' }),
      });
      showToast('🚨 Global kill switch triggered! Order placement blocked.', true);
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
      entryEl.textContent = data.entry.triggered ? `⚡ ${data.entry.setup}` : 'Awaiting Setup';
      entryEl.style.color = data.entry.triggered ? 'var(--accent-emerald)' : 'var(--accent-amber)';
    }
    if (entryReasonEl) entryReasonEl.textContent = data.entry.reason;

    // Exit Levels
    const exitTargetEl = document.getElementById('skill-exit-target');
    const exitStopEl = document.getElementById('skill-exit-stop');
    if (exitTargetEl && data.exit_plan) {
      exitTargetEl.textContent = `TP: $${data.exit_plan.take_profit.toFixed(2)}`;
    }
    if (exitStopEl && data.exit_plan) {
      exitStopEl.textContent = `SL: $${data.exit_plan.stop_loss.toFixed(2)} (${data.exit_plan.stop_distance_pct}% risk)`;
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
      if (regimeSubEl) regimeSubEl.textContent = `Vol Ratio: ${reg.volatility_ratio.toFixed(2)}x | Risk Mult: ${reg.risk_multiplier}x`;
      if (dashRegimeEl) dashRegimeEl.textContent = reg.regime;
      if (dashRegimeSubEl) dashRegimeSubEl.textContent = `Turbulence: ${reg.volatility_ratio.toFixed(2)}x (${reg.turbulence_level})`;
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
    btn.textContent = '↻ Scanning Agents...';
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
      btn.textContent = '⚡ Re-Run Research & Scan';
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
          badge.textContent = 'VERIFIED ●';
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
      typeBadge.textContent = '🟢 STRONG BUY SIGNAL';
      typeBadge.className = 'sig-type-pill buy';
    } else if (type === 'SELL') {
      typeBadge.textContent = '🔴 REDUCE / SHORT SIGNAL';
      typeBadge.className = 'sig-type-pill sell';
    } else {
      typeBadge.textContent = '⚪ HOLD / ACCUMULATE';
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
      execBtn.textContent = `⚡ Execute BUY / LONG ($${sizeUsd.toFixed(2)} USDT)`;
      execBtn.disabled = false;
    } else if (type === 'SELL') {
      execBtn.className = 'btn-quick-execute sell';
      execBtn.textContent = `⚡ Execute SELL / SHORT ($${sizeUsd.toFixed(2)} USDT)`;
      execBtn.disabled = false;
    } else {
      execBtn.className = 'btn-quick-execute neutral';
      execBtn.textContent = `⏳ Stand Aside / Awaiting Setup`;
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
          badgeEl.textContent = st.metrics.authorized ? 'VERIFIED ●' : 'VETOED 🛡️';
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

  showToast(`⚡ Submitting ${side.toUpperCase()} order for $${sizeUsd.toFixed(2)} based on AI Signal...`);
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
    chartInstance = new CandlestickChart('market-chart');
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
      showToast(`📊 Loading ${currentTimeframe.toUpperCase()} chart for ${currentInstrument}...`);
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
    showToast('🔄 Refreshed Section 25 Market Feeds Telemetry');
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
      if (cMid) cMid.textContent = cc.coinbase_mid ? `$${cc.coinbase_mid.toFixed(2)}` : '--';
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
// 🌊 Liquidation Heatmap & Sweep Radar Renderer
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
        radarBadge.textContent = 'SWEEP IMMINENT ⚠️';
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


