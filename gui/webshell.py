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

    try:
        webview.start(debug=False)
    except Exception as exc:
        sys.stderr.write(f"NexaResource IDE: webview backend failed — {exc}\n")
        sys.stderr.write("On Windows this app needs WebView2 (bundled with Edge).\n")
        return 1
    return 0
