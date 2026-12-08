# NexaResource IDE

**Qt Resource Workbench — Decompile · Inspect · Rebuild.**

NexaResource IDE is a desktop workbench for exploring, extracting and patching
Qt resource pools embedded in PE (`.exe` / `.dll`) binaries. Point it at a Qt
application, and it will discover the `qres` pools, list every file inside
them (QML, JavaScript, images, SVGs, JSON, QSS…), and let you inspect, edit,
extract and patch them.

Built with **PySide6** · Design System v3

---

## Features

- **Binary loading** — open a PE file (or drag & drop one onto the window) and
  it is scanned in the background with progress reporting.
- **Pool browser** — every Qt resource pool found in the image is listed with
  version, file count and payload size; selecting one populates the resource
  tree and a per-type outline breakdown.
- **Resource tree** — hierarchical view with size column and colour-coded file
  glyphs per type; double-click to open, right-click to extract.
- **Viewers & editors**
  - QML / JS — syntax-highlighted editor with line numbers
  - Images (PNG/JPG/…) — inline viewer
  - SVG — vector viewer
  - JSON / text — plain view
  - Hex inspector — first 8 KB with byte-offset view in the sidebar
  - Image metadata, properties table and file card for the selected resource
- **Extract & patch** — dump selected or all resources to disk, and write
  edited resources back into the binary.
- **Search** — filter by name or path across all pools (`Ctrl+F`).
- **Command palette** — quick access to every action (`Ctrl+K`).
- **Recent files** — persisted in `QSettings` for one-click re-open.
- **Bottom panel** — timestamped output log, terminal with commands
  (`help`, `pools`, `resources`, `open`, `analyze`, `clear`), debug console and
  problems tab.

## Quick start

```bash
# 1. Create a venv and install dependencies
python setup_venv.py

#    …or manually:
python -m venv venv
venv/Scripts/pip install PySide6 pefile zstandard pyelftools   # Windows
# venv/bin/pip install PySide6 pefile zstandard pyelftools     # Linux/macOS

# 2. Run
python run_gui.py        # adds venv site-packages to sys.path
# or
python run.py
```

Requirements: Python 3.9+, a Qt-capable PySide6 install, `pefile` and
`zstandard`.

## Building the Windows EXE

**Option A — pre-built (CI):** every push to the development branch runs
`.github/workflows/windows-exe.yml` on `windows-latest`. Grab the
`NexaResourceIDE-Windows-3.0.0` artifact from the **Windows EXE** workflow run
(GitHub → Actions). It contains a single, windowed `NexaResourceIDE.exe`
(icon, version metadata 3.0.0.0).

**Option B — local build:** on a Windows machine with Python 3.9+:

```bat
build.bat
```

or, manually:

```bash
python setup_venv.py
python build_exe.py
# output: dist/NexaResourceIDE.exe
```

The build uses `NexaResourceIDE.spec` (PyInstaller): onefile, `--noconsole`,
branded multi-resolution `assets/icon.ico`, and embedded file metadata from
`assets/version_info.txt`. `--clean` wipes `build/` and `dist/` first.

## Keyboard shortcuts

| Shortcut | Action |
| --- | --- |
| `Ctrl+O` | Open binary |
| `F5` | Analyze current binary |
| `Ctrl+F` | Search resources |
| `Ctrl+K` | Command palette |
| `Ctrl+S` | Save active editor |
| `Ctrl+Shift+F` | Format QML |
| `Ctrl+B` | Toggle sidebar |
| `Ctrl+Shift+I` | Toggle inspector |
| `Ctrl+\`` | Toggle bottom panel |
| `/` | Focus resource search |
| `Ctrl+Q` | Quit |

## Layout

```
├── gui/
│   ├── main_pyside.py   # Main window, all views & panels (PySide6)
│   ├── theme.py         # Design System v3 (palette, QSS, helpers)
│   ├── main.py          # Legacy Tkinter prototype
│   └── main_tk.py       # Legacy Tkinter prototype (alt)
├── core/
│   ├── binary.py        # PE/ELF scanning helpers
│   ├── qt_resources.py  # Qt resource pool discovery & extraction
│   └── qres_parser.py   # qres blob parser
├── cli/                 # Stand-alone scan/extract/debug scripts
├── extracted*/          # Sample extracted resources
├── QtResources*.cpp/.h  # C++ reference implementation
├── run_gui.py / run.py  # Entry points
└── setup_venv.py        # One-shot venv bootstrap
```

## Qt resource format

The scanner looks for the Qt resource magic (`0x6E726573` — `nres`) inside the
PE's `.rdata` (or other) sections and parses each pool: a tree of
(name, offset, size, flags) entries referencing payload data that may be raw,
zlib-compressed or zstd-compressed. See `core/qt_resources.py` and the C++
reference files for the byte-level details.

## License

Proprietary — internal tooling.
