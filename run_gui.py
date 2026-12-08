#!/usr/bin/env python3
"""Run the NexaResource IDE with the project venv."""
import sys
import os

ROOT = os.path.dirname(os.path.abspath(__file__))

# Fast pre-Qt path so the frozen exe can be smoke-tested from CI:
#   NexaResourceIDE.exe --version   -> prints version, exits 0, no GUI
FLAGS = set(sys.argv[1:])
if FLAGS & {"--version", "-V", "--help", "-h"}:
    from gui import main_pyside
    if FLAGS & {"--help", "-h"}:
        print("NexaResource IDE - Qt Resource Workbench")
        print("usage: NexaResourceIDE [--version] [--help]")
    print(f"{main_pyside.APP_NAME} v{main_pyside.APP_VERSION}")
    sys.exit(0)

# The venv that ships with the project owns PySide6.
for site in (
    os.path.join(ROOT, "venv", "Lib", "site-packages"),
    os.path.join(ROOT, "..", "App", ".venv", "Lib", "site-packages"),
):
    if os.path.isdir(site) and site not in sys.path:
        sys.path.insert(0, site)

sys.path.insert(0, ROOT)

from gui.main_pyside import NexaResourceIDE, create_app


if __name__ == "__main__":
    app = create_app(sys.argv)
    window = NexaResourceIDE()
    window.show()
    sys.exit(app.exec())
