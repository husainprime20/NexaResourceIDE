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
    hello: async () => ({ name: 'NexaResource IDE', version: '3.3.2', core: true }),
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
    binary_analysis: async () => ({
      ok: true, name: 'HD-Player.exe', path: 'D:/BlueStacks_msi5/HD-Player.exe',
      file_size: 183500000, sha256: 'a'.repeat(64), machine: 34404, architecture: 'x64',
      pe32_plus: true, image_base: 5368709120,
      entry_point: { rva: 4096, va: 5368713216, file_offset: 4096, section: '.text' },
      subsystem: 'IMAGE_SUBSYSTEM_WINDOWS_GUI', built_utc: '2026-11-19T14:24:00+00:00', timestamp: 1795098240,
      size_of_image: 141557760, size_of_headers: 1024, section_count: 4, sections_truncated: false,
      sections: [
        { name: '.text', rva: 4096, virtual_size: 135266304, raw_offset: 1024, raw_size: 135266304, entropy: 6.121, read: true, write: false, execute: true },
        { name: '.rdata', rva: 135270400, virtual_size: 32768, raw_offset: 135267328, raw_size: 32768, entropy: 5.411, read: true, write: false, execute: false },
        { name: '.data', rva: 135303168, virtual_size: 65536, raw_offset: 135300096, raw_size: 65536, entropy: 3.722, read: true, write: true, execute: false },
        { name: '.rsrc', rva: 135368704, virtual_size: 8192, raw_offset: 135365632, raw_size: 8192, entropy: 4.920, read: true, write: false, execute: false },
      ],
      import_count: 1240, imports_truncated: false, imports: [
        { dll: 'KERNEL32.dll', name: 'CreateFileW', ordinal: null, iat_rva: 1052672, file_offset: 1052672 },
        { dll: 'USER32.dll', name: 'MessageBoxW', ordinal: null, iat_rva: 1052680, file_offset: 1052680 },
      ],
      export_count: 2, exports_truncated: false, exports: [
        { name: 'DllCanUnloadNow', ordinal: 1, rva: 40960, file_offset: 38912, forwarder: null },
        { name: 'DllGetClassObject', ordinal: 2, rva: 41024, file_offset: 38976, forwarder: null },
      ],
      overlay: { offset: 135373824, size: 48126176 },
      security_directory: { plausible_certificate_record: false },
      aslr: true, dep: true, cfg: true, large_address_aware: true, warnings: [],
      managed: { present: true, parsed: true, runtime: '2.5', metadata_version: 'v4.0.30319',
        types: 2543, methods: 12120, il_only: true, entry_point: '0x06000123', entry_point_is_token: true,
        metadata_rva: 135300000, metadata_size: 262144,
        assemblies: [{ name: 'HD-Player', version: '1.0.0.0', culture: '' }],
        tables: [{ name: 'Module', count: 1 }, { name: 'TypeDef', count: 2543 }, { name: 'MethodDef', count: 12120 }, { name: 'Assembly', count: 1 }] },
    }),
    binary_strings: async (query, encoding = 'both', start = 0) => ({
      ok: true, query, encoding, next_offset: start + 128, has_more: false, file_size: 183500000,
      strings: [{ offset: 128, end_offset: 150, encoding: 'ascii', length: 22, text: 'BlueStacks Runtime API', truncated: false }],
    }),
    binary_disassemble: async (rva) => ({
      ok: true, architecture: 'x64', rva, file_offset: 4096, bytes_read: 512,
      executable_section: true, section: '.text', truncated: false,
      instructions: [
        { rva, file_offset: 4096, bytes: '48 31 C0', mnemonic: 'xor', operands: 'rax, rax', kind: 'instruction', target: null },
        { rva: rva + 3, file_offset: 4099, bytes: 'E8 06 00 00 00', mnemonic: 'call', operands: '0x14000100e', kind: 'call', target: rva + 14 },
        { rva: rva + 8, file_offset: 4104, bytes: 'C3', mnemonic: 'ret', operands: '', kind: 'return', target: null },
      ],
    }),
    managed_members: async (query = '', start = 0) => {
      const all = [
        { type: 'BlueStacks.Core.Player', name: 'Main', full_name: 'BlueStacks.Core.Player::Main', token: 100663297, rva: 4096, file_offset: 4096, has_body: true },
        { type: 'BlueStacks.Core.Player', name: 'Initialize', full_name: 'BlueStacks.Core.Player::Initialize', token: 100663298, rva: 8192, file_offset: 8192, has_body: true },
      ].filter(row => !query || row.full_name.toLowerCase().includes(query.toLowerCase()));
      const members = all.slice(start, start + 200);
      return { ok: true, query, start, total: all.length, has_more: start + members.length < all.length, members };
    },
    managed_il: async (token) => ({
      ok: true, token, name: 'Main', rva: 4096, file_offset: 4096, code_size: 12, header_size: 1, max_stack: 8,
      instructions: [
        { offset: 0, bytes: '02', opcode: 'ldarg.0', operand: '' },
        { offset: 1, bytes: '28 01 00 00 0A', opcode: 'call', operand: 'System.Console::WriteLine' },
        { offset: 6, bytes: '2A', opcode: 'ret', operand: '' },
      ], truncated: false, note: 'Managed IL listing only; no C# decompilation or runtime analysis.',
    }),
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

        # Exercise the built-in static analysis workbench through the Tools menu.
        page.click('.menu-btn[data-menu="mTools"]')
        page.click('#mTools [data-cmd="binaryAnalysis"]')
        page.wait_for_selector('#analysisModal.on .analysis-kpis', timeout=10000)
        page.screenshot(path=os.path.join(OUT, '05-analysis-overview.png'), full_page=False)
        print('saved 05-analysis-overview.png')

        page.click('[data-analysis-tab="symbols"]')
        page.wait_for_selector('#analysisBody table tbody tr', timeout=10000)
        page.click('[data-analysis-tab="strings"]')
        page.wait_for_selector('#analysisStringResults table tbody tr', timeout=10000)
        page.fill('#analysisStringQuery', 'BlueStacks')
        page.click('#analysisStringSearch')
        page.wait_for_selector('#analysisStringResults table tbody tr', timeout=10000)
        page.screenshot(path=os.path.join(OUT, '06-analysis-strings.png'), full_page=False)
        print('saved 06-analysis-strings.png')

        page.click('[data-analysis-tab="native"]')
        page.wait_for_selector('#analysisNativeResults table tbody tr', timeout=10000)
        page.screenshot(path=os.path.join(OUT, '07-analysis-native.png'), full_page=False)
        print('saved 07-analysis-native.png')

        page.click('[data-analysis-tab="dotnet"]')
        page.wait_for_selector('#analysisMemberResults table tbody tr', timeout=10000)
        page.screenshot(path=os.path.join(OUT, '08-analysis-dotnet.png'), full_page=False)
        page.click('#analysisMemberResults [data-il-token]')
        page.wait_for_selector('#analysisIlPanel table tbody tr', timeout=10000)
        page.screenshot(path=os.path.join(OUT, '09-analysis-il.png'), full_page=False)
        print('saved 08-analysis-dotnet.png and 09-analysis-il.png')

        if errors:
            print('PAGE ERRORS:', errors)
            # nonexistent element etc. — surface but don't hard fail CI artifact
        browser.close()
    print('done →', OUT)


if __name__ == '__main__':
    sys.exit(main())
