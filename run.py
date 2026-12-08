#!/usr/bin/env python3
"""Repo convenience launcher — same experience as `python run_gui.py`.

Default: pywebview shell.  --legacy-qt: old PySide6 UI.
"""
import runpy
import sys
import os

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

if __name__ == "__main__":
    runpy.run_path(os.path.join(ROOT, "run_gui.py"), run_name="__main__")
