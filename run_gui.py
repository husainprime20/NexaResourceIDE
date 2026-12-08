#!/usr/bin/env python3
"""Run the NexaResource IDE with the project venv."""
import sys
import os

ROOT = os.path.dirname(os.path.abspath(__file__))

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
