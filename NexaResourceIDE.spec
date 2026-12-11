# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for NexaResource IDE — windowed, single-file, branded.

Default boot: pywebview/HTML shell (gui/web). The legacy PySide6 UI is
available at runtime via --legacy-qt but is intentionally not bundled.
"""
import os
from PyInstaller.utils.hooks import collect_all, collect_submodules

block_cipher = None
root = os.path.abspath(os.path.dirname(SPEC))

# zstandard and Capstone ship native libraries; collect package data and binaries.
zs_datas, zs_binaries, zs_hidden = collect_all('zstandard')
cap_datas, cap_binaries, cap_hidden = collect_all('capstone')
dnfile_hidden = collect_submodules('dnfile')
dncil_hidden = collect_submodules('dncil')
# pywebview ships JS shims + platform backends; grab everything.
web_datas, web_binaries, web_hidden = collect_all('webview')

# Embed a local YouTube Data API key INTO the exe when youtube_api_key.txt
# exists at build time (gitignored — never committed). CI creates it from the
# NEXARESOURCE_YOUTUBE_KEY secret just before PyInstaller runs; local builds
# pick up the developer's own key file the same way. Forks without the file
# build a working keyless exe (public-page scrape path stays available).
_yt_key_path = os.path.join(root, 'youtube_api_key.txt')
_yt_datas = [(_yt_key_path, '.')] if os.path.isfile(_yt_key_path) else []
if _yt_datas:
    print('SPEC: embedding youtube_api_key.txt into the build')

a = Analysis(
    ['run_gui.py'],
    pathex=[root],
    binaries=zs_binaries + cap_binaries + web_binaries,
    datas=[
        ('assets/icon.png', 'assets'),
        ('gui/web', 'gui/web'),          # HTML/CSS/JS frontend + icon
    ] + _yt_datas + zs_datas + cap_datas + web_datas,
    hiddenimports=[
        'core', 'core.binary', 'core.qt_resources', 'core.qres_parser',
        'core.binary_analysis', 'pefile', 'pyelftools', 'capstone', 'dnfile', 'dncil',
        'proxy_tools',
        'webview.platforms.winforms', 'webview.platforms.edgechromium',
        'webview.platforms.cocoa', 'webview.platforms.gtk',
        'webview.platforms.qt', 'webview.platforms.android',
        'gui.version', 'gui.webapi', 'gui.webshell',
    ] + zs_hidden + cap_hidden + dnfile_hidden + dncil_hidden + web_hidden,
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
