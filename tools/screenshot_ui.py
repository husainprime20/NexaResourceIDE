#!/usr/bin/env python3
"""Capture UI screenshots of the NexaResource IDE web frontend.

Serves gui/web/ over http.server, injects a fake pywebview bridge (same
contract as gui/webapi.Api), drives the UI to a populated state and saves
PNGs to ./ui-preview/.

Usage:  python tools/screenshot_ui.py
Requires: pip install playwright && python -m playwright install chromium
"""
import http.server
import os
import socket
import sys
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, 'gui', 'web')
OUT = os.path.join(ROOT, 'ui-preview')

INIT_JS = r"""
window.pywebview = { api: (() => {
  const POOLS = [
    { version: 3, file_count: 3241, total_size: 18350080 },
    { version: 3, file_count: 812,  total_size: 4613734 },
    { version: 2, file_count: 97,   total_size: 1182208 },
  ];
  const FILES = [
    { name: 'main.qml', path: 'qml/main.qml', size: 14203, entry_offset: 4096,  flags: 0, compressed: false },
    { name: 'SecondaryPage.qml', path: 'qml/pages/SecondaryPage.qml', size: 9112, entry_offset: 21000, flags: 0, compressed: false },
    { name: 'util.js', path: 'qml/util.js', size: 3311, entry_offset: 33000, flags: 0, compressed: false },
    { name: 'app.js', path: 'js/app.js', size: 58230, entry_offset: 40000, flags: 1, compressed: true },
    { name: 'logo.svg', path: 'img/logo.svg', size: 2048, entry_offset: 120000, flags: 0, compressed: false },
    { name: 'hero.png', path: 'img/hero.png', size: 48211, entry_offset: 125000, flags: 1, compressed: true },
    { name: 'theme.json', path: 'config/theme.json', size: 1290, entry_offset: 200000, flags: 0, compressed: false },
  ];
  const BINARY_BYTES = new TextEncoder().encode('MZ\0NexaResourceIDE\0Qt\0qres\0Hex search fixture\0');
  const resourceBytes = new TextEncoder().encode('resource qml/main.qml\0QtQuick ApplicationWindow\0');
  const bytesFor = source => source && source.kind === 'resource' ? resourceBytes : BINARY_BYTES;
  const pathFor = source => source && source.kind === 'resource' ? (FILES[source.file_index]?.path || 'resource.bin') : 'D:/BlueStacks_msi5/HD-Player.exe';
  const encode64 = bytes => { let value = ''; bytes.forEach(byte => { value += String.fromCharCode(byte); }); return btoa(value); };
  let polls = 0, scanning = false, extracting = false, extractDone = false;
  return {
    hello: async () => ({ name: 'NexaResource IDE', version: '3.3.1', core: true }),
    current_path: async () => ({ path: 'D:/BlueStacks_msi5/HD-Player.exe' }),
    start_scan: async (p) => { scanning = true; polls = 0; extracting = false; extractDone = false; return { started: true, filePath: 'D:/BlueStacks_msi5/HD-Player.exe', fileName: 'HD-Player.exe' }; },
    poll: async () => {
      if (!scanning && !extracting) return { logs: [], scan: { running: false, done: false, pools: [] }, extract: null };
      polls++;
      if (extracting && !extractDone) {
        extractDone = true;
        return { logs: [{ level: 'ok', msg: 'Extract All complete — 4,150 files → D:/out' }],
                 scan: { running: false, done: true, progress: 100, msg: 'Scan complete', error: null, fileName: 'HD-Player.exe', filePath: 'D:/BlueStacks_msi5/HD-Player.exe', pools: POOLS },
                 extract: { done: true, count: 4150, dir: 'D:/out' } };
      }
      if (polls === 1) return { logs: [
          { level: 'info', msg: 'Opening D:/BlueStacks_msi5/HD-Player.exe…' },
          { level: 'info', msg: '183.4 MB on disk' },
          { level: 'info', msg: 'Scanning for registered qres pools (v1/v2/v3)…' }],
        scan: { running: true, progress: 38, msg: 'Scanning for Qt resource pools…', pools: [] }, extract: null };
      return { logs: [{ level: 'ok', msg: 'Scan complete in 2.4s — 3 pool(s), 4,150 files' }],
               scan: { running: false, done: true, progress: 100, msg: 'Scan complete', error: null,
                       fileName: 'HD-Player.exe', filePath: 'D:/BlueStacks_msi5/HD-Player.exe', pools: POOLS },
               extract: null };
    },
    get_files: async (i) => ({ files: FILES }),
    read_resource: async (p, f) => {
      if (f === 0) return { kind: 'text', name: 'main.qml', size: 14203, lang: 'qml',
        text: 'import QtQuick 2.15\nimport QtQuick.Controls 2.15\n\nApplicationWindow {\n  id: window\n  visible: true\n  width: 1280\n  height: 800\n  title: "HD Player"\n\n  // primary shell\n  Rectangle {\n    anchors.fill: parent\n    color: "#0b0b0d"\n\n    HeroBanner {\n      id: hero\n      source: "img/hero.png"\n      scale: 1.0\n    }\n  }\n}\n' };
      return { kind: 'image', name: 'hero.png', size: 48211, dataUrl: 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==' };
    },
    preview_bytes: async () => ({ text: '00000000: 69 6D 70 6F 72 74 20 51  74 51 75 69 63 6B 20 32  import QtQuick 2\n00000010: 2E 31 35 0A 69 6D 70 6F  72 74 20 51 74 51 75 69  .15.import QtQui\n00000020: 63 6B 2E 43 6F 6E 74 72  6F 6C 73 20 32 2E 31 35  ck.Controls 2.15', note: 'first 48 of 14,203 bytes' }),
    hex_read: async (source, offset = 0, length = 4096) => {
      const raw = bytesFor(source), page = raw.slice(offset, offset + length);
      return { ok: true, name: source && source.kind === 'resource' ? (FILES[source.file_index]?.name || 'resource.bin') : 'HD-Player.exe',
        path: pathFor(source), offset, size: raw.length, bytesRead: page.length, data: encode64(page) };
    },
    hex_search: async (source, query, mode = 'hex', start = 0, direction = 1) => {
      const raw = bytesFor(source);
      let needle;
      if (mode === 'text') needle = new TextEncoder().encode(query);
      else {
        const compact = query.replace(/0x/ig, '').replace(/[\s,;:_-]+/g, '');
        if (!compact || compact.length % 2 || /[^0-9a-f]/i.test(compact)) return { ok: false, error: 'Invalid hex bytes' };
        needle = new Uint8Array(compact.match(/../g).map(pair => parseInt(pair, 16)));
      }
      const matches = at => needle.every((byte, i) => raw[at + i] === byte);
      let found = -1, wrapped = false;
      if (direction >= 0) {
        for (let i = start; i <= raw.length - needle.length; i++) if (matches(i)) { found = i; break; }
        if (found < 0 && start > 0) { for (let i = 0; i < Math.min(start, raw.length - needle.length + 1); i++) if (matches(i)) { found = i; wrapped = true; break; } }
      } else {
        for (let i = Math.min(start, raw.length - needle.length); i >= 0; i--) if (matches(i)) { found = i; break; }
        if (found < 0) { for (let i = raw.length - needle.length; i > start; i--) if (matches(i)) { found = i; wrapped = true; break; } }
      }
      return { ok: true, found: found >= 0, offset: found >= 0 ? found : null, length: needle.length, wrapped, size: raw.length,
        message: found >= 0 ? `Found at 0x${found.toString(16).toUpperCase()}` : 'No match' };
    },
    extract_selected: async () => ({ path: 'D:/out/main.qml' }),
    extract_all: async () => { extracting = true; return { started: true, dir: 'D:/out' }; },
    save_editor_copy: async (n) => ({ path: 'D:/out/' + n }),
    win_minimize: async () => ({ ok: true }),
    win_toggle_max: async () => ({ ok: true }),
    win_close: async () => ({ ok: true }),
  };
})() };
"""


def serve(directory):
    class Handler(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **kw):
            super().__init__(*a, directory=directory, **kw)

        def log_message(self, *a):
            pass

    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        port = s.getsockname()[1]
    server = http.server.ThreadingHTTPServer(('127.0.0.1', port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return port, server


def main():
    os.makedirs(OUT, exist_ok=True)
    from playwright.sync_api import sync_playwright

    port, server = serve(WEB)
    url = f'http://127.0.0.1:{port}/index.html'
    print('serving', url)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(args=['--no-sandbox', '--force-device-scale-factor=1.5'])
        page = browser.new_page(viewport={'width': 1440, 'height': 900})
        page.add_init_script(INIT_JS)
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto(url, wait_until='load')
        time.sleep(0.6)
        page.screenshot(path=os.path.join(OUT, '01-welcome.png'))
        print('saved 01-welcome.png')

        # drive a full scan
        page.click('#heroOpen')
        page.wait_for_selector('.pool-item', timeout=15000)
        time.sleep(0.4)

        # open first resource (main.qml, sorted under img/ dir — pick qml folder first)
        page.click('.tree-row:has-text("main.qml")')
        time.sleep(0.3)
        page.dblclick('.tree-row:has-text("main.qml")')
        time.sleep(0.5)
        page.screenshot(path=os.path.join(OUT, '02-workspace.png'), full_page=False)
        print('saved 02-workspace.png')

        # Preview a selected resource as bytes and exercise UTF-8 text find.
        page.click('#actHex')
        page.wait_for_selector('#pageHex:not([hidden]) .hex-row', timeout=10000)
        page.select_option('#hexSearchMode', 'text')
        page.fill('#hexFindInput', 'main.qml')
        page.click('#hexNext')
        page.wait_for_function("document.querySelector('#hexFindStatus').classList.contains('good')")
        page.screenshot(path=os.path.join(OUT, '03-resource-hex.png'), full_page=False)
        print('saved 03-resource-hex.png')

        # Open the full executable Hex tab and search a signature byte pattern.
        page.click('#toolHex')
        page.wait_for_selector('#pageHex:not([hidden]) .hex-row', timeout=10000)
        page.fill('#hexFindInput', '4D 5A')
        page.click('#hexNext')
        page.wait_for_function("document.querySelector('#hexFindStatus').classList.contains('good')")
        page.screenshot(path=os.path.join(OUT, '04-binary-hex.png'), full_page=False)
        print('saved 04-binary-hex.png')

        if errors:
            print('PAGE ERRORS:', errors)
            # nonexistent element etc. — surface but don't hard fail CI artifact
        browser.close()
    print('done →', OUT)


if __name__ == '__main__':
    sys.exit(main())
