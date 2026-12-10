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
  settings: { rain: true, bands: true, comet: false, spot: true, motion: false,
              theme: 'mono', showExplorer: true, showInspector: true, showDock: true },
  kindFilter: 'all',
  scanRunning: false,
  extracting: false,
  patching: false,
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

const THEME_NAMES = { mono: 'Mono Glass', graphite: 'Graphite', midnight: 'Midnight' };
const THEME_CMD = { themeMono: 'mono', themeGraphite: 'graphite', themeMidnight: 'midnight' };
function applyTheme(name) {
  S.settings.theme = THEME_NAMES[name] ? name : 'mono';
  document.body.dataset.theme = S.settings.theme;
  try { localStorage.setItem(SET_KEY, JSON.stringify(S.settings)); } catch (_) {}
  $$('[data-cmd^="theme"]').forEach(b => b.classList.toggle('on', THEME_CMD[b.dataset.cmd] === S.settings.theme));
  $$('.theme-sw').forEach(b => b.classList.toggle('on', b.dataset.theme === S.settings.theme));
  logLine('info', 'Theme — ' + THEME_NAMES[S.settings.theme]);
}
const PANEL_CMD = { toggleExplorer: 'showExplorer', toggleInspector: 'showInspector', toggleDock: 'showDock' };
function applyPanelVisibility() {
  document.body.classList.toggle('hide-explorer', !S.settings.showExplorer);
  document.body.classList.toggle('hide-inspector', !S.settings.showInspector);
  document.body.classList.toggle('hide-dock', !S.settings.showDock);
  Object.keys(PANEL_CMD).forEach(cmd => $$(`[data-cmd="${cmd}"]`).forEach(b => b.classList.toggle('on', !!S.settings[PANEL_CMD[cmd]])));
  try { localStorage.setItem(SET_KEY, JSON.stringify(S.settings)); } catch (_) {}
}
function togglePanel(key) { S.settings[key] = !S.settings[key]; applyPanelVisibility(); }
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
  if (sc.running) { setScanning(true, sc.msg || 'Scanning…', sc.progress || 0); $('#toolStatus').textContent = 'SCANNING…'; }
  else if (sc.done && S.scanRunning && !S.extracting) {
    clearInterval(pollTimer); pollTimer = null;
    if (sc.error) {
      setScanning(false); $('#scanDot').className = 'side-dot';
      $('#stPill').textContent = 'ERROR'; $('#stPill').className = 'st-pill busy';
      $('#toolStatus').textContent = 'ERROR';
      logLine('err', 'Scan failed: ' + sc.error);
      toast('Scan failed — see Output');
      return;
    }
    S.pools = sc.pools || [];
    S.poolIdx = -1; S.files = []; S.selFile = -1;
    S.binaryLoaded = true; S.arch = sc.arch || 'unknown';
    renderPools(); updateCounts(); setReady(`Loaded ${sc.fileName} — ${S.pools.length} pool(s)`);
    $('#binName').textContent = sc.fileName || 'binary';
    $('#binSub').textContent = sc.filePath || '';
    $('#binCard').classList.add('live');
    $('#stFile').textContent = sc.fileName || '—';
    $('#tbPillText').textContent = 'NexaResource — ' + (sc.fileName || 'binary');
    $('#toolStatus').textContent = 'READY';
    $('#welcomeStats').textContent = `${fmtNum(totalFiles())} resources · PE ${S.arch !== 'unknown' ? S.arch : ''} · Qt`.replace('  ', ' ');
    logLine('ok', `Scan complete: ${S.pools.length} pool(s), ${fmtNum(totalFiles())} files`);
    pushRecent(sc.fileName, sc.filePath);
    if (S.pools.length) selectPool(0);
  }
}


/* ───────────────────────── type filter dropdown ───────────────────────── */
const KIND_LABELS = { all: 'All', qml: 'QML', js: 'JS', img: 'Images', text: 'Text', other: 'Other' };
function closeTypePop() { const w = $('#typeFilterWrap'); if (w) { w.classList.remove('open'); $('#typeFilterBtn').setAttribute('aria-expanded', 'false'); } }
function bindTypeFilter() {
  const wrap = $('#typeFilterWrap'); if (!wrap) return;
  $('#typeFilterBtn').addEventListener('click', e => {
    e.stopPropagation();
    const open = wrap.classList.toggle('open');
    $('#typeFilterBtn').setAttribute('aria-expanded', String(open));
  });
  $$('.kd-item', wrap).forEach(item => item.addEventListener('click', () => {
    S.kindFilter = item.dataset.kind || 'all';
    $('#typeFilterLabel').textContent = KIND_LABELS[S.kindFilter] || 'All';
    $$('.kd-item', wrap).forEach(x => { const on = x === item; x.classList.toggle('on', on); x.setAttribute('aria-selected', String(on)); });
    closeTypePop(); buildTree();
  }));
  document.addEventListener('click', closeTypePop);
}

/* ───────────────────────── pool list & tree ───────────────────────── */
function totalFiles() { return S.pools.reduce((a, p) => a + (p.file_count || 0), 0); }
function totalBytes() { return S.pools.reduce((a, p) => a + (p.total_size || 0), 0); }
function updateCounts() {
  $('#poolCount').textContent = S.pools.length;
  $('#nodesLabel').textContent = fmtNum(S.files.length) + ' nodes';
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
  const kindFilter = S.kindFilter || 'all';
  const kindOfName = n => {
    const e = (String(n || '').split('.').pop() || '').toLowerCase();
    if (e === 'qml') return 'qml';
    if (e === 'js' || e === 'mjs' || e === 'es6') return 'js';
    if (['png','jpg','jpeg','gif','webp','svg','ico','bmp','tga'].includes(e)) return 'img';
    if (['txt','md','json','xml','qrc','ui','css','html','htm','ini','cfg','conf','csv','log','yaml','yml','frag','vert','glsl'].includes(e)) return 'text';
    return 'other';
  };
  const matches = f => {
    const hay = ((f.path || '') + ' ' + (f.name || '')).toLowerCase();
    if (filter && !hay.includes(filter)) return false;
    if (kindFilter !== 'all' && kindOfName(f.path || f.name) !== kindFilter) return false;
    return true;
  };
  const items = S.files.map((f, i) => ({ f, i })).filter(({ f }) => matches(f));
  if (filter || kindFilter !== 'all') {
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
    if (!matches(f)) return;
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
  if (isDir) row.innerHTML = `<span class="tw">▶</span>${DIR_ICON}<span class="nm">${esc(f.name)}</span><span class="sz"></span>`;
  else {
    row.innerHTML = `<span class="tw"></span>${FILE_ICON}<span class="nm">${esc(fileName(f.path || f.name))}</span><span class="sz">${fmtBytes(f.size || 0)}</span>`;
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
    b.className = 'tab' + (t.id === S.activeTab ? ' on' : '') + (t.kind === 'qml' ? ' qml' : '') + (t.dirty ? ' dirty' : '');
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
  if (!t) { t = { id, kind, title: fname.length > 26 ? fname.slice(0, 24) + '…' : fname, cache: payload, dirty: false }; S.tabs.push(t); }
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
  { t: 'Save patch as…', d: 'Export the active document (Ctrl+S)', k: 'Ctrl+S', ico: '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M17 21v-8H7v8M7 3v5h8"/>', run: () => saveEditorCopy() },
  { t: 'Strip AOT (QV4)', d: 'Invalidate embedded bytecode — backup is written first', k: '', ico: '<path d="M4 7h16M4 12h16M4 17h10"/><circle cx="19" cy="17" r="2.4"/>', run: () => stripAot() },
  { t: 'Patch active tab', d: 'Write this buffer back into the binary (F7)', k: 'F7', ico: '<path d="M14.5 4.5l5 5L9 20H4v-5z"/><path d="M12.5 6.5l5 5"/>', run: () => patchSelected() },
  { t: 'Rebuild binary', d: 'Patch every edited tab + strip QV4 + re-scan (Ctrl+F7)', k: 'Ctrl+F7', ico: '<path d="M4 12a8 8 0 0 1 13.6-5.7M20 4v5h-5"/><path d="M20 12a8 8 0 0 1-13.6 5.7M4 20v-5h5"/>', run: () => rebuildAll() },
  { t: 'Toggle Explorer', d: 'Show / hide the file explorer (Ctrl+1)', k: 'Ctrl+1', ico: '<path d="M4 6h16M4 12h10M4 18h10"/>', run: () => togglePanel('showExplorer') },
  { t: 'Toggle Inspector', d: 'Show / hide the inspector (Ctrl+2)', k: 'Ctrl+2', ico: '<rect x="13" y="3" width="8" height="18" rx="1.5"/><path d="M3 6h6M3 12h6M3 18h6"/>', run: () => togglePanel('showInspector') },
  { t: 'Theme — Mono Glass', d: 'Default mono glass finish', k: '', ico: '<circle cx="12" cy="12" r="8"/>', run: () => applyTheme('mono') },
  { t: 'Theme — Graphite', d: 'Warm neutral graphite finish', k: '', ico: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3"/>', run: () => applyTheme('graphite') },
  { t: 'Theme — Midnight', d: 'Deep slate midnight finish', k: '', ico: '<path d="M20 13A8 8 0 1 1 11 4a7 7 0 0 0 9 9z"/>', run: () => applyTheme('midnight') },
  { t: 'Close active tab', d: 'Close the current editor tab (Ctrl+W)', k: 'Ctrl+W', ico: '<path d="M6 6l12 12M18 6L6 18"/>', run: () => closeTab(S.activeTab) },
  { t: 'Toggle output panel', d: 'Show / hide OUTPUT & TERMINAL (Ctrl+`)', k: 'Ctrl+`', ico: '<path d="M4 5h16M4 12h16M4 19h10"/>', run: () => toggleDock() },
  { t: 'Focus filter', d: 'Filter the resource tree (Ctrl+/)', k: 'Ctrl+/', ico: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>', run: () => $('#filter').focus() },
  { t: 'Keyboard shortcuts', d: 'Default keymap sheet (F1)', k: 'F1', ico: '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M7 10h.01M12 10h.01M17 10h.01M7 14h10"/>', run: () => toggleShortcuts(true) },
  { t: 'About NexaResource IDE', d: 'Version, live profiles & links', k: '', ico: '<circle cx="12" cy="12" r="9"/><path d="M12 11v6M12 8h.01"/>', run: () => openSettingsAbout() },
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
    if (r && r.path) {
      if (t && t.cache) { t.cache.text = content; t.dirty = false; renderTabs(); }
      toast('Saved → ' + r.path); logLine('ok', 'Saved a copy → ' + r.path);
    }
  } catch (e) { toast(e.message); }
}
function requireBinaryLoaded() {
  if ($('#binCard').classList.contains('live')) return true;
  toast('Open a binary first');
  return false;
}
async function stripAot() {
  if (S.stripping) return toast('A Strip AOT run is already in progress…');
  if (!requireBinaryLoaded()) return;
  const file = $('#binName').textContent;
  const target = $('#binSub').textContent || file;
  const ok = await confirmDialog({
    title: 'Strip AOT (QV4)', ok: 'Strip AOT',
    body: `Invalidate embedded QV4 bytecode in the selected executable at ${target}, so Qt recompiles QML/JS at next launch.`,
    note: 'A .bak is kept · close BlueStacks/HD-Player.exe first; if replacement is blocked, no live target is patched',
  });
  if (!ok) return;
  S.stripping = true;
  try {
    const r = await rpc('strip_aot');
    if (r && r.ok) {
      if (r.invalidated) {
        const msg = `Strip AOT complete — ${r.invalidated} QV4 unit(s) invalidated in ${r.target || target}`;
        toast(msg);
        logLine('ok', msg + (r.diskVerified ? ` · disk verified · SHA-256 ${r.afterSha256}` : '') +
          (r.backup ? ` · backup: ${r.backup}` : ''));
      } else {
        toast('No live QV4 units found'); logLine('info', 'Strip AOT: nothing to invalidate — units already reference source or are packed differently.');
      }
    } else {
      toast('Strip AOT failed'); logLine('err', 'Strip AOT failed: ' + ((r && r.error) || 'unknown error'));
    }
  } catch (e) { toast(e.message); }
  finally { S.stripping = false; }
}
function parseTabId(id) {
  const m = /^res:(\d+):(\d+)$/.exec(id || '');
  return m ? { poolIdx: +m[1], fileIdx: +m[2] } : null;
}
async function patchSelected() {
  if (S.patching) return toast('A patch is already running…');
  const t = S.tabs.find(x => x.id === S.activeTab);
  const ref = t && parseTabId(t.id);
  if (!t || !ref || (t.kind !== 'qml' && t.kind !== 'text')) {
    return toast('Patch works on QML/JS/text resource tabs — open a resource first');
  }
  const content = $('#editArea').value;
  const file = $('#binName').textContent;
  const target = $('#binSub').textContent || file;
  const ok = await confirmDialog({
    title: 'Patch into binary', ok: 'Patch',
    body: `Write ${t.title} into the selected executable at its exact path: ${target}. Qt-compatible compression and QML runtime-cache invalidation are verified before success; restart BlueStacks to load the edit.`,
    note: t.dirty ? 'A .bak is kept · this does not alter a running process in memory · if locked, the target stays unchanged until reboot' : 'Tab looks unmodified — the engine will verify the existing content and preserve the backup',
  });
  if (!ok) return;

  S.patching = true;
  const button = $('#toolPatch');
  button.disabled = true;
  $('#toolStatus').textContent = 'PATCHING…';
  $('#stPill').textContent = 'PATCHING';
  $('#stPill').className = 'st-pill busy';
  const progress = `Patching ${t.title} — rescanning, writing, and verifying ${target}…`;
  $('#stMsg').textContent = progress;
  $('#sideFoot').textContent = progress;
  toast(`Patching ${t.title}…`);
  logLine('info', `Patch started: ${t.title} → ${target}`);

  try {
    const r = await rpc('patch_resource', ref.poolIdx, ref.fileIdx, content);
    if (r && r.ok) {
      t.cache = t.cache || {}; t.cache.text = content; t.dirty = false; renderTabs();
      const detail = `Patched ${t.title} — ${r.msg || 'write completed'}${r.backup ? ' · backup: ' + r.backup : ''}`;
      const status = r.diskVerified
        ? `Disk verified · restart BlueStacks to load · ${t.title}`
        : `Patch completed · restart BlueStacks to load · ${t.title}`;
      $('#toolStatus').textContent = r.diskVerified ? 'VERIFIED' : 'PATCHED';
      $('#stPill').textContent = r.diskVerified ? 'VERIFIED' : 'PATCHED';
      $('#stPill').className = 'st-pill ok';
      $('#stMsg').textContent = status;
      $('#sideFoot').textContent = status;
      toast(r.diskVerified ? `Patch verified: ${t.title} ✓` : `Patched ${t.title} ✓`);
      logLine('ok', `${detail} — target: ${r.target || target}${r.afterSha256 ? ' · SHA-256 ' + r.afterSha256 : ''}`);
      startScan(r.target || target);
    } else if (r && (r.stagedPath || r.staged)) {
      const staged = r.stagedPath || r.staged;
      const msg = r.scheduledForReboot
        ? `Staged for next reboot — ${t.title}; the selected executable remains unchanged until reboot`
        : `Target unchanged — staged copy saved for ${t.title}; close BlueStacks and retry the patch`;
      $('#toolStatus').textContent = 'STAGED';
      $('#stPill').textContent = 'STAGED';
      $('#stPill').className = 'st-pill busy';
      $('#stMsg').textContent = msg;
      $('#sideFoot').textContent = msg;
      toast(r.scheduledForReboot ? 'Staged · applies after reboot' : 'Target unchanged · close BlueStacks');
      logLine('warn', `${msg}: ${staged} · ${r.error || ''}`);
    } else {
      const error = (r && r.error) || 'The backend returned no patch result.';
      $('#toolStatus').textContent = 'PATCH FAILED';
      $('#stPill').textContent = 'PATCH FAILED';
      $('#stPill').className = 'st-pill error';
      $('#stMsg').textContent = error;
      $('#sideFoot').textContent = error;
      toast('Patch failed — see Output');
      logLine('err', `Patch refused for ${t.title}: ${error}`);
    }
  } catch (e) {
    const error = e && e.message ? e.message : String(e || 'unknown error');
    $('#toolStatus').textContent = 'PATCH FAILED';
    $('#stPill').textContent = 'PATCH FAILED';
    $('#stPill').className = 'st-pill error';
    $('#stMsg').textContent = error;
    $('#sideFoot').textContent = error;
    toast('Patch failed — see Output');
    logLine('err', `Patch request failed for ${t.title}: ${error}`);
  } finally {
    S.patching = false;
    button.disabled = false;
  }
}
async function rebuildAll() {
  if (S.rebuilding) return toast('Rebuild already running…');
  const file = $('#binName').textContent;
  const target = $('#binSub').textContent || file;
  const dirty = S.tabs.filter(t => (t.kind === 'qml' || t.kind === 'text') && t.dirty && parseTabId(t.id));
  if (!dirty.length) return toast('No modified tabs — edit a QML/JS resource, then Rebuild (Ctrl+F7) writes it into the selected executable');
  const ok = await confirmDialog({
    title: 'Rebuild binary', ok: `Patch ${dirty.length} + Strip`,
    body: `Write ${dirty.length} edited resource(s) into the executable at ${target}, refresh matching Qt QML caches, then strip remaining raw QV4 units. Restart BlueStacks after the write to load the edits.`,
    note: 'Every patch is read back from this exact path · first .bak kept · this does not alter a running process in memory; a locked target stays unchanged until reboot',
  });
  if (!ok) return;
  S.rebuilding = true; $('#toolRebuild').classList.add('busy');
  const results = [];
  for (const t of dirty) {
    const ref = parseTabId(t.id);
    const content = (t.id === S.activeTab ? $('#editArea').value : (t.cache && t.cache.text)) || '';
    try {
      const r = await rpc('patch_resource', ref.poolIdx, ref.fileIdx, content);
      if (r && r.ok) {
        t.dirty = false; if (t.cache) t.cache.text = content;
        results.push([t.title, true]);
        logLine('ok', `Rebuild patched ${t.title} in ${r.target || file} — ${r.msg}${r.afterSha256 ? ' · disk SHA-256 ' + r.afterSha256 : ''}`);
      } else if (r && r.stagedPath) {
        results.push([t.title, false]);
        logLine('warn', `Rebuild staged ${t.title}; target remains unchanged until reboot — ${r.stagedPath} · ${r.error || ''}`);
      } else {
        results.push([t.title, false]); logLine('err', `Rebuild skipped ${t.title} — ${(r && r.error) || 'unknown error'}`);
      }
    } catch (e) {
      results.push([t.title, false]); logLine('err', `Rebuild failed on ${t.title} — ${e.message}`);
    }
  }
  let stripMsg = 'not run — one or more resource writes did not commit';
  if (results.length && results.every(row => row[1])) {
    try {
      const s = await rpc('strip_aot');
      if (s && s.ok) {
        stripMsg = `${s.invalidated} QV4 unit(s) stripped`;
        logLine('ok', `Rebuild strip — ${stripMsg}${s.diskVerified ? ` · ${s.target || target} · SHA-256 ${s.afterSha256}` : ''}`);
      } else stripMsg = `strip failed (${(s && s.error) || 'unknown'})`;
    } catch (e) { stripMsg = 'strip unavailable'; logLine('err', 'Rebuild strip failed — ' + e.message); }
  } else {
    logLine('warn', 'Rebuild left QV4 strip untouched because one or more resource writes failed or were staged; the selected target was not fully rebuilt.');
  }
  renderTabs();
  $('#toolRebuild').classList.remove('busy'); S.rebuilding = false;
  const okN = results.filter(r => r[1]).length;
  toast(`Rebuild done — ${okN}/${results.length} patched · ${stripMsg}${okN === results.length ? ' · restart BlueStacks to load' : ''}`);
  logLine('ok', `Rebuild complete — ${okN}/${results.length} patched, ${stripMsg}`);
  try { const p = await rpc('current_path'); if (p && p.path) startScan(p.path); } catch (_) {}
}
function selectAllAction() {
  const editorPage = $('#pageEditor');
  if (editorPage && !editorPage.hidden) { $('#editArea').focus(); $('#editArea').select(); return; }
  const rows = $$('.tree-row'); rows.forEach(r => r.classList.add('flash'));
  setTimeout(() => rows.forEach(r => r.classList.remove('flash')), 700);
  toast(rows.length ? `${rows.length} visible row(s) highlighted — Extract All exports everything` : 'Nothing to select yet');
}
function copySelectedPath() {
  const f = S.files[S.selFile];
  if (!f) return toast('Select a resource first');
  try { navigator.clipboard.writeText(f.path || f.name); toast('Path copied'); } catch (_) { toast('Clipboard unavailable'); }
}
function toggleShortcuts(force) {
  const sc = $('#shortcuts');
  const on = force !== undefined ? force : !sc.classList.contains('on');
  sc.classList.toggle('on', on);
  sc.setAttribute('aria-hidden', String(!on));
}
function openSettingsAbout() {
  const s = $('#settings');
  if (!s.classList.contains('on')) toggleSettings(); else refreshLive();
  const body = $('#setBody'), anchor = $('#aboutAnchor');
  setTimeout(() => { try { anchor.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (_) {} }, 60);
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
  const modal = $('#modal');
  if (!modal.classList.contains('show')) { mRun = false; return; }
  const _cvs = $('#mfx'); if (!_cvs.getContext) { mRun = false; return; } if (!modal.classList.contains('show')) { mRun = false; return; }
  const cvs = $('#mfx'), g = cvs.getContext('2d');
  g.clearRect(0, 0, cvs.width, cvs.height);
  mPieces.forEach(p => { p.y += p.vy; p.x += p.vx; p.rot += p.vr; if (p.y > cvs.height + 20) { p.y = -20; p.x = Math.random() * cvs.width; }
    g.save(); g.translate(p.x, p.y); g.rotate(p.rot); g.globalAlpha = .92; g.fillStyle = p.hue; g.fillRect(-p.w/2, -p.h/2, p.w, p.h); g.restore(); });
  requestAnimationFrame(mTick);
}
function hideSuccessModal() { $('#modal').classList.remove('show'); $('#modal').setAttribute('aria-hidden', 'true'); }

/* ───────────────────────── ambient canvas FX ───────────────────────── */
const fx = $('#fx'); const fctx = fx.getContext('2d');
if (!fctx) { /* canvas unavailable — ambient FX disabled, app stays usable */ }
let W = 0, H = 0;
function fxResize() { W = fx.width = innerWidth; H = fx.height = innerHeight; }
fxResize(); addEventListener('resize', fxResize);
const drops = [], comets = [];
let spot = { x: -999, y: -999 };
function spawnDrop() {
  drops.push({ x: Math.random() * W, y: -12, r: .8 + Math.random() * 2.1, vy: .5 + Math.random() * 1.6, wob: Math.random() * 6.3, op: .25 + Math.random() * .4 });
}
function fxTick() {
  if (!fctx) return;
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
const termHistory = []; let histIdx = -1;
async function termExec(raw) {
  const cmd = raw.trim(); if (!cmd) return;
  termHistory.push(cmd); if (termHistory.length > 80) termHistory.shift(); histIdx = termHistory.length;
  termLine(`<b>nexaresource&gt;</b> ${esc(cmd)}`);
  const [c, ...rest] = cmd.toLowerCase().split(/\s+/);
  const arg = rest.join(' ');
  switch (c) {
    case 'help': termLine('Commands — help · pools · resources · open · analyze · extract · strip · patch · rebuild · stats · theme <mono|graphite|midnight> · clear'); break;
    case 'stats': {
      const files = totalFiles();
      termLine(`Pools: ${S.pools.length} · Resources: ${fmtNum(files)} · Uncompressed size: ${fmtBytes(totalBytes())} · Arch: ${S.arch || 'unknown'}`);
      break;
    }
    case 'theme': {
      const t = (rest[0] || '').toLowerCase();
      if (['mono', 'graphite', 'midnight'].includes(t)) { applyTheme(t); termLine(`Theme — ${t}`); }
      else termLine('Usage: theme <mono|graphite|midnight>; current = ' + (S.settings.theme || 'mono'));
      break;
    }
    case 'rebuild': rebuildAll(); break;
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
    case 'strip': stripAot(); break;
    case 'patch': patchSelected(); break;
    case 'clear': $('#termLines').innerHTML = ''; break;
    default: termLine(`Unknown command: ${esc(c)} — try 'help'`, 'warn');
  }
}



/* ───────────────────────── workspace (settings) ───────────────────────── */
function bindWorkspace() {
  $$('.theme-sw').forEach(b => b.addEventListener('click', () => applyTheme(b.dataset.theme)));
  const restore = $('#setRestore');
  if (restore) restore.addEventListener('click', () => {
    S.settings.showExplorer = true; S.settings.showInspector = true; S.settings.showDock = true;
    applyTheme('mono'); applyPanelVisibility();
    $('#dock').classList.remove('collapsed');
    toast('Workspace restored — panels visible, Mono Glass theme');
    logLine('info', 'Workspace restored to defaults (panels on, Mono Glass, undocked dock).');
  });
}

/* ───────────────────────── about · live presence ───────────────────────── */
const PROFILE = { discordId: '1493634080921620490', github: 'husainprime20', youtube: '@nova_xis20' };
const fmtCompact = n => { n = Number(n) || 0; if (n >= 1e6) return (n / 1e6).toFixed(1) + 'M'; if (n >= 1e3) return (n / 1e3).toFixed(1) + 'K'; return String(n); };
const STATUS_TXT = { online: 'Online', idle: 'Idle', dnd: 'Do not disturb', offline: 'Offline' };
const ACT_VERB = { 0: 'Playing', 1: 'Streaming', 2: 'Listening to', 3: 'Watching', 5: 'Competing in' };
function setImgOrMonogram(imgId, monogramId, url) {
  const img = document.getElementById(imgId), mono = document.getElementById(monogramId);
  if (url) {
    img.hidden = false; mono.hidden = true;
    img.onerror = () => { img.hidden = true; mono.hidden = false; };
    if (img.src !== url) img.src = url;
  } else { img.hidden = true; mono.hidden = false; }
}
function renderDiscord(d) {
  const name = $('#dcName'), handle = $('#dcHandle'), act = $('#dcActivity'), st = $('#dcStatus'), hint = $('#dcHint');
  const id = PROFILE.discordId;
  if (!d || !d.ok) {
    name.textContent = 'Discord';
    handle.textContent = id ? '@user ' + id.slice(-4) : '@unknown';
    act.textContent = (d && d.message) || 'Presence unavailable';
    st.className = 'lc-status offline'; st.title = 'offline';
    setImgOrMonogram('dcAva', 'dcMonogram', null);
    if (d && d.error === 'user_not_monitored' || (d && d.error) === 'not-monitored') hint.innerHTML = 'Join <b>discord.gg/lanyard</b> once and this card goes live — real-time status, activity and avatar.';
    return;
  }
  name.textContent = d.globalName || 'Discord';
  handle.textContent = '@' + (d.username || 'user');
  const status = (d.status || 'offline').toLowerCase();
  st.className = 'lc-status ' + status; st.title = STATUS_TXT[status] || status;
  setImgOrMonogram('dcAva', 'dcMonogram', d.avatarUrl);
  const act0 = (d.activities || []).find(a => a && a.name);
  if (act0) act.textContent = (ACT_VERB[act0.type] || 'Activity') + ' ' + act0.name + (act0.details ? ' — ' + act0.details : '');
  else act.textContent = STATUS_TXT[status] + (status === 'offline' ? ' — appearances hidden' : ' — no current activity');
}
function renderGithub(g) {
  const name = $('#ghName'), handle = $('#ghHandle'), stats = $('#ghStats');
  const user = PROFILE.github;
  handle.textContent = '@' + user;
  if (!g || !g.ok) {
    name.textContent = 'GitHub';
    stats.textContent = (g && g.message) || 'Profile unavailable';
    setImgOrMonogram('ghAva', 'ghMonogram', null);
    return;
  }
  name.textContent = g.name || g.login;
  handle.textContent = '@' + g.login;
  stats.textContent = `${fmtCompact(g.publicRepos)} public repos · ${fmtCompact(g.followers)} followers`;
  setImgOrMonogram('ghAva', 'ghMonogram', g.avatarUrl);
}
function renderYoutube(y) {
  const name = $('#ytName'), handle = $('#ytHandle'), stats = $('#ytStats'), hint = $('#ytHint');
  handle.textContent = PROFILE.youtube;
  if (!y || !y.ok) {
    name.textContent = 'YouTube';
    stats.textContent = (y && y.message) || 'Channel unavailable';
    setImgOrMonogram('ytAva', 'ytMonogram', null);
    return;
  }
  name.textContent = y.title || 'YouTube';
  handle.textContent = y.handle || handle.textContent;
  const subs = y.subscribersText ? y.subscribersText + (/subscriber/.test(y.subscribersText) ? '' : ' subscribers') : null;
  const vids = y.videosText ? y.videosText + (/video/.test(y.videosText) ? '' : ' videos') : null;
  stats.textContent = [subs, vids].filter(Boolean).join(' · ') || 'Channel linked';
  setImgOrMonogram('ytAva', 'ytMonogram', y.avatarUrl);
}
async function refreshLive() {
  try {
    const r = await rpc('live_profile', PROFILE.discordId, PROFILE.github, PROFILE.youtube, '');
    renderDiscord(r.discord); renderGithub(r.github); renderYoutube(r.youtube);
  } catch (e) {
    $('#dcActivity').textContent = 'Bridge unreachable for presence';
    $('#ghStats').textContent = 'Bridge unreachable';
    $('#ytStats').textContent = 'Bridge unreachable';
  }
}
const copyText = async (text, okMsg) => {
  try { await navigator.clipboard.writeText(text); toast(okMsg || 'Copied'); }
  catch (_) { toast('Clipboard unavailable'); }
};
function bindAbout() {
  $('#dcRefresh').addEventListener('click', refreshLive);
  $('#ghCopy').addEventListener('click', () => copyText('https://github.com/' + PROFILE.github, 'GitHub link copied'));
  $('#ytCopy').addEventListener('click', () => copyText('https://www.youtube.com/' + PROFILE.youtube, 'YouTube link copied'));
  $('#aboutRepo').addEventListener('click', () => copyText('https://github.com/husainprime20/NexaResourceIDE', 'Repository URL copied'));
}
let liveTimer = null;
function toggleSettingsLive(on) {
  clearInterval(liveTimer); liveTimer = null;
  if (on) { refreshLive(); liveTimer = setInterval(refreshLive, 45000); }
}


/* ───────────────────────── confirm dialog ───────────────────────── */
let cfResolve = null;
function confirmDialog(opts) {
  return new Promise(resolve => {
    $('#cfTitle').textContent = opts.title || 'Are you sure?';
    $('#cfBody').textContent = opts.body || '';
    $('#cfNote').textContent = opts.note || 'A .bak backup of the binary is written first.';
    $('#cfOk').textContent = opts.ok || 'Confirm';
    $('#confirmModal').classList.add('on');
    $('#confirmModal').setAttribute('aria-hidden', 'false');
    cfResolve = resolve;
  });
}
function closeConfirm(result) {
  $('#confirmModal').classList.remove('on');
  $('#confirmModal').setAttribute('aria-hidden', 'true');
  if (cfResolve) { const r = cfResolve; cfResolve = null; r(!!result); }
}

/* ───────────────────────── menus ───────────────────────── */
let openMenuId = null;
function closeMenus() {
  $$('.menu-pop.on').forEach(p => p.classList.remove('on'));
  $$('.menu-btn.on').forEach(b => b.classList.remove('on'));
  openMenuId = null;
}
function openMenu(btn) {
  closeMenus();
  const pop = document.getElementById(btn.dataset.menu);
  if (!pop) return;
  pop.classList.add('on'); btn.classList.add('on'); openMenuId = pop.id;
}
const MENU_CMDS = {
  open: () => startScan(null),
  extractAll: () => extractAll(),
  savePatchAs: () => saveEditorCopy(),
  exit: () => rpc('win_close').catch(() => {}),
  copyPath: () => copySelectedPath(),
  selectAll: () => selectAllAction(),
  focusFilter: () => $('#filter').focus(),
  toggleExplorer: () => togglePanel('showExplorer'),
  toggleInspector: () => togglePanel('showInspector'),
  toggleDock: () => togglePanel('showDock'),
  themeMono: () => applyTheme('mono'),
  themeGraphite: () => applyTheme('graphite'),
  themeMidnight: () => applyTheme('midnight'),
  stripAot: () => stripAot(),
  patch: () => patchSelected(),
  rebuild: () => rebuildAll(),
  shortcuts: () => toggleShortcuts(true),
  about: () => openSettingsAbout(),
};
function runMenuCmd(cmd) { const fn = MENU_CMDS[cmd]; if (fn) fn(); }
function bindMenus() {
  $$('.menu-btn').forEach(btn => {
    btn.addEventListener('click', e => {
      e.stopPropagation();
      const pop = document.getElementById(btn.dataset.menu);
      if (pop && pop.classList.contains('on')) { closeMenus(); return; }
      openMenu(btn);
    });
    btn.addEventListener('mouseenter', () => { if (openMenuId && document.getElementById(openMenuId) !== document.getElementById(btn.dataset.menu)) openMenu(btn); });
  });
  document.addEventListener('click', closeMenus);
  $$('.menu-pop .mi[data-cmd]').forEach(item => item.addEventListener('click', () => { const cmd = item.dataset.cmd; closeMenus(); runMenuCmd(cmd); }));
  $('#menuPaletteHint').addEventListener('click', openPalette);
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
  toggleSettingsLive(on);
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
  $('#binBrowse').addEventListener('click', () => startScan(null));
  $('#poolOpenBtn').addEventListener('click', () => startScan(null));
  $('#filter').addEventListener('input', buildTree);
  bindTypeFilter();
  $('#actOpen').addEventListener('click', openSelected);
  $('#actExtract').addEventListener('click', extractSelected);
  $('#actCopy').addEventListener('click', copySelectedPath);
  $('#inspCopy').addEventListener('click', copySelectedPath);
  $('#editSave').addEventListener('click', saveEditorCopy);
  $('#editArea').addEventListener('input', () => {
    const t = S.tabs.find(x => x.id === S.activeTab);
    if (t && t.cache && (t.kind === 'qml' || t.kind === 'text')) {
      t.cache.text = $('#editArea').value;
      if (!t.dirty) { t.dirty = true; renderTabs(); }
    }
    highlightNow();
  });
  $('#editArea').addEventListener('scroll', () => { $('#hlLayer').scrollTop = $('#editArea').scrollTop; $('#hlLayer').scrollLeft = $('#editArea').scrollLeft; });
  $('#dockCollapse').addEventListener('click', toggleDock);
  $('#dockClear').addEventListener('click', () => { $('#outLines').innerHTML = ''; $('#termLines').innerHTML = ''; });
  $$('.dock-tab').forEach(b => b.addEventListener('click', () => {
    $$('.dock-tab').forEach(x => x.classList.toggle('on', x === b));
    $('#dockOut').hidden = b.dataset.dock !== 'out';
    $('#dockTerm').hidden = b.dataset.dock !== 'term';
    if (b.dataset.dock === 'term') $('#termInput').focus();
  }));
  $('#termInput').addEventListener('keydown', e => {
    if (e.key === 'Enter') { termExec(e.target.value); e.target.value = ''; return; }
    if (e.key === 'ArrowUp' && termHistory.length) { e.preventDefault(); histIdx = Math.max(0, histIdx - 1); e.target.value = termHistory[histIdx] || ''; }
    else if (e.key === 'ArrowDown' && termHistory.length) { e.preventDefault(); histIdx = Math.min(termHistory.length, histIdx + 1); e.target.value = termHistory[histIdx] || ''; }
  });
  $('#paletteInput').addEventListener('input', e => renderPalette(e.target.value));
  $('#paletteInput').addEventListener('keydown', e => {
    if (e.key === 'ArrowDown') { e.preventDefault(); paletteNav(1); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); paletteNav(-1); }
    else if (e.key === 'Enter') { e.preventDefault(); paletteRun(); }
    else if (e.key === 'Escape') closePalette();
  });
  $('#palette').addEventListener('click', e => { if (e.target.id === 'palette') closePalette(); });
  $('#toolOpen').addEventListener('click', () => startScan(null));
  $('#toolRescan').addEventListener('click', () => rescan());
  $('#toolSearch').addEventListener('click', () => $('#filter').focus());
  $('#toolExtract').addEventListener('click', () => extractAll());
  $('#toolSave').addEventListener('click', () => saveEditorCopy());
  $('#toolStrip').addEventListener('click', () => stripAot());
  $('#toolPatch').addEventListener('click', () => patchSelected());
  $('#toolRebuild').addEventListener('click', () => rebuildAll());
  $('#cfOk').addEventListener('click', () => closeConfirm(true));
  $('#cfCancel').addEventListener('click', () => closeConfirm(false));
  $('#confirmModal').addEventListener('click', e => { if (e.target.id === 'confirmModal') closeConfirm(false); });
  $('#shortcutsClose').addEventListener('click', () => toggleShortcuts(false));
  $('#shortcuts').addEventListener('click', e => { if (e.target.id === 'shortcuts') toggleShortcuts(false); });
  $('#modalDone').addEventListener('click', hideSuccessModal);
  $('#scrim');
  bindChrome(); bindSettings(); bindAbout(); bindMenus(); bindWorkspace();
  $('.tb-drag').addEventListener('dblclick', () => rpc('win_toggle_max').catch(() => {}));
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
    else if (e.key === 'F7' && mod) { e.preventDefault(); rebuildAll(); }
    else if (e.key === 'F7') { e.preventDefault(); patchSelected(); }
    else if (e.key === 'F1') { e.preventDefault(); toggleShortcuts(true); }
    else if (mod && e.key === '1') { e.preventDefault(); togglePanel('showExplorer'); }
    else if (mod && e.key === '2') { e.preventDefault(); togglePanel('showInspector'); }
    else if (mod && e.shiftKey && (e.key === 'C' || e.key === 'c')) { e.preventDefault(); copySelectedPath(); }
    else if (e.key === 'Escape') { closePalette(); closeMenus(); closeConfirm(false); closeTypePop(); toggleShortcuts(false); if ($('#settings').classList.contains('on')) toggleSettings(); hideSuccessModal(); }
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
  loadSettings(); saveSettings(); bindAll(); renderRecent(); applyTheme(S.settings.theme); applyPanelVisibility();
  S.tabs = [{ id: 'welcome', kind: 'welcome', title: 'Welcome' }];
  activateTab('welcome');
  requestAnimationFrame(fxTick);
  logLine('info', 'NexaResource IDE v3.2.0 ready. Open a Qt binary to begin.');
  let bridgeAttempt = 0;
  (function checkBridge() {
    const bridge = window.pywebview && window.pywebview.api;
    if (bridge) {
      logLine('ok', 'Backend bridge connected (pywebview).');
      rpc('about_info').then(a => { if (a && a.version) $('#aboutVer').textContent = 'v' + a.version + ' · ' + (a.build || 'glass-mono') + ' build'; }).catch(() => {});
      return;
    }
    if (++bridgeAttempt > 50) { logLine('err', 'Backend bridge MISSING — this build cannot talk to Python.'); toast('Backend bridge missing — see Output'); return; }
    setTimeout(checkBridge, 120);
  })();
}
boot();
})();
