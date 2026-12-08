#!/usr/bin/env python3
"""
NexaResource IDE launcher.

Default: the pywebview/HTML experience (gui/webshell.py).
Legacy:  --legacy-qt (or env NEXA_LEGACY_QT=1) starts the old PySide6 UI.

Fast pre-GUI path so the frozen exe can be smoke-tested from CI:
   NexaResourceIDE.exe --version   -> prints version, exits 0, no GUI
"""
import sys
import os

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

from gui.version import APP_NAME, APP_VERSION

FLAGS = set(sys.argv[1:])
if FLAGS & {"--version", "-V", "--help", "-h"}:
    if FLAGS & {"--help", "-h"}:
        print(f"{APP_NAME} — Qt Resource Workbench")
        print("usage: NexaResourceIDE [--version] [--help] [--legacy-qt]")
    print(f"{APP_NAME} v{APP_VERSION}")
    sys.exit(0)

USE_LEGACY = "--legacy-qt" in FLAGS or os.environ.get("NEXA_LEGACY_QT") == "1"

if USE_LEGACY:
    # The venv that ships with the project owns PySide6.
    for site in (
        os.path.join(ROOT, "venv", "Lib", "site-packages"),
        os.path.join(ROOT, "..", "App", ".venv", "Lib", "site-packages"),
    ):
        if os.path.isdir(site) and site not in sys.path:
            sys.path.insert(0, site)

    from gui.main_pyside import NexaResourceIDE, create_app

    app = create_app(sys.argv)
    window = NexaResourceIDE()
    window.show()
    sys.exit(app.exec())

from gui.webshell import launch

sys.exit(launch())
