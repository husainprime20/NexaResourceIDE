"""
NexaResource IDE — pywebview bridge.

Exposes the Qt resource toolkit (core.qt_resources / core.binary) to the
HTML/CSS/JS frontend in gui/web/. Everything the JS side calls goes through
the ``Api`` class; methods returning data must stay JSON-serialisable.

pywebview executes js_api calls on worker threads, so all shared state is
guarded by a lock and the frontend polls ``poll()`` for logs / scan status
exactly like the Boot Wallpaper Patcher reference UI does.
"""

import base64
import binascii
import hashlib
import json
import os
import sys
import threading
import time
import traceback

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gui.version import APP_NAME, APP_VERSION  # noqa: E402

try:
    import pefile  # noqa: F401  (imported for early failure diagnostics)
    from core import binary_analysis, pe_writer, process_guard, qt_resources
    HAVE_CORE = True
except Exception:  # pragma: no cover - import failure path
    HAVE_CORE = False
    qt_resources = None

IMAGE_MIME = {
    '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif',
    '.webp': 'image/webp', '.bmp': 'image/bmp', '.ico': 'image/x-icon',
}
TEXT_EXTS = {
    '.qml', '.js', '.mjs', '.es6', '.json', '.txt', '.md', '.xml', '.qrc', '.html', '.htm', '.css',
    '.svg', '.ini', '.cfg', '.conf', '.ui', '.qss', '.cpp', '.h', '.hpp', '.c', '.ts',
    '.yaml', '.yml', '.csv', '.log', '.frag', '.vert', '.glsl',
}
TEXT_LIMIT = 512 * 1024
HEX_PREVIEW = 96
HEX_VIEW = 4096


def _fmt_bytes(n):
    n = int(n or 0)
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    if n < 1024 * 1024 * 1024:
        return f"{n / 1024 / 1024:.1f} MB"
    return f"{n / 1024 / 1024 / 1024:.2f} GB"


def _hexdump(data, base=0, limit=4096):
    data = data[:limit]
    lines = []
    for off in range(0, len(data), 16):
        chunk = data[off:off + 16]
        hexbytes = ' '.join(f'{b:02X}' for b in chunk)
        # pad second group for short lines
        if len(chunk) > 8:
            hexbytes = hexbytes[:23] + ' ' + hexbytes[23:]
        ascii_part = ''.join(chr(b) if 32 <= b < 127 else '.' for b in chunk)
        lines.append(f'{base + off:08X}: {hexbytes:<48}  {ascii_part}')
    if len(data) == limit and limit < 10**9:
        lines.append('… (truncated preview)')
    return '\n'.join(lines)


def _read_local_yt_key():
    """
    Fallback key source for the About → YouTube live card: a youtube_api_key.txt
    file next to the executable (frozen builds) or in the repo/cwd (dev runs).
    The file is gitignored and never committed. Returns '' when absent.
    """
    try:
        import sys as _sys
        candidates = []
        if getattr(_sys, 'frozen', False):
            # onefile: the key baked in via the spec's datas lands here
            candidates.append(getattr(_sys, '_MEIPASS', ''))
            candidates.append(os.path.dirname(_sys.executable))
        else:
            here = os.path.dirname(os.path.abspath(__file__))
            candidates.append(os.path.dirname(here))      # repo root
            candidates.append(os.getcwd())
        for base in candidates:
            p = os.path.join(base, 'youtube_api_key.txt')
            if os.path.isfile(p):
                with open(p, 'r', encoding='utf-8', errors='ignore') as fh:
                    key = fh.read().strip()
                    if key:
                        return key
    except Exception:
        pass
    return ''


def _http_get_text(url, headers=None, timeout=6.0):
    import urllib.request
    req = urllib.request.Request(url, headers=headers or {})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode('utf-8', errors='replace')


def _parse_youtube_channel(html):
    """
    Best-effort extraction of channel name / avatar / counts from the public
    channel page. YouTube's markup changes often — every step is guarded and
    returns None rather than garbage.
    """
    import re as _re
    if not html:
        return None
    def _first(pattern):
        m = _re.search(pattern, html)
        return m.group(1) if m else None

    title = (_first(r'<meta property="og:title" content="([^"]+)"')
             or _first(r'"title":"([^"]{2,120})"'))
    avatar = _first(r'<meta property="og:image" content="([^"]+)"')
    subs = _first(r'"subscriberCountText":\{"simpleText":"([^"]+)"')
    vids = _first(r'"videoCountText":\{"simpleText":"([^"]+)"')
    if not title and not subs:
        return None
    return {'title': title, 'avatar': avatar, 'subscribers': subs, 'videos': vids}


class Api:
    """Methods here are exposed to JavaScript as window.pywebview.api.*"""

    def __init__(self):
        # NOTE: the window handle is deliberately _underscore-prefixed.
        # pywebview enumerates every public attribute of this object to build
        # window.pywebview.api — a public `window` attribute sends it
        # recursively into the entire Window/CLR object graph and the bridge
        # is never injected (observed as "Backend bridge not ready").
        self._window = None          # injected by gui.webshell after window creation
        self._lock = threading.Lock()
        self._logs = []             # [{'level','msg'}]
        self._cursor = 0            # poll() read position
        self._data = None           # bytes of the loaded binary
        self._pools = []            # heavy pool dicts (with files)
        self._path = None
        self._binary_write_lock = threading.RLock()
        self._scan = {'running': False, 'done': False, 'progress': 0, 'msg': '',
                      'error': None, 'fileName': None, 'filePath': None, 'pools': []}
        self._extract_done = None
        self._max_state = False

    # ── internal ────────────────────────────────────────────────────
    def _log(self, level, msg):
        with self._lock:
            self._logs.append({'level': level, 'msg': str(msg)})
            if len(self._logs) > 600:
                self._logs = self._logs[-400:]
                self._cursor = max(0, self._cursor - 200)

    def _reset_scan(self, path):
        with self._lock:
            self._scan = {'running': True, 'done': False, 'progress': 2,
                          'msg': 'Opening binary…', 'error': None,
                          'fileName': os.path.basename(path) if path else None,
                          'filePath': path, 'pools': [], 'arch': None}
            self._extract_done = None

    def _file_info(self, pool_index, file_index):
        if not self._pools or not (0 <= pool_index < len(self._pools)):
            raise IndexError(f'Pool index out of range: {pool_index}')
        files = self._pools[pool_index].get('files', [])
        if not (0 <= file_index < len(files)):
            raise IndexError(f'File index out of range: {file_index}')
        return files[file_index]

    @staticmethod
    def _ensure_target_stopped(path):
        try:
            process_guard.assert_not_running(path)
        except process_guard.ProcessCheckError as exc:
            raise RuntimeError(f'write refused; {exc}') from exc

    @staticmethod
    def _authenticode_refusal(target_path, image):
        try:
            if pe_writer.has_authenticode_certificate_table(image):
                return (f"refusing to modify {os.path.basename(target_path)}: a structurally "
                        f"plausible Authenticode certificate record is present. This check does "
                        f"not validate the signature; editing a genuinely signed PE invalidates "
                        f"its publisher signature and may make BlueStacks exit. Target unchanged; "
                        f"use an unsigned test build or supported customization path instead.")
        except Exception as exc:
            return (f"refusing to modify {os.path.basename(target_path)} because the PE "
                    f"signature metadata could not be checked safely: {exc}")
        return None

    @staticmethod
    def _verify_strip_candidate(candidate, original, original_pools):
        """Check PE and every Qt pool before/after an all-AOT invalidation."""
        if len(candidate) != len(original):
            raise RuntimeError('Strip AOT unexpectedly changed the image length')
        pe = pefile.PE(data=candidate, fast_load=True)
        try:
            sections = qt_resources.get_pe_sections(pe)
            image_end = max((section['va'] + max(section['virt_size'], section['raw_size'])
                             for section in sections), default=0)
            if image_end > int(pe.OPTIONAL_HEADER.SizeOfImage):
                raise RuntimeError('PE SizeOfImage does not cover all sections')
        finally:
            pe.close()

        for pool_index, pool in enumerate(original_pools):
            version = int(pool['version'])
            link = {
                'found': True,
                'tree_offset': int(pool['tree_raw']),
                'name_base': int(pool['names_raw']),
                'data_base_rva': int(pool['data_rva']),
                'node_size': 14 if version == 1 else 22,
                'version': version,
                'explicit_bases': True,
            }
            updated = qt_resources.files_in_pool(candidate, sections, link)
            before_files = pool.get('files', [])

            def key(item):
                path = str(item.get('path') or item.get('name') or '')
                return path.replace('\\', '/').casefold(), item.get('node_index')

            before_map = {key(item): item for item in before_files}
            after_map = {key(item): item for item in updated}
            if len(before_map) != len(before_files) or before_map.keys() != after_map.keys():
                raise RuntimeError(f'Qt pool {pool_index + 1} tree changed during Strip AOT')
            for resource_key, before_info in before_map.items():
                before_payload = qt_resources.read_file(original, before_info)
                after_payload = qt_resources.read_file(candidate, after_map[resource_key])
                if before_payload is not None and after_payload is None:
                    raise RuntimeError(
                        f'Qt resource {before_info.get("path") or before_info.get("name")} no longer decodes')

        for position in qt_resources.find_qv4_units(candidate):
            if qt_resources.read_le32(candidate, position + 8) != 0:
                raise RuntimeError('one or more valid QV4 units remain active after Strip AOT')

    @staticmethod
    def _match_disk_resource(pools, preferred_pool, info):
        """Resolve a selected resource against a fresh on-disk scan."""
        wanted_path = str(info.get('path') or info.get('name') or '')
        wanted_path = wanted_path.replace('\\', '/').casefold()
        wanted_node = info.get('node_index')
        wanted_version = info.get('version')
        wanted_data_rva = info.get('pool_data_rva')
        path_matches = []
        strong_matches = []
        for pool_index, pool in enumerate(pools):
            signature_match = (
                wanted_version is not None and wanted_data_rva is not None
                and int(pool.get('version', -1)) == int(wanted_version)
                and int(pool.get('data_rva', -1)) == int(wanted_data_rva))
            for item in pool.get('files', []):
                item_path = str(item.get('path') or item.get('name') or '')
                if item_path.replace('\\', '/').casefold() != wanted_path:
                    continue
                path_matches.append((pool_index, item))
                node_matches = wanted_node is None or item.get('node_index') == wanted_node
                if signature_match and node_matches:
                    strong_matches.append((pool_index, item))
        if len(strong_matches) == 1:
            return strong_matches[0]
        if not strong_matches and len(path_matches) == 1:
            return path_matches[0]
        if not strong_matches and len(path_matches) > 1 and 0 <= preferred_pool < len(pools):
            preferred = [match for match in path_matches if match[0] == preferred_pool]
            if len(preferred) == 1 and wanted_node is not None:
                node_matches = [match for match in preferred
                                if match[1].get('node_index') == wanted_node]
                if len(node_matches) == 1:
                    return node_matches[0]
        return None, None

    def _read_raw(self, pool_index, file_index):
        with self._binary_write_lock:
            info = self._file_info(pool_index, file_index)
            if self._data is None:
                raise RuntimeError('No binary loaded')
            raw = qt_resources.read_file(self._data, info)
            if raw is None and info.get('compressed'):
                # Fall back to the stored payload even if decompression failed
                entry = info.get('entry_offset', 0)
                size = info.get('size', 0)
                if entry and size and qt_resources.in_range(self._data, entry + 4, size):
                    raw = bytes(self._data[entry + 4: entry + 4 + size])
            return dict(info), raw

    # ── lifecycle / housekeeping ───────────────────────────────────
    def hello(self):
        return {'name': APP_NAME, 'version': APP_VERSION, 'core': HAVE_CORE}

    def current_path(self):
        return {'path': self._path or ''}

    def poll(self):
        """Frontend calls this ~4×/s. Returns new logs + scan status + extract result."""
        with self._lock:
            new_logs = self._logs[self._cursor:]
            self._cursor = len(self._logs)
            scan = dict(self._scan)
            if not scan.get('done'):
                scan['pools'] = []
            extract = self._extract_done
            self._extract_done = None
        return {'logs': new_logs, 'scan': scan, 'extract': extract}

    # ── dialogs & actions ──────────────────────────────────────────
    def start_scan(self, path=None):
        if not HAVE_CORE:
            return {'started': False, 'error': 'core modules failed to import — see Output'}
        if path is None:
            path = self._pick_open_dialog()
            if not path:
                return {'cancelled': True}
        self._reset_scan(path)
        threading.Thread(target=self._scan_worker, args=(path,), daemon=True).start()
        return {'started': True, 'filePath': path, 'fileName': os.path.basename(path)}

    def _pick_open_dialog(self):
        if os.name == 'nt':
            path = _native_open_file('Open Qt binary — NexaResource IDE',
                                     [('PE binaries (*.exe;*.dll;*.bin;*.qrc)', '*.exe;*.dll;*.bin;*.qrc'),
                                      ('All files (*.*)', '*.*')])
            if path is None:
                self._log('info', 'Open dialog cancelled')
            return path
        if self._window is None:
            return None
        try:
            import webview
            result = self._window.create_file_dialog(
                webview.OPEN_DIALOG,
                allow_multiple=False,
                file_types=('PE binaries (*.exe;*.dll;*.bin;*.qrc)', 'All files (*.*)'),
            )
        except Exception:
            self._log('err', 'Open dialog failed:\n' + traceback.format_exc())
            return None
        if not result:
            return None
        return result[0] if isinstance(result, (list, tuple)) else str(result)

    def _pick_save_dialog(self, default_name):
        if os.name == 'nt':
            try:
                return _sta_call(lambda: _win_save_file('Extract / save resource — NexaResource IDE',
                                                        default_name or 'resource.bin',
                                                        [('All files (*.*)', '*.*')]))
            except Exception:
                self._log('err', 'Save dialog failed:\n' + traceback.format_exc())
                return None
        if self._window is None:
            return None
        try:
            import webview
            result = self._window.create_file_dialog(
                webview.SAVE_DIALOG,
                save_filename=default_name or 'resource.bin',
                file_types=('All files (*.*)',),
            )
        except Exception:
            self._log('err', 'Save dialog failed:\n' + traceback.format_exc())
            return None
        if not result:
            return None
        return result[0] if isinstance(result, (list, tuple)) else str(result)

    def _pick_folder_dialog(self):
        if os.name == 'nt':
            try:
                return _sta_call(lambda: _win_pick_folder('Choose destination folder for extraction'))
            except Exception:
                self._log('err', 'Folder dialog failed:\n' + traceback.format_exc())
                return None
        if self._window is None:
            return None
        try:
            import webview
            result = self._window.create_file_dialog(webview.FOLDER_DIALOG, allow_multiple=False)
        except Exception:
            self._log('err', 'Folder dialog failed:\n' + traceback.format_exc())
            return None
        if not result:
            return None
        return result[0] if isinstance(result, (list, tuple)) else str(result)

    def _scan_worker(self, path):
        # Serialize file loading/rescans with executable writes so a stale scan
        # cannot overwrite the bridge's refreshed pool offsets mid-patch.
        with self._binary_write_lock:
            return self._scan_worker_locked(path)

    def _scan_worker_locked(self, path):
        t0 = time.time()
        try:
            self._log('info', f'Opening {path}…')
            size = os.path.getsize(path)
            self._log('info', f'{_fmt_bytes(size)} on disk')
            with self._lock:
                self._scan.update(progress=18, msg='Reading binary…')
            with open(path, 'rb') as fh:
                self._data = fh.read()
            arch = 'unknown'
            pe = None
            try:
                import pefile
                # Parse the bytes already loaded above. File-backed pefile.PE
                # objects own an mmap that can block Windows replacement of the
                # selected executable until explicitly closed.
                pe = pefile.PE(data=self._data, fast_load=True)
                arch = {0x14c: 'x86', 0x8664: 'x64', 0xaa64: 'arm64', 0x1c0: 'arm', 0x200: 'ia64'}.get(
                    pe.FILE_HEADER.Machine, hex(pe.FILE_HEADER.Machine))
            except Exception:
                arch = 'unknown'
            finally:
                if pe is not None:
                    pe.close()
            with self._lock:
                self._scan.update(progress=38, msg='Scanning for Qt resource pools…', arch=arch)
            self._log('info', 'Scanning for registered qres pools (v1/v2/v3)…')
            pools = qt_resources.scan_resources(path)
            with self._lock:
                self._scan.update(progress=80, msg='Processing pool metadata…')
            summary = []
            for p in pools:
                files = p.get('files', [])
                total = sum(int(f.get('size', 0)) for f in files)
                p['file_count'] = len(files)
                p['total_size'] = total
                summary.append({'version': p.get('version', 3), 'file_count': len(files),
                                'total_size': total})
            self._pools = pools
            self._path = path
            dt = time.time() - t0
            self._log('ok', f'Scan complete in {dt:.1f}s — {len(pools)} pool(s), '
                            f'{sum(s["file_count"] for s in summary):,} files')
            with self._lock:
                self._scan.update(running=False, done=True, progress=100,
                                  msg='Scan complete', error=None, pools=summary)
        except Exception as exc:
            traceback.print_exc()
            self._log('err', f'Scan failed: {exc}')
            self._data = None
            self._pools = []
            with self._lock:
                self._scan.update(running=False, done=True, progress=0,
                                  msg='Scan failed', error=str(exc), pools=[])

    # ── data queries ───────────────────────────────────────────────
    def get_files(self, pool_index):
        with self._binary_write_lock:
            return self._get_files_locked(pool_index)

    def _get_files_locked(self, pool_index):
        try:
            idx = int(pool_index)
        except (TypeError, ValueError):
            return {'files': [], 'error': 'bad pool index'}
        if not (0 <= idx < len(self._pools)):
            return {'files': [], 'error': 'pool index out of range'}
        files = []
        for f in self._pools[idx].get('files', []):
            files.append({'name': f.get('name', ''), 'path': f.get('path', ''),
                          'size': int(f.get('size', 0)),
                          'entry_offset': int(f.get('entry_offset', 0)),
                          'flags': int(f.get('flags', 0)),
                          'node_index': int(f.get('node_index', -1)),
                          'compressed': bool(f.get('compressed'))})
        return {'files': files}

    def read_resource(self, pool_index, file_index):
        try:
            info, raw = self._read_raw(int(pool_index), int(file_index))
        except Exception as exc:
            return {'kind': 'error', 'msg': str(exc)}
        if raw is None:
            return {'kind': 'error', 'msg': 'Unable to read/decompress this payload'}

        name = info.get('name') or os.path.basename(info.get('path') or 'file')
        ext = os.path.splitext(name)[1].lower()
        size = len(raw)

        if ext in IMAGE_MIME:
            b64 = base64.b64encode(raw).decode('ascii')
            return {'kind': 'image', 'name': name, 'size': size,
                    'dataUrl': f'data:{IMAGE_MIME[ext]};base64,{b64}'}
        if ext == '.svg':
            text = raw.decode('utf-8', errors='replace')
            b64 = base64.b64encode(raw).decode('ascii')
            return {'kind': 'image', 'name': name, 'size': size, 'svgText': text[:TEXT_LIMIT],
                    'dataUrl': f'data:image/svg+xml;base64,{b64}'}
        if ext in TEXT_EXTS:
            # Editors receive the complete resource. TEXT_LIMIT is reserved
            # for lightweight SVG snippets/previews; truncating QML here would
            # turn a harmless edit into an accidental partial-file overwrite.
            text = raw.decode('utf-8', errors='replace')
            return {'kind': 'text', 'name': name, 'size': size, 'text': text,
                    'lang': ext.lstrip('.') or 'txt'}
        # Binary → hex view of the head, plus a note
        return {'kind': 'hex', 'name': name, 'size': size,
                'dump': _hexdump(raw, 0, HEX_VIEW),
                'note': f'first {min(HEX_VIEW, size):,} of {size:,} bytes'}

    def preview_bytes(self, pool_index, file_index, count=HEX_PREVIEW):
        try:
            info, raw = self._read_raw(int(pool_index), int(file_index))
        except Exception as exc:
            return {'text': f'preview unavailable: {exc}', 'note': ''}
        if raw is None:
            return {'text': 'preview unavailable (decompress failed)', 'note': ''}
        try:
            n = max(16, min(int(count), 512))
        except (TypeError, ValueError):
            n = HEX_PREVIEW
        return {'text': _hexdump(raw, 0, n), 'note': f'first {min(n, len(raw))} of {len(raw):,} bytes'}

    def _hex_payload_locked(self, source):
        """Resolve the current executable or a selected Qt resource as bytes."""
        if self._data is None:
            raise RuntimeError('Open a binary first')
        source = source if isinstance(source, dict) else {'kind': 'binary'}
        kind = str(source.get('kind') or 'binary').lower()
        expected_binary = str(source.get('binary_path') or '')
        if expected_binary and self._path:
            current = os.path.normcase(os.path.abspath(self._path))
            expected = os.path.normcase(os.path.abspath(expected_binary))
            if current != expected:
                raise ValueError('The opened binary changed; reopen this Hex tab')
        if kind == 'binary':
            return self._data, os.path.basename(self._path or 'binary'), self._path or ''
        if kind != 'resource':
            raise ValueError('Hex source must be the opened binary or a selected resource')

        pool_index = int(source.get('pool_index', -1))
        file_index = int(source.get('file_index', -1))
        pool = self._pools[pool_index] if 0 <= pool_index < len(self._pools) else None
        if pool is None:
            raise IndexError(f'Pool index out of range: {pool_index}')
        expected_path = str(source.get('path') or '').replace('\\', '/').casefold()
        expected_node = int(source.get('node_index', -1))
        files = pool.get('files', [])
        if expected_path or expected_node >= 0:
            candidates = []
            for index, item in enumerate(files):
                item_path = str(item.get('path') or item.get('name') or '').replace('\\', '/').casefold()
                if expected_path and item_path != expected_path:
                    continue
                if expected_node >= 0 and int(item.get('node_index', -1)) != expected_node:
                    continue
                candidates.append(index)
            if len(candidates) == 1:
                file_index = candidates[0]
            elif not (0 <= file_index < len(files)):
                raise IndexError('Selected resource is no longer available in the opened binary')
        info, raw = self._read_raw(pool_index, file_index)
        if raw is None:
            raise ValueError('Selected resource could not be decoded for hex viewing')
        actual_path = str(info.get('path') or info.get('name') or '').replace('\\', '/').casefold()
        if expected_path and actual_path != expected_path:
            raise ValueError('Selected resource is no longer available in the opened binary')
        if expected_node >= 0 and int(info.get('node_index', -1)) != expected_node:
            raise ValueError('Selected resource changed in the opened binary; reopen it')
        return raw, str(info.get('path') or info.get('name') or 'resource'), self._path or ''

    def hex_read(self, source, offset=0, length=4096):
        """Read a bounded page from a binary image/resource for the hex viewer."""
        with self._binary_write_lock:
            try:
                raw, name, path = self._hex_payload_locked(source)
                offset = int(offset)
                length = max(1, min(int(length), 16384))
                if offset < 0 or offset > len(raw):
                    raise ValueError(f'Offset must be between 0 and {len(raw):,}')
                page = raw[offset:offset + length]
                return {'ok': True, 'name': name, 'path': path, 'offset': offset,
                        'size': len(raw), 'bytesRead': len(page),
                        'data': base64.b64encode(page).decode('ascii')}
            except (TypeError, ValueError, IndexError, RuntimeError) as exc:
                return {'ok': False, 'error': str(exc)}

    def hex_search(self, source, query, mode='hex', start_offset=0, direction=1):
        """Find the next/previous literal byte sequence, wrapping once if needed."""
        with self._binary_write_lock:
            try:
                raw, name, _path = self._hex_payload_locked(source)
                query = str(query or '')
                if not query.strip():
                    raise ValueError('Enter bytes or text to find')
                if len(query) > 4096:
                    raise ValueError('Search query is too long (maximum 4,096 characters)')
                search_mode = str(mode or 'hex').lower()
                if search_mode == 'text':
                    needle = query.encode('utf-8')
                elif search_mode == 'hex':
                    import re
                    compact = re.sub(r'(?i)0x', '', query)
                    compact = re.sub(r'[\s,;:_-]+', '', compact)
                    if not compact or re.search(r'[^0-9a-fA-F]', compact):
                        raise ValueError('Use hexadecimal bytes such as DE AD BE EF')
                    if len(compact) % 2:
                        raise ValueError('Hex search needs complete byte pairs')
                    needle = bytes.fromhex(compact)
                else:
                    raise ValueError('Search mode must be hex or text')
                if not needle:
                    raise ValueError('Search query is empty')
                if len(needle) > 2048:
                    raise ValueError('Search pattern exceeds 2,048 bytes')
                start = int(start_offset)
                if start < 0 or start > len(raw):
                    raise ValueError(f'Search offset must be between 0 and {len(raw):,}')
                forward = int(direction) >= 0
                wrapped = False
                if forward:
                    found = raw.find(needle, start)
                    if found < 0 and start > 0:
                        # End is extended by pattern length so a match that
                        # straddles the wrap point is not accidentally missed.
                        end = min(len(raw), start + len(needle) - 1)
                        found = raw.find(needle, 0, end)
                        wrapped = found >= 0
                else:
                    end = min(len(raw), start + len(needle))
                    found = raw.rfind(needle, 0, end)
                    if found < 0 and start < len(raw):
                        found = raw.rfind(needle, min(len(raw), start + 1))
                        wrapped = found >= 0
                return {'ok': True, 'found': found >= 0, 'offset': found if found >= 0 else None,
                        'wrapped': wrapped, 'length': len(needle), 'name': name, 'size': len(raw),
                        'message': f'Found at 0x{found:X}' if found >= 0 else 'No match'}
            except (TypeError, ValueError, IndexError, RuntimeError) as exc:
                return {'ok': False, 'error': str(exc)}

    def binary_analysis(self):
        """Return a read-only PE/CLR overview for the currently loaded image."""
        with self._binary_write_lock:
            if self._data is None:
                return {'ok': False, 'error': 'Open a PE binary first'}
            try:
                report = binary_analysis.analyze_pe(self._data)
                report['path'] = self._path or ''
                report['name'] = os.path.basename(self._path or 'binary')
                self._log('info', f"Static analysis ready — {report['architecture']} · "
                                  f"{report['section_count']} sections · "
                                  f"{report['import_count']} imports")
                return report
            except Exception as exc:
                return {'ok': False, 'error': str(exc)}

    def binary_strings(self, query='', encoding='both', start_offset=0, limit=200):
        """Search printable strings in the exact image currently loaded."""
        with self._binary_write_lock:
            if self._data is None:
                return {'ok': False, 'error': 'Open a PE binary first'}
            try:
                result = binary_analysis.search_strings(
                    self._data, query=query, encoding=encoding,
                    start_offset=start_offset, limit=limit)
                result['name'] = os.path.basename(self._path or 'binary')
                return result
            except Exception as exc:
                return {'ok': False, 'error': str(exc)}

    def binary_disassemble(self, rva, max_instructions=160):
        """Disassemble a bounded native-code window at an RVA (read-only)."""
        with self._binary_write_lock:
            if self._data is None:
                return {'ok': False, 'error': 'Open a PE binary first'}
            try:
                return binary_analysis.disassemble_rva(
                    self._data, rva, max_instructions=max_instructions)
            except Exception as exc:
                return {'ok': False, 'error': str(exc)}

    def managed_members(self, query='', start=0, limit=200):
        """Search CLR TypeDef/MethodDef metadata in the loaded image."""
        with self._binary_write_lock:
            if self._data is None:
                return {'ok': False, 'error': 'Open a PE binary first'}
            try:
                return binary_analysis.managed_members(
                    self._data, query=query, start=start, limit=limit)
            except Exception as exc:
                return {'ok': False, 'error': str(exc)}

    def managed_il(self, token):
        """Decode the managed IL body for one MethodDef metadata token."""
        with self._binary_write_lock:
            if self._data is None:
                return {'ok': False, 'error': 'Open a PE binary first'}
            try:
                return binary_analysis.managed_il(self._data, token)
            except Exception as exc:
                return {'ok': False, 'error': str(exc)}

    # ── extraction / export ────────────────────────────────────────
    def extract_selected(self, pool_index, file_index):
        try:
            info, raw = self._read_raw(int(pool_index), int(file_index))
        except Exception as exc:
            return {'path': None, 'error': str(exc)}
        if raw is None:
            return {'path': None, 'error': 'read/decompress failed'}
        default = (info.get('name') or 'resource.bin').replace('/', '_')
        target = self._pick_save_dialog(default)
        if not target:
            return {'path': None}
        try:
            with open(target, 'wb') as fh:
                fh.write(raw)
        except OSError as exc:
            return {'path': None, 'error': str(exc)}
        self._log('ok', f'Extracted {info.get("path") or info.get("name")} → {target}')
        return {'path': target}

    def extract_all(self):
        with self._binary_write_lock:
            if not self._path or not self._pools:
                return {'started': False, 'error': 'Open a binary first'}
        dest = self._pick_folder_dialog()
        if not dest:
            return {'started': False}
        with self._binary_write_lock:
            src = self._path
        threading.Thread(target=self._extract_worker, args=(src, dest), daemon=True).start()
        return {'started': True, 'dir': dest}

    def _extract_worker(self, src, dest):
        with self._binary_write_lock:
            try:
                pools = qt_resources.scan_resources(src)
            except Exception as exc:
                self._log('err', f'Extract All could not rescan {src}: {exc}')
                with self._lock:
                    self._extract_done = {'done': True, 'count': 0, 'dir': dest, 'error': str(exc)}
                return
            return self._extract_worker_locked(src, pools, dest)

    def _extract_worker_locked(self, src, pools, dest):
        total = 0
        try:
            for i, pool in enumerate(pools):
                pool_dir = os.path.join(dest, f'pool_{i + 1}')
                os.makedirs(pool_dir, exist_ok=True)
                try:
                    results = qt_resources.extract_pool_resources(src, pool, pool_dir)
                    count = len(results) if isinstance(results, list) else int(results or 0)
                except Exception as exc:
                    count = 0
                    self._log('err', f'Pool {i + 1}: extraction failed — {exc}')
                total += count
                self._log('info', f'Pool {i + 1}: extracted {count} files → {pool_dir}')
            self._log('ok', f'Extract All complete — {total} files → {dest}')
            with self._lock:
                self._extract_done = {'done': True, 'count': total, 'dir': dest}
        except Exception as exc:
            self._log('err', f'Extract All failed: {exc}')
            with self._lock:
                self._extract_done = {'done': True, 'count': total, 'dir': dest, 'error': str(exc)}

    def save_editor_copy(self, filename, content):
        target = self._pick_save_dialog(os.path.basename(filename or 'resource.qml'))
        if not target:
            return {'path': None}
        try:
            with open(target, 'w', encoding='utf-8') as fh:
                fh.write(content or '')
        except OSError as exc:
            return {'path': None, 'error': str(exc)}
        self._log('ok', f'Saved a copy → {target}')
        return {'path': target}

    # ── about / live presence ───────────────────────────────────────
    def about_info(self):
        return {
            'name': APP_NAME,
            'version': APP_VERSION,
            'tagline': 'Qt Resource Workbench — Decompile · Inspect · Rebuild',
            'engine': 'pywebview + Edge WebView2',
            'build': 'glass-mono',
            'credits': 'husainprime20',
            'repo': 'github.com/husainprime20/NexaResourceIDE',
        }

    def rebuild_resources(self, edits):
        """Build all edited resources against a scratch image and commit once."""
        with self._binary_write_lock:
            return self._rebuild_resources_locked(edits)

    def _rebuild_resources_locked(self, edits):
        if not HAVE_CORE:
            return {'ok': False, 'error': 'core modules failed to import'}
        if not self._path:
            return {'ok': False, 'error': 'Open a binary first'}
        target_path = os.path.abspath(self._path)
        if not os.path.isfile(target_path):
            return {'ok': False, 'error': 'File no longer exists: ' + target_path,
                    'target': target_path, 'written': False}
        if not isinstance(edits, (list, tuple)) or not edits:
            return {'ok': False, 'error': 'No edited resources were supplied',
                    'target': target_path, 'written': False}
        if len(edits) > 256:
            return {'ok': False, 'error': 'A single rebuild is limited to 256 resources',
                    'target': target_path, 'written': False}
        try:
            self._ensure_target_stopped(target_path)
        except RuntimeError as exc:
            return {'ok': False, 'error': str(exc), 'target': target_path,
                    'written': False}

        try:
            with open(target_path, 'rb') as fh:
                before_bytes = fh.read()
        except OSError as exc:
            return {'ok': False, 'error': f'Cannot read target binary {target_path}: {exc}',
                    'target': target_path, 'written': False}
        signature_error = self._authenticode_refusal(target_path, before_bytes)
        if signature_error:
            return {'ok': False, 'error': signature_error, 'target': target_path,
                    'written': False, 'restored': True}
        before_hash = hashlib.sha256(before_bytes).hexdigest()

        # Resolve every user-supplied tab against a fresh scan before staging.
        # A stale or ambiguous reference must never be guessed.
        try:
            fresh_pools = qt_resources.scan_resources(target_path)
        except Exception as exc:
            return {'ok': False, 'error': f'Cannot rescan {target_path} before rebuild: {exc}',
                    'target': target_path, 'written': False}
        normalized = []
        seen_indices = set()
        seen_records = {}
        for index, edit in enumerate(edits):
            if not isinstance(edit, dict):
                return {'ok': False, 'error': f'Rebuild edit {index + 1} is malformed',
                        'target': target_path, 'written': False}
            try:
                old_pool_index = int(edit['pool_index'])
                old_file_index = int(edit['file_index'])
                content = edit['content']
                if not isinstance(content, str):
                    raise TypeError('content must be text')
                content_bytes = content.encode('utf-8')
                original_info = dict(self._file_info(old_pool_index, old_file_index))
            except Exception as exc:
                return {'ok': False, 'error': f'Rebuild edit {index + 1} is invalid: {exc}',
                        'target': target_path, 'written': False}
            old_key = (old_pool_index, old_file_index)
            if old_key in seen_indices:
                return {'ok': False, 'error': f'Rebuild contains duplicate tab reference {old_key}',
                        'target': target_path, 'written': False}
            seen_indices.add(old_key)
            if original_info.get('flags') not in (qt_resources.FLAG_FILE, qt_resources.FLAG_FILE_COMP):
                return {'ok': False,
                        'error': f'Resource {original_info.get("path") or original_info.get("name")} is not a file resource',
                        'target': target_path, 'written': False}

            pool_index, fresh_info = self._match_disk_resource(
                fresh_pools, old_pool_index, original_info)
            if fresh_info is None:
                return {'ok': False,
                        'error': f'Resource {original_info.get("path") or original_info.get("name")} no longer matches the target; rescan and reopen it',
                        'target': target_path, 'written': False}
            pool_files = fresh_pools[pool_index].get('files', [])
            try:
                file_index = next(i for i, item in enumerate(pool_files) if item is fresh_info)
            except StopIteration:
                file_index = pool_files.index(fresh_info)

            record_key = (pool_index, int(fresh_info.get('entry_offset', -1)))
            prior = seen_records.get(record_key)
            if prior is not None:
                if prior['content_bytes'] != content_bytes:
                    return {'ok': False,
                            'error': f'Conflicting edits target the same resource record: {fresh_info.get("path") or fresh_info.get("name")}',
                            'target': target_path, 'written': False}
                continue
            item = {
                'pool_index': pool_index,
                'file_index': file_index,
                'info': dict(fresh_info),
                'content': content,
                'content_bytes': content_bytes,
                'name': fresh_info.get('path') or fresh_info.get('name') or f'Resource {index + 1}',
            }
            normalized.append(item)
            seen_records[record_key] = item

        if not normalized:
            return {'ok': False, 'error': 'No unique resource edits remain after validation',
                    'target': target_path, 'written': False}

        target_dir = os.path.dirname(target_path) or os.curdir
        target_name = os.path.basename(target_path)
        stem, extension = os.path.splitext(target_name)
        stage_name = f'{stem}.nexa-stage-{os.getpid()}{extension or ".bin"}'
        committed = False
        backup = None
        try:
            import tempfile
            with tempfile.TemporaryDirectory(prefix='.nexa-rebuild-', dir=target_dir) as stage_dir:
                stage_path = os.path.join(stage_dir, stage_name)
                with open(stage_path, 'wb') as fh:
                    fh.write(before_bytes)
                    fh.flush()
                    os.fsync(fh.fileno())

                stage_api = Api()
                stage_api._path = stage_path
                stage_api._data = before_bytes
                stage_api._pools = qt_resources.scan_resources(stage_path)
                stage_results = []
                for item in normalized:
                    stage_pool, stage_info = self._match_disk_resource(
                        stage_api._pools, item['pool_index'], item['info'])
                    if stage_info is None:
                        return {'ok': False,
                                'error': f"Rebuild staging could not resolve {item['name']}; original target unchanged",
                                'target': target_path, 'written': False}
                    stage_files = stage_api._pools[stage_pool].get('files', [])
                    try:
                        stage_file = next(i for i, candidate in enumerate(stage_files)
                                          if candidate is stage_info)
                    except StopIteration:
                        stage_file = stage_files.index(stage_info)
                    stage_api._log('info', f"Staging resource {item['name']} ({len(stage_results) + 1}/{len(normalized)})")
                    result = stage_api._patch_resource_locked(
                        stage_pool, stage_file, item['content'], clear_disk_cache=False,
                        guard_process=False)
                    if not result.get('ok') or not result.get('diskVerified'):
                        detail = result.get('error') or result.get('msg') or 'disk verification failed'
                        return {'ok': False,
                                'error': f"Rebuild staging failed for {item['name']}: {detail}; original target unchanged",
                                'target': target_path, 'written': False, 'restored': True}
                    stage_results.append(result)

                with open(stage_path, 'rb') as fh:
                    candidate_bytes = fh.read()
                candidate_pools = qt_resources.scan_resources(stage_path)
                for item in normalized:
                    candidate_pool, candidate_info = self._match_disk_resource(
                        candidate_pools, item['pool_index'], item['info'])
                    if candidate_info is None:
                        return {'ok': False,
                                'error': f"Rebuild candidate lost {item['name']}; original target unchanged",
                                'target': target_path, 'written': False, 'restored': True}
                    roundtrip = qt_resources.read_file(candidate_bytes, candidate_info)
                    if roundtrip != item['content_bytes']:
                        return {'ok': False,
                                'error': f"Rebuild candidate did not preserve the edited bytes for {item['name']}; original target unchanged",
                                'target': target_path, 'written': False, 'restored': True}

                if candidate_bytes == before_bytes:
                    self._data = before_bytes
                    self._pools = fresh_pools
                    self._path = target_path
                    return {'ok': True, 'msg': 'unchanged — all requested resources already match',
                            'target': target_path, 'diskVerified': True,
                            'runtimeVerified': False, 'verificationScope':
                            'resource bytes and PE/resource structure on disk; emulator not launched',
                            'beforeSha256': before_hash, 'afterSha256': before_hash,
                            'backup': None, 'written': False, 'files': [item['name'] for item in normalized]}

                # All edits and PE/resource checks succeeded in scratch space.
                # Only now can the selected executable be changed.
                try:
                    self._ensure_target_stopped(target_path)
                    from core import pe_writer
                    backup = pe_writer.replace_binary_atomic(
                        target_path, candidate_bytes, expected_original=before_bytes)
                    committed = True
                except Exception as exc:
                    return {'ok': False,
                            'error': f'Rebuild commit refused; original target unchanged: {exc}',
                            'target': target_path, 'written': False, 'restored': True,
                            'backup': target_path + '.bak' if os.path.exists(target_path + '.bak') else None}

                try:
                    with open(target_path, 'rb') as fh:
                        disk_bytes = fh.read()
                    if disk_bytes != candidate_bytes:
                        raise RuntimeError('on-disk image differs from the verified rebuild candidate')
                    verified_pools = qt_resources.scan_resources(target_path)
                    for item in normalized:
                        verify_pool, verify_info = self._match_disk_resource(
                            verified_pools, item['pool_index'], item['info'])
                        if verify_info is None or qt_resources.read_file(disk_bytes, verify_info) != item['content_bytes']:
                            raise RuntimeError(f"on-disk resource mismatch for {item['name']}")
                except Exception as exc:
                    try:
                        with open(target_path, 'rb') as fh:
                            current_bytes = fh.read()
                        if current_bytes == candidate_bytes:
                            pe_writer.replace_binary_atomic(
                                target_path, before_bytes, expected_original=candidate_bytes)
                        elif current_bytes != before_bytes:
                            raise OSError('target changed after rebuild commit; external bytes were left untouched')
                        with open(target_path, 'rb') as fh:
                            restored = fh.read()
                        if restored != before_bytes:
                            raise OSError('pre-rebuild image restoration did not verify')
                        return {'ok': False,
                                'error': f'Rebuild disk verification failed: {exc}; pre-rebuild image restored',
                                'target': target_path, 'written': current_bytes != before_bytes,
                                'restored': True, 'backup': backup}
                    except Exception as restore_exc:
                        self._data = None
                        self._pools = []
                        return {'ok': False,
                                'error': f'Rebuild verification failed: {exc}; restoration failed: {restore_exc}. Manual recovery may be needed from {backup}',
                                'target': target_path, 'written': True, 'restored': False,
                                'backup': backup}

                source_names = []
                for item in normalized:
                    path = str(item['info'].get('path') or item['info'].get('name') or '')
                    if not path.lower().endswith(('.qml', '.js', '.mjs')):
                        continue
                    found_pool, found_info = self._match_disk_resource(
                        verified_pools, item['pool_index'], item['info'])
                    if found_info is None:
                        continue
                    entry = found_info.get('entry_offset')
                    for alias in verified_pools[found_pool].get('files', []):
                        if alias.get('entry_offset') == entry:
                            name = alias.get('name') or alias.get('path')
                            if name and name not in source_names:
                                source_names.append(name)
                cache_count = 0
                if source_names:
                    cache_count = qt_resources.clear_source_qml_cache(
                        target_path, source_names,
                        qt_resources.qml_runtime_identifiers(source_names))

                after_hash = hashlib.sha256(disk_bytes).hexdigest()
                self._data = disk_bytes
                self._pools = verified_pools
                self._path = target_path
                self._log('warn', f"Rebuild committed {len(normalized)} resource(s) to {target_path}; "
                                  f"SHA-256 {before_hash[:12]} → {after_hash[:12]}; "
                                  f"{cache_count} matching disk cache file(s) cleared; runtime not tested")
                return {'ok': True,
                        'msg': f'atomic rebuild committed {len(normalized)} resource(s); {cache_count} matching disk cache file(s) cleared',
                        'target': target_path, 'diskVerified': True,
                        'runtimeVerified': False,
                        'verificationScope': 'all edited resource bytes and PE/resource structure on disk; emulator not launched',
                        'beforeSha256': before_hash, 'afterSha256': after_hash,
                        'backup': backup, 'written': True,
                        'files': [item['name'] for item in normalized]}
        except Exception as exc:
            if committed:
                self._data = None
                self._pools = []
                return {'ok': False,
                        'error': f'Rebuild hit an error after the atomic commit; the target may contain the new image. Verify it and preserve {backup or target_path + ".bak"}: {exc}',
                        'target': target_path, 'written': True, 'restored': False,
                        'backup': backup}
            return {'ok': False,
                    'error': f'Rebuild staging failed; original target unchanged: {exc}',
                    'target': target_path, 'written': False, 'restored': True}

    def strip_aot(self):
        with self._binary_write_lock:
            return self._strip_aot_locked()

    def _strip_aot_locked(self):
        """
        Advanced destructive operation: invalidate every embedded QV4 unit.

        This can break startup when a matching QML/JS source is absent. Always
        writes a `.bak` next to the binary first (once per file). The caller
        must show an explicit warning. Disk verification is not a launch test.
        Returns a JSON-serialisable report.
        """
        if not HAVE_CORE:
            return {'ok': False, 'error': 'core modules failed to import'}
        path = self._path
        if not path:
            return {'ok': False, 'error': 'Open a binary first'}
        target_path = os.path.abspath(path)
        if not os.path.exists(target_path):
            return {'ok': False, 'error': 'File no longer exists: ' + target_path}
        try:
            self._ensure_target_stopped(target_path)
        except RuntimeError as exc:
            return {'ok': False, 'error': str(exc), 'target': target_path,
                    'written': False}
        try:
            with open(target_path, 'rb') as fh:
                before_bytes = fh.read()
            original_pools = qt_resources.scan_resources(target_path)
            data = bytearray(before_bytes)
        except Exception as exc:
            return {'ok': False, 'error': f'Cannot read or scan {target_path}: {exc}',
                    'target': target_path, 'written': False}
        signature_error = self._authenticode_refusal(target_path, before_bytes)
        if signature_error:
            return {'ok': False, 'error': signature_error, 'target': target_path,
                    'written': False, 'restored': True}
        before_hash = hashlib.sha256(before_bytes).hexdigest()

        try:
            invalidated = qt_resources.invalidate_qv4_units(data)
        except Exception as exc:
            traceback.print_exc()
            return {'ok': False, 'error': f'Strip scan failed: {exc}'}

        if invalidated <= 0:
            self._log('info', f'Strip AOT: no live QV4 units found in {os.path.basename(path)} — nothing to invalidate')
            return {'ok': True, 'invalidated': 0, 'backup': None,
                    'runtimeVerified': False,
                    'verificationScope': 'no-change; emulator not launched'}

        candidate_bytes = bytes(data)
        try:
            self._verify_strip_candidate(candidate_bytes, before_bytes, original_pools)
        except Exception as exc:
            return {'ok': False,
                    'error': f'Strip candidate validation failed; target unchanged: {exc}',
                    'target': target_path, 'written': False, 'restored': True}

        from core import pe_writer
        try:
            self._ensure_target_stopped(target_path)
            backup = pe_writer.replace_binary_atomic(
                target_path, candidate_bytes, expected_original=before_bytes)
            with open(target_path, 'rb') as fh:
                disk_bytes = fh.read()
            if disk_bytes != candidate_bytes:
                raise RuntimeError('on-disk image differs from the invalidated candidate')
            refreshed_pools = qt_resources.scan_resources(target_path)
            self._verify_strip_candidate(disk_bytes, before_bytes, original_pools)
        except Exception as exc:
            try:
                with open(target_path, 'rb') as fh:
                    current = fh.read()
                if current == candidate_bytes:
                    pe_writer.replace_binary_atomic(
                        target_path, before_bytes, expected_original=candidate_bytes)
                elif current != before_bytes:
                    raise OSError('target changed independently; external bytes were left untouched')
                with open(target_path, 'rb') as fh:
                    restored = fh.read()
                if restored != before_bytes:
                    raise OSError('pre-strip image restoration did not verify')
                self._data = before_bytes
                self._pools = original_pools
                self._path = target_path
                return {'ok': False,
                        'error': f'Strip failed: {exc}; pre-strip image restored. Close BlueStacks/HD-Player.exe and retry if the file is locked.',
                        'target': target_path, 'restored': True,
                        'backup': target_path + '.bak' if os.path.exists(target_path + '.bak') else None}
            except Exception as restore_exc:
                self._data = None
                self._pools = []
                return {'ok': False,
                        'error': f'Strip failed: {exc}; restoration failed: {restore_exc}. Manual recovery may be needed from {target_path}.bak',
                        'target': target_path, 'restored': False,
                        'backup': target_path + '.bak'}

        self._data = disk_bytes
        self._pools = refreshed_pools
        self._path = target_path
        after_hash = hashlib.sha256(disk_bytes).hexdigest()
        self._log('warn', f'Strip AOT: invalidated {invalidated} QV4 unit(s) in {target_path} '
                         f'(SHA-256 {before_hash[:12]} → {after_hash[:12]}, backup: {os.path.basename(backup)}); '
                         'startup/runtime was not tested and may fail if source QML/JS is absent')
        return {'ok': True, 'invalidated': int(invalidated), 'backup': backup,
                'target': target_path, 'diskVerified': True,
                'runtimeVerified': False,
                'verificationScope': 'disk image bytes only; emulator not launched',
                'beforeSha256': before_hash, 'afterSha256': after_hash}

    def patch_resource(self, pool_index, file_index, content):
        with self._binary_write_lock:
            return self._patch_resource_locked(pool_index, file_index, content)

    def _patch_resource_locked(self, pool_index, file_index, content, clear_disk_cache=True,
                               guard_process=True):
        """
        Write `content` into the selected on-disk PE resource. Compressed
        records use the qCompress format the Qt runtime actually consumes;
        oversized data is relocated into mapped PE storage. For QML/JS, source
        timestamps, matching embedded QV4 units and identified on-disk caches
        are refreshed before commit. The writer keeps the first `.bak`, checks
        the candidate PE/resource pool, atomically replaces the selected path,
        then reopens and verifies the resource bytes. The emulator is not
        launched or runtime-tested. A locked file is refused; no reboot
        replacement is queued.
        """
        if not HAVE_CORE:
            return {'ok': False, 'error': 'core modules failed to import'}
        path = self._path
        if not path:
            return {'ok': False, 'error': 'Open a binary first'}
        if not os.path.exists(path):
            return {'ok': False, 'error': 'File no longer exists: ' + path}
        target_path = os.path.abspath(path)
        if guard_process:
            try:
                self._ensure_target_stopped(target_path)
            except RuntimeError as exc:
                return {'ok': False, 'error': str(exc), 'target': target_path,
                        'written': False}
        try:
            pi, fi = int(pool_index), int(file_index)
            info = self._file_info(pi, fi)
        except Exception as exc:
            return {'ok': False, 'error': f'Bad resource reference: {exc}'}

        payload = (content or '')
        try:
            new_bytes = payload.encode('utf-8')
        except UnicodeEncodeError as exc:
            return {'ok': False, 'error': f'Content is not valid UTF-8: {exc}'}

        try:
            with open(target_path, 'rb') as fh:
                before_bytes = fh.read()
        except OSError as exc:
            return {'ok': False, 'error': f'Cannot read target binary {target_path}: {exc}'}
        signature_error = self._authenticode_refusal(target_path, before_bytes)
        if signature_error:
            return {'ok': False, 'error': signature_error, 'target': target_path,
                    'written': False, 'restored': True}
        before_hash = hashlib.sha256(before_bytes).hexdigest()

        # A prior process, external tool, or previous relocation may have
        # changed raw offsets since the UI loaded this resource. Resolve the
        # selected path against a fresh scan of the exact target before giving
        # any offsets to the writer; never trust a stale editor-only snapshot.
        try:
            disk_pools = qt_resources.scan_resources(target_path)
        except Exception as exc:
            return {'ok': False,
                    'error': f'Cannot rescan selected executable {target_path} before patch: {exc}',
                    'target': target_path, 'written': False}
        fresh_pool_index, fresh_info = self._match_disk_resource(disk_pools, pi, info)
        if fresh_info is None:
            return {'ok': False,
                    'error': f'The selected resource {info.get("path") or info.get("name")} no longer matches {target_path}. Re-open/rescan the binary before patching.',
                    'target': target_path, 'written': False}
        pi, info = fresh_pool_index, dict(fresh_info)
        self._pools = disk_pools
        self._data = before_bytes
        self._path = target_path

        from core import pe_writer

        def fail_and_restore(reason, allow_restore=False):
            """Restore only a candidate this call is known to have committed."""
            changed = False
            try:
                with open(target_path, 'rb') as fh:
                    current = fh.read()
                changed = current != before_bytes
                if changed and not allow_restore:
                    # The writer refused before commit or raised unexpectedly.
                    # Do not overwrite a concurrent external update.
                    self._data = current
                    self._path = target_path
                    try:
                        self._pools = qt_resources.scan_resources(target_path)
                    except Exception:
                        self._pools = []
                    message = f'{reason} (target changed independently; it was not overwritten)'
                    self._log('err', f'{message}: {target_path}')
                    return {'ok': False, 'error': message, 'target': target_path,
                            'written': False, 'restored': False,
                            'targetChangedExternally': True,
                            'backup': (target_path + '.bak') if os.path.exists(target_path + '.bak') else None}
                if changed:
                    pe_writer.replace_binary_atomic(
                        target_path, before_bytes, expected_original=current)
                with open(target_path, 'rb') as fh:
                    restored = fh.read()
                if restored != before_bytes:
                    raise OSError('restored target bytes still differ from the pre-write image')
                self._data = before_bytes
                self._path = target_path
                try:
                    self._pools = qt_resources.scan_resources(target_path)
                except Exception:
                    # The pre-write scan already refreshed this metadata, and
                    # the byte-for-byte restore makes it valid again.
                    pass
                state = 'pre-write image restored' if changed else 'target unchanged'
                message = f'{reason} ({state})'
                self._log('err', f'{message}: {target_path}')
                return {'ok': False, 'error': message, 'target': target_path,
                        'written': changed, 'restored': True, 'backup':
                        (target_path + '.bak') if os.path.exists(target_path + '.bak') else None}
            except Exception as restore_exc:
                self._data = None
                self._pools = []
                message = (f'{reason}; could not restore/verify the pre-write image: {restore_exc}. '
                           f'Manual recovery may be required from {target_path}.bak')
                self._log('err', message)
                return {'ok': False, 'error': message, 'target': target_path,
                        'written': changed, 'restored': False,
                        'backup': target_path + '.bak'}

        try:
            if guard_process:
                self._ensure_target_stopped(target_path)
            ok, msg, backup = pe_writer.patch_file(
                target_path, info, new_bytes, clear_disk_cache=clear_disk_cache)
        except Exception as exc:
            return fail_and_restore(f'Patch backend raised: {exc}')
        if not ok:
            lower_msg = str(msg).lower()
            allow_restore = ('restore failed' in lower_msg or 'restoration failed' in lower_msg
                             or 'manual recovery' in lower_msg)
            result = fail_and_restore(msg, allow_restore=allow_restore)
            if result.get('restored'):
                state = ('pre-write image restored' if result.get('written') else 'target unchanged')
                result['error'] = f'{msg} — {state}'
            else:
                result['error'] = msg + ' — restoration failed; see recovery details'
            return result

        # Independently re-open and rescan the actual selected path. Relocation
        # can change a resource's raw entry offset, so verification must use the
        # freshly discovered node, not the pre-write `info` object.
        try:
            with open(target_path, 'rb') as fh:
                disk_bytes = fh.read()
            self._data = disk_bytes
            self._path = target_path
            after_hash = hashlib.sha256(disk_bytes).hexdigest()
            refreshed_pools = qt_resources.scan_resources(target_path)

            wanted_path = str(info.get('path') or info.get('name') or '').casefold()
            wanted_node = info.get('node_index')
            pool_order = [pi] if 0 <= pi < len(refreshed_pools) else []
            pool_order += [i for i in range(len(refreshed_pools)) if i not in pool_order]
            fresh_info = None
            for candidate_pool in pool_order:
                candidates = refreshed_pools[candidate_pool].get('files', [])
                matches = [item for item in candidates
                           if str(item.get('path') or item.get('name') or '').casefold() == wanted_path]
                if wanted_node is not None:
                    fresh_info = next((item for item in matches
                                       if item.get('node_index') == wanted_node), None)
                if fresh_info is None and len(matches) == 1:
                    fresh_info = matches[0]
                if fresh_info is not None:
                    break
            if fresh_info is None:
                raise RuntimeError(f'Cannot rediscover {info.get("path") or info.get("name")} after the write')

            roundtrip = qt_resources.read_file(disk_bytes, fresh_info)
            if roundtrip != new_bytes:
                raise RuntimeError('fresh on-disk resource bytes do not match the edited content')
            self._pools = refreshed_pools
        except Exception as exc:
            return fail_and_restore(
                f'Independent on-disk verification failed for {target_path}: {exc}',
                allow_restore=True)

        name = info.get('name') or info.get('path') or 'resource'
        self._log('warn', f'Disk-verified {name} in {target_path} — SHA-256 {before_hash[:12]} → {after_hash[:12]} — {msg}; emulator runtime was not tested')
        return {'ok': True, 'msg': msg, 'backup': backup,
                'target': target_path, 'diskVerified': True,
                'runtimeVerified': False,
                'verificationScope': 'resource bytes and PE/resource structure on disk; emulator not launched',
                'beforeSha256': before_hash, 'afterSha256': after_hash}

    def live_profile(self, discord_id=None, github=None, yt_handle=None, yt_key=None):
        """
        Fetch live presence/info for the three linked profiles. Never raises:
        every service reports its own ok/error so the About page renders
        partially offline. Runs in one js_api call from the frontend.
        """
        import json as _json
        import urllib.request
        import urllib.error

        def _get(url, headers=None, timeout=6.0):
            req = urllib.request.Request(url, headers=headers or {})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return _json.loads(resp.read().decode('utf-8', errors='replace'))

        ua = {'User-Agent': f'NexaResourceIDE/{APP_VERSION} (+github.com/husainprime20)'}
        out = {'fetchedAt': int(time.time()), 'discord': None, 'github': None, 'youtube': None}

        # ── Discord via Lanyard (https://lanyard.rest) ──
        did = (discord_id or '').strip()
        if not did.isdigit():
            out['discord'] = {'ok': False, 'error': 'no-id',
                              'message': 'Enter a Discord user ID (developer mode → right-click → Copy User ID)'}
        else:
            try:
                body = _get(f'https://api.lanyard.rest/v1/users/{did}', ua)
                if body.get('success') and isinstance(body.get('data'), dict):
                    d = body['data']
                    user = d.get('discord_user') or {}
                    avatar = user.get('avatar')
                    out['discord'] = {
                        'ok': True,
                        'id': did,
                        'username': user.get('username') or '',
                        'globalName': user.get('global_name') or user.get('username') or 'Discord user',
                        'avatarUrl': (f'https://cdn.discordapp.com/avatars/{did}/{avatar}.png?size=128'
                                      if avatar else None),
                        'status': (d.get('discord_status') or 'offline').lower(),
                        'activities': [
                            {'name': a.get('name') or '', 'details': a.get('details') or '',
                             'state': a.get('state') or '', 'type': int(a.get('type') or 0)}
                            for a in (d.get('activities') or [])[:3]
                        ],
                    }
                else:
                    err = (body.get('error') or {})
                    out['discord'] = {'ok': False, 'error': str(err.get('code') or 'unknown'),
                                      'message': 'Not broadcasting via Lanyard — join discord.gg/lanyard once to go live'}
            except urllib.error.HTTPError as exc:
                out['discord'] = {'ok': False, 'error': f'http-{exc.code}', 'message': f'Lanyard returned HTTP {exc.code}'}
            except Exception as exc:
                out['discord'] = {'ok': False, 'error': 'offline', 'message': f'Could not reach Lanyard ({exc.__class__.__name__})'}

        # ── GitHub public profile ──
        gh = (github or '').strip().lstrip('@')
        if not gh:
            out['github'] = {'ok': False, 'error': 'no-user', 'message': 'Enter a GitHub username'}
        else:
            try:
                body = _get(f'https://api.github.com/users/{gh}', {**ua, 'Accept': 'application/vnd.github+json'})
                out['github'] = {
                    'ok': True,
                    'login': body.get('login') or gh,
                    'name': body.get('name') or body.get('login') or gh,
                    'avatarUrl': body.get('avatar_url'),
                    'bio': body.get('bio') or '',
                    'publicRepos': int(body.get('public_repos') or 0),
                    'followers': int(body.get('followers') or 0),
                    'htmlUrl': body.get('html_url') or f'https://github.com/{gh}',
                }
            except urllib.error.HTTPError as exc:
                out['github'] = {'ok': False, 'error': f'http-{exc.code}',
                                 'message': f'GitHub returned HTTP {exc.code}' + (' — rate limited, try again later' if exc.code == 403 else '')}
            except Exception as exc:
                out['github'] = {'ok': False, 'error': 'offline', 'message': f'Could not reach GitHub ({exc.__class__.__name__})'}

        # ── YouTube channel ──
        handle = (yt_handle or '').strip()
        if handle and not handle.startswith('@'):
            handle = '@' + handle
        key = ((yt_key or '').strip()
                or os.environ.get('NEXARESOURCE_YOUTUBE_KEY', '').strip()
                or _read_local_yt_key())
        channel_url = f'https://www.youtube.com/{handle}' if handle else None
        if not handle:
            out['youtube'] = {'ok': False, 'error': 'no-handle', 'message': 'No channel configured'}
        elif not key:
            # No API key — try the public channel page (degrades to link-card on any failure)
            try:
                page = _http_get_text(channel_url, {'User-Agent': ua['User-Agent']}, timeout=6.0)
                parsed = _parse_youtube_channel(page)
            except Exception:
                parsed = None
            if parsed:
                out['youtube'] = {'ok': True, 'live': 'scrape',
                                  'title': parsed.get('title') or handle,
                                  'avatarUrl': parsed.get('avatar'),
                                  'subscribersText': parsed.get('subscribers'),
                                  'videosText': parsed.get('videos'),
                                  'handle': handle, 'channelUrl': channel_url}
            else:
                out['youtube'] = {'ok': False, 'error': 'no-key',
                                  'message': 'Live stats need a YouTube Data API v3 key (set NEXARESOURCE_YOUTUBE_KEY)',
                                  'handle': handle, 'channelUrl': channel_url}
        else:
            try:
                import urllib.parse
                q = urllib.parse.quote(handle.lstrip('@'), safe='')
                body = _get(f'https://www.googleapis.com/youtube/v3/channels?part=snippet,statistics&forHandle=@{q}&key={urllib.parse.quote(key, safe="")}', ua)
                items = body.get('items') or []
                if not items:
                    out['youtube'] = {'ok': False, 'error': 'not-found',
                                      'message': f'No channel found for {handle}',
                                      'handle': handle, 'channelUrl': f'https://www.youtube.com/{handle}'}
                else:
                    it = items[0]
                    sn = it.get('snippet') or {}
                    st = it.get('statistics') or {}
                    thumbs = (sn.get('thumbnails') or {})
                    thumb = (thumbs.get('medium') or thumbs.get('default') or {}).get('url')
                    subs = int(st['subscriberCount']) if str(st.get('subscriberCount', '')).isdigit() else None
                    vids = int(st['videoCount']) if str(st.get('videoCount', '')).isdigit() else None
                    out['youtube'] = {
                        'ok': True, 'live': 'api',
                        'title': sn.get('title') or handle,
                        'description': (sn.get('description') or '')[:180],
                        'avatarUrl': thumb,
                        'subscribersText': (f'{subs:,}' if subs is not None else None),
                        'videosText': (f'{vids:,}' if vids is not None else None),
                        'handle': handle,
                        'channelUrl': channel_url,
                    }
            except urllib.error.HTTPError as exc:
                reason = ''
                try:
                    err_body = _json.loads(exc.read().decode('utf-8', errors='replace'))
                    err = err_body.get('error') or {}
                    reason = ((err.get('errors') or [{}])[0] or {}).get('reason') or str(err.get('message') or '')[:120]
                except Exception:
                    reason = ''
                hints = {
                    'keyInvalid': 'API key rejected — create a fresh key (AIza…) in Google Cloud → Credentials',
                    'quotaExceeded': 'Daily YouTube API quota exhausted — resets midnight Pacific (10,000 units/day)',
                    'dailyLimitExceeded': 'Daily YouTube API quota exhausted — resets midnight Pacific',
                    'accessNotConfigured': 'YouTube Data API v3 is OFF in this project — enable it in APIs & Services → Library',
                    'forbidden': 'Key restrictions block this call — set Application restrictions: None, API restrictions: YouTube Data API v3',
                    'keyExpired': 'API key expired — create a new one',
                }
                message = hints.get(reason) or (f'YouTube API HTTP {exc.code}' + (f' ({reason})' if reason else ' — check the API key'))
                out['youtube'] = {'ok': False, 'error': f'http-{exc.code}', 'reason': reason or None,
                                  'message': message,
                                  'handle': handle, 'channelUrl': channel_url}
            except Exception as exc:
                out['youtube'] = {'ok': False, 'error': 'offline',
                                  'message': f'Could not reach YouTube ({exc.__class__.__name__})',
                                  'handle': handle, 'channelUrl': f'https://www.youtube.com/{handle}'}

        return out

    # ── window chrome ──────────────────────────────────────────────
    def win_minimize(self):
        try:
            if self._window is not None:
                self._window.minimize()
            return {'ok': True}
        except Exception as exc:
            return {'ok': False, 'msg': str(exc)}

    def win_toggle_max(self):
        # Windows: maximize to the MONITOR WORK AREA via the raw HWND so the
        # taskbar is never covered (frameless pywebview maximize fills the
        # whole monitor, which is what swallowed the taskbar).
        if os.name == 'nt':
            try:
                return self._win_toggle_max_native()
            except Exception as exc:
                self._log('err', f'native maximize failed, falling back: {exc}')
        try:
            if self._window is None:
                return {'ok': False, 'msg': 'no window'}
            if self._max_state:
                self._window.restore()
            else:
                self._window.maximize()
            self._max_state = not self._max_state
            return {'ok': True, 'maximized': self._max_state}
        except Exception as exc:
            return {'ok': False, 'msg': str(exc)}

    def _win_toggle_max_native(self):
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        hwnd = _app_hwnd()
        if not hwnd:
            raise OSError('window handle not found')

        MONITOR_DEFAULTTONEAREST = 2
        SWP_NOZORDER, SWP_NOACTIVATE = 0x0004, 0x0010
        SWP_FRAMECHANGED, SWP_NOMOVE, SWP_NOSIZE = 0x0020, 0x0002, 0x0001

        class MONITORINFO(ctypes.Structure):
            _fields_ = [('cbSize', wintypes.DWORD),
                        ('rcMonitor', wintypes.RECT),
                        ('rcWork', wintypes.RECT),
                        ('dwFlags', wintypes.DWORD)]

        if not getattr(self, '_saved_rect', None):
            rect = wintypes.RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                raise OSError('GetWindowRect failed')
            self._saved_rect = (rect.left, rect.top,
                                rect.right - rect.left, rect.bottom - rect.top)

        if not self._max_state:
            mon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if not user32.GetMonitorInfoW(mon, ctypes.byref(mi)):
                raise OSError('GetMonitorInfoW failed')
            wa = mi.rcWork
            ok = user32.SetWindowPos(hwnd, 0, wa.left, wa.top,
                                     wa.right - wa.left, wa.bottom - wa.top,
                                     SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
        else:
            left, top, w, h = self._saved_rect
            ok = user32.SetWindowPos(hwnd, 0, left, top, w, h,
                                     SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED)
        if not ok:
            raise OSError('SetWindowPos failed')
        self._max_state = not self._max_state
        return {'ok': True, 'maximized': self._max_state}

    def win_close(self):
        try:
            if self._window is not None:
                self._window.destroy()
            return {'ok': True}
        except Exception as exc:
            return {'ok': False, 'msg': str(exc)}

# ── Windows-native dialogs via ctypes (no pythonnet marshaling) ─────────
# pywebview executes js_api calls on worker threads; on the Windows
# EdgeChromium/WinForms backend, window.create_file_dialog() marshals
# ShowDialog onto the owner form from a foreign thread and fails silently
# (bare except -> None). We therefore talk to comdlg32/shell32 ourselves
# on a self-managed STA thread. Deterministic, no COM apartment surprises.

def _sta_call(fn):
    """Run fn() in a fresh thread with COM initialized as STA."""
    import ctypes
    result, error = {}, {}

    def runner():
        try:
            ctypes.windll.ole32.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
            result["value"] = fn()
        except Exception as exc:  # surfaced to caller
            error["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            try:
                ctypes.windll.ole32.CoUninitialize()
            except Exception:
                pass

    t = threading.Thread(target=runner, daemon=True)
    t.start()
    t.join()  # modal dialog — blocking here is fine, it is user-driven
    if "error" in error:
        raise RuntimeError(error["error"])
    return result.get("value")


def _win_open_file(title, filter_pairs):
    """GetOpenFileNameW -> absolute path or None if cancelled."""
    import ctypes
    from ctypes import wintypes

    comdlg32 = ctypes.windll.comdlg32
    filt = "".join(f"{label}\0{pattern}\0" for label, pattern in filter_pairs) + "\0"
    buf = ctypes.create_unicode_buffer(4096)

    DWORD = ctypes.c_uint32
    WORD = ctypes.c_uint16
    HWND_ = ctypes.c_void_p
    LPCWSTR = wintypes.LPCWSTR
    LPWSTR = wintypes.LPWSTR

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [("lStructSize", DWORD),
                    ("hwndOwner", HWND_),
                    ("hInstance", HWND_),
                    ("lpstrFilter", LPCWSTR),
                    ("lpstrCustomFilter", LPWSTR),
                    ("nMaxCustFilter", DWORD),
                    ("nFilterIndex", DWORD),
                    ("lpstrFile", LPWSTR),
                    ("nMaxFile", DWORD),
                    ("lpstrFileTitle", LPWSTR),
                    ("nMaxFileTitle", DWORD),
                    ("lpstrInitialDir", LPCWSTR),
                    ("lpstrTitle", LPCWSTR),
                    ("Flags", DWORD),
                    ("nFileOffset", WORD),
                    ("nFileExtension", WORD),
                    ("lpstrDefExt", LPCWSTR),
                    ("lCustData", ctypes.c_longlong),
                    ("lpfnHook", ctypes.c_void_p),
                    ("lpTemplateName", LPCWSTR),
                    ("pvReserved", ctypes.c_void_p),
                    ("dwReserved", DWORD),
                    ("FlagsEx", DWORD)]

    OFN_PATHMUSTEXIST, OFN_FILEMUSTEXIST, OFN_NOCHANGEDIR = 0x00000800, 0x00001000, 0x00000008
    ofn = OPENFILENAMEW()
    ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
    ofn.hwndOwner = _app_hwnd()
    ofn.lpstrFilter = filt
    ofn.lpstrFile = ctypes.cast(buf, wintypes.LPWSTR)
    ofn.nMaxFile = 4096
    ofn.lpstrTitle = title
    ofn.Flags = OFN_PATHMUSTEXIST | OFN_FILEMUSTEXIST | OFN_NOCHANGEDIR
    ofn.nFilterIndex = 1

    ok = comdlg32.GetOpenFileNameW(ctypes.byref(ofn))
    return buf.value if ok else None


def _win_save_file(title, default_name, filter_pairs):
    """GetSaveFileNameW -> absolute path or None if cancelled."""
    import ctypes
    from ctypes import wintypes

    comdlg32 = ctypes.windll.comdlg32
    filt = "".join(f"{label}\0{pattern}\0" for label, pattern in filter_pairs) + "\0"
    buf = ctypes.create_unicode_buffer(4096)
    buf.value = default_name or "resource.bin"

    DWORD = ctypes.c_uint32
    WORD = ctypes.c_uint16
    HWND_ = ctypes.c_void_p
    LPCWSTR = wintypes.LPCWSTR
    LPWSTR = wintypes.LPWSTR

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [("lStructSize", DWORD),
                    ("hwndOwner", HWND_),
                    ("hInstance", HWND_),
                    ("lpstrFilter", LPCWSTR),
                    ("lpstrCustomFilter", LPWSTR),
                    ("nMaxCustFilter", DWORD),
                    ("nFilterIndex", DWORD),
                    ("lpstrFile", LPWSTR),
                    ("nMaxFile", DWORD),
                    ("lpstrFileTitle", LPWSTR),
                    ("nMaxFileTitle", DWORD),
                    ("lpstrInitialDir", LPCWSTR),
                    ("lpstrTitle", LPCWSTR),
                    ("Flags", DWORD),
                    ("nFileOffset", WORD),
                    ("nFileExtension", WORD),
                    ("lpstrDefExt", LPCWSTR),
                    ("lCustData", ctypes.c_longlong),
                    ("lpfnHook", ctypes.c_void_p),
                    ("lpTemplateName", LPCWSTR),
                    ("pvReserved", ctypes.c_void_p),
                    ("dwReserved", DWORD),
                    ("FlagsEx", DWORD)]

    OFN_OVERWRITEPROMPT, OFN_PATHMUSTEXIST, OFN_NOCHANGEDIR = 0x00000002, 0x00000800, 0x00000008
    ofn = OPENFILENAMEW()
    ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
    ofn.hwndOwner = _app_hwnd()
    ofn.lpstrFilter = filt
    ofn.lpstrFile = ctypes.cast(buf, wintypes.LPWSTR)
    ofn.nMaxFile = 4096
    ofn.lpstrTitle = title
    ofn.Flags = OFN_OVERWRITEPROMPT | OFN_PATHMUSTEXIST | OFN_NOCHANGEDIR
    ok = comdlg32.GetSaveFileNameW(ctypes.byref(ofn))
    return buf.value if ok else None


def _win_pick_folder(title):
    """SHBrowseForFolderW + SHGetPathFromIDListW -> path or None."""
    import ctypes
    from ctypes import wintypes

    shell32 = ctypes.windll.shell32
    ole32 = ctypes.windll.ole32
    display = ctypes.create_unicode_buffer(260)

    class BROWSEINFOW(ctypes.Structure):
        _fields_ = [("hwndOwner", wintypes.HWND),
                    ("pidlRoot", ctypes.c_void_p),
                    ("pszDisplayName", wintypes.LPWSTR),
                    ("lpszTitle", wintypes.LPCWSTR),
                    ("ulFlags", wintypes.UINT),
                    ("lpfn", ctypes.c_void_p),
                    ("lParam", wintypes.LPARAM),
                    ("iImage", wintypes.INT)]

    BIF_RETURNONLYFSDIRS, BIF_NEWDIALOGSTYLE, BIF_EDITBOX = 0x0001, 0x0040, 0x0010
    bi = BROWSEINFOW()
    bi.hwndOwner = _app_hwnd()
    bi.pszDisplayName = ctypes.cast(display, wintypes.LPWSTR)
    bi.lpszTitle = title
    bi.ulFlags = BIF_RETURNONLYFSDIRS | BIF_NEWDIALOGSTYLE | BIF_EDITBOX

    pidl = shell32.SHBrowseForFolderW(ctypes.byref(bi))
    if not pidl:
        return None
    try:
        path_buf = ctypes.create_unicode_buffer(260)
        if shell32.SHGetPathFromIDListW(pidl, path_buf):
            return path_buf.value
        return None
    finally:
        ole32.CoTaskMemFree(pidl)


def _app_hwnd():
    """Best-effort handle of the NexaResource window — used as dialog owner."""
    if os.name != "nt":
        return 0
    try:
        import ctypes
        hwnd = ctypes.windll.user32.FindWindowW(None, APP_NAME)
        return hwnd or 0
    except Exception:
        return 0


def _native_open_file(title, filter_pairs):
    """Windows-only native open dialog. Returns None on cancel or failure."""
    if os.name != "nt":
        return None
    try:
        return _sta_call(lambda: _win_open_file(title, filter_pairs))
    except Exception:
        return None
