"""
NexaResource IDE — pywebview application shell.

Creates the frameless, transparent-backed WebView2 window that hosts the
HTML/CSS/JS frontend from gui/web/. The heavy lifting (PE scanning, qres
parsing, extract/patch) stays in Python via gui.webapi.Api.
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB_DIR = os.path.join(ROOT, 'gui', 'web')

from gui.version import APP_NAME, APP_VERSION  # noqa: E402


def launch():
    try:
        import webview
    except ImportError:
        sys.stderr.write(
            "NexaResource IDE: the 'pywebview' package is not installed.\n"
            "  pip install -r requirements.txt\n"
            "or run with the legacy Qt UI:  python run_gui.py --legacy-qt\n"
        )
        return 1

    from gui.webapi import Api

    index = os.path.join(WEB_DIR, 'index.html')
    if not os.path.isfile(index):
        sys.stderr.write(f"NexaResource IDE: frontend missing at {index}\n")
        return 1

    api = Api()

    # NOTE on window chrome: we deliberately do NOT use transparent=True.
    # On the Windows EdgeChromium backend, transparency flips the WinForms
    # host to a color-keyed transparent window (TransparencyKey), and several
    # systems end up with a dead-input window (renders fine, clicks pass
    # through). The page background is opaque anyway, so transparency buys us
    # nothing and costs input reliability.
    kwargs = dict(
        js_api=api,
        width=1440,
        height=900,
        min_size=(1180, 720),
        frameless=True,
        background_color='#0B0B0D',
        easy_drag=False,          # we drive dragging via .pywebview-drag-region
        text_select=False,
    )
    try:
        window = webview.create_window(APP_NAME, index, **kwargs)
    except Exception:
        kwargs['frameless'] = False
        window = webview.create_window(APP_NAME, index, **kwargs)

    api._window = window
    _harden_frameless_hwnd()

    try:
        webview.start(debug=False)
    except Exception as exc:
        sys.stderr.write(f"NexaResource IDE: webview backend failed — {exc}\n")
        sys.stderr.write("On Windows this app needs WebView2 (bundled with Edge).\n")
        return 1
    return 0


def _harden_frameless_hwnd():
    """
    Give the frameless window a thin resizable border (WS_THICKFRAME) plus
    minimize/maximize box style bits. Without this, a frameless WinForms
    window has no resize hit-testing: the taskbar swallow bug aside, the
    window could not be resized at all and Aero Snap never engaged.
    Best-effort — failures are logged, never fatal.
    """
    if os.name != 'nt':
        return
    try:
        import ctypes
        GWL_STYLE = -16
        WS_THICKFRAME, WS_MINIMIZEBOX, WS_MAXIMIZEBOX = 0x00040000, 0x00020000, 0x00010000
        hwnd = ctypes.windll.user32.FindWindowW(None, APP_NAME)
        if not hwnd:
            return
        style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_STYLE)
        ctypes.windll.user32.SetWindowLongW(hwnd, GWL_STYLE,
                                            style | WS_THICKFRAME | WS_MINIMIZEBOX | WS_MAXIMIZEBOX)
        SWP_NOMOVE, SWP_NOSIZE, SWP_NOZORDER, SWP_FRAMECHANGED = 0x0002, 0x0001, 0x0004, 0x0020
        ctypes.windll.user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0,
                                          SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED)
    except Exception as exc:  # pragma: no cover - cosmetic hardening
        sys.stderr.write(f'NexaResource IDE: window hardening skipped — {exc}\n')
