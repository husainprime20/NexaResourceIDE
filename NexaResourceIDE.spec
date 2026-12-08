# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for NexaResource IDE — windowed, single-file, branded."""
import os
from PyInstaller.utils.hooks import collect_all

block_cipher = None
root = os.path.abspath(os.path.dirname(SPEC))

# zstandard ships a compiled backend; pull in its binaries + submodules.
zs_datas, zs_binaries, zs_hidden = collect_all('zstandard')

a = Analysis(
    ['run_gui.py'],
    pathex=[root],
    binaries=zs_binaries,
    datas=[('assets/icon.png', 'assets')] + zs_datas,
    hiddenimports=[
        'core', 'core.binary', 'core.qt_resources', 'core.qres_parser',
        'pefile', 'pyelftools',
    ] + zs_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', '_tkinter', 'pytest', 'matplotlib', 'numpy'],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='NexaResourceIDE',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon='assets/icon.ico',
    version='assets/version_info.txt',
)
