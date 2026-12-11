#!/usr/bin/env python3
"""Headless sanity check for the pywebview JS bridge.

pywebview builds window.pywebview.api by enumerating every public attribute
of the js_api object (see webview/util.py:get_functions). A single public
attribute that explodes the enumeration (e.g. a `window` handle) makes the
injection thread hang forever and the bridge is never injected — the UI then
reports "Backend bridge not ready" on every call.

This script replicates that enumeration verbatim and asserts it completes
fast and exposes the full expected API surface. Run in CI:

    python tools/check_bridge.py
"""
import inspect
import sys
import time

ROOT = __import__('os').path.dirname(__import__('os').path.dirname(__import__('os').path.abspath(__file__)))
sys.path.insert(0, ROOT)

EXPECTED = {
    'hello', 'current_path', 'poll',
    'start_scan', 'get_files', 'read_resource', 'preview_bytes',
    'extract_selected', 'extract_all', 'save_editor_copy',
    'patch_resource', 'rebuild_resources', 'strip_aot', 'hex_read', 'hex_search',
    'binary_analysis', 'binary_strings', 'binary_disassemble',
    'managed_members', 'managed_il',
    'win_minimize', 'win_toggle_max', 'win_close',
}


def get_functions(obj, base_name='', functions=None, exposed_objects=None):
    """Verbatim replica of webview.util.inject_pywebview.get_functions."""
    if functions is None:
        functions, exposed_objects = {}, []
    if obj in exposed_objects:
        return functions
    exposed_objects.append(obj)
    for name in dir(obj):
        full_name = f"{base_name}.{name}" if base_name else name
        if name.startswith('_'):
            continue
        try:
            attr = getattr(obj, name)
        except Exception:
            continue
        if inspect.ismethod(attr):
            try:
                functions[full_name] = list(inspect.getfullargspec(attr).args)[1:]
            except Exception as exc:
                print(f'BRIDGE FAIL: getfullargspec({full_name}) -> {exc}')
        elif inspect.isclass(attr) or (isinstance(attr, object) and not callable(attr)
                                       and hasattr(attr, "__module__")):
            get_functions(attr, full_name, functions, exposed_objects)
    return functions


def main():
    t0 = time.time()
    from gui.webapi import Api

    api = Api()
    # Emulate what gui.webshell does after create_window(): give the Api its
    # window handle (as _underscore attr — it must NOT be enumerated).
    try:
        from webview.window import Window
        api._window = Window('uid-check', 'NexaResource IDE', 'about:blank')
    except Exception:
        pass  # enumeration works with or without a window attached

    funcs = get_functions(api)
    elapsed = time.time() - t0

    print(f'enumeration: {elapsed:.3f}s, {len(funcs)} functions: {sorted(funcs)}')
    if elapsed > 5:
        print('BRIDGE FAIL: enumeration too slow — a public attribute is recursing')
        return 1
    missing = EXPECTED - set(funcs)
    if missing:
        print(f'BRIDGE FAIL: missing expected api functions: {sorted(missing)}')
        return 1
    leaked = [k for k in funcs if k.startswith('window')]
    if leaked:
        print(f'BRIDGE FAIL: window object leaked into api surface: {leaked}')
        return 1
    print('BRIDGE OK')
    return 0


if __name__ == '__main__':
    sys.exit(main())
