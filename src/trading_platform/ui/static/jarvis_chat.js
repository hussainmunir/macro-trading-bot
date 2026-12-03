/* Jarvis: floating chat + voice assistant. Talks to /api/v1/jarvis/*.
   Voice uses the browser's Web Speech API (no keys): mic = speech-to-text, replies are spoken aloud.
   Hands-free mode keeps listening and reacts to anything that starts with "Jarvis". */
(function () {
  "use strict";
  const css = `
  #jv-fab{position:fixed;right:20px;bottom:20px;z-index:9998;width:56px;height:56px;border-radius:50%;border:1px solid var(--accent-cyan,#22d3ee);
    background:radial-gradient(circle at 35% 30%,#0e7490,#020617 70%);color:#67e8f9;font:600 13px var(--font-mono,monospace);cursor:pointer;
    box-shadow:0 0 18px rgba(34,211,238,.45)}
  #jv-fab.jv-live{animation:jvpulse 1.4s infinite}
  @keyframes jvpulse{0%,100%{box-shadow:0 0 10px rgba(34,211,238,.4)}50%{box-shadow:0 0 28px rgba(34,211,238,.9)}}
  #jv-panel{position:fixed;right:20px;bottom:88px;z-index:9999;width:min(430px,calc(100vw - 32px));height:min(620px,calc(100vh - 120px));
    display:none;flex-direction:column;background:var(--surface-1,#0b1220);color:var(--text-main,#e2e8f0);border:1px solid var(--border-color,#1e293b);
    border-radius:14px;box-shadow:0 20px 50px rgba(0,0,0,.5);overflow:hidden;font-size:13.5px}
  #jv-panel.open{display:flex}
  .jv-head{display:flex;align-items:center;gap:8px;padding:10px 12px;border-bottom:1px solid var(--border-color,#1e293b)}
  .jv-title{font:700 14px var(--font-mono,monospace);color:#67e8f9;letter-spacing:.12em;flex:1}
  .jv-btn{background:transparent;border:1px solid var(--border-color,#334155);color:inherit;border-radius:8px;padding:4px 8px;cursor:pointer;font-size:12px}
  .jv-btn.on{border-color:#22d3ee;color:#67e8f9}
  #jv-log{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:10px}
  .jv-msg{max-width:92%;padding:8px 11px;border-radius:10px;line-height:1.45;overflow-wrap:anywhere}
  .jv-user{align-self:flex-end;background:#164e63;color:#ecfeff}
  .jv-bot{align-self:flex-start;background:var(--surface-2,#111a2e);border:1px solid var(--border-color,#1e293b)}
  .jv-bot table{border-collapse:collapse;margin:6px 0;font-size:12px}
  .jv-bot td,.jv-bot th{border:1px solid var(--border-color,#334155);padding:2px 6px}
  .jv-bot ul{margin:4px 0 4px 18px;padding:0}
  .jv-steps{font:11px var(--font-mono,monospace);color:var(--text-muted,#94a3b8);margin-top:6px}
  .jv-act{margin-top:8px;padding:8px;border:1px dashed #f59e0b;border-radius:8px;background:rgba(245,158,11,.08)}
  .jv-act .jv-btn{margin-right:6px;margin-top:6px}
  .jv-ok{border-color:#10b981!important;color:#34d399}
  .jv-foot{display:flex;gap:6px;padding:10px;border-top:1px solid var(--border-color,#1e293b)}
  #jv-in{flex:1;resize:none;height:38px;background:var(--surface-2,#111a2e);color:inherit;border:1px solid var(--border-color,#334155);border-radius:8px;padding:8px}
  .jv-chips{display:flex;flex-wrap:wrap;gap:6px;padding:0 12px 8px}
  .jv-chip{font-size:11.5px;padding:3px 8px;border-radius:12px;border:1px solid var(--border-color,#334155);cursor:pointer;background:transparent;color:var(--text-muted,#94a3b8)}
  .jv-mic.rec{background:#7f1d1d;border-color:#ef4444}
  .jv-typing{color:var(--text-muted,#94a3b8);font-style:italic}`;
  const st = document.createElement("style"); st.textContent = css; document.head.appendChild(st);

  const fab = el("button", { id: "jv-fab", title: "Jarvis (Ctrl+J)" }, "JARVIS");
  const panel = el("div", { id: "jv-panel" });
  panel.innerHTML = `
    <div class="jv-head"><span class="jv-title">J.A.R.V.I.S.</span>
      <button class="jv-btn" id="jv-voice" title="Speak replies aloud">🔊</button>
      <button class="jv-btn" id="jv-hands" title="Hands-free: say 'Jarvis ...'">Hands-free</button>
      <button class="jv-btn" id="jv-new" title="New conversation">New</button>
      <button class="jv-btn" id="jv-x">✕</button></div>
    <div id="jv-log"></div>
    <div class="jv-chips">
      <button class="jv-chip">Scan the markets and suggest the best trade</button>
      <button class="jv-chip">How are my open positions doing?</button>
      <button class="jv-chip">Why did we lose money today?</button>
      <button class="jv-chip">Analyse gold</button></div>
    <div class="jv-foot"><textarea id="jv-in" placeholder="Ask Jarvis… (Enter to send)"></textarea>
      <button class="jv-btn jv-mic" id="jv-mic" title="Talk">🎤</button>
      <button class="jv-btn" id="jv-send">Send</button></div>`;
  document.body.append(fab, panel);
  const $ = (id) => document.getElementById(id);
  const log = $("jv-log"), input = $("jv-in");
  const S = { speak: load("jv_speak", true), hands: false, busy: false, session: "web-" + Math.random().toString(36).slice(2, 8) };
  $("jv-voice").classList.toggle("on", S.speak);

  function el(tag, attrs, text) { const e = document.createElement(tag); Object.assign(e, attrs || {}); if (text) e.textContent = text; return e; }
  function load(k, d) { try { const v = localStorage.getItem(k); return v === null ? d : v === "1"; } catch (_) { return d; } }
  function save(k, v) { try { localStorage.setItem(k, v ? "1" : "0"); } catch (_) { } }
  function esc(s) { return String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }

  // Small markdown: tables, bullets, bold, code, line breaks.
  function md(text) {
    const lines = esc(text).split("\n"); const out = []; let i = 0;
    while (i < lines.length) {
      const l = lines[i];
      if (/^\s*\|.*\|\s*$/.test(l)) {
        const rows = []; while (i < lines.length && /^\s*\|.*\|\s*$/.test(lines[i])) rows.push(lines[i++]);
        const cells = (r) => r.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
        const body = rows.filter((r) => !/^\s*\|[\s:-|]+\|\s*$/.test(r));
        out.push("<table>" + body.map((r, k) => "<tr>" + cells(r).map((c) => (k ? "<td>" : "<th>") + inline(c) + (k ? "</td>" : "</th>")).join("") + "</tr>").join("") + "</table>");
        continue;
      }
      if (/^\s*[-*•]\s+/.test(l)) {
        const items = []; while (i < lines.length && /^\s*[-*•]\s+/.test(lines[i])) items.push(lines[i++].replace(/^\s*[-*•]\s+/, ""));
        out.push("<ul>" + items.map((x) => "<li>" + inline(x) + "</li>").join("") + "</ul>"); continue;
      }
      out.push(l.trim() ? inline(l.replace(/^#+\s*/, "")) + "<br>" : "<br>"); i++;
    }
    return out.join("");
  }
  function inline(s) { return s.replace(/\*\*(.+?)\*\*/g, "<b>$1</b>").replace(/`([^`]+)`/g, "<code>$1</code>"); }

  function add(role, html) { const m = el("div", { className: "jv-msg " + (role === "user" ? "jv-user" : "jv-bot") }); m.innerHTML = html; log.appendChild(m); log.scrollTop = log.scrollHeight; return m; }

  // --- voice out ---
  function say(text) {
    if (!S.speak || !("speechSynthesis" in window) || !text) return;
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    const voices = speechSynthesis.getVoices();
    u.voice = voices.find((v) => /en-GB/i.test(v.lang) && /male|daniel|george|ryan/i.test(v.name)) || voices.find((v) => /en-GB/i.test(v.lang)) || voices.find((v) => /^en/i.test(v.lang)) || null;
    u.rate = 1.03; u.pitch = 0.95;
    if (rec && S.hands) { u.onstart = () => { try { rec.stop(); } catch (_) { } }; u.onend = () => startRec(); }
    speechSynthesis.speak(u);
  }

  // --- voice in ---
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null, recording = false;
  if (SR) {
    rec = new SR(); rec.lang = "en-US"; rec.interimResults = true; rec.continuous = false;
    rec.onresult = (e) => {
      let txt = ""; let final = false;
      for (const r of e.results) { txt += r[0].transcript; final = final || r.isFinal; }
      input.value = txt;
      if (final) {
        if (S.hands) { const m = txt.match(/\bjarvis\b[\s,]*(.*)/i); if (m && m[1].trim()) { openPanel(); send(m[1].trim()); } else if (m) { openPanel(); say("Yes?"); } input.value = ""; }
        else send(txt);
      }
    };
    rec.onend = () => { recording = false; $("jv-mic").classList.remove("rec"); fab.classList.toggle("jv-live", S.hands); if (S.hands && !S.busy && !speechSynthesis.speaking) setTimeout(startRec, 300); };
    rec.onerror = (e) => { if (e.error === "not-allowed") { S.hands = false; $("jv-hands").classList.remove("on"); add("bot", "Microphone permission was denied."); } };
  } else { $("jv-mic").title = "Voice input needs Chrome or Edge"; $("jv-hands").disabled = true; }
  function startRec() { if (!rec || recording) return; try { rec.start(); recording = true; $("jv-mic").classList.add("rec"); } catch (_) { } }

  // --- chat ---
  async function api(path, body) {
    const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (!r.ok) throw new Error("HTTP " + r.status); return r.json();
  }
  async function send(text) {
    text = (text || input.value).trim(); if (!text || S.busy) return;
    input.value = ""; add("user", esc(text)); S.busy = true;
    const wait = add("bot", '<span class="jv-typing">Working on it…</span>');
    try {
      const res = await api("/api/v1/jarvis/chat", { message: text, session_id: S.session });
      let html = md(res.reply || "");
      if (res.steps && res.steps.length) html += `<div class="jv-steps">used: ${res.steps.map((s) => esc(s.tool) + (s.ok ? "" : " ✗")).join(" → ")} · ${esc(res.model || "")}</div>`;
      wait.innerHTML = html;
      (res.pending_actions || []).forEach((a) => wait.appendChild(actionCard(a)));
      say(res.speak);
    } catch (e) { wait.innerHTML = "Jarvis is unreachable: " + esc(e.message); }
    S.busy = false; log.scrollTop = log.scrollHeight;
  }
  function actionCard(a) {
    const c = el("div", { className: "jv-act" });
    c.innerHTML = `<b>Needs your OK:</b> ${esc(a.summary)}<br>`;
    const ok = el("button", { className: "jv-btn jv-ok" }, "Confirm"), no = el("button", { className: "jv-btn" }, "Cancel");
    ok.onclick = async () => {
      ok.disabled = no.disabled = true;
      try { const r = await api("/api/v1/jarvis/confirm", { action_id: a.id });
        const msg = r.ok ? "Done: " + JSON.stringify(r.result).slice(0, 300) : "Failed: " + (r.error || "unknown");
        c.innerHTML += `<div class="jv-steps">${esc(msg)}</div>`; say(r.ok ? "Done." : "That failed.");
      } catch (e) { c.innerHTML += `<div class="jv-steps">${esc(e.message)}</div>`; }
    };
    no.onclick = async () => { ok.disabled = no.disabled = true; await api("/api/v1/jarvis/cancel", { action_id: a.id }).catch(() => { }); c.innerHTML += '<div class="jv-steps">Cancelled.</div>'; };
    c.append(ok, no); return c;
  }

  function openPanel() { panel.classList.add("open"); input.focus(); if (!log.children.length) add("bot", "Good day. I can analyse markets, suggest trades, review your positions and losses, or pause the bot. Type or press 🎤 to talk."); }
  fab.onclick = () => panel.classList.contains("open") ? panel.classList.remove("open") : openPanel();
  $("jv-x").onclick = () => panel.classList.remove("open");
  $("jv-send").onclick = () => send();
  $("jv-mic").onclick = () => { if (recording) { rec.stop(); } else startRec(); };
  $("jv-voice").onclick = () => { S.speak = !S.speak; save("jv_speak", S.speak); $("jv-voice").classList.toggle("on", S.speak); if (!S.speak) speechSynthesis.cancel(); };
  $("jv-hands").onclick = () => { S.hands = !S.hands; $("jv-hands").classList.toggle("on", S.hands); fab.classList.toggle("jv-live", S.hands); if (S.hands) { startRec(); say("Hands-free on. Say Jarvis, then your question."); } else if (rec) rec.stop(); };
  $("jv-new").onclick = async () => { await api("/api/v1/jarvis/reset?session_id=" + S.session, {}).catch(() => { }); log.innerHTML = ""; openPanel(); };
  panel.querySelectorAll(".jv-chip").forEach((b) => (b.onclick = () => send(b.textContent)));
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } });
  document.addEventListener("keydown", (e) => { if (e.ctrlKey && e.key.toLowerCase() === "j") { e.preventDefault(); fab.onclick(); } });
  if ("speechSynthesis" in window) speechSynthesis.onvoiceschanged = () => { };
})();
