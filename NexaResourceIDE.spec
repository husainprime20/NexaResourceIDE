# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for NexaResource IDE — windowed, single-file, branded.

Default boot: pywebview/HTML shell (gui/web). The legacy PySide6 UI is
available at runtime via --legacy-qt but is intentionally not bundled.
"""
import os
from PyInstaller.utils.hooks import collect_all

block_cipher = None
root = os.path.abspath(os.path.dirname(SPEC))

# zstandard ships a compiled backend; pull in its binaries + submodules.
zs_datas, zs_binaries, zs_hidden = collect_all('zstandard')
# pywebview ships JS shims + platform backends; grab everything.
web_datas, web_binaries, web_hidden = collect_all('webview')

a = Analysis(
    ['run_gui.py'],
    pathex=[root],
    binaries=zs_binaries + web_binaries,
    datas=[
        ('assets/icon.png', 'assets'),
        ('gui/web', 'gui/web'),          # HTML/CSS/JS frontend + icon
    ] + zs_datas + web_datas,
    hiddenimports=[
        'core', 'core.binary', 'core.qt_resources', 'core.qres_parser',
        'pefile', 'pyelftools',
        'proxy_tools',
        'webview.platforms.winforms', 'webview.platforms.edgechromium',
        'webview.platforms.cocoa', 'webview.platforms.gtk',
        'webview.platforms.qt', 'webview.platforms.android',
        'gui.version', 'gui.webapi', 'gui.webshell',
    ] + zs_hidden + web_hidden,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter', '_tkinter', 'pytest', 'matplotlib', 'numpy',
        # the legacy Qt UI is not part of the frozen default build
        'PySide6', 'PySide2', 'shiboken6', 'shiboken2',
    ],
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
