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
  rebuilding: false,
  stripping: false,
  binaryLoaded: false,
  binaryPath: '',
  binaryName: '',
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
const motionMedia = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
function reducedMotionActive() { return !!S.settings.motion || !!(motionMedia && motionMedia.matches); }
function applyMotionPreference() {
  document.body.classList.toggle('reduce-motion', reducedMotionActive());
  syncMotionLoops();
}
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
  applyMotionPreference();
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
const PANE_CONFIG = {
  explorerWidth: { css: '--explorer-width', selector: '#side', handle: '#resizeExplorer', min: 220, max: 480, fromRight: false },
  inspectorWidth: { css: '--inspector-width', selector: '#insp', handle: '#resizeInspector', min: 240, max: 520, fromRight: true },
};
function setPaneWidth(key, width) {
  const cfg = PANE_CONFIG[key]; if (!cfg) return;
  const value = Math.max(cfg.min, Math.min(cfg.max, Math.round(width)));
  S.settings[key] = value;
  const app = $('#app'); if (app) app.style.setProperty(cfg.css, value + 'px');
  const handle = $(cfg.handle); if (handle) handle.setAttribute('aria-valuenow', String(value));
}
function applyPanelVisibility() {
  document.body.classList.toggle('hide-explorer', !S.settings.showExplorer);
  document.body.classList.toggle('hide-inspector', !S.settings.showInspector);
  document.body.classList.toggle('hide-dock', !S.settings.showDock);
  const app = $('#app');
  if (app) Object.entries(PANE_CONFIG).forEach(([key, cfg]) => {
    const value = Number(S.settings[key]);
    if (Number.isFinite(value) && value >= cfg.min && value <= cfg.max) app.style.setProperty(cfg.css, value + 'px');
    const handle = $(cfg.handle), pane = $(cfg.selector);
    if (handle) {
      handle.setAttribute('aria-valuemin', String(cfg.min));
      handle.setAttribute('aria-valuemax', String(cfg.max));
      const current = Number(S.settings[key]) || (pane ? pane.getBoundingClientRect().width : cfg.min);
      handle.setAttribute('aria-valuenow', String(Math.round(current)));
    }
  });
  Object.keys(PANEL_CMD).forEach(cmd => $$(`[data-cmd="${cmd}"]`).forEach(b => b.classList.toggle('on', !!S.settings[PANEL_CMD[cmd]])));
  try { localStorage.setItem(SET_KEY, JSON.stringify(S.settings)); } catch (_) {}
}
function bindPaneResizers() {
  Object.entries(PANE_CONFIG).forEach(([key, cfg]) => {
    const handle = $(cfg.handle); if (!handle) return;
    handle.addEventListener('pointerdown', e => {
      if (e.button !== 0 || !e.isPrimary) return;
      e.preventDefault();
      const pane = $(cfg.selector), startX = e.clientX;
      const startWidth = pane ? pane.getBoundingClientRect().width : cfg.min;
      const pointerId = e.pointerId;
      handle.classList.add('dragging'); document.body.classList.add('resizing');
      try { handle.setPointerCapture(pointerId); } catch (_) {}
      const move = event => {
        if (event.pointerId !== pointerId) return;
        const delta = event.clientX - startX;
        setPaneWidth(key, startWidth + (cfg.fromRight ? -delta : delta));
      };
      const finish = event => {
        if (event.pointerId !== undefined && event.pointerId !== pointerId) return;
        handle.classList.remove('dragging'); document.body.classList.remove('resizing');
        handle.removeEventListener('pointermove', move);
        handle.removeEventListener('pointerup', finish);
        handle.removeEventListener('pointercancel', finish);
        saveSettings();
      };
      handle.addEventListener('pointermove', move);
      handle.addEventListener('pointerup', finish);
      handle.addEventListener('pointercancel', finish);
    });
    handle.addEventListener('keydown', e => {
      const step = e.shiftKey ? 36 : 12;
      if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
        e.preventDefault();
        const pane = $(cfg.selector), current = Number(S.settings[key]) || (pane ? pane.getBoundingClientRect().width : cfg.min);
        const direction = e.key === 'ArrowRight' ? 1 : -1;
        setPaneWidth(key, current + direction * step * (cfg.fromRight ? -1 : 1));
        saveSettings();
      } else if (e.key === 'Home' || e.key === 'End') {
        e.preventDefault(); setPaneWidth(key, e.key === 'Home' ? cfg.min : cfg.max); saveSettings();
      }
    });
  });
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
  if ($('#analysisModal').classList.contains('on')) closeBinaryAnalysis();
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
    S.binaryLoaded = true; S.binaryPath = sc.filePath || S.binaryPath; S.binaryName = sc.fileName || fileName(S.binaryPath); S.arch = sc.arch || 'unknown';
    const binaryHexTab = S.tabs.find(x => x.id === 'binary:hex');
    if (binaryHexTab) {
      assignHexSource(binaryHexTab, { kind: 'binary', binary_path: S.binaryPath });
      binaryHexTab.title = `${fileName(S.binaryName || S.binaryPath)} · Hex`;
      if (S.activeTab === binaryHexTab.id) activateTab(binaryHexTab.id);
    }
    renderPools(); updateCounts(); setReady(`Loaded ${sc.fileName} — ${S.pools.length} pool(s)`);
    $('#binName').textContent = sc.fileName || 'binary';
    $('#binSub').textContent = sc.filePath || '';
    $('#binCard').classList.add('live');
    $('#stFile').textContent = sc.fileName || '—';
    $('#tbPillText').textContent = 'NexaResource — ' + (sc.fileName || 'binary');
    $('#toolStatus').textContent = 'READY';
    const archLabel = S.arch !== 'unknown' ? S.arch : 'unknown architecture';
    $('#welcomeStats').textContent = S.pools.length
      ? `${fmtNum(totalFiles())} resources · PE ${archLabel} · Qt pools found`
      : `PE ${archLabel} · no Qt resources detected · static analysis available`;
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
  if (kind === 'hex') {
    assignHexSource(t, resourceHexSource(S.poolIdx, S.selFile));
    if (!Number.isFinite(t.hexOffset)) t.hexOffset = 0;
  }
  activateTab(id);
}
function openSelectedHex() {
  if (S.poolIdx < 0 || S.selFile < 0) return toast('Select a resource first');
  const file = S.files[S.selFile]; if (!file) return toast('Selected resource is no longer available');
  const id = `res:${S.poolIdx}:${S.selFile}`;
  let t = S.tabs.find(x => x.id === id);
  if (!t) {
    const title = fileName(file.path || file.name || 'resource');
    t = { id, kind: 'hex', title: title.length > 26 ? title.slice(0, 24) + '…' : title,
          cache: { name: title, size: file.size || 0 }, dirty: false, hexOffset: 0 };
    S.tabs.push(t);
  }
  t.kind = 'hex'; assignHexSource(t, resourceHexSource(S.poolIdx, S.selFile));
  if (!Number.isFinite(t.hexOffset)) t.hexOffset = 0;
  activateTab(id);
  logLine('info', `Opened ${file.path || file.name} in Hex view`);
}
function openBinaryHex() {
  if (!S.binaryLoaded || !S.binaryPath) return toast('Open a binary first');
  let t = S.tabs.find(x => x.id === 'binary:hex');
  const source = { kind: 'binary', binary_path: S.binaryPath };
  if (!t) {
    const title = `${fileName(S.binaryName || S.binaryPath)} · Hex`;
    t = { id: 'binary:hex', kind: 'hex', title, source, cache: null, dirty: false, hexOffset: 0 };
    S.tabs.push(t);
  } else {
    assignHexSource(t, source);
    t.title = `${fileName(S.binaryName || S.binaryPath)} · Hex`;
  }
  t.kind = 'hex';
  activateTab(t.id);
  logLine('info', `Opened ${S.binaryName || fileName(S.binaryPath)} in Hex view`);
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
const HEX_PAGE_SIZE = 4096;
function resourceHexSource(poolIndex, fileIndex) {
  const file = S.files[fileIndex] || {};
  return { kind: 'resource', binary_path: S.binaryPath || '', pool_index: poolIndex,
           file_index: fileIndex, node_index: Number(file.node_index ?? -1),
           path: file.path || file.name || '' };
}
function assignHexSource(tab, source) {
  const old = tab.source || {};
  const changed = old.kind !== source.kind || old.binary_path !== source.binary_path
    || old.pool_index !== source.pool_index || old.file_index !== source.file_index
    || old.node_index !== source.node_index || old.path !== source.path;
  tab.source = source;
  if (changed) {
    tab.hexOffset = 0; tab.hexBytes = null; tab.hexDataOffset = null;
    tab.hexSize = null; tab.hexName = ''; tab.hexPath = '';
    tab.hexLastMatch = null; tab.hexMatchLength = 0; tab.hexLastQuery = null;
  }
}
function formatHexOffset(value) { return '0x' + Math.max(0, Number(value) || 0).toString(16).toUpperCase().padStart(8, '0'); }
function parseHexOffset(value) {
  const text = String(value || '').trim();
  if (!text) return NaN;
  const base = /^0x/i.test(text) || /[a-f]/i.test(text) ? 16 : 10;
  const parsed = Number.parseInt(text.replace(/^0x/i, ''), base);
  return Number.isSafeInteger(parsed) && parsed >= 0 ? parsed : NaN;
}
function hexFindStatus(message, kind) {
  const status = $('#hexFindStatus');
  status.textContent = message || '—';
  status.classList.toggle('good', kind === 'good');
  status.classList.toggle('bad', kind === 'bad');
}
function paintHex(t) {
  if (!t.source) t.source = { kind: 'binary', binary_path: S.binaryPath || '' };
  $('#hexFindInput').value = t.hexQuery || '';
  $('#hexSearchMode').value = t.hexMode || 'hex';
  $('#hexTargetName').textContent = t.hexName || t.title || 'Hex view';
  $('#hexTargetMeta').textContent = t.hexPath || t.source.path || S.binaryPath || 'Opened file';
  $('#hexOffsetInput').value = formatHexOffset(t.hexOffset || 0);
  if (Number.isInteger(t.hexLastMatch)) hexFindStatus(formatHexOffset(t.hexLastMatch), 'good');
  else hexFindStatus(t.hexQuery ? 'Ready' : '—');
  if (t.hexBytes && t.hexDataOffset === (t.hexOffset || 0)) renderHexPage(t);
  else loadHexPage(t, t.hexOffset || 0);
}
async function loadHexPage(t, offset) {
  const requestedOffset = Math.max(0, Math.floor((Number(offset) || 0) / HEX_PAGE_SIZE) * HEX_PAGE_SIZE);
  const requestId = (t.hexRequestId || 0) + 1;
  t.hexRequestId = requestId;
  t.hexOffset = requestedOffset;
  if (S.activeTab === t.id) {
    $('#hexView').innerHTML = '<div class="hex-empty">Reading bytes…</div>';
    $('#hexPageInfo').textContent = `Reading ${formatHexOffset(requestedOffset)}…`;
  }
  try {
    const result = await rpc('hex_read', t.source, requestedOffset, HEX_PAGE_SIZE);
    if (requestId !== t.hexRequestId) return;
    if (!result || !result.ok) throw new Error((result && result.error) || 'Hex data unavailable');
    const decoded = atob(result.data || '');
    const bytes = new Uint8Array(decoded.length);
    for (let i = 0; i < decoded.length; i++) bytes[i] = decoded.charCodeAt(i);
    t.hexBytes = bytes; t.hexDataOffset = result.offset; t.hexOffset = result.offset;
    t.hexSize = result.size; t.hexName = result.name || t.title; t.hexPath = result.path || '';
    if (S.activeTab === t.id) {
      $('#hexTargetName').textContent = t.hexName;
      $('#hexTargetMeta').textContent = `${t.hexPath || 'Opened file'} · ${fmtBytes(t.hexSize)}`;
      renderHexPage(t);
    }
  } catch (error) {
    if (requestId !== t.hexRequestId) return;
    t.hexBytes = null;
    if (S.activeTab === t.id) {
      $('#hexView').innerHTML = `<div class="hex-empty">${esc(error.message || 'Hex data unavailable')}</div>`;
      $('#hexPageInfo').textContent = 'Unable to read this file';
      $('#hexFoot').textContent = 'Check that the file or selected resource is still available, then reopen it.';
      hexFindStatus('Unavailable', 'bad');
    }
  }
}
function renderHexPage(t) {
  const view = $('#hexView'), bytes = t.hexBytes || new Uint8Array(0);
  if (!bytes.length) view.innerHTML = '<div class="hex-empty">This file is empty.</div>';
  else {
    let html = '';
    for (let row = 0; row < bytes.length; row += 16) {
      const absolute = t.hexDataOffset + row;
      const rowEnd = Math.min(row + 16, bytes.length);
      let hex = '', ascii = '', rowHasMatch = false;
      for (let i = row; i < rowEnd; i++) {
        const address = t.hexDataOffset + i;
        const hit = Number.isInteger(t.hexLastMatch) && address >= t.hexLastMatch && address < t.hexLastMatch + (t.hexMatchLength || 0);
        if (hit) rowHasMatch = true;
        const byteClass = hit ? ' hex-byte hit' : ' hex-byte';
        const asciiClass = hit ? 'hex-ascii-byte hit' : 'hex-ascii-byte';
        hex += `<span class="${byteClass.trim()}">${bytes[i].toString(16).toUpperCase().padStart(2, '0')}</span>`;
        const ch = bytes[i] >= 32 && bytes[i] < 127 ? String.fromCharCode(bytes[i]) : '.';
        ascii += `<span class="${asciiClass}">${esc(ch)}</span>`;
      }
      html += `<div class="hex-row${rowHasMatch ? ' match-start' : ''}" role="row" data-offset="${absolute}"><span class="hex-offset" role="rowheader">${formatHexOffset(absolute).slice(2)}</span><span class="hex-bytes" role="gridcell">${hex}</span><span class="hex-ascii" role="gridcell">${ascii}</span></div>`;
    }
    view.innerHTML = html;
  }
  const start = t.hexDataOffset || 0, end = start + bytes.length;
  const endLabel = bytes.length ? formatHexOffset(end - 1) : formatHexOffset(start);
  $('#hexPageInfo').textContent = `${formatHexOffset(start)} – ${endLabel} · ${fmtBytes(bytes.length)} of ${fmtBytes(t.hexSize || 0)}`;
  $('#hexOffsetInput').value = formatHexOffset(start);
  $('#hexPagePrev').disabled = start <= 0;
  $('#hexPageNext').disabled = end >= (t.hexSize || 0) || !bytes.length;
  $('#hexFoot').textContent = `Showing ${fmtNum(start)}–${fmtNum(Math.max(start, end - 1))} of ${fmtNum(t.hexSize || 0)} bytes · Find searches the complete opened file.`;
}
async function findHex(direction) {
  const t = S.tabs.find(x => x.id === S.activeTab && x.kind === 'hex');
  if (!t || !t.source) return toast('Open a file in Hex view first');
  const query = $('#hexFindInput').value;
  const mode = $('#hexSearchMode').value || 'hex';
  t.hexQuery = query; t.hexMode = mode;
  if (!query.trim()) { hexFindStatus('Enter a value', 'bad'); $('#hexFindInput').focus(); return; }
  const sameQuery = t.hexLastQuery === query && t.hexLastMode === mode && Number.isInteger(t.hexLastMatch);
  if (!sameQuery) { t.hexLastMatch = null; t.hexMatchLength = 0; if (t.hexBytes) renderHexPage(t); }
  const size = Number(t.hexSize) || 0;
  let start;
  if (sameQuery) {
    start = direction >= 0 ? (t.hexLastMatch + 1 >= size ? 0 : t.hexLastMatch + 1)
                            : (t.hexLastMatch <= 0 ? size : t.hexLastMatch - 1);
  } else {
    start = direction >= 0 ? (t.hexOffset || 0) : Math.min(size, (t.hexOffset || 0) + HEX_PAGE_SIZE);
  }
  hexFindStatus('Searching…');
  try {
    const result = await rpc('hex_search', t.source, query, mode, start, direction);
    if (!result || !result.ok) throw new Error((result && result.error) || 'Search failed');
    t.hexLastQuery = query; t.hexLastMode = mode;
    if (!result.found) {
      t.hexLastMatch = null; t.hexMatchLength = 0;
      hexFindStatus('No match', 'bad');
      return;
    }
    t.hexLastMatch = result.offset; t.hexMatchLength = result.length || 1;
    hexFindStatus(`${result.wrapped ? 'Wrapped · ' : ''}${formatHexOffset(result.offset)}`, 'good');
    await loadHexPage(t, result.offset);
    if (S.activeTab === t.id) {
      const row = $(`.hex-row[data-offset="${Math.floor(result.offset / 16) * 16}"]`, $('#hexView'));
      if (row) row.scrollIntoView({ block: 'center' });
    }
  } catch (error) { hexFindStatus(error.message || 'Search failed', 'bad'); }
}
function navigateHexPage(direction) {
  const t = S.tabs.find(x => x.id === S.activeTab && x.kind === 'hex'); if (!t) return;
  const target = Math.max(0, Math.min(Math.max(0, (t.hexSize || 0) - 1), (t.hexOffset || 0) + direction * HEX_PAGE_SIZE));
  loadHexPage(t, target);
}
function goToHexOffset() {
  const t = S.tabs.find(x => x.id === S.activeTab && x.kind === 'hex'); if (!t) return;
  const offset = parseHexOffset($('#hexOffsetInput').value);
  if (!Number.isFinite(offset)) { hexFindStatus('Invalid offset', 'bad'); return; }
  if (Number.isFinite(t.hexSize) && offset > t.hexSize) { hexFindStatus('Offset is past end', 'bad'); return; }
  loadHexPage(t, offset);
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

/* ───────────────────────── static binary analysis ───────────────────────── */
let analysisReport = null;
let analysisActiveTab = 'overview';
let analysisLoadId = 0;
let analysisNativeId = 0;
let analysisStringId = 0;
let analysisMemberId = 0;
let analysisIlId = 0;
let analysisStringState = { query: '', encoding: 'both', nextOffset: 0, rows: [], hasMore: false };
let analysisMemberState = { query: '', next: 0, rows: [], total: 0, hasMore: false };

function closeBinaryAnalysis() {
  analysisLoadId++; analysisNativeId++; analysisStringId++; analysisMemberId++; analysisIlId++;
  $('#analysisModal').classList.remove('on');
  $('#analysisModal').setAttribute('aria-hidden', 'true');
}
async function openBinaryAnalysis() {
  if (!S.binaryLoaded) return toast('Open a PE binary first');
  const loadId = ++analysisLoadId;
  analysisNativeId++; analysisStringId++; analysisMemberId++; analysisIlId++;
  analysisReport = null;
  analysisActiveTab = 'overview';
  analysisStringState = { query: '', encoding: 'both', nextOffset: 0, rows: [], hasMore: false };
  analysisMemberState = { query: '', next: 0, rows: [], total: 0, hasMore: false };
  $('#analysisModal').classList.add('on');
  $('#analysisModal').setAttribute('aria-hidden', 'false');
  $('#analysisSubtitle').textContent = `${S.binaryName || fileName(S.binaryPath)} · read-only analysis`;
  $('#analysisStatus').textContent = 'Parsing PE headers and metadata…';
  $('#analysisBody').innerHTML = '<div class="analysis-empty">Reading the loaded image…</div>';
  $$('.analysis-tab').forEach(button => {
    const active = button.dataset.analysisTab === 'overview';
    button.classList.toggle('on', active);
    button.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  try {
    const report = await rpc('binary_analysis');
    if (loadId !== analysisLoadId) return;
    if (!report || !report.ok) throw new Error((report && report.error) || 'Static analysis failed');
    analysisReport = report;
    $('#analysisSubtitle').textContent = `${report.name || fileName(report.path)} · ${report.architecture} · ${fmtBytes(report.file_size)}`;
    $('#analysisStatus').textContent = `SHA-256 ${report.sha256}`;
    renderAnalysisTab();
    logLine('info', `Static analysis opened for ${report.name || 'binary'} — no code executed`);
  } catch (error) {
    if (loadId !== analysisLoadId) return;
    $('#analysisStatus').textContent = 'Analysis unavailable';
    $('#analysisBody').innerHTML = `<div class="analysis-empty error">${esc(error.message || 'Analysis failed')}</div>`;
  }
}
function selectAnalysisTab(tab) {
  const allowed = ['overview', 'symbols', 'strings', 'native', 'dotnet'];
  if (!allowed.includes(tab)) return;
  if (tab !== analysisActiveTab) {
    analysisNativeId++; analysisStringId++; analysisMemberId++; analysisIlId++;
  }
  analysisActiveTab = tab;
  $$('.analysis-tab').forEach(button => {
    const active = button.dataset.analysisTab === tab;
    button.classList.toggle('on', active);
    button.setAttribute('aria-selected', active ? 'true' : 'false');
  });
  renderAnalysisTab();
}
function analysisValue(value) { return value === null || value === undefined || value === '' ? '—' : esc(value); }
function analysisHex(value, width=8) {
  if (value === null || value === undefined || value === '') return '—';
  const n = Number(value);
  return Number.isFinite(n) && n >= 0 ? '0x' + Math.trunc(n).toString(16).toUpperCase().padStart(width, '0') : '—';
}
function analysisJump(offset) {
  if (offset === null || offset === undefined || offset === '') return '<span class="analysis-muted">—</span>';
  const n = Number(offset);
  return Number.isSafeInteger(n) && n >= 0
    ? `<button class="analysis-jump" data-jump-offset="${n}" title="Open this file offset in Hex">HEX</button>`
    : '<span class="analysis-muted">—</span>';
}
function renderAnalysisTab() {
  if (!analysisReport) return;
  const filterWrap = $('#analysisFilterWrap');
  filterWrap.hidden = !['overview', 'symbols'].includes(analysisActiveTab);
  $('#analysisFilter').value = '';
  $('#analysisFilter').placeholder = analysisActiveTab === 'overview' ? 'Filter sections…' : 'Filter symbols…';
  if (analysisActiveTab === 'overview') renderAnalysisOverview();
  else if (analysisActiveTab === 'symbols') renderAnalysisSymbols();
  else if (analysisActiveTab === 'strings') renderAnalysisStrings();
  else if (analysisActiveTab === 'native') renderAnalysisNative();
  else renderAnalysisDotnet();
}
function renderAnalysisOverview() {
  const r = analysisReport, ep = r.entry_point || {}, sec = r.security_directory || {};
  const kpis = [
    ['ARCHITECTURE', r.architecture], ['ENTRY POINT', analysisHex(ep.rva)],
    ['SECTIONS', fmtNum(r.section_count)], ['IMPORTS / EXPORTS', `${fmtNum(r.import_count)} / ${fmtNum(r.export_count)}`],
  ];
  const sectionRows = (r.sections || []).map(section => {
    const access = `${section.read ? 'R' : '–'}${section.write ? 'W' : '–'}${section.execute ? 'X' : '–'}`;
    const search = `${section.name} ${analysisHex(section.rva)} ${access}`.toLowerCase();
    return `<tr class="analysis-filter-row" data-search="${esc(search)}"><td class="mono">${analysisValue(section.name)}</td><td class="mono">${analysisHex(section.rva)}</td><td class="mono">${fmtBytes(section.virtual_size)}</td><td class="mono">${analysisHex(section.raw_offset)}</td><td class="mono">${fmtBytes(section.raw_size)}</td><td class="mono">${Number(section.entropy || 0).toFixed(3)}</td><td class="mono perms ${section.execute ? 'exec' : ''}">${access}</td><td>${analysisJump(section.raw_offset)}</td></tr>`;
  }).join('');
  const protections = [
    ['ASLR', r.aslr], ['DEP / NX', r.dep], ['CFG', r.cfg], ['Large address aware', r.large_address_aware],
  ].map(([label, value]) => `<span class="analysis-badge ${value ? 'good' : ''}">${esc(label)} · ${value ? 'ON' : 'OFF'}</span>`).join('');
  const certLabel = sec.plausible_certificate_record
    ? '<span class="analysis-badge warn">WIN_CERTIFICATE record found · trust not verified</span>'
    : '<span class="analysis-badge">No structurally plausible certificate record detected</span>';
  const certDetail = sec.size
    ? `Security directory: file ${analysisHex(sec.file_offset)} · ${fmtBytes(sec.size)}.`
    : 'No security-directory range is declared.';
  const parseWarnings = (r.warnings || []).slice(0, 8)
    .map(warning => `<p class="analysis-note warning">${esc(warning)}</p>`).join('');
  const managed = r.managed && r.managed.present
    ? (r.managed.parsed ? `${analysisValue(r.managed.metadata_version)} · ${fmtNum(r.managed.types)} types · ${fmtNum(r.managed.methods)} methods` : analysisValue(r.managed.reason))
    : 'Native PE (no CLR directory detected)';
  $('#analysisBody').innerHTML = `
    <div class="analysis-kpis">${kpis.map(([label, value]) => `<div class="analysis-kpi"><span>${esc(label)}</span><b>${analysisValue(value)}</b></div>`).join('')}</div>
    <div class="analysis-grid">
      <section class="analysis-panel"><header>IMAGE</header><dl class="analysis-dl">
        <dt>File</dt><dd class="mono">${analysisValue(r.name)}</dd>
        <dt>Machine</dt><dd>${analysisValue(r.architecture)} <span class="mono">(${analysisHex(r.machine, 4)})</span></dd>
        <dt>Image base</dt><dd class="mono">${analysisHex(r.image_base, r.pe32_plus ? 16 : 8)}</dd>
        <dt>Entry point</dt><dd class="mono">RVA ${analysisHex(ep.rva)} · VA ${analysisHex(ep.va, r.pe32_plus ? 16 : 8)} · file ${analysisHex(ep.file_offset)}</dd>
        <dt>Entry section</dt><dd class="mono">${analysisValue(ep.section)}</dd>
        <dt>Subsystem</dt><dd>${analysisValue(r.subsystem)}</dd>
        <dt>Timestamp</dt><dd class="mono">${analysisValue(r.built_utc || `raw ${analysisHex(r.timestamp)}`)}</dd>
        <dt>Image size</dt><dd class="mono">${fmtBytes(r.size_of_image)} · headers ${fmtBytes(r.size_of_headers)}</dd>
        <dt>Overlay</dt><dd class="mono">${r.overlay && r.overlay.offset !== null ? `${fmtBytes(r.overlay.size)} at ${analysisHex(r.overlay.offset)}` : '—'}</dd>
        <dt>CLR</dt><dd>${managed}</dd>
      </dl></section>
      <section class="analysis-panel"><header>LOADER / SIGNING INDICATORS</header><div class="analysis-badges">${protections}${certLabel}</div><p class="analysis-note">${esc(certDetail)} Certificate detection is structural only; Authenticode trust and publisher identity are not verified.</p><p class="analysis-note">Static inspection only: the file was not executed.</p>${parseWarnings}</section>
    </div>
    <section class="analysis-panel analysis-section-panel"><header>SECTIONS <span>${fmtNum(r.section_count)}${r.sections_truncated ? ' · truncated' : ''}</span></header>
      <div class="analysis-table-wrap"><table><thead><tr><th>Name</th><th>RVA</th><th>Virtual</th><th>Raw offset</th><th>Raw size</th><th>Entropy</th><th>RWX</th><th></th></tr></thead><tbody>${sectionRows || '<tr><td colspan="8" class="analysis-empty">No sections reported.</td></tr>'}</tbody></table></div>
    </section>`;
  applyAnalysisFilter();
}
function renderAnalysisSymbols() {
  const r = analysisReport, imports = r.imports || [], exports = r.exports || [];
  const importRows = imports.map(item => {
    const search = `${item.dll} ${item.name} ${item.ordinal ?? ''}`.toLowerCase();
    return `<tr class="analysis-filter-row" data-search="${esc(search)}"><td class="mono">${analysisValue(item.dll)}</td><td class="mono">${analysisValue(item.name)}</td><td class="mono">${item.ordinal === null ? '—' : fmtNum(item.ordinal)}</td><td class="mono">${analysisHex(item.iat_rva)}</td><td>${analysisJump(item.file_offset)}</td></tr>`;
  }).join('');
  const exportRows = exports.map(item => {
    const search = `${item.name} ${item.ordinal} ${analysisHex(item.rva)}`.toLowerCase();
    return `<tr class="analysis-filter-row" data-search="${esc(search)}"><td class="mono">${analysisValue(item.name)}</td><td class="mono">${fmtNum(item.ordinal)}</td><td class="mono">${analysisHex(item.rva)}</td><td class="mono">${analysisValue(item.forwarder)}</td><td>${analysisJump(item.file_offset)}</td></tr>`;
  }).join('');
  $('#analysisBody').innerHTML = `
    <div class="analysis-grid">
      <section class="analysis-panel"><header>IMPORT ADDRESS TABLE <span>${fmtNum(r.import_count)}${r.imports_truncated ? ' · first 5,000 shown' : ''}</span></header>
        <div class="analysis-table-wrap"><table><thead><tr><th>DLL</th><th>Imported symbol</th><th>Ordinal</th><th>IAT RVA</th><th></th></tr></thead><tbody>${importRows || '<tr><td colspan="5" class="analysis-empty">No parsed imports in this image.</td></tr>'}</tbody></table></div>
      </section>
      <section class="analysis-panel"><header>EXPORTS <span>${fmtNum(r.export_count)}${r.exports_truncated ? ' · first 5,000 shown' : ''}</span></header>
        <div class="analysis-table-wrap"><table><thead><tr><th>Export</th><th>Ordinal</th><th>RVA</th><th>Forwarder</th><th></th></tr></thead><tbody>${exportRows || '<tr><td colspan="5" class="analysis-empty">No parsed exports in this image.</td></tr>'}</tbody></table></div>
      </section>
    </div>
    <p class="analysis-note">Imports are external references, not complete cross-references. Use the native-code view for a bounded entry-point/ RVA disassembly window.</p>`;
  applyAnalysisFilter();
}
function applyAnalysisFilter() {
  const query = String($('#analysisFilter').value || '').trim().toLowerCase();
  $$('.analysis-filter-row', $('#analysisBody')).forEach(row => {
    row.hidden = !!query && !(row.dataset.search || '').includes(query);
  });
}
function renderAnalysisStrings() {
  $('#analysisBody').innerHTML = `
    <div class="analysis-controls">
      <input id="analysisStringQuery" placeholder="Filter text (optional)" autocomplete="off" spellcheck="false">
      <select id="analysisStringEncoding" aria-label="String encoding"><option value="both">ASCII + UTF-16</option><option value="ascii">ASCII</option><option value="utf16le">UTF-16LE</option><option value="utf16be">UTF-16BE</option></select>
      <button id="analysisStringSearch" class="btn-mini primary">Search strings</button>
    </div>
    <p class="analysis-note">Printable runs of 4+ characters, with file offsets. This is a strings view, not semantic recovery.</p>
    <div id="analysisStringResults" class="analysis-table-wrap"><div class="analysis-empty">Scanning…</div></div>
    <div class="analysis-more-wrap"><button id="analysisStringMore" class="btn-mini" hidden>Load 200 more</button></div>`;
  $('#analysisStringQuery').value = analysisStringState.query;
  $('#analysisStringEncoding').value = analysisStringState.encoding;
  $('#analysisStringSearch').addEventListener('click', () => searchAnalysisStrings(false));
  $('#analysisStringQuery').addEventListener('keydown', event => { if (event.key === 'Enter') searchAnalysisStrings(false); });
  $('#analysisStringEncoding').addEventListener('change', () => searchAnalysisStrings(false));
  $('#analysisStringMore').addEventListener('click', () => searchAnalysisStrings(true));
  void searchAnalysisStrings(false);
}
async function searchAnalysisStrings(append) {
  if (analysisActiveTab !== 'strings') return;
  const query = $('#analysisStringQuery').value || '';
  const encoding = $('#analysisStringEncoding').value || 'both';
  if (!append) analysisStringState = { query, encoding, nextOffset: 0, rows: [], hasMore: false };
  const start = append ? analysisStringState.nextOffset : 0;
  const requestId = ++analysisStringId;
  const status = $('#analysisStatus');
  if (status) status.textContent = `Searching ${encoding} strings from ${analysisHex(start)}…`;
  try {
    const result = await rpc('binary_strings', query, encoding, start, 200);
    if (requestId !== analysisStringId || analysisActiveTab !== 'strings') return;
    if (!result || !result.ok) throw new Error((result && result.error) || 'String search failed');
    analysisStringState.query = query; analysisStringState.encoding = encoding;
    analysisStringState.rows = append ? analysisStringState.rows.concat(result.strings || []) : (result.strings || []);
    analysisStringState.nextOffset = Number(result.next_offset || 0);
    analysisStringState.hasMore = !!result.has_more;
    renderAnalysisStringRows();
    if (status) status.textContent = `${fmtNum(analysisStringState.rows.length)} strings shown · ${fmtBytes(result.file_size)} scanned`;
  } catch (error) {
    if (requestId !== analysisStringId || analysisActiveTab !== 'strings') return;
    if (status) status.textContent = `String search failed: ${error.message || error}`;
    $('#analysisStringResults').innerHTML = `<div class="analysis-empty error">${esc(error.message || 'String search failed')}</div>`;
  }
}
function renderAnalysisStringRows() {
  const rows = analysisStringState.rows.map(item => `<tr><td class="mono">${analysisHex(item.offset)}</td><td class="mono">${esc(item.encoding)}</td><td class="mono">${fmtNum(item.length)}${item.truncated ? '+' : ''}</td><td class="analysis-string-text">${esc(item.text)}${item.truncated ? '…' : ''}</td><td>${analysisJump(item.offset)}</td></tr>`).join('');
  $('#analysisStringResults').innerHTML = `<table><thead><tr><th>File offset</th><th>Encoding</th><th>Length</th><th>String</th><th></th></tr></thead><tbody>${rows || '<tr><td colspan="5" class="analysis-empty">No strings matched.</td></tr>'}</tbody></table>`;
  const more = $('#analysisStringMore');
  more.hidden = !analysisStringState.hasMore;
  more.disabled = false;
}
function renderAnalysisNative() {
  const ep = analysisReport.entry_point || {};
  $('#analysisBody').innerHTML = `
    <div class="analysis-controls"><label class="analysis-rva-label">START RVA <input id="analysisRva" class="mono" value="${analysisHex(ep.rva)}" spellcheck="false"></label><button id="analysisDisassemble" class="btn-mini primary">Disassemble</button><span class="analysis-note">Bounded window · x86/x64/ARM support</span></div>
    <div id="analysisNativeResults" class="analysis-table-wrap"><div class="analysis-empty">Decoding the entry point…</div></div>`;
  $('#analysisDisassemble').addEventListener('click', () => loadAnalysisDisassembly($('#analysisRva').value));
  $('#analysisRva').addEventListener('keydown', event => { if (event.key === 'Enter') loadAnalysisDisassembly($('#analysisRva').value); });
  void loadAnalysisDisassembly(analysisHex(ep.rva));
}
async function loadAnalysisDisassembly(value) {
  if (analysisActiveTab !== 'native') return;
  const rva = parseHexOffset(value);
  const host = $('#analysisNativeResults');
  if (!Number.isFinite(rva)) { host.innerHTML = '<div class="analysis-empty error">Enter an RVA such as 0x1000.</div>'; return; }
  $('#analysisRva').value = analysisHex(rva);
  const requestId = ++analysisNativeId;
  host.innerHTML = '<div class="analysis-empty">Disassembling the bounded window…</div>';
  try {
    const result = await rpc('binary_disassemble', rva, 160);
    if (requestId !== analysisNativeId || analysisActiveTab !== 'native') return;
    if (!result || !result.ok) throw new Error((result && result.error) || 'Disassembly failed');
    const rows = (result.instructions || []).map(insn => {
      const target = Number.isSafeInteger(insn.target) ? `<button class="analysis-target" data-disasm-rva="${insn.target}">${analysisHex(insn.target)}</button>` : '';
      return `<tr><td class="mono">${analysisHex(insn.rva)}</td><td class="mono analysis-bytes">${esc(insn.bytes)}</td><td><span class="analysis-kind ${esc(insn.kind)}">${esc(insn.mnemonic)}</span></td><td class="mono">${esc(insn.operands)}</td><td class="mono">${target}</td><td>${analysisJump(insn.file_offset)}</td></tr>`;
    }).join('');
    const warning = result.executable_section ? '' : '<p class="analysis-note warning">The requested RVA is not in a section marked executable; the listing may be data.</p>';
    const truncated = result.truncated ? '<p class="analysis-note">Instruction/byte limit reached; enter another RVA to continue.</p>' : '';
    host.innerHTML = `${warning}<p class="analysis-note">${esc(result.architecture)} · section ${analysisValue(result.section)} · RVA ${analysisHex(result.rva)} · file ${analysisHex(result.file_offset)} · ${fmtBytes(result.bytes_read)} read</p><table><thead><tr><th>RVA</th><th>Bytes</th><th>Mnemonic</th><th>Operands</th><th>Target RVA</th><th></th></tr></thead><tbody>${rows || '<tr><td colspan="6" class="analysis-empty">No instructions decoded.</td></tr>'}</tbody></table>${truncated}`;
    $('#analysisStatus').textContent = `${fmtNum(rows ? result.instructions.length : 0)} native instructions · static only`;
  } catch (error) {
    if (requestId !== analysisNativeId || analysisActiveTab !== 'native') return;
    host.innerHTML = `<div class="analysis-empty error">${esc(error.message || 'Disassembly failed')}</div>`;
    $('#analysisStatus').textContent = 'Native disassembly unavailable';
  }
}
function renderAnalysisDotnet() {
  const managed = analysisReport.managed || {};
  if (!managed.present) {
    $('#analysisBody').innerHTML = '<div class="analysis-empty">No CLR header detected. Native PE analysis is available in the other views.</div>';
    return;
  }
  if (!managed.parsed) {
    $('#analysisBody').innerHTML = `<div class="analysis-empty error">${analysisValue(managed.reason || 'CLR metadata could not be parsed')}</div>`;
    return;
  }
  const assemblyRows = (managed.assemblies || []).map(row => `<tr><td class="mono">${analysisValue(row.name)}</td><td class="mono">${analysisValue(row.version)}</td><td>${analysisValue(row.culture || 'neutral')}</td></tr>`).join('');
  const tableRows = (managed.tables || []).map(row => `<tr><td class="mono">${analysisValue(row.name)}</td><td class="mono">${fmtNum(row.count)}</td></tr>`).join('');
  $('#analysisBody').innerHTML = `
    <div class="analysis-kpis"><div class="analysis-kpi"><span>CLR RUNTIME</span><b>${analysisValue(managed.runtime)}</b></div><div class="analysis-kpi"><span>METADATA</span><b>${analysisValue(managed.metadata_version)}</b></div><div class="analysis-kpi"><span>TYPES / METHODS</span><b>${fmtNum(managed.types)} / ${fmtNum(managed.methods)}</b></div><div class="analysis-kpi"><span>IL ONLY</span><b>${managed.il_only ? 'YES' : 'NO / MIXED'}</b></div></div>
    <div class="analysis-grid"><section class="analysis-panel"><header>ASSEMBLIES</header><div class="analysis-table-wrap"><table><thead><tr><th>Name</th><th>Version</th><th>Culture</th></tr></thead><tbody>${assemblyRows || '<tr><td colspan="3" class="analysis-empty">No Assembly row (possibly a netmodule).</td></tr>'}</tbody></table></div><p class="analysis-note">CLR entry point ${analysisValue(managed.entry_point)} · metadata RVA ${analysisHex(managed.metadata_rva)} · ${fmtBytes(managed.metadata_size)}</p></section>
      <section class="analysis-panel"><header>METADATA TABLE COUNTS</header><div class="analysis-table-wrap"><table><thead><tr><th>Table</th><th>Rows</th></tr></thead><tbody>${tableRows || '<tr><td colspan="2" class="analysis-empty">No metadata tables were parsed.</td></tr>'}</tbody></table></div></section></div>
    <section class="analysis-panel analysis-members"><header>METHOD DEFINITIONS <span>token-based IL listing · not reconstructed C#</span></header>
      <div class="analysis-controls"><input id="analysisMemberQuery" placeholder="Search namespace, type or method…" autocomplete="off" spellcheck="false"><button id="analysisMemberSearch" class="btn-mini primary">Search methods</button></div>
      <div id="analysisMemberResults" class="analysis-table-wrap"><div class="analysis-empty">Loading metadata rows…</div></div>
      <div class="analysis-more-wrap"><button id="analysisMemberMore" class="btn-mini" hidden>Load next page</button></div>
      <div id="analysisIlPanel" class="analysis-il-panel" hidden></div>
    </section>`;
  $('#analysisMemberQuery').value = analysisMemberState.query;
  $('#analysisMemberSearch').addEventListener('click', () => loadManagedMembers(false));
  $('#analysisMemberQuery').addEventListener('keydown', event => { if (event.key === 'Enter') loadManagedMembers(false); });
  $('#analysisMemberMore').addEventListener('click', () => loadManagedMembers(true));
  void loadManagedMembers(false);
}
async function loadManagedMembers(append) {
  if (analysisActiveTab !== 'dotnet') return;
  const query = $('#analysisMemberQuery').value || '';
  if (!append) analysisMemberState = { query, next: 0, rows: [], total: 0, hasMore: false };
  const start = append ? analysisMemberState.next : 0;
  const requestId = ++analysisMemberId;
  $('#analysisStatus').textContent = `Searching CLR method metadata from row ${fmtNum(start)}…`;
  try {
    const result = await rpc('managed_members', query, start, 200);
    if (requestId !== analysisMemberId || analysisActiveTab !== 'dotnet') return;
    if (!result || !result.ok) throw new Error((result && result.error) || 'CLR member search failed');
    analysisMemberState.query = query;
    analysisMemberState.rows = append ? analysisMemberState.rows.concat(result.members || []) : (result.members || []);
    analysisMemberState.next = start + (result.members || []).length;
    analysisMemberState.total = Number(result.total || 0);
    analysisMemberState.hasMore = !!result.has_more;
    renderManagedRows();
    $('#analysisStatus').textContent = `${fmtNum(analysisMemberState.rows.length)} of ${fmtNum(analysisMemberState.total)} methods shown`;
  } catch (error) {
    if (requestId !== analysisMemberId || analysisActiveTab !== 'dotnet') return;
    $('#analysisMemberResults').innerHTML = `<div class="analysis-empty error">${esc(error.message || 'CLR member search failed')}</div>`;
    $('#analysisStatus').textContent = 'CLR member search unavailable';
  }
}
function renderManagedRows() {
  const rows = analysisMemberState.rows.map(item => `<tr><td class="mono">${analysisHex(item.token)}</td><td class="mono">${esc(item.type)}</td><td class="mono">${esc(item.name)}</td><td class="mono">${item.has_body ? analysisHex(item.rva) : '—'}</td><td><button class="analysis-jump" data-il-token="${analysisHex(item.token)}" ${item.has_body ? '' : 'disabled'}>VIEW IL</button></td><td>${analysisJump(item.file_offset)}</td></tr>`).join('');
  $('#analysisMemberResults').innerHTML = `<table><thead><tr><th>Token</th><th>Type</th><th>Method</th><th>RVA</th><th></th><th></th></tr></thead><tbody>${rows || '<tr><td colspan="6" class="analysis-empty">No methods matched.</td></tr>'}</tbody></table>`;
  $('#analysisMemberMore').hidden = !analysisMemberState.hasMore;
  $('#analysisMemberMore').disabled = false;
}
async function loadManagedIL(token) {
  const panel = $('#analysisIlPanel');
  const requestId = ++analysisIlId;
  panel.hidden = false;
  panel.innerHTML = '<div class="analysis-empty">Decoding method body…</div>';
  try {
    const result = await rpc('managed_il', token);
    if (requestId !== analysisIlId || analysisActiveTab !== 'dotnet') return;
    if (!result || !result.ok) throw new Error((result && result.error) || 'IL decode failed');
    const rows = (result.instructions || []).map(item => `<tr><td class="mono">${analysisHex(item.offset, 4)}</td><td class="mono analysis-bytes">${esc(item.bytes)}</td><td class="mono">${esc(item.opcode)}</td><td class="mono">${esc(item.operand)}</td></tr>`).join('');
    panel.innerHTML = `<header>${analysisValue(result.name)} <span>${analysisValue(result.token)} · RVA ${analysisHex(result.rva)} · ${fmtNum(result.code_size)} IL bytes · max stack ${fmtNum(result.max_stack)}</span></header><div class="analysis-table-wrap"><table><thead><tr><th>IL offset</th><th>Bytes</th><th>Opcode</th><th>Operand / token</th></tr></thead><tbody>${rows || '<tr><td colspan="4" class="analysis-empty">No IL instructions.</td></tr>'}</tbody></table></div><p class="analysis-note">${esc(result.note || 'IL listing; no C# source reconstruction.')}${result.truncated ? ' · instruction limit reached' : ''}</p>`;
  } catch (error) {
    if (requestId !== analysisIlId || analysisActiveTab !== 'dotnet') return;
    panel.innerHTML = `<div class="analysis-empty error">${esc(error.message || 'IL decode failed')}</div>`;
  }
}
async function jumpToAnalysisOffset(offset) {
  const value = Number(offset);
  if (!Number.isSafeInteger(value) || value < 0) return;
  closeBinaryAnalysis();
  openBinaryHex();
  const tab = S.tabs.find(item => item.id === 'binary:hex');
  if (!tab) return;
  tab.hexLastMatch = value; tab.hexMatchLength = 1;
  await loadHexPage(tab, value);
  const row = $(`.hex-row[data-offset="${Math.floor(value / 16) * 16}"]`, $('#hexView'));
  if (row) row.scrollIntoView({ block: 'center' });
}
function bindAnalysisUI() {
  $$('.analysis-tab').forEach(button => button.addEventListener('click', () => selectAnalysisTab(button.dataset.analysisTab)));
  $('#analysisClose').addEventListener('click', closeBinaryAnalysis);
  $('#analysisModal').addEventListener('click', event => { if (event.target.id === 'analysisModal') closeBinaryAnalysis(); });
  $('#analysisFilter').addEventListener('input', applyAnalysisFilter);
  $('#analysisBody').addEventListener('click', event => {
    const jump = event.target.closest('[data-jump-offset]');
    if (jump) { jumpToAnalysisOffset(jump.dataset.jumpOffset); return; }
    const target = event.target.closest('[data-disasm-rva]');
    if (target) { loadAnalysisDisassembly(analysisHex(target.dataset.disasmRva)); return; }
    const il = event.target.closest('[data-il-token]');
    if (il) { loadManagedIL(il.dataset.ilToken); }
  });
}

/* ───────────────────────── command palette ───────────────────────── */
const COMMANDS = [
  { t: 'Open binary…', d: 'Open any PE; Qt resources are optional for static analysis', k: 'Ctrl+O', ico: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>', run: () => startScan(null) },
  { t: 'Open loaded binary in Hex view', d: 'Browse bytes and search the complete executable', k: 'Ctrl+Shift+H', ico: '<path d="M4 5h16M4 12h16M4 19h16"/><path d="M8 3v4M16 10v4M10 17v4"/>', run: () => openBinaryHex() },
  { t: 'Static binary analysis', d: 'Inspect PE sections, symbols, strings, native code and CLR IL', k: 'Ctrl+Shift+A', ico: '<path d="M4 19V5m0 14h16M7 15l4-5 3 2 5-7"/><circle cx="7" cy="15" r="1"/><circle cx="11" cy="10" r="1"/><circle cx="14" cy="12" r="1"/><circle cx="19" cy="5" r="1"/>', run: () => openBinaryAnalysis() },
  { t: 'Find in active Hex tab', d: 'Search hexadecimal bytes or UTF-8 text', k: 'F3', ico: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>', run: () => { if (S.activeTab && S.tabs.some(x => x.id === S.activeTab && x.kind === 'hex')) $('#hexFindInput').focus(); else toast('Open a file in Hex view first'); } },
  { t: 'Rescan current binary', d: 'Re-run pool detection (F5)', k: 'F5', ico: '<path d="M21 12a9 9 0 1 1-2.6-6.3M21 3v6h-6"/>', run: () => rescan() },
  { t: 'Extract all resources', d: 'Dump every payload to a folder', k: '', ico: '<path d="M12 3v12M8 7l4-4 4 4M4 17v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3"/>', run: () => extractAll() },
  { t: 'Save patch as…', d: 'Export the active document (Ctrl+S)', k: 'Ctrl+S', ico: '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M17 21v-8H7v8M7 3v5h8"/>', run: () => saveEditorCopy() },
  { t: 'Strip ALL AOT (advanced)', d: 'Invalidate every embedded QV4 unit; can prevent startup if sources are absent', k: '', ico: '<path d="M4 7h16M4 12h16M4 17h10"/><circle cx="19" cy="17" r="2.4"/>', run: () => stripAot() },
  { t: 'Patch active tab', d: 'Write this buffer back into the binary (F7)', k: 'F7', ico: '<path d="M14.5 4.5l5 5L9 20H4v-5z"/><path d="M12.5 6.5l5 5"/>', run: () => patchSelected() },
  { t: 'Rebuild edited resources', d: 'Patch edited tabs, refresh only matching caches, and re-scan (Ctrl+F7)', k: 'Ctrl+F7', ico: '<path d="M4 12a8 8 0 0 1 13.6-5.7M20 4v5h-5"/><path d="M20 12a8 8 0 0 1-13.6 5.7M4 20v-5h5"/>', run: () => rebuildAll() },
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
  if (S.patching || S.rebuilding) return toast('Wait for the current binary write to finish…');
  if (!requireBinaryLoaded()) return;
  if ($('#analysisModal').classList.contains('on')) closeBinaryAnalysis();
  const file = $('#binName').textContent;
  const target = $('#binSub').textContent || file;
  const ok = await confirmDialog({
    title: 'Strip ALL AOT (advanced)', ok: 'Strip all units',
    body: `Invalidate every embedded QV4 unit in ${target}, not only the resource currently being edited. If any unit has no matching QML/JS source, BlueStacks may fail to start or render a window. Use targeted Patch instead unless you have a tested recovery plan.`,
    note: 'A .bak is kept · close BlueStacks first · disk bytes can be verified, but this tool does not test emulator startup',
  });
  if (!ok) return;
  S.stripping = true;
  try {
    const r = await rpc('strip_aot');
    if (r && r.ok) {
      if (r.invalidated) {
        const msg = `Strip AOT wrote ${r.invalidated} unit(s) — disk verified; runtime not tested`;
        toast(msg);
        logLine('warn', msg + (r.diskVerified ? ` · ${r.target || target} · SHA-256 ${r.afterSha256}` : '') +
          (r.backup ? ` · backup: ${r.backup}` : '') + ' · startup may fail if sources are absent');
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
  if (S.rebuilding || S.stripping) return toast('Wait for the current binary write to finish…');
  const t = S.tabs.find(x => x.id === S.activeTab);
  const ref = t && parseTabId(t.id);
  if (!t || !ref || (t.kind !== 'qml' && t.kind !== 'text')) {
    return toast('Patch works on QML/JS/text resource tabs — open a resource first');
  }
  const content = $('#editArea').value;
  if ($('#analysisModal').classList.contains('on')) closeBinaryAnalysis();
  const file = $('#binName').textContent;
  const target = $('#binSub').textContent || file;
  const ok = await confirmDialog({
    title: 'Patch into binary', ok: 'Patch',
    body: `Write ${t.title} into the selected executable at its exact path: ${target}. The backend checks that the target process is stopped, verifies the resource bytes and PE/resource structure, and refreshes only matching QML runtime caches. It does not compile/parse the edited QML or JavaScript, launch the target, or verify runtime behavior. A structurally plausible Authenticode certificate record triggers a conservative refusal; this check does not validate the signature.`,
    note: t.dirty ? 'The target process must be closed · certificate-bearing PEs are refused · a .bak is kept before an atomic write' : 'Tab looks unmodified — certificate-bearing PEs are refused and the engine verifies existing content',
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
    if (r && r.ok && r.diskVerified) {
      t.cache = t.cache || {}; t.cache.text = content; t.dirty = false; renderTabs();
      const detail = `Resource bytes verified on disk — ${t.title} — ${r.msg || 'write completed'}${r.backup ? ' · backup: ' + r.backup : ''}`;
      const status = `Disk resource verified only · runtime not tested · restart BlueStacks to test ${t.title}`;
      $('#toolStatus').textContent = 'DISK ONLY';
      $('#stPill').textContent = 'DISK ONLY';
      $('#stPill').className = 'st-pill warn';
      $('#stMsg').textContent = status;
      $('#sideFoot').textContent = status;
      toast(`Disk bytes verified; runtime not tested — ${t.title}`);
      logLine('warn', `${detail} — target: ${r.target || target}${r.afterSha256 ? ' · SHA-256 ' + r.afterSha256 : ''} · emulator launch was not tested`);
      startScan(r.target || target);
    } else {
      const error = (r && r.error) || (r && r.ok
        ? 'The backend reported a write without confirming its bytes on disk; do not launch this candidate.'
        : 'The backend returned no patch result.');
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
  if (S.patching || S.stripping) return toast('Wait for the current binary write to finish…');
  const file = $('#binName').textContent;
  const target = $('#binSub').textContent || file;
  const dirty = S.tabs.filter(t => (t.kind === 'qml' || t.kind === 'text') && t.dirty && parseTabId(t.id));
  if (!dirty.length) return toast('No modified tabs — edit a QML/JS resource, then Rebuild (Ctrl+F7)');
  const edits = dirty.map(t => {
    const ref = parseTabId(t.id);
    const content = t.id === S.activeTab ? $('#editArea').value : (t.cache && t.cache.text);
    return { pool_index: ref.poolIdx, file_index: ref.fileIdx, content: content == null ? '' : content };
  });
  if ($('#analysisModal').classList.contains('on')) closeBinaryAnalysis();
  const ok = await confirmDialog({
    title: 'Rebuild edited resources', ok: `Rebuild ${dirty.length}`,
    body: `Prepare ${dirty.length} resource edit(s) in a temporary copy, validate every edited resource and the PE/resource structure, then commit the finished image to ${target} once. Only matching QML runtime caches are invalidated.`,
    note: 'Keep the target application closed. No QML/JS compilation or emulator launch is performed. A structurally plausible Authenticode record triggers a conservative refusal; the check does not validate the signature. Disk checks do not prove startup.',
  });
  if (!ok) return;

  S.rebuilding = true;
  const button = $('#toolRebuild');
  button.disabled = true;
  button.classList.add('busy');
  $('#toolStatus').textContent = 'REBUILDING…';
  $('#stPill').textContent = 'REBUILDING';
  $('#stPill').className = 'st-pill busy';
  $('#stMsg').textContent = `Staging and validating ${dirty.length} resource edit(s)…`;
  $('#sideFoot').textContent = `Rebuilding ${target} — original remains untouched until final commit…`;
  logLine('info', `Transactional rebuild started for ${dirty.length} resource(s) → ${target}`);

  try {
    const r = await rpc('rebuild_resources', edits);
    if (r && r.ok && r.diskVerified) {
      dirty.forEach((t, index) => {
        t.dirty = false;
        t.cache = t.cache || {};
        t.cache.text = edits[index].content;
      });
      renderTabs();
      const details = `${r.msg || 'all edited resources verified'}${r.backup ? ' · backup: ' + r.backup : ''}`;
      const status = `Disk-verified ${dirty.length} resource(s); runtime not tested — ${target}`;
      $('#toolStatus').textContent = 'DISK ONLY';
      $('#stPill').textContent = 'DISK ONLY';
      $('#stPill').className = 'st-pill warn';
      $('#stMsg').textContent = status;
      $('#sideFoot').textContent = status;
      toast(r.written === false ? 'No binary changes needed' : 'Rebuild disk-verified; runtime not tested');
      logLine('warn', `${details} — target: ${r.target || target}${r.afterSha256 ? ' · SHA-256 ' + r.afterSha256 : ''}; one atomic commit; emulator launch was not tested`);
      if (r.written !== false) startScan(r.target || target);
    } else {
      const error = (r && r.error) || 'The backend did not verify the rebuild candidate.';
      $('#toolStatus').textContent = 'REBUILD FAILED';
      $('#stPill').textContent = 'REBUILD FAILED';
      $('#stPill').className = 'st-pill error';
      $('#stMsg').textContent = error;
      $('#sideFoot').textContent = error;
      toast('Rebuild failed — edits remain open; see Output');
      logLine('err', `Transactional rebuild refused for ${r && r.target || target}: ${error}`);
    }
  } catch (e) {
    const error = e && e.message ? e.message : String(e || 'unknown error');
    $('#toolStatus').textContent = 'REBUILD FAILED';
    $('#stPill').textContent = 'REBUILD FAILED';
    $('#stPill').className = 'st-pill error';
    $('#stMsg').textContent = error;
    $('#sideFoot').textContent = error;
    toast('Rebuild failed — see Output');
    logLine('err', `Transactional rebuild request failed for ${target}: ${error}`);
  } finally {
    S.rebuilding = false;
    button.disabled = false;
    button.classList.remove('busy');
  }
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
  setTimeout(() => { try { anchor.scrollIntoView({ behavior: reducedMotionActive() ? 'auto' : 'smooth', block: 'start' }); } catch (_) {} }, 60);
}
function toggleDock() { $('#dock').classList.toggle('collapsed'); }

/* ───────────────────────── success modal ───────────────────────── */
let mFx = null, mPieces = [], mRun = false, mFrameId = 0;
function showSuccessModal(count, dir) {
  const modal = $('#modal');
  $('#modalSub').textContent = `${fmtNum(count)} files written to disk.`;
  $('#modalChips').innerHTML = `<span class="chip-ok">✓ ${fmtNum(count)} files</span><span class="chip-ok">📁 ${esc(String(dir).slice(-46))}</span>`;
  modal.classList.add('show'); modal.setAttribute('aria-hidden', 'false');
  const cvs = $('#mfx'); const g = cvs.getContext('2d');
  cvs.width = innerWidth; cvs.height = innerHeight;
  mPieces = [];
  for (let i = 0; i < 90; i++) mPieces.push({ x: Math.random() * cvs.width, y: -40 - Math.random() * cvs.height * .5, w: 4 + Math.random() * 7, h: 6 + Math.random() * 10, vy: 1.6 + Math.random() * 2.4, vx: -1 + Math.random() * 2, rot: Math.random() * 6.3, vr: -.06 + Math.random() * .12, hue: [ '#f5f5f7', '#6ee7b7', '#a5b4fc', '#fcd34d' ][i % 4] });
  requestModalFrame();
  setTimeout(() => $('#modalDone').focus(), 120);
}
function requestModalFrame() {
  if (mFrameId || reducedMotionActive() || !$('#modal').classList.contains('show')) return;
  mRun = true;
  mFrameId = requestAnimationFrame(() => { mFrameId = 0; mTick(); });
}
function mTick() {
  const modal = $('#modal'), cvs = $('#mfx');
  if (reducedMotionActive() || !modal.classList.contains('show') || !cvs.getContext) {
    mRun = false;
    if (cvs.getContext) cvs.getContext('2d').clearRect(0, 0, cvs.width, cvs.height);
    return;
  }
  const g = cvs.getContext('2d');
  g.clearRect(0, 0, cvs.width, cvs.height);
  mPieces.forEach(p => { p.y += p.vy; p.x += p.vx; p.rot += p.vr; if (p.y > cvs.height + 20) { p.y = -20; p.x = Math.random() * cvs.width; }
    g.save(); g.translate(p.x, p.y); g.rotate(p.rot); g.globalAlpha = .92; g.fillStyle = p.hue; g.fillRect(-p.w/2, -p.h/2, p.w, p.h); g.restore(); });
  requestModalFrame();
}
function hideSuccessModal() {
  $('#modal').classList.remove('show'); $('#modal').setAttribute('aria-hidden', 'true');
  if (mFrameId) cancelAnimationFrame(mFrameId); mFrameId = 0; mRun = false;
}

/* ───────────────────────── ambient canvas FX ───────────────────────── */
const fx = $('#fx'); const fctx = fx.getContext('2d');
if (!fctx) { /* canvas unavailable — ambient FX disabled, app stays usable */ }
let fxFrameId = 0, cursorFrameId = 0;
let W = 0, H = 0;
function fxResize() { W = fx.width = innerWidth; H = fx.height = innerHeight; }
fxResize(); addEventListener('resize', fxResize);
const drops = [], comets = [];
let spot = { x: -999, y: -999 };
function spawnDrop() {
  drops.push({ x: Math.random() * W, y: -12, r: .8 + Math.random() * 2.1, vy: .5 + Math.random() * 1.6, wob: Math.random() * 6.3, op: .25 + Math.random() * .4 });
}
function requestFxFrame() {
  if (!fctx || fxFrameId || reducedMotionActive()) return;
  fxFrameId = requestAnimationFrame(() => { fxFrameId = 0; fxTick(); });
}
function fxTick() {
  if (!fctx) return;
  if (reducedMotionActive()) { fctx.clearRect(0, 0, W, H); return; }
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
  requestFxFrame();
}

/* ───────────────────────── custom cursor ───────────────────────── */
const dot = $('#cdot'), ring = $('#cring');
let rx = innerWidth / 2, ry = innerHeight / 2, mx = rx, my = ry;
function placeRing() { ring.style.transform = `translate(${rx}px,${ry}px) translate(-50%,-50%)`; }
function requestCursorFrame() {
  if (cursorFrameId || reducedMotionActive()) return;
  cursorFrameId = requestAnimationFrame(() => { cursorFrameId = 0; cursorTick(); });
}
function cursorTick() {
  if (reducedMotionActive()) { rx = mx; ry = my; placeRing(); return; }
  rx += (mx - rx) * .18; ry += (my - ry) * .18;
  placeRing(); requestCursorFrame();
}
addEventListener('mousemove', e => {
  mx = e.clientX; my = e.clientY; spot.x = mx; spot.y = my;
  dot.style.transform = `translate(${mx}px,${my}px) translate(-50%,-50%)`;
  const over = e.target.closest('button, input, textarea, .tree-row, .pool-item, .tab, .set-row, a');
  ring.classList.toggle('grow', !!over);
  if (reducedMotionActive()) { rx = mx; ry = my; placeRing(); }
});
addEventListener('mouseleave', () => { spot.x = -999; });
function syncMotionLoops() {
  if (reducedMotionActive()) {
    if (fxFrameId) cancelAnimationFrame(fxFrameId); fxFrameId = 0;
    if (cursorFrameId) cancelAnimationFrame(cursorFrameId); cursorFrameId = 0;
    if (mFrameId) cancelAnimationFrame(mFrameId); mFrameId = 0; mRun = false;
    if (fctx) fctx.clearRect(0, 0, W, H);
    const cvs = $('#mfx'); if (cvs && cvs.getContext) cvs.getContext('2d').clearRect(0, 0, cvs.width, cvs.height);
    rx = mx; ry = my; placeRing();
    return;
  }
  requestFxFrame(); requestCursorFrame();
  if ($('#modal').classList.contains('show')) requestModalFrame();
}

/* ───────────────────────── terminal ───────────────────────── */
const termHistory = []; let histIdx = -1;
async function termExec(raw) {
  const cmd = raw.trim(); if (!cmd) return;
  termHistory.push(cmd); if (termHistory.length > 80) termHistory.shift(); histIdx = termHistory.length;
  termLine(`<b>nexaresource&gt;</b> ${esc(cmd)}`);
  const [c, ...rest] = cmd.toLowerCase().split(/\s+/);
  const arg = rest.join(' ');
  switch (c) {
    case 'help': termLine('Commands — help · pools · resources · open · analyze (static analysis) · rescan · extract · strip · patch · rebuild · stats · theme <mono|graphite|midnight> · clear'); break;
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
    case 'analyze': openBinaryAnalysis(); break;
    case 'rescan': rescan(); break;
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
    delete S.settings.explorerWidth; delete S.settings.inspectorWidth;
    $('#app').style.removeProperty('--explorer-width'); $('#app').style.removeProperty('--inspector-width');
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
  openBinaryHex: () => openBinaryHex(),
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
  binaryAnalysis: () => openBinaryAnalysis(),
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
  bind('#setMotion', 'motion', () => { const fx = $('#fx'); if (reducedMotionActive()) { fx.getContext('2d').clearRect(0, 0, fx.width, fx.height); } });
  applyMotionPreference();
  if (motionMedia) {
    if (motionMedia.addEventListener) motionMedia.addEventListener('change', applyMotionPreference);
    else if (motionMedia.addListener) motionMedia.addListener(applyMotionPreference);
  }
  $('#setClose').addEventListener('click', toggleSettings);
  $('#scrim').addEventListener('click', toggleSettings);
}

/* ───────────────────────── boot ───────────────────────── */
function bindAll() {
  $('#heroOpen').addEventListener('click', () => startScan(null));
  $('#binBrowse').addEventListener('click', () => startScan(null));
  $('#poolOpenBtn').addEventListener('click', () => startScan(null));
  $('#filter').addEventListener('input', buildTree);
  $('#hexNext').addEventListener('click', () => findHex(1));
  $('#hexPrev').addEventListener('click', () => findHex(-1));
  $('#hexPageNext').addEventListener('click', () => navigateHexPage(1));
  $('#hexPagePrev').addEventListener('click', () => navigateHexPage(-1));
  $('#hexGoOffset').addEventListener('click', goToHexOffset);
  $('#hexOffsetInput').addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); goToHexOffset(); } });
  $('#hexFindInput').addEventListener('keydown', e => {
    if (e.key === 'Enter') { e.preventDefault(); findHex(e.shiftKey ? -1 : 1); }
    else if (e.key === 'Escape') { e.preventDefault(); e.target.blur(); }
  });
  $('#hexFindInput').addEventListener('input', e => {
    const t = S.tabs.find(x => x.id === S.activeTab && x.kind === 'hex'); if (t) t.hexQuery = e.target.value;
    hexFindStatus('Ready');
  });
  $('#hexSearchMode').addEventListener('change', e => {
    const t = S.tabs.find(x => x.id === S.activeTab && x.kind === 'hex'); if (t) t.hexMode = e.target.value;
    hexFindStatus('Ready');
  });
  bindTypeFilter();
  bindAnalysisUI();
  $('#actOpen').addEventListener('click', openSelected);
  $('#actHex').addEventListener('click', openSelectedHex);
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
  $('#toolHex').addEventListener('click', openBinaryHex);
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
  bindChrome(); bindSettings(); bindAbout(); bindMenus(); bindWorkspace(); bindPaneResizers();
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
    if (mod && e.shiftKey && (e.key === 'a' || e.key === 'A')) { e.preventDefault(); openBinaryAnalysis(); }
    else if (mod && (e.key === 'k' || e.key === 'K')) { e.preventDefault(); openPalette(); }
    else if (mod && (e.key === 'o' || e.key === 'O')) { e.preventDefault(); startScan(null); }
    else if (mod && (e.key === 's' || e.key === 'S')) { e.preventDefault(); saveEditorCopy(); }
    else if (mod && (e.key === 'w' || e.key === 'W')) { e.preventDefault(); closeTab(S.activeTab); }
    else if (mod && e.key === '`') { e.preventDefault(); toggleDock(); }
    else if (mod && e.shiftKey && (e.key === 'h' || e.key === 'H')) { e.preventDefault(); openBinaryHex(); }
    else if (mod && e.key === '/') { e.preventDefault(); $('#filter').focus(); }
    else if (mod && (e.key === 'f' || e.key === 'F')) { e.preventDefault(); if (S.tabs.some(t => t.id === S.activeTab && t.kind === 'hex')) $('#hexFindInput').focus(); else $('#filter').focus(); }
    else if (e.key === 'F3') { e.preventDefault(); if (S.tabs.some(t => t.id === S.activeTab && t.kind === 'hex')) findHex(e.shiftKey ? -1 : 1); }
    else if (e.key === 'F5') { e.preventDefault(); rescan(); }
    else if (e.key === 'F7' && mod) { e.preventDefault(); rebuildAll(); }
    else if (e.key === 'F7') { e.preventDefault(); patchSelected(); }
    else if (e.key === 'F1') { e.preventDefault(); toggleShortcuts(true); }
    else if (mod && e.key === '1') { e.preventDefault(); togglePanel('showExplorer'); }
    else if (mod && e.key === '2') { e.preventDefault(); togglePanel('showInspector'); }
    else if (mod && e.shiftKey && (e.key === 'C' || e.key === 'c')) { e.preventDefault(); copySelectedPath(); }
    else if (e.key === 'Escape') { closePalette(); closeMenus(); closeConfirm(false); closeTypePop(); closeBinaryAnalysis(); toggleShortcuts(false); if ($('#settings').classList.contains('on')) toggleSettings(); hideSuccessModal(); }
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
  logLine('info', 'NexaResource IDE v3.3.2 ready. Open a PE binary to begin.');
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
