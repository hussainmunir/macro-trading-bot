let isKillActive = false;

async function fetchStatus() {
  try {
    const res = await fetch('/system/status');
    if (!res.ok) return;
    const data = await res.json();
    
    document.getElementById('env-display').textContent = data.environment;
    document.getElementById('mode-display').textContent = data.trading_mode.toUpperCase();
    
    const killBtn = document.getElementById('kill-btn');
    isKillActive = data.kill_switch_active;
    
    if (isKillActive) {
      killBtn.textContent = '🛡️ DEACTIVATE KILL SWITCH';
      killBtn.className = 'btn-kill active-kill';
      document.getElementById('kill-status-text').textContent = 'ACTIVATED: ' + (data.kill_switch_reason || 'HALTED');
      document.getElementById('kill-status-text').style.color = '#ef4444';
    } else {
      killBtn.textContent = '🚨 TRIGGER KILL SWITCH';
      killBtn.className = 'btn-kill';
      document.getElementById('kill-status-text').textContent = 'Normal Operations';
      document.getElementById('kill-status-text').style.color = '#10b981';
    }
  } catch (err) {
    console.error('Failed to fetch status:', err);
  }
}

async function fetchBalancesAndPositions() {
  try {
    const [balRes, posRes] = await Promise.all([
      fetch('/balances'),
      fetch('/positions')
    ]);
    
    if (balRes.ok) {
      const bal = await balRes.json();
      document.getElementById('cash-display').textContent = `$${(bal.USDT || 1000).toFixed(2)}`;
    }
    
    if (posRes.ok) {
      const pos = await posRes.json();
      const posTable = document.getElementById('positions-body');
      posTable.innerHTML = '';
      
      const entries = Object.entries(pos);
      if (entries.length === 0) {
        posTable.innerHTML = '<tr><td colspan="4" style="text-align:center;color:var(--text-muted);">No open positions (Flat)</td></tr>';
      } else {
        entries.forEach(([symbol, qty]) => {
          const row = document.createElement('tr');
          row.innerHTML = `
            <td><strong>${symbol}</strong></td>
            <td><span class="status-badge status-approved">LONG</span></td>
            <td>${qty}</td>
            <td>$${(qty * 65000).toFixed(2)}</td>
          `;
          posTable.appendChild(row);
        });
      }
    }
  } catch (err) {
    console.error('Failed to fetch balances/positions:', err);
  }
}

async function toggleKillSwitch() {
  try {
    if (isKillActive) {
      await fetch('/risk/kill-switch/deactivate', { method: 'POST' });
    } else {
      await fetch('/risk/kill-switch', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ reason: 'Manual operator emergency stop via GUI' })
      });
    }
    await fetchStatus();
  } catch (err) {
    console.error('Failed to toggle kill switch:', err);
  }
}

function setupNavigation() {
  const tabs = document.querySelectorAll('.nav-link');
  tabs.forEach(tab => {
    tab.addEventListener('click', () => {
      tabs.forEach(t => t.classList.remove('active'));
      document.querySelectorAll('.tab-content').forEach(c => c.classList.remove('active'));
      
      tab.classList.add('active');
      const targetId = tab.getAttribute('data-target');
      document.getElementById(targetId).classList.add('active');
    });
  });
}

function updateClock() {
  const now = new Date();
  document.getElementById('clock-display').textContent = now.toUTCString().slice(17, 25) + ' UTC';
}

document.addEventListener('DOMContentLoaded', () => {
  setupNavigation();
  fetchStatus();
  fetchBalancesAndPositions();
  
  document.getElementById('kill-btn').addEventListener('click', toggleKillSwitch);
  
  setInterval(updateClock, 1000);
  setInterval(fetchStatus, 3000);
  setInterval(fetchBalancesAndPositions, 5000);
});
