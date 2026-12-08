import sys
import os

# Add gui and core to path
ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, 'gui'))
sys.path.insert(0, os.path.join(ROOT, 'core'))
sys.path.insert(0, os.path.join(ROOT, 'venv', 'Lib', 'site-packages'))

from PySide6.QtWidgets import QApplication
from gui.main_pyside import NexaResourceIDE, create_app


def main():
    app = create_app(sys.argv)
    window = NexaResourceIDE()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
