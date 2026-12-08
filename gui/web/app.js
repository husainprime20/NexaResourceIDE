/* NexaResource IDE — web UI shell. Talks to Python via window.pywebview.api */
(() => {
'use strict';

/* ───────────────────────── state ───────────────────────── */
const S = {
  pools: [],           // summary rows from backend
  poolIdx: -1,
  files: [],           // files of selected pool
  selFile: -1,         // index into files
  tabs: [],            // {id, kind, title, cache}
  activeTab: 'welcome',
  settings: { rain: true, bands: true, comet: false, spot: true, motion: false },
  scanRunning: false,
  extracting: false,
  recent: [],
};
const $ = (s, r) => (r || document).querySelector(s);
const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const fmtBytes = n => { n = n || 0; if (n < 1024) return n + ' B'; if (n < 1048576) return (n/1024).toFixed(1) + ' KB'; if (n < 1073741824) return (n/1048576).toFixed(1) + ' MB'; return (n/1073741824).toFixed(2) + ' GB'; };
const fmtNum = n => (n||0).toLocaleString('en-US');
const fmtTime = () => { const d = new Date(); return d.toTimeString().slice(0,8); };
const rpc = (name, ...args) => new Promise((resolve, reject) => {
  const b = window.pywebview && window.pywebview.api;
  if (!b || typeof b[name] !== 'function') {
    const err = new Error('Backend bridge not ready (' + name + ')');
    if (name !== 'poll') { try { logLine('err', err.message); } catch (_) {} }
    return reject(err);
  }
  b[name](...args).then(resolve, err => {
    const msg = 'bridge ' + name + ' failed: ' + (err && (err.message || err));
    if (name !== 'poll') logLine('err', msg);
    reject(new Error(msg));
  });
});

/* ───────────────────────── toasts & logs ───────────────────────── */
function toast(msg) {
  let t = $('#toast');
  if (!t) { t = document.createElement('div'); t.id = 'toast'; document.body.appendChild(t); }
  t.textContent = msg;
  t.classList.add('on');
  clearTimeout(t._tm);
  t._tm = setTimeout(() => t.classList.remove('on'), 3400);
}
function logLine(level, msg) {
  const box = $('#outLines'); if (!box) return;
  const div = document.createElement('div');
  div.className = 'line' + (level && level !== 'info' ? ' ' + level : '');
  div.innerHTML = `<span class="t">${fmtTime()}</span><span>${esc(msg)}</span>`;
  box.appendChild(div);
  while (box.children.length > 400) box.removeChild(box.firstChild);
  box.scrollTop = box.scrollHeight;
}
function termLine(msg, cls) {
  const box = $('#termLines'); if (!box) return;
  const div = document.createElement('div');
  div.className = 'line' + (cls ? ' ' + cls : '');
  div.innerHTML = `<span class="t">${fmtTime()}</span><span>${msg}</span>`;
  box.appendChild(div);
  box.scrollTop = box.scrollHeight;
}

/* ───────────────────────── settings ───────────────────────── */
const SET_KEY = 'nexaresource.settings';
function loadSettings() {
  try { Object.assign(S.settings, JSON.parse(localStorage.getItem(SET_KEY) || '{}')); } catch (_) {}
  try { S.recent = JSON.parse(localStorage.getItem('nexaresource.recent') || '[]'); } catch (_) { S.recent = []; }
}
function saveSettings() {
  try { localStorage.setItem(SET_KEY, JSON.stringify(S.settings)); } catch (_) {}
  $('#setRain').classList.toggle('on', S.settings.rain);
  $('#setBands').classList.toggle('on', S.settings.bands);
  $('#setComet').classList.toggle('on', S.settings.comet);
  $('#setSpot').classList.toggle('on', S.settings.spot);
  $('#setMotion').classList.toggle('on', S.settings.motion);
  $('#panel').style.opacity = S.settings.bands ? .55 : 0;
}
function pushRecent(name, path) {
  S.recent = [{ name, path }].concat(S.recent.filter(r => r.path !== path)).slice(0, 5);
  try { localStorage.setItem('nexaresource.recent', JSON.stringify(S.recent)); } catch (_) {}
  renderRecent();
}
function renderRecent() {
  const row = $('#recentRow'); if (!row) return;
  row.innerHTML = '';
  S.recent.forEach(r => {
    const b = document.createElement('button');
    b.className = 'recent-chip'; b.title = r.path;
    b.innerHTML = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><path d="M12 8v5l3 2"/><circle cx="12" cy="12" r="9"/></svg>${esc(r.name)}`;
    b.addEventListener('click', () => startScan(r.path));
    row.appendChild(b);
  });
}

/* ───────────────────────── scan / bridge ───────────────────────── */
let pollTimer = null;
async function startScan(path) {
  if (S.scanRunning) return toast('A scan is already running…');
  try {
    const r = await rpc('start_scan', path || null);
    if (r && r.cancelled) return;
    setScanning(true, 'Opening binary…', 4);
    clearInterval(pollTimer);
    pollTimer = setInterval(pollBridge, 220);
  } catch (e) { toast(e.message || String(e)); }
}
function setScanning(on, msg, pct) {
  S.scanRunning = on;
  $('#scanDot').className = 'side-dot ' + (on ? 'busy' : 'live');
  const pill = $('#stPill');
  pill.textContent = on ? 'SCANNING' : 'READY';
  pill.className = 'st-pill' + (on ? ' busy' : '');
  if (msg) { $('#stMsg').textContent = msg; $('#sideFoot').textContent = msg; }
}
function setReady(msg) {
  S.scanRunning = false;
  $('#scanDot').className = 'side-dot live';
  const pill = $('#stPill'); pill.textContent = 'READY'; pill.className = 'st-pill ok';
  if (msg) { $('#stMsg').textContent = msg; $('#sideFoot').textContent = msg; }
}
async function pollBridge() {
  let r;
  try { r = await rpc('poll'); } catch (_) { return; }
  if (!r) return;
  (r.logs || []).forEach(l => logLine(l.level, l.msg));
  if (r.extract && r.extract.done) {
    S.extracting = false;
    clearInterval(pollTimer); pollTimer = null;
    setReady(`Extracted ${r.extract.count} files → ${r.extract.dir}`);
    showSuccessModal(r.extract.count, r.extract.dir);
    logLine('ok', `Extract All finished: ${r.extract.count} files → ${r.extract.dir}`);
  }
  const sc = r.scan || {};
  if (sc.running) setScanning(true, sc.msg || 'Scanning…', sc.progress || 0);
  else if (sc.done && S.scanRunning && !S.extracting) {
    clearInterval(pollTimer); pollTimer = null;
    if (sc.error) {
      setScanning(false); $('#scanDot').className = 'side-dot';
      $('#stPill').textContent = 'ERROR'; $('#stPill').className = 'st-pill busy';
      logLine('err', 'Scan failed: ' + sc.error);
      toast('Scan failed — see Output');
      return;
    }
    S.pools = sc.pools || [];
    S.poolIdx = -1; S.files = []; S.selFile = -1;
    renderPools(); updateCounts(); setReady(`Loaded ${sc.fileName} — ${S.pools.length} pool(s)`);
    $('#binName').textContent = sc.fileName || 'binary';
    $('#binSub').textContent = sc.filePath || '';
    $('#binCard').classList.add('live');
    $('#stFile').textContent = sc.fileName || '—';
    logLine('ok', `Scan complete: ${S.pools.length} pool(s), ${fmtNum(totalFiles())} files`);
    pushRecent(sc.fileName, sc.filePath);
    if (S.pools.length) selectPool(0);
  }
}

/* ───────────────────────── pool list & tree ───────────────────────── */
function totalFiles() { return S.pools.reduce((a, p) => a + (p.file_count || 0), 0); }
function totalBytes() { return S.pools.reduce((a, p) => a + (p.total_size || 0), 0); }
function updateCounts() {
  $('#poolCount').textContent = S.pools.length;
  $('#treeCount').textContent = S.files.length;
  $('#stCounts').textContent = `${S.pools.length} pools · ${fmtNum(totalFiles())} files · ${fmtBytes(totalBytes())}`;
}
const SPARK = (seed) => {
  // deterministic mini waveform per pool — pure canvas, no deps
  let x = 0; const c = document.createElement('canvas'); c.width = 38; c.height = 38; const g = c.getContext('2d');
  g.clearRect(0, 0, 38, 38); g.strokeStyle = 'rgba(255,255,255,.85)'; g.lineWidth = 1.6; g.lineCap = 'round'; g.beginPath();
  let s = seed * 9301 + 49297;
  for (let i = 0; i <= 12; i++) { s = (s * 9301 + 49297) % 233280; const h = 6 + (s / 233280) * 24; const px = 5 + i * 2.35; g.moveTo(px, 19 - h/2); g.lineTo(px, 19 + h/2); }
  g.stroke(); return c.toDataURL();
};
function renderPools() {
  const list = $('#poolList'); list.innerHTML = '';
  $('#poolEmpty').hidden = S.pools.length !== 0;
  S.pools.forEach((p, i) => {
    const b = document.createElement('button');
    b.className = 'pool-item' + (i === S.poolIdx ? ' sel' : '');
    b.innerHTML = `<img class="pool-spark" src="${SPARK(i + 7)}" alt=""><span class="pool-meta"><b>Pool ${i+1}</b><span>${fmtNum(p.file_count)} files · ${fmtBytes(p.total_size)}</span></span><span class="pool-ver">v${p.version}</span>`;
    b.addEventListener('click', () => selectPool(i));
    list.appendChild(b);
  });
}
async function selectPool(i) {
  S.poolIdx = i; S.selFile = -1;
  renderPools();
  $('#treeEmpty').hidden = true;
  try {
    const r = await rpc('get_files', i);
    S.files = r.files || [];
  } catch (e) { S.files = []; logLine('err', 'Could not list files: ' + e.message); }
  S.flatList = null; $('#filter').value = '';
  buildTree(); updateCounts(); updateInspector();
}
const FILE_ICON = `<svg viewBox="0 0 24 24"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5"/></svg>`;
const DIR_ICON = `<svg viewBox="0 0 24 24"><path d="M3 8a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg>`;
const fileName = p => String(p || '').split('/').filter(Boolean).pop() || 'file';

function buildTree() {
  const host = $('#tree'); host.innerHTML = '';
  const filter = $('#filter').value.trim().toLowerCase();
  const items = S.files.map((f, i) => ({ f, i })).filter(({ f }) =>
    !filter || (f.path || '').toLowerCase().includes(filter) || (f.name || '').toLowerCase().includes(filter));
  if (filter) {
    // flat match view
    const frag = document.createDocumentFragment();
    items.slice(0, 400).forEach(({ f, i }) => frag.appendChild(treeRow(f, i, 0, false)));
    if (items.length > 400) { const d = document.createElement('div'); d.className = 'sec-hint'; d.style.padding = '6px 10px'; d.textContent = `+${items.length - 400} more — refine filter`; frag.appendChild(d); }
    host.appendChild(frag);
    $('#treeEmpty').hidden = items.length !== 0;
    return;
  }
  // nested tree
  const root = { dirs: new Map(), files: [] };
  S.files.forEach((f, i) => {
    const parts = String(f.path || f.name || 'file').split('/').filter(Boolean);
    let node = root;
    parts.slice(0, -1).forEach(seg => {
      if (!node.dirs.has(seg)) node.dirs.set(seg, { dirs: new Map(), files: [] });
      node = node.dirs.get(seg);
    });
    node.files.push({ f, i });
  });
  const renderNode = (node, depth) => {
    const frag = document.createDocumentFragment();
    [...node.dirs.entries()].sort((a, b) => a[0].localeCompare(b[0])).forEach(([name, child]) => {
      const row = treeRow({ name, isDir: true }, -1, depth, true);
      const kids = document.createElement('div'); kids.className = 'tree-kids' + (depth < 1 ? ' on' : '');
      row.addEventListener('click', () => { row.classList.toggle('open'); kids.classList.toggle('on'); });
      if (depth < 1) row.classList.add('open');
      kids.appendChild(renderNode(child, depth + 1));
      frag.appendChild(row); frag.appendChild(kids);
    });
    node.files.sort((a, b) => String(a.f.name).localeCompare(String(b.f.name))).forEach(({ f, i }) => frag.appendChild(treeRow(f, i, depth, false)));
    return frag;
  };
  host.appendChild(renderNode(root, 0));
  $('#treeEmpty').hidden = S.files.length !== 0;
}
function treeRow(f, idx, depth, isDir) {
  const row = document.createElement('button');
  row.className = 'tree-row' + (isDir ? ' dir' : '');
  row.style.paddingLeft = (8 + depth * 14) + 'px';
  if (isDir) row.innerHTML = `<span class="tw">▶</span>${DIR_ICON}<span class="nm">${esc(f.name)}</span>`;
  else {
    row.innerHTML = `<span class="tw"></span>${FILE_ICON}<span class="nm">${esc(fileName(f.path || f.name))}</span>`;
    row.title = f.path || f.name;
    if (idx === S.selFile) row.classList.add('sel');
    row.addEventListener('click', () => selectFile(idx));
  }
  return row;
}
async function selectFile(i) {
  S.selFile = i;
  $$('.tree-row', $('#tree')).forEach(r => r.classList.remove('sel'));
  // find row by rebuilding cheaply: re-render tree selection classes
  buildTreeSel();
  updateInspector();
}
function buildTreeSel() {
  // mark selected by matching title against selected file path
  const target = S.files[S.selFile]; if (!target) return;
  $$('.tree-row', $('#tree')).forEach(r => { if (r.title === (target.path || target.name)) r.classList.add('sel'); });
}

/* ───────────────────────── inspector ───────────────────────── */
const TYPE_META = [
  [/\.(qml)$/i, 'QML', 'Q'], [/\.(js)$/i, 'JS', 'JS'], [/\.(json)$/i, 'JSON', '{ }'],
  [/\.(svg)$/i, 'SVG', '◬'], [/\.(png)$/i, 'PNG', '▧'], [/\.(jpe?g)$/i, 'JPG', '▧'], [/\.(gif)$/i, 'GIF', '▧'], [/\.(webp)$/i, 'WEBP', '▧'], [/\.(ico|bmp)$/i, 'IMG', '▧'],
  [/\.(txt|md)$/i, 'TEXT', 'T'], [/\.(xml|qrc|ui|html|css)$/i, 'XML', '<>'],
];
function kindOf(name) {
  for (const [re, label, short] of TYPE_META) if (re.test(name || '')) return { label, short, re };
  return { label: 'BIN', short: '01', re: null };
}
async function updateInspector() {
  const f = S.files[S.selFile];
  $('#fileCardEmpty').hidden = !!f; $('#fileCard').hidden = !f; $('#inspActions').hidden = !f;
  const props = $('#props');
  const hexMini = $('#hexMini');
  if (!f) {
    props.innerHTML = '<div class="props-empty">—</div>';
    hexMini.textContent = '';
    $('#inspFoot').textContent = 'No selection';
    return;
  }
  const meta = kindOf(f.path || f.name);
  $('#fcName').textContent = fileName(f.path || f.name);
  $('#fcPath').textContent = f.path || f.name || '';
  $('#fcType').textContent = meta.label;
  $('#fcTile').textContent = meta.short;
  const rows = [
    ['Type', meta.label], ['Size', fmtBytes(f.size)], ['Pool', `#${S.poolIdx + 1} (v${(S.pools[S.poolIdx] || {}).version || '?'})`],
    ['Offset', '0x' + (f.entry_offset ?? 0).toString(16).toUpperCase().padStart(8, '0')],
    ['Compressed', f.compressed ? 'Yes (zstd/zlib)' : 'No'],
  ];
  props.innerHTML = rows.map(([k, v]) => `<div class="props-row"><span class="k">${esc(k)}</span><span class="v">${esc(v)}</span></div>`).join('');
  $('#inspFoot').textContent = f.path || f.name || '';
  // hex preview lazily
  try {
    const r = await rpc('preview_bytes', S.poolIdx, S.selFile, 96);
    hexMini.textContent = r.text || '—';
    $('#hexNote').textContent = r.note || '';
  } catch (_) { hexMini.textContent = 'preview unavailable'; }
}

/* ───────────────────────── tabs & viewers ───────────────────────── */
function renderTabs() {
  const host = $('#tabs'); host.innerHTML = '';
  S.tabs.forEach(t => {
    const b = document.createElement('button');
    b.className = 'tab' + (t.id === S.activeTab ? ' on' : '') + (t.kind === 'qml' ? ' qml' : '');
    b.innerHTML = `<span class="tdot"></span><span>${esc(t.title)}</span>${t.id !== 'welcome' ? '<span class="x" title="Close">×</span>' : ''}`;
    b.addEventListener('click', e => { if (e.target.classList.contains('x')) return closeTab(t.id); activateTab(t.id); });
    host.appendChild(b);
  });
}
function activateTab(id) {
  S.activeTab = id;
  const t = S.tabs.find(x => x.id === id);
  $$('.tab-page').forEach(p => p.hidden = true);
  if (!t) { $('#pageWelcome').hidden = false; renderTabs(); return; }
  const page = { welcome: '#pageWelcome', qml: '#pageEditor', text: '#pageEditor', image: '#pageImage', hex: '#pageHex' }[t.kind] || '#pageWelcome';
  $(page).hidden = false;
  renderTabs();
  if (t.kind === 'qml' || t.kind === 'text') paintEditor(t);
  else if (t.kind === 'image') paintImage(t);
  else if (t.kind === 'hex') paintHex(t);
}
function closeTab(id) {
  const i = S.tabs.findIndex(t => t.id === id); if (i < 0 || id === 'welcome') return;
  S.tabs.splice(i, 1);
  if (S.activeTab === id) activateTab((S.tabs[i - 1] || S.tabs[0] || { id: 'welcome' }).id);
  renderTabs();
}
function openResourceTab(payload) {
  const id = `res:${S.poolIdx}:${S.selFile}`;
  let t = S.tabs.find(x => x.id === id);
  const fname = fileName(payload.name || 'file');
  const kind = payload.kind === 'image' ? 'image' : (payload.kind === 'hex' ? 'hex' : 'qml');
  if (!t) { t = { id, kind, title: fname.length > 26 ? fname.slice(0, 24) + '…' : fname, cache: payload }; S.tabs.push(t); }
  else { t.cache = payload; t.kind = kind; }
  activateTab(id);
}
function paintEditor(t) {
  const c = t.cache; if (!c) return;
  $('#editArea').value = c.text || '';
  $('#editMeta').textContent = `${(c.lang || 'TEXT').toUpperCase()} · ${fmtNum((c.text || '').length)} chars · UTF-8`;
  highlightNow();
}
function highlightNow() {
  const src = $('#editArea').value;
  $('#hlLayer').innerHTML = highlightCode(src) + '\n';
  $('#hlLayer').scrollTop = $('#editArea').scrollTop; $('#hlLayer').scrollLeft = $('#editArea').scrollLeft;
}
const RX = /(\/\*[\s\S]*?\*\/|\/\/[^\n]*)|("(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|`(?:[^`\\]|\\.)*`)|\b(\d[\d_]*(?:\.\d+)?)\b|\b(import|as|on|property|readonly|required|signal|function|return|if|else|for|while|switch|case|default|break|continue|try|catch|finally|throw|new|in|of|var|let|const|true|false|null|undefined|enum)\b|([A-Za-z_][\w]*)(?=\s*:)|\b([A-Z][A-Za-z0-9_]*)\b/g;
function highlightCode(src) {
  let out = '', last = 0, m;
  while ((m = RX.exec(src))) {
    out += esc(src.slice(last, m.index));
    if (m[1]) out += `<span class="tk-com">${esc(m[1])}</span>`;
    else if (m[2]) out += `<span class="tk-str">${esc(m[2])}</span>`;
    else if (m[3]) out += `<span class="tk-num">${esc(m[3])}</span>`;
    else if (m[4]) out += `<span class="tk-key">${esc(m[4])}</span>`;
    else if (m[5]) out += `<span class="tk-prop">${esc(m[5])}</span>`;
    else if (m[6]) out += `<span class="tk-type">${esc(m[6])}</span>`;
    last = m.index + m[0].length;
  }
  return out + esc(src.slice(last));
}
function paintImage(t) {
  const c = t.cache; if (!c) return;
  $('#imgView').src = c.dataUrl || '';
  $('#imgMeta').textContent = `${c.name || ''} — ${fmtBytes(c.size || 0)}`;
}
function paintHex(t) { $('#hexView').innerHTML = colorizeHex(t.cache && t.cache.dump || ''); }
function colorizeHex(dump) {
  return esc(dump).split('\n').map(line => {
    const m = line.match(/^([0-9a-fA-F]+):(.*?)(  .*)?$/);
    if (!m) return `<span class="hc">${line}</span>`;
    return `<span class="ho">${m[1]}</span>:<span class="ha">${m[2]}</span><span class="hc">${m[3] || ''}</span>`;
  }).join('\n');
}
async function openSelected() {
  if (S.poolIdx < 0 || S.selFile < 0) return toast('Select a resource first');
  try {
    const payload = await rpc('read_resource', S.poolIdx, S.selFile);
    if (payload.kind === 'error') return toast(payload.msg || 'Cannot read resource');
    openResourceTab(payload);
    logLine('info', `Opened ${payload.name}`);
  } catch (e) { toast(e.message); }
}

/* ───────────────────────── command palette ───────────────────────── */
const COMMANDS = [
  { t: 'Open binary…', d: 'Pick a PE file with Qt resources', k: 'Ctrl+O', ico: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>', run: () => startScan(null) },
  { t: 'Rescan current binary', d: 'Re-run pool detection (F5)', k: 'F5', ico: '<path d="M21 12a9 9 0 1 1-2.6-6.3M21 3v6h-6"/>', run: () => rescan() },
  { t: 'Extract all resources', d: 'Dump every payload to a folder', k: '', ico: '<path d="M12 3v12M8 7l4-4 4 4M4 17v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/>', run: () => extractAll() },
  { t: 'Save editor a copy…', d: 'Export the active document (Ctrl+S)', k: 'Ctrl+S', ico: '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M17 21v-8H7v8M7 3v5h8"/>', run: () => saveEditorCopy() },
  { t: 'Close active tab', d: 'Close the current editor tab (Ctrl+W)', k: 'Ctrl+W', ico: '<path d="M6 6l12 12M18 6L6 18"/>', run: () => closeTab(S.activeTab) },
  { t: 'Toggle output panel', d: 'Show / hide OUTPUT & TERMINAL (Ctrl+`)', k: 'Ctrl+`', ico: '<path d="M4 5h16M4 12h16M4 19h10"/>', run: () => toggleDock() },
  { t: 'Focus filter', d: 'Filter the resource tree (Ctrl+/)', k: 'Ctrl+/', ico: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>', run: () => $('#filter').focus() },
  { t: 'About NexaResource IDE', d: 'Version, build and feature list', k: '', ico: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 8h.01"/>', run: () => showAbout() },
];
let palIdx = 0;
function openPalette() { $('#palette').classList.add('on'); $('#palette').setAttribute('aria-hidden', 'false'); $('#paletteInput').value = ''; renderPalette(''); setTimeout(() => $('#paletteInput').focus(), 30); }
function closePalette() { $('#palette').classList.remove('on'); $('#palette').setAttribute('aria-hidden', 'true'); }
function renderPalette(q) {
  q = q.trim().toLowerCase();
  const hits = COMMANDS.filter(c => !q || c.t.toLowerCase().includes(q) || c.d.toLowerCase().includes(q));
  palIdx = 0;
  $('#paletteList').innerHTML = hits.length
    ? hits.map((c, i) => `<button class="pal-item${i === 0 ? ' sel' : ''}" data-i="${i}"><span class="pi-ico"><svg viewBox="0 0 24 24">${c.ico}</svg></span><span><b>${esc(c.t)}</b><span>${esc(c.d)}</span></span>${c.k ? `<span class="pk">${esc(c.k)}</span>` : ''}</button>`).join('')
    : '<div class="pal-empty">No matching commands</div>';
  $$('.pal-item', $('#paletteList')).forEach(btn => btn.addEventListener('click', () => { const c = hits[+btn.dataset.i]; closePalette(); c.run(); }));
  $('#paletteList')._hits = hits;
}
function paletteNav(dir) {
  const hits = $('#paletteList')._hits || []; if (!hits.length) return;
  palIdx = (palIdx + dir + hits.length) % hits.length;
  $$('.pal-item', $('#paletteList')).forEach((el, i) => el.classList.toggle('sel', i === palIdx));
}
function paletteRun() {
  const hits = $('#paletteList')._hits || []; const c = hits[palIdx]; if (!c) return;
  closePalette(); c.run();
}

/* ───────────────────────── actions ───────────────────────── */
async function rescan() {
  if (!S.pools.length && !$('#binName').textContent.includes('.')) return startScan(null);
  try { const p = await rpc('current_path'); if (p && p.path) startScan(p.path); } catch (e) { toast(e.message); }
}
async function extractAll() {
  try {
    const r = await rpc('extract_all');
    if (r && r.started) {
      logLine('info', 'Extraction started → ' + r.dir);
      S.extracting = true;
      const pill = $('#stPill'); pill.textContent = 'EXTRACTING'; pill.className = 'st-pill busy';
      $('#stMsg').textContent = 'Extracting resources…';
      clearInterval(pollTimer); pollTimer = setInterval(pollBridge, 250);
    }
    else if (r && r.error) toast(r.error);
  } catch (e) { toast(e.message); }
}
async function extractSelected() {
  if (S.poolIdx < 0 || S.selFile < 0) return toast('Select a resource first');
  try {
    const r = await rpc('extract_selected', S.poolIdx, S.selFile);
    if (r && r.path) { toast('Saved → ' + r.path); logLine('ok', 'Extracted → ' + r.path); }
  } catch (e) { toast(e.message); }
}
async function saveEditorCopy() {
  const content = $('#editArea').value;
  if (!content) return toast('Editor is empty');
  const t = S.tabs.find(x => x.id === S.activeTab);
  try {
    const r = await rpc('save_editor_copy', (t && t.title) || 'resource.qml', content);
    if (r && r.path) { toast('Saved → ' + r.path); logLine('ok', 'Saved a copy → ' + r.path); }
  } catch (e) { toast(e.message); }
}
function showAbout() {
  logLine('info', 'NexaResource IDE v3.1.0 — Qt resource workbench. Scans v1/v2/v3 qres pools; edits QML/JS; extracts & patches PE-embedded payloads.');
  toast('NexaResource IDE v3.1.0');
}
function toggleDock() { $('#dock').classList.toggle('collapsed'); }

/* ───────────────────────── success modal ───────────────────────── */
let mFx = null, mPieces = [], mRun = false;
function showSuccessModal(count, dir) {
  const modal = $('#modal');
  $('#modalSub').textContent = `${fmtNum(count)} files written to disk.`;
  $('#modalChips').innerHTML = `<span class="chip-ok">✓ ${fmtNum(count)} files</span><span class="chip-ok">📁 ${esc(String(dir).slice(-46))}</span>`;
  modal.classList.add('show'); modal.setAttribute('aria-hidden', 'false');
  const cvs = $('#mfx'); const g = cvs.getContext('2d');
  cvs.width = innerWidth; cvs.height = innerHeight;
  mPieces = [];
  for (let i = 0; i < 90; i++) mPieces.push({ x: Math.random() * cvs.width, y: -40 - Math.random() * cvs.height * .5, w: 4 + Math.random() * 7, h: 6 + Math.random() * 10, vy: 1.6 + Math.random() * 2.4, vx: -1 + Math.random() * 2, rot: Math.random() * 6.3, vr: -.06 + Math.random() * .12, hue: [ '#f5f5f7', '#6ee7b7', '#a5b4fc', '#fcd34d' ][i % 4] });
  if (!mRun) { mRun = true; requestAnimationFrame(mTick); }
  setTimeout(() => $('#modalDone').focus(), 120);
}
function mTick() {
  const modal = $('#modal'); if (!modal.classList.contains('show')) { mRun = false; return; }
  const cvs = $('#mfx'), g = cvs.getContext('2d');
  g.clearRect(0, 0, cvs.width, cvs.height);
  mPieces.forEach(p => { p.y += p.vy; p.x += p.vx; p.rot += p.vr; if (p.y > cvs.height + 20) { p.y = -20; p.x = Math.random() * cvs.width; }
    g.save(); g.translate(p.x, p.y); g.rotate(p.rot); g.globalAlpha = .92; g.fillStyle = p.hue; g.fillRect(-p.w/2, -p.h/2, p.w, p.h); g.restore(); });
  requestAnimationFrame(mTick);
}
function hideSuccessModal() { $('#modal').classList.remove('show'); $('#modal').setAttribute('aria-hidden', 'true'); }

/* ───────────────────────── ambient canvas FX ───────────────────────── */
const fx = $('#fx'); const fctx = fx.getContext('2d');
let W = 0, H = 0;
function fxResize() { W = fx.width = innerWidth; H = fx.height = innerHeight; }
fxResize(); addEventListener('resize', fxResize);
const drops = [], comets = [];
let spot = { x: -999, y: -999 };
function spawnDrop() {
  drops.push({ x: Math.random() * W, y: -12, r: .8 + Math.random() * 2.1, vy: .5 + Math.random() * 1.6, wob: Math.random() * 6.3, op: .25 + Math.random() * .4 });
}
function fxTick() {
  if (S.settings.motion) { fctx.clearRect(0, 0, W, H); requestAnimationFrame(fxTick); return; }
  fctx.clearRect(0, 0, W, H);
  const t = performance.now() / 1000;
  // drifting light bands
  if (S.settings.bands) {
    const g1 = fctx.createLinearGradient(0, 0, W, H);
    const a = .05 + .035 * Math.sin(t * .35);
    g1.addColorStop(0, 'rgba(255,255,255,0)');
    g1.addColorStop(.35 + .1 * Math.sin(t * .22), `rgba(255,255,255,${a})`);
    g1.addColorStop(.6, 'rgba(255,255,255,0)');
    fctx.fillStyle = g1; fctx.fillRect(0, 0, W, H);
  }
  // rain on glass
  if (S.settings.rain) {
    if (drops.length < 46 && Math.random() < .45) spawnDrop();
    for (let i = drops.length - 1; i >= 0; i--) {
      const d = drops[i]; d.y += d.vy; d.x += Math.sin(t * 1.6 + d.wob) * .35;
      const grad = fctx.createRadialGradient(d.x, d.y, 0, d.x, d.y, d.r * 3.2);
      grad.addColorStop(0, `rgba(255,255,255,${d.op + .22})`); grad.addColorStop(.45, `rgba(255,255,255,${d.op * .35})`); grad.addColorStop(1, 'rgba(255,255,255,0)');
      fctx.fillStyle = grad; fctx.beginPath(); fctx.arc(d.x, d.y, d.r * 3.2, 0, 6.3); fctx.fill();
      if (d.y > H + 16) drops.splice(i, 1);
    }
  }
  // edge comet
  if (S.settings.comet) {
    if (comets.length === 0 && Math.random() < .012) comets.push({ p: 0 });
    for (let i = comets.length - 1; i >= 0; i--) {
      const c = comets[i]; c.p += .0038;
      const per = 2 * (W + H); let d = c.p * per, x, y;
      if (d < W) { x = d; y = 0; } else if (d < W + H) { x = W; y = d - W; } else if (d < 2 * W + H) { x = W - (d - W - H); y = H; } else { x = 0; y = H - (d - 2 * W - H); }
      const tail = 90, grd = fctx.createLinearGradient(x, y, x - (x > W/2 ? 1 : -1) * tail * .2, y + tail * .12);
      grd.addColorStop(0, 'rgba(255,255,255,.95)'); grd.addColorStop(1, 'rgba(255,255,255,0)');
      fctx.strokeStyle = grd; fctx.lineWidth = 2.2; fctx.shadowBlur = 14; fctx.shadowColor = '#fff';
      fctx.beginPath(); fctx.moveTo(x, y); fctx.lineTo(x - tail * .35, y + tail * .12); fctx.stroke(); fctx.shadowBlur = 0;
      if (c.p >= 1) comets.splice(i, 1);
    }
  }
  // cursor spotlight
  if (S.settings.spot && spot.x > -100) {
    const g = fctx.createRadialGradient(spot.x, spot.y, 0, spot.x, spot.y, 240);
    g.addColorStop(0, 'rgba(255,255,255,.055)'); g.addColorStop(1, 'rgba(255,255,255,0)');
    fctx.fillStyle = g; fctx.fillRect(0, 0, W, H);
  }
  requestAnimationFrame(fxTick);
}

/* ───────────────────────── custom cursor ───────────────────────── */
const dot = $('#cdot'), ring = $('#cring');
let rx = innerWidth / 2, ry = innerHeight / 2, mx = rx, my = ry;
addEventListener('mousemove', e => {
  mx = e.clientX; my = e.clientY; spot.x = mx; spot.y = my;
  dot.style.transform = `translate(${mx}px,${my}px) translate(-50%,-50%)`;
  const over = e.target.closest('button, input, textarea, .tree-row, .pool-item, .tab, .set-row, a');
  ring.classList.toggle('grow', !!over);
});
addEventListener('mouseleave', () => { spot.x = -999; });
(function cursorTick() {
  rx += (mx - rx) * .18; ry += (my - ry) * .18;
  ring.style.transform = `translate(${rx}px,${ry}px) translate(-50%,-50%)`;
  requestAnimationFrame(cursorTick);
})();

/* ───────────────────────── terminal ───────────────────────── */
async function termExec(raw) {
  const cmd = raw.trim(); if (!cmd) return;
  termLine(`<b>nexaresource&gt;</b> ${esc(cmd)}`);
  const [c, ...rest] = cmd.toLowerCase().split(/\s+/);
  const arg = rest.join(' ');
  switch (c) {
    case 'help': termLine('Commands — help · pools · resources · open · analyze · extract · clear'); break;
    case 'pools':
      if (!S.pools.length) termLine('No pools loaded — open a binary first.');
      S.pools.forEach((p, i) => termLine(`Pool ${i + 1} [v${p.version}] — ${fmtNum(p.file_count)} files · ${fmtBytes(p.total_size)}`));
      break;
    case 'resources': {
      if (!S.pools.length) return termLine('No pools loaded.');
      termLine('Listing first 8 entries of each pool…');
      for (let i = 0; i < S.pools.length; i++) {
        try { const r = await rpc('get_files', i); (r.files || []).slice(0, 8).forEach(f => termLine(`  [pool ${i + 1}] ${esc(f.path || f.name)}`)); if ((r.files || []).length > 8) termLine(`  … and ${r.files.length - 8} more`); } catch (_) {}
      }
      break;
    }
    case 'open': startScan(null); break;
    case 'analyze': case 'rescan': rescan(); break;
    case 'extract': extractSelected(); break;
    case 'clear': $('#termLines').innerHTML = ''; break;
    default: termLine(`Unknown command: ${esc(c)} — try 'help'`, 'warn');
  }
}

/* ───────────────────────── window chrome ───────────────────────── */
function bindChrome() {
  $('#tbMin').addEventListener('click', () => rpc('win_minimize').catch(() => {}));
  $('#tbMax').addEventListener('click', () => rpc('win_toggle_max').catch(() => {}));
  $('#tbClose').addEventListener('click', () => rpc('win_close').catch(() => window.close()));
  $('#tbSettings').addEventListener('click', toggleSettings);
}
function toggleSettings() {
  const on = !$('#settings').classList.contains('on');
  $('#settings').classList.toggle('on', on); $('#scrim').classList.toggle('on', on);
  $('#settings').setAttribute('aria-hidden', String(!on));
}
function bindSettings() {
  const bind = (id, key, fn) => $(id).addEventListener('click', () => { S.settings[key] = !S.settings[key]; saveSettings(); if (fn) fn(S.settings[key]); });
  bind('#setRain', 'rain'); bind('#setBands', 'bands'); bind('#setComet', 'comet'); bind('#setSpot', 'spot');
  bind('#setMotion', 'motion', () => { const fx = $('#fx'); if (S.settings.motion) { fx.getContext('2d').clearRect(0, 0, fx.width, fx.height); } });
  $('#setClose').addEventListener('click', toggleSettings);
  $('#scrim').addEventListener('click', toggleSettings);
}

/* ───────────────────────── boot ───────────────────────── */
function bindAll() {
  $('#heroOpen').addEventListener('click', () => startScan(null));
  $('#heroPalette').addEventListener('click', openPalette);
  $('#binBrowse').addEventListener('click', () => startScan(null));
  $('#poolOpenBtn').addEventListener('click', () => startScan(null));
  $('#filter').addEventListener('input', buildTree);
  $('#actOpen').addEventListener('click', openSelected);
  $('#actExtract').addEventListener('click', extractSelected);
  const copyPath = () => { const f = S.files[S.selFile]; if (f) { try { navigator.clipboard.writeText(f.path || f.name); toast('Path copied'); } catch (_) {} } };
  $('#actCopy').addEventListener('click', copyPath);
  $('#inspCopy').addEventListener('click', copyPath);
  $('#editSave').addEventListener('click', saveEditorCopy);
  $('#editArea').addEventListener('input', highlightNow);
  $('#editArea').addEventListener('scroll', () => { $('#hlLayer').scrollTop = $('#editArea').scrollTop; $('#hlLayer').scrollLeft = $('#editArea').scrollLeft; });
  $('#dockCollapse').addEventListener('click', toggleDock);
  $('#dockClear').addEventListener('click', () => { $('#outLines').innerHTML = ''; $('#termLines').innerHTML = ''; });
  $$('.dock-tab').forEach(b => b.addEventListener('click', () => {
    $$('.dock-tab').forEach(x => x.classList.toggle('on', x === b));
    $('#dockOut').hidden = b.dataset.dock !== 'out';
    $('#dockTerm').hidden = b.dataset.dock !== 'term';
    if (b.dataset.dock === 'term') $('#termInput').focus();
  }));
  $('#termInput').addEventListener('keydown', e => { if (e.key === 'Enter') { termExec(e.target.value); e.target.value = ''; } });
  $('#paletteInput').addEventListener('input', e => renderPalette(e.target.value));
  $('#paletteInput').addEventListener('keydown', e => {
    if (e.key === 'ArrowDown') { e.preventDefault(); paletteNav(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); paletteNav(-1); }
    else if (e.key === 'Enter') { e.preventDefault(); paletteRun(); }
    else if (e.key === 'Escape') closePalette();
  });
  $('#palette').addEventListener('click', e => { if (e.target.id === 'palette') closePalette(); });
  $('#modalDone').addEventListener('click', hideSuccessModal);
  $('#scrim');
  bindChrome(); bindSettings();
  // tree double-click to open (selects the row first, like a native tree)
  $('#tree').addEventListener('dblclick', e => {
    const row = e.target.closest('.tree-row:not(.dir)');
    if (!row) return;
    const idx = S.files.findIndex(f => (f.path || f.name) === row.title);
    if (idx >= 0) { S.selFile = idx; buildTreeSel(); updateInspector(); }
    openSelected();
  });
  // global keys
  addEventListener('keydown', e => {
    const mod = e.ctrlKey || e.metaKey;
    if (mod && (e.key === 'k' || e.key === 'K')) { e.preventDefault(); openPalette(); }
    else if (mod && (e.key === 'o' || e.key === 'O')) { e.preventDefault(); startScan(null); }
    else if (mod && (e.key === 's' || e.key === 'S')) { e.preventDefault(); saveEditorCopy(); }
    else if (mod && (e.key === 'w' || e.key === 'W')) { e.preventDefault(); closeTab(S.activeTab); }
    else if (mod && e.key === '`') { e.preventDefault(); toggleDock(); }
    else if (mod && e.key === '/') { e.preventDefault(); $('#filter').focus(); }
    else if (mod && (e.key === 'f' || e.key === 'F')) { e.preventDefault(); $('#filter').focus(); }
    else if (e.key === 'F5') { e.preventDefault(); rescan(); }
    else if (e.key === 'Escape') { closePalette(); if ($('#settings').classList.contains('on')) toggleSettings(); hideSuccessModal(); }
    else if (e.key === '/' && !/INPUT|TEXTAREA/.test((e.target.tagName || ''))) { e.preventDefault(); $('#filter').focus(); }
  });
  // drag & drop (best-effort; webviews may not expose full path)
  addEventListener('dragover', e => { e.preventDefault(); });
  addEventListener('drop', e => {
    e.preventDefault();
    const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
    const p = f && (f.path || f.mozFullPath);
    if (p && /\.(exe|dll|bin|qrc)$/i.test(p)) startScan(p);
    else toast('Drop not supported by this webview — use Open (Ctrl+O)');
  });
}
window.addEventListener('error', e => { try { logLine('err', 'JS error: ' + (e.message || 'unknown')); } catch (_) {} });
window.addEventListener('unhandledrejection', e => {
  try { logLine('err', 'async error: ' + ((e.reason && (e.reason.message || e.reason)) || 'unknown')); } catch (_) {}
});
function boot() {
  loadSettings(); saveSettings(); bindAll(); renderRecent();
  S.tabs = [{ id: 'welcome', kind: 'welcome', title: 'Welcome' }];
  activateTab('welcome');
  requestAnimationFrame(fxTick);
  logLine('info', 'NexaResource IDE v3.1.0 ready. Open a Qt binary to begin.');
  const bridge = window.pywebview && window.pywebview.api;
  logLine(bridge ? 'ok' : 'err', bridge ? 'Backend bridge connected (pywebview).'
                                       : 'Backend bridge MISSING — this build cannot talk to Python.');
  if (!bridge) toast('Backend bridge missing — see Output');
}
boot();
})();
