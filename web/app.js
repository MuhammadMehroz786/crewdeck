// Crewdeck: a studio floor of Claude agents. No names or text are ever placed inside scripts or handlers.
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const SAFE = /^[a-z0-9-]{1,30}$/, UUID = /^[0-9a-f-]{36}$/;
const WORDS = {idle:'Idle', working:'Working', dialog:'Waiting for you', unknown:'Screen not recognised'};
let S = {sessions:[], terminal:[]}, T = [], view = {kind:'team'};
let armed = null, answering = false, shownAt = {}, notified = new Set(), sigs = {};
const store = {get: k => { try { return localStorage.getItem(k); } catch(e){ return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch(e){} }};
let termOpen = store.get('sc.term') === '1';
const openSteps = new Set();
const outbox = {}; // name -> [{text, at, state}] shown at once, until the conversation file has them
const squash = t => String(t).replace(/\s+/g, ' ').trim();
function pendingHtml(name, history){
  const seen = history.filter(m => m.role === 'user').slice(-20).map(m => squash(m.text));
  outbox[name] = (outbox[name] || []).filter(p => !seen.includes(squash(p.text)) && Date.now() - p.at < 120000);
  return outbox[name].map(p => `<div class="msg user pending"><div class="when">${p.state === 'queued' ? 'Queued, sends when it is free' : p.state === 'failed' ? 'Not sent' : 'Sending…'}</div><div class="tx">${esc(p.text)}</div></div>`).join('');
}
const HEAD_CHIPS = ['What needs me right now?', 'Give me a status of every agent', 'Summarise what got done today'];
const AGENT_CHIPS = ['What is your status?', 'Continue', 'Summarise what you did'];
function toast(text, kind = ''){ if ([...$('toasts').children].some(x => x.textContent === text)) return; const t = document.createElement('div'); t.className = 'toast ' + kind; t.textContent = text; $('toasts').appendChild(t); setTimeout(() => t.remove(), kind === 'err' ? 7000 : 3500); }
// Light formatting for agent replies. Everything is escaped first; only our own tags are added.
function md(text){
  const blocks = [];
  let s = String(text ?? '').replace(/\u0000/g, '').replace(/```[^\n]*\n([\s\S]*?)(```|$)/g, (m, code) => { blocks.push(code); return '\u0000' + (blocks.length - 1) + '\u0000'; });
  s = esc(s).replace(/`([^`\n]+)`/g, '<code>$1</code>').replace(/\*\*([^*\n]+)\*\*/g, '<b>$1</b>').replace(/^#{1,4} +(.+)$/gm, '<b class="h">$1</b>');
  return s.replace(/\u0000(\d+)\u0000/g, (m, i) => `<pre class="code">${esc((blocks[+i] || '').replace(/\n$/, ''))}</pre>`);
}

async function api(path, body){
  const r = await fetch(path, body ? {method:'POST', headers:{'Content-Type':'application/json','X-Ctl':'1'}, body:JSON.stringify(body)} : {});
  const j = await r.json().catch(() => ({error:'The server did not answer. Is it running?'}));
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}
const hint = (t, err) => { const h = $('hint'); if (h){ h.textContent = t || ''; h.className = 'hint' + (err ? ' err' : ''); } };
const fmt = iso => { const d = new Date(iso); return isNaN(d) || d.getFullYear() < 2000 ? '' : d.toLocaleString([], {month:'short', day:'numeric', hour:'numeric', minute:'2-digit'}); };
const display = s => s ? (s.name === 'head' ? 'Head' : s.label || s.title || s.name) : '';
const byName = n => S.sessions.find(s => s.name === n);
const money = u => u.unpriced && !u.cost ? 'cost unknown' : `$${u.cost < 0.01 && u.cost > 0 ? '<0.01' : u.cost.toFixed(2)} at API rates`;
const nameOf = n => n === 'you' ? 'You' : n === 'head' ? 'Head' : display(byName(n)) || (S.terminal.find(t => t.name === n) || {}).title || n;

/* ---------- characters: soft cartoon faces, one per agent, drawn in code ---------- */
function rng(seed){ let a = 0; for (const c of seed) a = (a * 31 + c.charCodeAt(0)) >>> 0; return () => { a |= 0; a = a + 0x6D2B79F5 | 0; let t = Math.imul(a ^ a >>> 15, 1 | a); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; }; }
const SKINS = [['#ffe3c8','#f0b88c'],['#f8d2a8','#dba470'],['#e6b080','#c18454'],['#bd8052','#96603a'],['#8f5a36','#6c4126']];
const HAIRS = [['#3a2a22','#1f1512'],['#6b4428','#472a16'],['#b0723a','#84501f'],['#e6c56e','#c39a3c'],['#d9dce3','#a9aeb8'],['#8c3346','#5f1f2e'],['#2f3c52','#1b2536']];
const EYES = ['#4a3020','#2f6ea5','#3f7a4c','#6a4a2e','#54606e'];
function sprite(name, kind){
  const r = rng(name + '|' + kind), pick = a => a[Math.floor(r() * a.length)];
  const [skin, shade] = pick(SKINS), [hair, hairDark] = kind === 'head' ? HAIRS[4] : pick(HAIRS);
  const eye = pick(EYES), style = Math.floor(r() * 5), acc = Math.floor(r() * 5), grin = r() < 0.45;
  const hue = kind === 'head' ? 45 : kind === 'you' ? 212 : Math.floor(r() * 360);
  const id = 'f' + (SAFE.test(name) ? name : 'x') + kind;
  const top = ['M15.5 28c-.6-12 6.6-19 16.5-19s17.1 7 16.5 19c-2.6-6.6-8-10-16.5-10s-13.9 3.400-16.500 10z',
    'M15 30c-1.500-13.500 6.500-21 17-21 9.500 0 17 6.500 16.500 18.500-4-7.500-9-10-14.500-10-7.500 0-13 4.500-19 12.500z',
    'M15.5 28c-.6-12 6.6-19 16.5-19s17.1 7 16.5 19c-2.6-6.6-8-10-16.5-10s-13.9 3.400-16.500 10z',
    'M15.5 28c-.6-12 6.6-19 16.5-19s17.1 7 16.5 19c-2.6-6.6-8-10-16.5-10s-13.9 3.400-16.500 10z', ''][style];
  const extra = style === 2 ? `<circle cx="32" cy="8.500" r="6" fill="url(#${id}h)"/>`
    : style === 4 ? [[19,17],[25,12],[32,10],[39,12],[45,17],[16,23],[48,23]].map(([x, y]) => `<circle cx="${x}" cy="${y}" r="6.200" fill="url(#${id}h)"/>`).join('') : '';
  const back = style === 3 ? `<path d="M13 31c0-15 8.500-22 19-22s19 7 19 22v15c0 3.500-5 4-5.500 .5V30h-27v16.500c-.5 3.500-5.500 3-5.500-.5z" fill="${hairDark}"/>` : '';
  const mouth = grin ? `<path d="M26 39.500q6 6.500 12 0z" fill="#7c2f33"/><path d="M27.600 40.100h8.800q-4.400 2.200-8.800 0z" fill="#fff"/>`
    : `<path d="M26.500 39.800q5.500 4.600 11 0" fill="none" stroke="#8a4034" stroke-width="1.800" stroke-linecap="round"/>`;
  const gear = kind === 'head' ? `<path d="M22 14.500l2.600-8 4 5.200L32 4.500l3.400 7.200 4-5.200 2.600 8z" fill="#f7cb45" stroke="#d79b1c" stroke-width=".8" stroke-linejoin="round"/><circle cx="32" cy="11.500" r="1.300" fill="#e2546b"/>`
    : acc === 1 ? `<g fill="none" stroke="#2a2a2e" stroke-width="1.300"><circle cx="25.500" cy="30.500" r="5.600"/><circle cx="38.500" cy="30.500" r="5.600"/><path d="M31.100 30h1.800"/></g>`
    : acc === 2 ? `<path d="M14.500 30c0-13 7.500-20 17.500-20s17.500 7 17.500 20" fill="none" stroke="#3a3a40" stroke-width="2.400"/><rect x="11.500" y="27" width="5.500" height="9.500" rx="2.700" fill="#3a3a40"/><rect x="47" y="27" width="5.500" height="9.500" rx="2.700" fill="#3a3a40"/>` : '';
  return `<svg class="sprite" viewBox="0 0 64 64" aria-hidden="true"><defs>
    <linearGradient id="${id}b" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="hsl(${hue} 85% 88%)"/><stop offset="1" stop-color="hsl(${hue} 70% 70%)"/></linearGradient>
    <radialGradient id="${id}s" cx=".38" cy=".3" r=".8"><stop offset="0" stop-color="${skin}"/><stop offset=".7" stop-color="${skin}"/><stop offset="1" stop-color="${shade}"/></radialGradient>
    <linearGradient id="${id}h" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="${hair}"/><stop offset="1" stop-color="${hairDark}"/></linearGradient>
    <clipPath id="${id}c"><circle cx="32" cy="32" r="32"/></clipPath></defs>
    <g clip-path="url(#${id}c)"><rect width="64" height="64" fill="url(#${id}b)"/>${back}
    <path d="M9 66c0-13 10-19.500 23-19.500S55 53 55 66z" fill="hsl(${(hue + 150) % 360} 48% 50%)"/>
    <rect x="27" y="41" width="10" height="10" rx="4.500" fill="${shade}"/>
    <circle cx="15.800" cy="31.500" r="3.800" fill="${shade}"/><circle cx="48.200" cy="31.500" r="3.800" fill="${shade}"/>
    <ellipse cx="32" cy="30" rx="16.200" ry="17.600" fill="url(#${id}s)"/>
    ${top ? `<path d="${top}" fill="url(#${id}h)"/>` : ''}${extra}
    <path d="M21.500 24.300q3.800-2.300 7.400-.2M35.100 24.100q3.600-2.100 7.400 .2" fill="none" stroke="${hairDark}" stroke-width="1.700" stroke-linecap="round"/>
    <ellipse cx="25.500" cy="30.500" rx="4.300" ry="4.900" fill="#fff"/><ellipse cx="38.500" cy="30.500" rx="4.300" ry="4.900" fill="#fff"/>
    <circle cx="26.100" cy="31" r="3" fill="${eye}"/><circle cx="39.100" cy="31" r="3" fill="${eye}"/>
    <circle cx="26.100" cy="31" r="1.500" fill="#16161a"/><circle cx="39.100" cy="31" r="1.500" fill="#16161a"/>
    <circle cx="27.300" cy="29.600" r="1" fill="#fff"/><circle cx="40.300" cy="29.600" r="1" fill="#fff"/>
    <path d="M30.800 35.300q1.200 1.500 2.400 0" fill="none" stroke="${shade}" stroke-width="1.300" stroke-linecap="round"/>
    <circle cx="21" cy="37.500" r="3.200" fill="#ff7b7b" opacity=".26"/><circle cx="43" cy="37.500" r="3.200" fill="#ff7b7b" opacity=".26"/>
    ${mouth}${gear}</g></svg>`;
}
const kindOf = n => n === 'head' ? 'head' : n === 'you' ? 'you' : 'agent';
const portrait = (n, cls = '') => `<div class="portrait ${cls}">${sprite(n, kindOf(n))}</div>`;
const groupAvatar = () => `<div class="portrait group">${sprite('head', 'head')}${sprite('you', 'you')}</div>`;
const ACTIVITY = [[/^Bash\b/, 'Running a command'], [/^(Read|Grep|Glob|LS|NotebookRead)\b/, 'Reading files'], [/^(WebSearch|WebFetch|mcp__claude-in-chrome|mcp__\S*(browser|chrome|search))/i, 'Browsing the web'],
  [/^(Edit|Write|MultiEdit|NotebookEdit)\b/, 'Editing files'], [/^mcp__\S*(gmail|slack|upwork|instantly|apollo|send|reply|message|draft)/i, 'Sending a message']];
const activity = doing => (ACTIVITY.find(([re]) => re.test(doing || '')) || [0, 'Working'])[1];
const NOTE_RE = /^(answered option|started |moved |interrupted|closed it|named this chat)/;
const lastSaid = n => { for (let i = T.length - 1; i >= 0; i--) if ((n ? T[i].from === n : true) && !NOTE_RE.test(T[i].text)) return T[i]; return null; };
const shortTime = iso => { const d = new Date(iso); if (isNaN(d)) return ''; return d.toDateString() === new Date().toDateString() ? d.toLocaleTimeString([], {hour:'numeric', minute:'2-digit'}) : d.toLocaleDateString([], {month:'short', day:'numeric'}); };
const statusText = s => s.state === 'working' ? activity(s.doing) : WORDS[s.state];

/* ---------- data ---------- */
async function refresh(){
  try { S = await api('/api/state'); } catch(e){ $('summary').textContent = e.message; return; }
  S.sessions = S.sessions.filter(s => SAFE.test(s.name));
  S.terminal = S.terminal.filter(t => UUID.test(t.session_id));
  const asking = S.sessions.filter(s => s.state === 'dialog');
  const busy = S.sessions.filter(s => s.state === 'working').length;
  $('summary').textContent = `${S.sessions.length} agent${S.sessions.length === 1 ? '' : 's'}, ${busy} working` + (S.terminal.length ? `, ${S.terminal.length} in Terminal` : '');
  document.title = asking.length ? `(${asking.length}) Crewdeck` : 'Crewdeck';
  const a = $('alert');
  a.style.display = asking.length ? 'flex' : 'none';
  if (asking.length) a.innerHTML = `<b>!</b><span>Waiting for your answer:</span>` + asking.map(s => `<button data-open="${esc(s.name)}">${esc(display(s))}</button>`).join('');
  for (const s of asking){ const k = s.name + s.prompt?.id; if (!notified.has(k)){ notified.add(k);
    if (window.Notification && Notification.permission === 'granted') new Notification(`${display(s)} needs you`, {body:(s.prompt?.dialog || '').trim().slice(0, 140)}); } }
  if (view.kind === 'chat' && !byName(view.name)) view = {kind:'team'};
  drawParty(); drawFloor(); await drawPane(false);
}
async function refreshTeam(){ try { T = (await api('/api/team')).feed; } catch(e){} drawFloor(); if (view.kind === 'team') drawPane(false); }

/* ---------- left: the chat list ---------- */
function drawParty(){
  const head = byName('head'), rest = S.sessions.filter(s => s.name !== 'head');
  const one = t => String(t || '').replace(/[*`#]/g, '').replace(/\s+/g, ' ').slice(0, 110);
  const preview = s => s.state === 'dialog' ? 'Waiting for your answer' : s.state === 'working' ? activity(s.doing) + '…'
    : one(lastSaid(s.name)?.text) || (s.name === 'head' ? 'Hands out work and reports back' : s.role || 'Ready');
  const row = s => { const l = lastSaid(s.name);
    return `<button class="row ${view.kind === 'chat' && view.name === s.name ? 'on' : ''}" data-open="${esc(s.name)}">${portrait(s.name, s.state)}
      <div class="rt"><div class="r1"><span class="nm">${esc(display(s))}</span><span class="tm">${esc(l ? shortTime(l.iso) : '')}</span></div>
      <div class="r2"><span class="pv ${s.state}">${esc(preview(s))}</span>${s.state === 'dialog' ? '<span class="badge"></span>' : ''}</div></div></button>`; };
  const lt = lastSaid(null);
  let h = `<button class="row ${view.kind === 'team' ? 'on' : ''}" data-view="team">${groupAvatar()}<div class="rt"><div class="r1"><span class="nm">Team</span><span class="tm">${esc(lt ? shortTime(lt.iso) : '')}</span></div>
      <div class="r2"><span class="pv">${esc(lt ? nameOf(lt.from) + ': ' + one(lt.text) : 'Everything said between you, the head and the agents')}</span></div></div></button>`;
  h += head ? row(head) : `<button class="row" data-start-head><div class="portrait dim">${sprite('head', 'head')}</div><div class="rt"><div class="r1"><span class="nm">Start the head</span></div><div class="r2"><span class="pv">It hands out work and recruits agents</span></div></div></button>`;
  h += rest.map(row).join('');
  const copies = (S.copies || []).filter(c => SAFE.test(c.name));
  if (copies.length) h += `<div class="group">Left-over copies</div>` + copies.map(c => `<button class="row ${view.kind === 'copy' && view.name === c.name ? 'on' : ''}" data-copy="${esc(c.name)}">
      <div class="portrait dim">${sprite(c.name, 'agent')}</div><div class="rt"><div class="r1"><span class="nm">${esc(c.name)}'s copy</span></div><div class="r2"><span class="pv">${esc(c.branch)}, not running</span></div></div></button>`).join('');
  if (S.terminal.length){ const open = termOpen || view.kind === 'term';
    h += `<button class="group toggle" data-toggle-term>${S.terminal.length} still in Terminal<span>${open ? 'Hide' : 'Show'}</span></button>`;
    if (open) h += S.terminal.map(t => `<button class="row ${view.kind === 'term' && view.sid === t.session_id ? 'on' : ''}" data-term="${t.session_id}">
      <div class="portrait dim">${sprite(t.name, 'agent')}</div><div class="rt"><div class="r1"><span class="nm">${esc(t.title || t.name)}</span></div>
      <div class="r2"><span class="pv">${esc(t.name)}${t.master ? ', runs this page' : ', read only until moved here'}</span></div></div></button>`).join('');
  }
  $('party').innerHTML = h;
}

/* ---------- right: details ---------- */
function drawDetails(){
  const el = $('details'), s = view.kind === 'chat' ? byName(view.name) : null;
  const fact = (k, v) => `<div class="fact"><span>${esc(k)}</span><b>${esc(v)}</b></div>`;
  let h;
  if (s){ const u = s.usage, isHead = s.name === 'head';
    h = `<div class="d-hero">${portrait(s.name, s.state)}<h3>${esc(display(s))}</h3>
        <div class="d-sub">${esc(isHead ? 'Leader' : s.role || 'Agent')}${s.model ? `<span class="chip ${esc(s.model)}">${esc(s.model)}</span>` : ''}</div>
        <div class="stat ${s.state}"><i></i>${esc(statusText(s))}</div></div>
      <div class="facts">${u ? fact('Cost at API rates', money(u).replace(' at API rates', '')) + fact('Context used', (u.context_pct ?? 0) + '%') + `<div class="bar-ctx"><i style="width:${Math.min(100, +u.context_pct || 0)}%"></i></div>` : ''}
        ${s.queued ? fact('Queued messages', s.queued) : ''}${fact('Address', s.name)}${s.hired ? fact('Managed by', 'The head') : ''}${s.state === 'working' && s.doing ? fact('Now', s.doing) : ''}</div>
      <label class="small" for="modelPick" style="display:block;margin:0 0 5px">Model</label>
      <select id="modelPick" data-model-for="${esc(s.name)}" ${s.state === 'idle' && !s.draft ? '' : 'disabled'} style="margin:0 0 4px">
        ${s.model ? '' : '<option value="" selected>Default model</option>'}${[['haiku','Haiku, quick and cheap'],['sonnet','Sonnet, everyday work'],['opus','Opus, hard or long jobs'],['fable','Fable, hardest work, most expensive']].map(([v, l]) => `<option value="${v}" ${s.model === v ? 'selected' : ''}>${l}</option>`).join('')}</select>
      <p class="small" style="margin:0 0 12px">${s.state === 'idle' && !s.draft ? 'Switching restarts it on the new model and keeps the conversation.' : 'You can switch models when it is idle.'}</p>
      <div class="d-actions">${isHead ? '' : `<button data-rename>Rename</button><button data-role>Set role</button>`}
        <button ${s.state === 'working' ? '' : 'disabled'} data-interrupt>Interrupt</button><button class="danger" ${s.state === 'idle' && !s.draft ? '' : 'disabled'} data-dismiss>Close</button></div>`;
  } else if (view.kind === 'term'){ const t = S.terminal.find(x => x.session_id === view.sid);
    h = !t ? '' : `<div class="d-hero"><div class="portrait dim">${sprite(t.name, 'agent')}</div><h3>${esc(t.title || t.name)}</h3><div class="d-sub">Open in a Terminal window</div></div>
      <div class="facts">${fact('Address', t.name)}${fact('Status', t.status || 'unknown')}</div>
      <p class="small">You can read it here. To reply from here, move it: that closes it in Terminal and reopens the same conversation in Crewdeck.</p>
      ${t.master ? '<p class="small">This session runs the page, so it stays where it is.</p>' : `<div class="d-actions"><button class="go wide" data-move="${t.session_id}">Move here</button></div>`}`;
  } else {
    h = `<h4>Your team</h4>` + (S.sessions.map(m => `<button class="member" data-open="${esc(m.name)}">${portrait(m.name, m.state)}<div style="min-width:0"><div class="nm">${esc(display(m))}</div>
        <div class="stat ${m.state}"><i></i>${esc(statusText(m))}</div></div></button>`).join('') || '<p class="small">Nobody yet.</p>')
      + `<div class="d-actions" style="margin-top:12px"><button class="wide" data-recruit>Recruit an agent</button></div>`;
  }
  if (el.dataset.html !== h){ el.innerHTML = h; el.dataset.html = h; }
}
function drawFloor(){ drawDetails(); }

/* ---------- the pane below ---------- */
async function drawPane(force){
  if (view.kind === 'log') return drawLog();
  if (view.kind === 'inbox') return refreshInbox();
  if (view.kind === 'board') return drawBoard();
  if (view.kind === 'copy'){
    $('paneHead').innerHTML = `${portrait(view.name)}<div class="t"><h2>${esc(view.name)}'s left-over copy</h2><div class="meta">The agent is closed but its copy was kept. Review, commit, or remove it.</div></div><button data-copy-remove>Remove copy</button>`;
    setFoot('copy', '');
    return drawChanges({name: view.name});
  }
  if (view.kind === 'team') return drawTeam(force);
  const s = view.kind === 'chat' ? byName(view.name) : S.terminal.find(t => t.session_id === view.sid);
  if (!s) return;
  drawHead(s, force); drawFoot(s, force); await drawChat(s);
}
function drawHead(s, force){
  const sig = JSON.stringify(['h', view, s.state, s.label, s.role, s.title, s.doing]);
  if (!force && sig === sigs.head) return; sigs.head = sig;
  if (view.kind === 'term'){
    $('paneHead').innerHTML = `<div class="portrait dim">${sprite(s.name, 'agent')}</div><div class="t"><h2>${esc(s.title || s.name)}</h2>
      <div class="meta">${esc(s.name)} is open in a Terminal window. Read only until you move it here.</div></div>
      ${s.master ? '' : `<button class="go" data-move="${s.session_id}">Move here</button>`}`;
    return;
  }
  $('paneHead').innerHTML = `${portrait(s.name, s.state)}<div class="t"><h2 id="titleText">${esc(display(s))}</h2>
      <div class="meta" id="metaText">${esc(s.name === 'head' ? 'Leader' : s.role || 'Agent')}, ${esc(statusText(s).toLowerCase())}</div></div>
      <div class="seg"><button data-mode="chat" class="${!view.changes && !view.screen ? 'on' : ''}">Chat</button><button data-mode="changes" class="${view.changes ? 'on' : ''}">Changes</button><button data-mode="screen" class="${view.screen ? 'on' : ''}">Screen</button></div>`;
}
function composer(placeholder, can, why){
  const chips = placeholder === 'Give the head a task' ? HEAD_CHIPS : AGENT_CHIPS;
  return `${can ? `<div class="chips">${chips.map(c => `<button data-chip="${esc(c)}">${esc(c)}</button>`).join('')}</div>` : ''}<div class="composer"><textarea id="box" rows="2" placeholder="${esc(placeholder)}" ${can ? '' : 'disabled'}></textarea>
    <button class="go" id="sendBtn" ${can ? '' : 'disabled'}>Send</button></div><div class="hint" id="hint">${esc(why)}</div>`;
}
function wire(to, can){
  const box = $('box'); if (!box) return;
  box.onkeydown = e => { if (e.key === 'Enter' && !e.shiftKey){ e.preventDefault(); send(to); } };
  $('sendBtn').onclick = () => send(to);
  box.oninput = () => { box.style.height = 'auto'; box.style.height = Math.min(box.scrollHeight, 180) + 'px'; };
  if (can && !document.querySelector('dialog[open]') && document.activeElement?.tagName !== 'INPUT') box.focus();
}
function setFoot(sig, html, to, can){
  if (sig === sigs.foot) return; sigs.foot = sig;
  const kept = $('box')?.value || '';
  $('foot').innerHTML = html;
  if ($('box') && kept) $('box').value = kept;
  if (to) wire(to, can);
}
function drawFoot(s, force){
  if (force) sigs.foot = '';
  if (view.kind === 'term') return setFoot('term', `<div class="hint">Bringing it onto the floor closes it in Terminal and reopens the same conversation here.</div>`);
  const can = !s.draft && s.state !== 'unknown';
  const why = s.state === 'dialog' ? 'Answer the question above. Anything you send now is queued until it is free.' : s.state === 'working' ? 'It is working. Anything you send now is queued and goes when it finishes.'
    : s.draft ? `Its input box already holds "${s.draft}". Clear it in Terminal (Ctrl-U) before sending.` : s.state === 'unknown' ? 'Its screen is not recognised. Open Screen to see why.'
    : 'Enter sends. Shift+Enter adds a line, which is sent as a space.';
  setFoot(JSON.stringify([view.name, s.state, s.draft]), composer(s.name === 'head' ? 'Give the head a task' : `Message ${display(s)}`, can, why), s.name, can);
}
function paint(html){
  const feed = $('feed'), near = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 80;
  if (feed.dataset.html === html) return;
  const first = !feed.dataset.html, keep = {};
  // a redraw must not eat what is being typed (new task, commit message, comment)
  if (!first) feed.querySelectorAll('input[id],textarea[id]').forEach(i => keep[i.id] = i.value);
  const focus = !first && feed.contains(document.activeElement) ? document.activeElement.id : null;
  feed.innerHTML = html; feed.dataset.html = html;
  for (const [id, v] of Object.entries(keep)){ const el = $(id); if (el && v) el.value = v; }
  if (focus) $(focus)?.focus();
  if (near || first) feed.scrollTop = feed.scrollHeight;
}
async function drawChat(s){
  if (view.kind === 'chat' && view.changes) return drawChanges(s);
  const want = JSON.stringify(view); let html;
  try {
    if (view.kind === 'chat' && view.screen) html = `<pre style="max-height:none">${esc((await api('/api/screen?name=' + encodeURIComponent(s.name))).screen)}</pre>`;
    else {
      const r = await api('/api/history?' + (view.kind === 'chat' ? 'name=' + encodeURIComponent(s.name) : 'session_id=' + s.session_id));
      const out = []; let run = [];
      const flush = () => { if (!run.length) return;
        if (run.length === 1) out.push(`<div class="msg tool"><div class="tx">${esc(run[0].text)}</div></div>`);
        else { const key = String(run[0].ts || out.length);
          out.push(`<details class="steps" data-steps="${esc(key)}" ${openSteps.has(key) ? 'open' : ''}><summary><b>${run.length} steps</b>${esc(run[run.length - 1].text)}</summary>${run.map(m => `<div class="msg tool"><div class="tx">${esc(m.text)}</div></div>`).join('')}</details>`); }
        run = []; };
      for (const m of r.messages){ if (m.role === 'tool'){ run.push(m); continue; } flush();
        out.push(`<div class="msg ${m.role}"><div class="when">${esc(fmt(m.ts))}</div><div class="tx">${m.role === 'assistant' ? md(m.text) : esc(m.text)}</div></div>`); }
      flush();
      const mine = view.kind === 'chat' ? pendingHtml(s.name, r.messages) : '';
      html = (out.join('') + mine) || `<div class="empty">No conversation yet. Open Screen to see what it is doing.</div>`;
    }
  } catch(e){ html = `<div class="empty">${esc(e.message)}</div>`; }
  if (JSON.stringify(view) !== want) return; // the person moved on while this loaded
  if (s.queued) html += (await queuedFor(s.name)).map(q => `<div class="queued"><div class="when">Queued, sends when ${esc(display(s))} is free <button class="open" data-unqueue="${esc(q.id)}">Cancel</button></div><div class="tx">${esc(q.text)}</div></div>`).join('');
  if (s.prompt) html += question(s);
  else if (s.waiting) html += `<div class="ask"><h3>${esc(display(s))} is waiting for you</h3><p class="small">Claude reports it is waiting for: ${esc(s.waiting)}. The question is not readable from here, so open Screen, or take over in Terminal.</p><button data-screen>Show screen</button></div>`;
  if (s.state === 'working' && view.kind === 'chat' && !view.screen) html += `<div class="typing">${portrait(s.name)}<span class="d"><i></i><i></i><i></i></span>${esc(s.doing || 'Working')}</div>`;
  paint(`<div class="col">${html}</div>`);
  if (s.prompt && !shownAt[s.prompt.id]) shownAt[s.prompt.id] = Date.now();
}
function question(s){
  const p = s.prompt;
  const careful = o => o.widen || (p.danger && !/^no\b/i.test(o.label));
  return `<div class="ask"><h3>${esc(display(s))} is asking you</h3>
    ${p.danger ? `<div class="warn">This touches the controller itself (its files, tmux or the page). Approving could let a session act for you on the others. Two clicks needed.</div>` : ''}
    <pre>${esc(p.dialog)}</pre><div class="choices">` + p.options.map(o => { const key = p.id + ':' + o.n, on = armed === key;
      return `<button class="${careful(o) ? 'careful' : ''} ${on ? 'armed' : ''}" data-answer="${o.n}" data-prompt="${esc(p.id)}" data-name="${esc(s.name)}" data-widen="${o.widen ? 1 : ''}" data-careful="${careful(o) ? 1 : ''}" ${answering ? 'disabled' : ''}>${o.n}. ${esc(o.label)}
        ${careful(o) ? `<span class="why">${on ? 'Click again to confirm.' : o.widen ? 'Allows more than this one action' : 'Check the command first'}</span>` : ''}</button>`; }).join('') +
    `</div><div class="small">Your choice applies to this exact question. If it changes before you click, nothing is sent.</div></div>`;
}
async function drawTeam(force){
  const head = byName('head'), busy = S.sessions.filter(s => s.state === 'working');
  const hs = JSON.stringify(['team', busy.length]);
  if (force || hs !== sigs.head){ sigs.head = hs;
    $('paneHead').innerHTML = `${groupAvatar()}<div class="t"><h2>Team</h2><div class="meta">${busy.length ? `${busy.length} working right now` : 'Nobody is working right now'}. Every message between you, the head and the agents.</div></div>`; }
  if (force) sigs.foot = '';
  if (!head) setFoot('nohead', `<div class="hint">Start the head in the party list, then hand it tasks from here.</div>`);
  else { const can = !head.draft && head.state !== 'unknown';
    setFoot(JSON.stringify(['team', head.state, head.draft]), composer('Give the head a task', can, head.state === 'idle' ? 'The head splits the work, recruits agents if needed, and reports back here.' : can ? 'The head is busy. Your task is queued and goes when it is free.' : 'The head\'s screen is not recognised. Open it to check.'), 'head', can); }
  const NOTE = /^(answered option|started |moved |interrupted|closed it|named this chat)/;
  const html = T.map(f => `<div class="line ${NOTE.test(f.text) ? 'sys' : f.from === 'you' ? 'mine' : ''}">${portrait(SAFE.test(f.from) || f.from === 'you' ? f.from : 'x')}<div style="min-width:0">
      <div class="hd"><b>${esc(nameOf(f.from))}</b>${f.to ? ` <span class="to">to ${esc(nameOf(f.to))}</span>` : ''}<span class="when">${esc(fmt(f.iso))}</span></div>
      <div class="tx">${SAFE.test(f.from) ? md(f.text) : esc(f.text)}</div>${f.more && SAFE.test(f.from) ? `<button class="open" data-open="${esc(f.from)}">Read the full message</button>` : ''}</div></div>`).join('')
    || `<div class="empty">Nothing said yet. Give the head a task below, or click an agent's desk to talk to it.</div>`;
  paint(`<div class="col">${html}</div>`);
}
async function drawLog(){
  $('paneHead').innerHTML = `<div class="t"><h2>Activity</h2><div class="meta">Every message, answer and change, and who made it.</div></div>`;
  setFoot('log', '');
  try { const r = await api('/api/log');
    paint(`<div class="col" id="log">` + (r.entries.reverse().map(e => `<div class="e"><span class="when">${esc(fmt(e.ts))}</span><br>
      <b class="px">${esc(e.actor === 'you' ? 'You' : e.actor === 'head' ? 'Head' : e.actor)}</b> ${esc(e.action)} ${esc(e.name || '')}${e.option ? `, option ${esc(e.option)}${e.label ? ` (${esc(e.label)})` : ''}` : ''}${e.text ? `: ${esc(e.text)}` : ''}${e.role ? `, role ${esc(e.role)}` : ''}</div>`).join('') || '<div class="empty">Nothing yet.</div>') + `</div>`);
  } catch(e){ paint(`<div class="empty">${esc(e.message)}</div>`); }
}

async function queuedFor(name){ try { return (await api('/api/queue')).items.filter(q => q.name === name); } catch(e){ return []; } }
let lastUnread = -1;
async function refreshInbox(){
  let r; try { r = await api('/api/notifications'); } catch(e){ return; }
  const c = $('bellCount'); c.textContent = r.unread; c.className = 'count' + (r.unread ? ' on' : '');
  if (view.kind === 'chat' && !document.hidden){
    const ids = r.items.filter(n => !n.read && n.name === view.name && n.kind !== 'failed' && n.kind !== 'kept').map(n => n.id);
    if (ids.length){ api('/api/notifications-read', {ids}).catch(() => {}); r.unread -= ids.length; r.items.forEach(n => { if (ids.includes(n.id)) n.read = true; }); }
  }
  c.textContent = r.unread; c.className = 'count' + (r.unread ? ' on' : '');
  if (lastUnread >= 0 && r.unread > lastUnread && window.Notification && Notification.permission === 'granted'){
    const n = [...r.items].reverse().find(x => !x.read);
    if (n && (document.hidden || ['needs_you', 'failed', 'kept'].includes(n.kind))) new Notification(`${nameOf(n.name)} ${n.text.split(':')[0]}`, {body: n.text.slice(0, 160)});
  }
  lastUnread = r.unread;
  if (view.kind === 'inbox') drawInbox(r);
}
function drawInbox(r){
  $('paneHead').innerHTML = `<div class="t"><h2>Inbox</h2><div class="meta">What happened while you were away: questions, finished work and failures.</div></div><button data-read-all>Mark all read</button>`;
  setFoot('inbox', '');
  const KIND = {needs_you:'Needs you', finished:'Finished', failed:'Failed', unrecognised:'Check screen', gone:'Gone'};
  paint(`<div class="col">` + ([...r.items].reverse().map(n => `<div class="note-row ${n.read ? '' : 'unread'}">${portrait(SAFE.test(n.name) ? n.name : 'x')}
    <div style="flex:1;min-width:0"><span class="k ${esc(n.kind)}">${esc(KIND[n.kind] || n.kind)}</span> <b class="px">${esc(nameOf(n.name))}</b> <span class="when" style="color:var(--faint);font-size:12px">${esc(fmt(new Date(n.at * 1000)))}</span>
    <div class="tx">${esc(n.text)}</div>${SAFE.test(n.name) && byName(n.name) ? `<button class="open" data-open="${esc(n.name)}" data-note="${esc(n.id)}">Open</button>` : ''}</div></div>`).join('') || '<div class="empty">Nothing yet. You will see questions, finished work and failures here.</div>') + `</div>`);
}

/* ---------- changes: diff, comments, commit, PR ---------- */
const comments = {};   // name -> {key: {path, line, side, text}}
const pendingFor = {}; // name -> {count, sensitive} from the last diff
let openComment = null; // "path:line" being written
async function drawChanges(s){
  const want = JSON.stringify(view);
  let r; try { r = await api('/api/diff?name=' + encodeURIComponent(s.name)); } catch(e){ return paint(`<div class="col"><div class="empty">${esc(e.message)}</div></div>`); }
  if (JSON.stringify(view) !== want) return;
  if (!r.worktree) return paint(`<div class="col"><div class="empty">${esc(r.note)}</div></div>`);
  pendingFor[s.name] = r.pending;
  const mine = comments[s.name] || {}, n = Object.keys(mine).length;
  let html = `<div class="bar"><span class="small" style="margin:0">Branch <b class="px">${esc(r.worktree.branch)}</b> from ${esc(r.worktree.base_branch)}, ${r.files.length} changed file${r.files.length === 1 ? '' : 's'}.</span></div>
    ${r.hidden ? `<div class="bar"><span class="small" style="margin:0">${r.hidden} more new file${r.hidden === 1 ? ' is' : 's are'} not shown here but would be committed.</span></div>` : ''}
    <div class="bar">${n && r.running !== false ? `<button class="go" data-send-review>Send ${n} comment${n === 1 ? '' : 's'} to ${esc(display(s))}</button>` : '<span class="small" style="margin:0">Click a line to comment on it.</span>'}</div>
    <div class="bar"><input id="commitMsg" placeholder="Commit message" maxlength="200"><button data-commit>Commit all</button></div>
    <div class="bar"><input id="prTitle" placeholder="Pull request title" maxlength="200"><button data-pr>Push and open draft PR</button></div>`;
  html += r.files.map(f => {
    const adds = f.hunks.reduce((a, h) => a + h.lines.filter(l => l.kind === 'add').length, 0);
    const dels = f.hunks.reduce((a, h) => a + h.lines.filter(l => l.kind === 'del').length, 0);
    const body = f.binary ? '<div class="hh">Binary file, not shown.</div>' : f.too_big ? '<div class="hh">Too large to show.</div>'
      : f.hunks.map(h => `<div class="hh">${esc(h.header)}</div>` + h.lines.map(l => {
          const ln = l.new ?? l.old, key = f.path + ':' + ln + ':' + l.kind, c = mine[key];
          return `<div class="dl ${l.kind}" data-line="${esc(key)}"><span class="no">${esc(ln ?? '')}</span><span class="sg">${l.kind === 'add' ? '+' : l.kind === 'del' ? '-' : ''}</span><span>${esc(l.text)}</span></div>`
            + (c ? `<div class="cm">${esc(c.text)} <button class="open" data-uncomment="${esc(key)}">Remove</button></div>` : '')
            + (openComment === key ? `<div class="cm"><input id="cmInput" placeholder="Comment on line ${esc(ln)}" maxlength="400"><button data-save-comment="${esc(key)}">Add</button></div>` : '');
        }).join('')).join('') + (f.truncated ? '<div class="hh">Long diff cut short here.</div>' : '');
    return `<details class="file" open><summary><span class="st">${esc(f.status)}</span>${esc(f.path)}<span class="n">+${adds} -${dels}</span></summary>${body}</details>`;
  }).join('') || '<div class="empty">No changes yet.</div>';
  paint(`<div class="col">${html}</div>`);
  if (openComment) $('cmInput')?.focus();
}
document.addEventListener('click', e => {
  const row = e.target.closest('.dl'); if (!row || view.kind !== 'chat' || !view.changes) return;
  openComment = row.dataset.line; $('feed').dataset.html = ''; drawChanges(byName(view.name));
});
document.addEventListener('keydown', e => { if (e.target.id === 'cmInput' && e.key === 'Enter') document.querySelector('[data-save-comment]')?.click(); });

/* ---------- board ---------- */
async function drawBoard(){
  $('paneHead').innerHTML = `<div class="t"><h2>Task board</h2><div class="meta">What the team is working on. The head keeps it up to date; you can add and move cards too.</div></div>`;
  setFoot('board', '');
  let r; try { r = await api('/api/tasks'); } catch(e){ return paint(`<div class="empty">${esc(e.message)}</div>`); }
  const NAMES = {todo:'To do', doing:'Doing', review:'Review', done:'Done'}, L = r.lanes;
  const opts = sel => `<option value="">Nobody</option>` + S.sessions.map(s => `<option value="${esc(s.name)}" ${s.name === sel ? 'selected' : ''}>${esc(display(s))}</option>`).join('');
  const card = t => { const a = t.assignee && byName(t.assignee), i = L.indexOf(t.lane);
    return `<div class="card-t" draggable="true" data-task="${esc(t.id)}"><div class="tt">${esc(t.title)}</div>${t.detail ? `<div class="dd">${esc(t.detail)}</div>` : ''}
      <div class="row">${t.assignee ? `<span class="who2">${portrait(SAFE.test(t.assignee) ? t.assignee : 'x')}${esc(a ? display(a) : t.assignee)}${a ? `, ${esc(WORDS[a.state].toLowerCase())}` : ', not on the floor'}</span>` : '<span class="who2">Unassigned</span>'}</div>
      <div class="row">${i > 0 ? `<button data-task-move="${esc(t.id)}" data-lane="${L[i - 1]}">Back</button>` : ''}${i < L.length - 1 ? `<button data-task-move="${esc(t.id)}" data-lane="${L[i + 1]}">Next</button>` : ''}
      <select data-task-assign="${esc(t.id)}">${opts(t.assignee)}</select><button class="flat" data-task-delete="${esc(t.id)}">Delete</button></div>
      <div class="small" style="margin-top:4px">Added by ${esc(t.by === 'you' ? 'you' : t.by === 'head' ? 'the head' : t.by)}</div></div>`; };
  paint(`<div class="board">` + L.map(l => `<div class="lane" data-lane-drop="${esc(l)}"><h3>${NAMES[l]} <span>${r.tasks.filter(t => t.lane === l).length}</span></h3>
    ${l === 'todo' ? `<div class="card-t"><input id="newTask" placeholder="Add a task" maxlength="120"><div class="row"><button data-task-add>Add</button></div></div>` : ''}
    ${r.tasks.filter(t => t.lane === l).map(card).join('')}</div>`).join('') + `</div>`);
}
document.addEventListener('change', async e => {
  const who = e.target.dataset?.modelFor; if (!who) return;
  const m = e.target.value;
  if (!m || !confirm(`Switch ${nameOf(who)} to ${m}? It restarts on the new model and keeps its conversation. This takes about 15 seconds.`)){ $('details').dataset.html = ''; return drawDetails(); }
  e.target.disabled = true; toast(`Switching ${nameOf(who)} to ${m}…`);
  try { await act('model', {name:who, model:m}); toast(`${nameOf(who)} is now on ${m}.`); } catch(err){}
  $('details').dataset.html = ''; drawDetails();
});
document.addEventListener('change', e => { const id = e.target.dataset?.taskAssign; if (id) act('task-assign', {id, assignee:e.target.value}).then(() => drawBoard()).catch(() => {}); });

/* ---------- actions ---------- */
function updateTabs(){ document.querySelectorAll('#tabs [data-tab]').forEach(b => b.classList.toggle('on', b.dataset.tab === view.kind)); }
function go(v){ view = v; armed = null; sigs = {}; $('feed').dataset.html = ''; updateTabs(); drawParty(); drawFloor(); drawPane(true); }
async function act(action, body){
  try { const r = await api('/api/' + action, body); hint(''); return r; }
  catch(e){ hint(e.message, true); toast('Not done: ' + e.message, 'err'); throw e; }
  finally { sigs = {}; $('feed').dataset.html = ''; refresh(); refreshTeam(); }
}
async function send(to){
  const box = $('box'); const text = box.value.replace(/\s*\n\s*/g, ' ').trim(); if (!text) return;
  const shell = text.startsWith('!');
  if (shell && !confirm(`Run this command in ${nameOf(to)}'s session?\n\n${text.slice(1).trim()}\n\nIt runs on your Mac right away, with no approval step.`)) return;
  box.disabled = true; $('sendBtn').disabled = true; hint('Sending');
  const mine = shell ? null : {text, at: Date.now(), state: 'sending'};
  if (mine){ (outbox[to] ||= []).push(mine); if (view.name === to){ $('feed').dataset.html = ''; drawPane(false); } }
  box.value = ''; // clear first: the footer may be rebuilt while sending
  try { const r = await act('send', shell ? {name:to, text, shell:true} : {name:to, text}); if (mine) mine.state = r.queued ? 'queued' : 'sent'; toast(r.queued ? `Queued. It goes to ${nameOf(to)} when it is free.` : `Sent to ${nameOf(to)}.`); } catch(e){ if (mine){ outbox[to] = (outbox[to] || []).filter(x => x !== mine); } if ($('box')) $('box').value = text; }
  sigs.foot = '';
}
function editInline(el, value, placeholder, max, save){
  el.innerHTML = `<input id="inlineEdit" maxlength="${max}" value="${esc(value)}" placeholder="${esc(placeholder)}">`;
  const i = $('inlineEdit'); i.focus(); i.select();
  const done = async keep => { i.onblur = null; if (keep){ try { await save(i.value); } catch(e){} } sigs.head = ''; drawPane(true); };
  i.onkeydown = e => { if (e.key === 'Enter') done(true); if (e.key === 'Escape') done(false); };
  i.onblur = () => done(true);
}

document.addEventListener('click', async e => {
  const b = e.target.closest('button'); if (!b) return;
  const d = b.dataset;
  if (d.tab) return go({kind:d.tab});
  if (b.id === 'jumpBtn') return openJump();
  if (d.jump) return runJump(+d.jump);
  if ('toggleTerm' in d){ termOpen = !termOpen; store.set('sc.term', termOpen ? '1' : '0'); return drawParty(); }
  if (d.chip){ const box = $('box'); if (box && !box.disabled){ box.value = d.chip; box.focus(); box.oninput?.(); } return; }
  if (d.mode){ view.changes = d.mode === 'changes'; view.screen = d.mode === 'screen'; sigs = {}; $('feed').dataset.html = ''; return drawPane(true); }
  if (d.note) api('/api/notifications-read', {ids:[+d.note]}).catch(() => {});
  if (d.view === 'team') return go({kind:'team'});
  if (d.open && SAFE.test(d.open)) return go({kind:'chat', name:d.open});
  if (d.term && UUID.test(d.term)) return go({kind:'term', sid:d.term});
  if ('startHead' in d){ try { await act('start-head', {}); go({kind:'chat', name:'head'}); } catch(e){} return; }
  if (b.id === 'logBtn') return go({kind:'log'});
  if (b.id === 'bellBtn') return go({kind:'inbox'});
  const cur = view.kind === 'chat' ? byName(view.name) : null;
  if (b.id === 'boardBtn') return go({kind:'board'});
  if (d.copy && SAFE.test(d.copy)) return go({kind:'copy', name:d.copy});
  if ('copyRemove' in d && view.kind === 'copy'){ if (!confirm(`Remove ${view.name}'s copy? Its branch is kept if it has commits. Uncommitted work blocks removal.`)) return;
    try { const r = await act('copy-remove', {name:view.name}); go({kind:'team'}); hint(r.branch_kept ? 'Copy removed; its branch was kept.' : 'Copy removed.'); } catch(e){} return; }
  if ('taskAdd' in d){ const t = $('newTask').value.trim(); if (t) await act('task-add', {title:t}).catch(() => {}); return drawBoard(); }
  if (d.taskMove){ await act('task-move', {id:d.taskMove, lane:d.lane}).catch(() => {}); return drawBoard(); }
  if (d.taskDelete){ if (confirm('Delete this task?')) await act('task-delete', {id:d.taskDelete}).catch(() => {}); return drawBoard(); }
  if ('changes' in d){ view.changes = !view.changes; view.screen = false; sigs = {}; $('feed').dataset.html = ''; return drawPane(true); }
  if (d.saveComment && cur){ const text = $('cmInput').value.trim(); if (text){ const [path, line] = [d.saveComment.split(':').slice(0, -2).join(':'), d.saveComment.split(':').slice(-2)[0]];
      (comments[cur.name] ||= {})[d.saveComment] = {path, line:+line || 0, side:d.saveComment.split(':').pop(), text}; } openComment = null; $('feed').dataset.html = ''; return drawChanges(cur); }
  if (d.uncomment && cur){ delete (comments[cur.name] || {})[d.uncomment]; $('feed').dataset.html = ''; return drawChanges(cur); }
  if ('sendReview' in d && cur){ try { const r = await act('review', {name:cur.name, comments:Object.values(comments[cur.name] || {})}); comments[cur.name] = {}; hint(r.queued ? 'Comments queued.' : 'Comments sent.'); } catch(e){} $('feed').dataset.html = ''; return drawChanges(cur); }
  if ('commit' in d && (cur || view.kind === 'copy')){ const who = cur ? cur.name : view.name; const m = $('commitMsg').value.trim(); if (!m) return hint('Write a commit message first.', true);
    const p = pendingFor[who] || {count:0, sensitive:[]};
    if (!confirm(`Commit ${p.count} changed file${p.count === 1 ? '' : 's'} on ${who}'s branch?` + (p.sensitive.length ? `\n\nThese look like secrets and would be committed too: ${p.sensitive.join(', ')}` : ''))) return;
    try { const r = await act('commit', {name:who, message:m}); toast(`Committed ${r.commit}.`); } catch(e){} $('feed').dataset.html = ''; return drawChanges({name:who}); }
  if ('pr' in d && cur){ const t = $('prTitle').value.trim(); if (!t) return hint('Write a pull request title first.', true);
    if (!confirm(`Push ${cur.name}'s branch to GitHub and open a draft pull request titled "${t}"?`)) return;
    try { const r = await act('pr', {name:cur.name, title:t}); toast('Draft PR opened: ' + r.url); } catch(e){} return; }
  if (d.unqueue && /^[0-9a-f]{8}$/.test(d.unqueue)) return act('queue-cancel', {id:d.unqueue}).catch(() => {});
  if ('readAll' in d){ await api('/api/notifications-read', {}).catch(() => {}); return refreshInbox(); }
  if (b.id === 'recruitBtn' || 'recruit' in d){ $('recruitDlg').showModal(); faceRecruit(); if (window.Notification && Notification.permission === 'default') Notification.requestPermission(); return; }
  if ('close' in d) return b.closest('dialog').close();
  const s = byName(view.name);
  if ('screen' in d){ view.screen = !view.screen; sigs = {}; $('feed').dataset.html = ''; return drawPane(true); }
  if ('interrupt' in d && s) return act('interrupt', {name:s.name}).catch(() => {});
  if ('dismiss' in d && s){ if (confirm(`Close ${display(s)}? Its conversation is kept and can be resumed.`)) act('close', {name:s.name}).then(r => { if (r.kept) alert(`${s.name}'s copy has uncommitted work, so it was kept at ${r.kept}. You can review it under Left-over copies.`); }).catch(() => {}); return; }
  if ('rename' in d && s) return editInline($('titleText'), s.label || '', s.title || s.name, 60, v => act('label', {name:s.name, label:v}));
  if ('role' in d && s) return editInline($('metaText'), s.role || '', 'Writer, Builder, Reviewer', 30, v => act('role', {name:s.name, role:v}));
  if (d.move && UUID.test(d.move)){
    const t = S.terminal.find(x => x.session_id === d.move) || {};
    $('moveText').textContent = `This types /exit into ${t.name}'s Terminal window, but only if it is idle with nothing typed, then reopens the same conversation here.`;
    $('moveName').value = String(t.name || 'session').toLowerCase().replace(/[^a-z0-9-]/g, '-').slice(0, 30); $('moveDlg').dataset.sid = d.move; $('moveDlg').showModal(); return;
  }
  if (d.answer){
    if (answering || Date.now() - (shownAt[d.prompt] || 0) < 1000) return; // ignore clicks on a question that just appeared
    const n = +d.answer, key = d.prompt + ':' + n;
    if (d.careful && armed !== key){ armed = key; $('feed').dataset.html = ''; return drawPane(false); }
    armed = null; answering = true; document.querySelectorAll('[data-answer]').forEach(x => x.disabled = true);
    try { await act('answer', {name:d.name, prompt_id:d.prompt, option:n, widen:!!d.widen}); } catch(e){}
    answering = false;
  }
});
function faceRecruit(){ const n = $('rName').value; $('recruitFace').innerHTML = sprite(SAFE.test(n) ? n : 'new-agent', 'agent'); }
$('rName').addEventListener('input', faceRecruit);
$('recruitForm').onsubmit = async e => { e.preventDefault(); const name = $('rName').value; $('recruitDlg').close(); hint('Recruiting');
  try { await act('new', {name, cwd:$('rCwd').value, role:$('rRole').value, label:$('rLabel').value, model:$('rModel').value, worktree:$('rWorktree').checked}); go({kind:'chat', name}); } catch(e){} };
$('moveForm').onsubmit = async e => { e.preventDefault(); const name = $('moveName').value; $('moveDlg').close(); hint('Moving');
  try { await act('move', {name, session_id:$('moveDlg').dataset.sid}); go({kind:'chat', name}); } catch(e){} };


/* ---------- remembered tool-step groups ---------- */
document.addEventListener('toggle', e => { const k = e.target.dataset?.steps; if (k) e.target.open ? openSteps.add(k) : openSteps.delete(k); }, true);

/* ---------- jump palette and keys ---------- */
let jumpShown = [], jumpSel = 0;
function jumpItems(){
  return [{label:'Team', hint:'View', v:{kind:'team'}}, {label:'Board', hint:'View', v:{kind:'board'}}, {label:'Inbox', hint:'View', v:{kind:'inbox'}}, {label:'Activity', hint:'View', v:{kind:'log'}},
    {label:'Recruit an agent', hint:'Action', run:() => $('recruitBtn').click()},
    ...S.sessions.map(s => ({label:display(s), name:s.name, hint:`${s.name === 'head' ? 'Leader' : s.role || 'Agent'}, ${WORDS[s.state].toLowerCase()}`, v:{kind:'chat', name:s.name}})),
    ...S.terminal.map(t => ({label:t.title || t.name, hint:'In Terminal', v:{kind:'term', sid:t.session_id}}))];
}
function drawJump(){
  const q = $('jumpInput').value.trim().toLowerCase();
  jumpShown = jumpItems().filter(i => (i.label + ' ' + i.hint + ' ' + (i.name || '')).toLowerCase().includes(q));
  jumpSel = Math.max(0, Math.min(jumpSel, jumpShown.length - 1));
  $('jumpList').innerHTML = jumpShown.map((it, i) => `<button class="jump ${i === jumpSel ? 'on' : ''}" data-jump="${i}">${it.name ? portrait(it.name) : '<div class="portrait"></div>'}<span>${esc(it.label)}</span><small>${esc(it.hint)}</small></button>`).join('')
    || '<div class="empty" style="margin:18px auto">Nothing matches.</div>';
  $('jumpList').querySelector('.on')?.scrollIntoView({block:'nearest'});
}
function openJump(){ $('jumpInput').value = ''; jumpSel = 0; $('jumpDlg').showModal(); drawJump(); $('jumpInput').focus(); }
function runJump(i){ const it = jumpShown[i]; if (!it) return; $('jumpDlg').close(); it.run ? it.run() : go(it.v); }
$('jumpInput').addEventListener('input', () => { jumpSel = 0; drawJump(); });
$('jumpInput').addEventListener('keydown', e => {
  if (e.key === 'ArrowDown'){ e.preventDefault(); jumpSel++; drawJump(); }
  else if (e.key === 'ArrowUp'){ e.preventDefault(); jumpSel--; drawJump(); }
  else if (e.key === 'Enter'){ e.preventDefault(); runJump(jumpSel); }
});
$('jumpDlg').addEventListener('click', e => { if (e.target === $('jumpDlg')) $('jumpDlg').close(); });
document.addEventListener('keydown', e => {
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k'){ e.preventDefault(); return $('jumpDlg').open ? $('jumpDlg').close() : openJump(); }
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement?.tagName || '');
  if (e.key === '/' && !typing && !document.querySelector('dialog[open]') && $('box') && !$('box').disabled){ e.preventDefault(); $('box').focus(); }
});

/* ---------- board: drag cards between lanes ---------- */
document.addEventListener('dragstart', e => { const c = e.target.closest?.('.card-t[data-task]'); if (!c) return; e.dataTransfer.setData('text/plain', c.dataset.task); e.dataTransfer.effectAllowed = 'move'; c.classList.add('dragging'); });
document.addEventListener('dragend', e => { e.target.closest?.('.card-t')?.classList.remove('dragging'); document.querySelectorAll('.lane.over').forEach(l => l.classList.remove('over')); });
document.addEventListener('dragover', e => { const l = e.target.closest?.('[data-lane-drop]'); if (!l) return; e.preventDefault(); document.querySelectorAll('.lane.over').forEach(x => x !== l && x.classList.remove('over')); l.classList.add('over'); });
document.addEventListener('drop', async e => { const l = e.target.closest?.('[data-lane-drop]'); if (!l) return; e.preventDefault(); l.classList.remove('over');
  const id = e.dataTransfer.getData('text/plain'); if (!/^[0-9a-f]{6}$/.test(id)) return;
  try { await act('task-move', {id, lane:l.dataset.laneDrop}); } catch(err){} drawBoard(); });

refresh().then(refreshTeam).then(() => go({kind:'team'}));
setInterval(refresh, 2500); setInterval(refreshTeam, 5000); setInterval(refreshInbox, 4000); refreshInbox();
