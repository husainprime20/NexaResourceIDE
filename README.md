# NexaResource IDE

**Qt Resource Workbench — Decompile · Inspect · Rebuild.**

NexaResource IDE is a desktop workbench for exploring, extracting and patching
Qt resource pools embedded in PE (`.exe` / `.dll`) binaries. Point it at a Qt
application, and it will discover the `qres` pools, list every file inside
them (QML, JavaScript, images, SVGs, JSON, QSS…), and let you inspect, edit,
extract and patch them.

Built with **pywebview + WebView2** · HTML/CSS/JS frontend · glass & neon design system
(legacy PySide6 UI still ships in-repo — see *Legacy UI*).

---

## Features

- **Frameless glass window** — custom title bar, near-black gradient,
  translucent blurred cards, ambient rain-on-glass canvas FX, custom glow
  cursor and a settings popup (rain / light bands / edge comet / cursor
  spotlight / reduced-motion toggle).
- **Menu bar + toolbar** — File / Edit / View / Themes / Tools / Help with a
  known keymap, plus one-click toolbar for open, re-scan, filter, extract,
  save-patch-as and a prominent **Rebuild** action.
- **Themes** — Mono Glass (default), Graphite and Midnight, with
  per-theme CSS variable overrides; panel visibility toggles (Explorer /
  Inspector / Output dock) persist.
- **Binary loading** — open a PE file (Ctrl+O or drag & drop); scanned on a
  background thread with live Output-panel logging and PE architecture
  detection. **No size limits** on payloads anywhere in the pipeline.
- **Pool browser** — every Qt resource pool found in the image is listed with
  version, file count, payload size and a deterministic sparkline.
- **Resource tree** — collapsible directory tree with instant `/`-filter,
  kind dropdown (All / QML / JS / Images / Text / Other), per-file size
  column and a live `N nodes` counter; single click selects, double click opens.
- **Viewers & editors**
  - QML / JS / JSON / text — syntax-highlighted editor (ghost-caret textarea
    over a highlighted layer) with one-click “Save patch as…”
  - Images (PNG/JPG/GIF/WEBP/BMP/ICO) — inline checkerboard viewer
  - SVG — rendered inline
  - Binary — hex view (colorized offsets / ASCII gutter)
  - Always-on inspector card: type chip, properties table, 96-byte hex preview
- **Patch & Rebuild** — edits are tracked per tab (dirty dot). `F7` patches
  the active tab back into the binary at its resource slot; `Ctrl+F7` /
  **Rebuild** patches every edited tab, then strips QV4 bytecode and
  re-scans. Edits are **refit** automatically: the engine re-encodes with a
  zstd (22/19/15/9/3) + zlib-9 ladder and keeps the smallest output. If no
  encoding fits the slot, the payload is **relocated** — either into a new
  appended PE section (`.nres0`) when the headers have room for one more
  section header, or by **growing the section that contains the pool**
  (shifting later sections and the certificate table) when they don't — the
  resource's pool node is repointed either way. Effectively **no byte
  ceiling**, verified by whole-pool re-parse (every untouched resource must
  read back byte-identical). Round-trip verification, first `.bak` kept,
  atomic replace — works even on running executables; when the running
  process blocks the replace, the patched image is staged and applied on the
  next reboot (Windows session manager, needs admin).
- **Strip AOT (QV4)** — invalidates embedded QV4 bytecode units in place so
  Qt recompiles your QML/JS at runtime (`Tools → Strip AOT (QV4)`); `.bak`
  backup written first.
- **Extract** — dump selected resources (save dialog) or every payload from
  every pool (`Extract All…`) with a success modal + confetti.
- **About with live profiles** — Settings → About shows the version/build and
  three live cards wired to the author's profiles: Discord presence via
  Lanyard (status dot + current activity), GitHub public profile, and the
  YouTube channel (public page scrape out of the box — official numbers
  with a Data API v3 key; see below). All three degrade to link-cards offline.
- **Command palette** — `Ctrl+K` fuzzy command launcher.
- **Recent files** — persisted locally for one-click re-open.
- **Bottom dock** — timestamped output log + built-in terminal
  (`help`, `pools`, `resources`, `open`, `analyze`, `extract`, `strip`,
  `patch`, `rebuild`, `stats`, `theme <mono|graphite|midnight>`,
  `clear`, with Up/Down history).
- **Status bar** — live counts (pools / files / bytes), file chip, READY /
  SCANNING pill.

### Official YouTube numbers (YouTube Data API v3)

The card works out of the box (public channel-page scrape, no key needed).
For official live numbers — exact subscriber/video counts — use a free API
key. Note: the OAuth **Client ID** (`…apps.googleusercontent.com`) is *not* a
Data API v3 key and is not used anywhere in the app.

1. Open Google Cloud Console (`console.cloud.google.com`) with the Google
   account that owns the channel.
2. Create or select a project.
3. **APIs & Services → Library** → search **YouTube Data API v3** → **Enable**.
4. **APIs & Services → Credentials → Create credentials → API key** — copy
   the `AIza…` key. (Recommended: restrict it → *API restrictions → YouTube
   Data API v3*. Do **not** set HTTP-referrer restrictions — the request does
   not come from a browser.)
5. Give the app the key, any of these (checked in this order):
   - **Baked into the exe at build time (embedded):** leave a
     `youtube_api_key.txt` at the repo root when you run PyInstaller (or the
     packaging script) — the spec adds it to the bundle and the frozen app
     reads it from its extraction directory. It is gitignored and never
     committed. In GitHub Actions, set a repository secret named
     `NEXARESOURCE_YOUTUBE_KEY` and the workflow writes the file before the
     build, so every CI artifact embeds the key.
     **Warning for public repos:** the embedded key is trivially extractable
     from the exe — anyone with the artifact can pull it out. Restrict the
     key (below) if you distribute builds.
   - **Local file (easiest):** create `youtube_api_key.txt` next to the
     executable (or in the repo root for dev) containing just the key. It
     is gitignored and never committed.
   - **Environment variable:** `setx NEXARESOURCE_YOUTUBE_KEY "AIza…"` in a
     new terminal, then relaunch the app.

Quota: `channels.list` costs **1 unit** per call against a default
10,000 units/day — the About panel refreshes every 45 s, so this is
negligible. If the key is wrong, disabled, or over-quota the card says
exactly which (`keyInvalid` / `accessNotConfigured` / `quotaExceeded`)
instead of a generic HTTP 400.

## Quick start

```bash
# 1. Create a venv and install dependencies
python -m venv venv
venv/Scripts/pip install -r requirements.txt   # Windows
# venv/bin/pip install -r requirements.txt     # Linux/macOS

# 2. Run
python run_gui.py
```

Requirements: Python 3.9+ with **WebView2** (bundled with Microsoft Edge on
Windows 10/11), `pywebview`, `pefile` and `zstandard`.

### Legacy Qt UI

The previous PySide6 interface is still available:

```bash
venv/Scripts/pip install -r requirements-qt.txt
python run_gui.py --legacy-qt
```

## Building the Windows EXE

**Option A — pre-built (CI):** every push to the development branch runs
`.github/workflows/windows-exe.yml` on `windows-latest`. Grab the
`NexaResourceIDE-Windows-3.2.0` artifact from the **Windows EXE** workflow run
(GitHub → Actions). It contains a single, windowed `NexaResourceIDE.exe`
(icon, version metadata 3.2.0.0). The frozen exe boots the webview UI;
`--version` prints and exits without opening a window (used by CI).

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
| `F5` | Analyze / rescan current binary |
| `Ctrl+F` or `Ctrl+/` | Focus the resource filter |
| `Ctrl+K` | Command palette |
| `Ctrl+S` | “Save a copy…” of the active editor |
| `Ctrl+W` | Close the active tab |
| `Ctrl+`\` | Toggle the bottom dock |
| `Esc` | Close palette / settings / modal |

## Layout

```
├── gui/
│   ├── web/             # WebView frontend (index.html, style.css, app.js)
│   ├── webapi.py        # pywebview JS↔Python bridge (scan/extract/save)
│   ├── webshell.py      # Frameless transparent window creation
│   ├── version.py       # Single source of APP_NAME / APP_VERSION
│   ├── main_pyside.py   # Legacy PySide6 UI (--legacy-qt)
│   ├── theme.py         # Legacy Qt Design System v3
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
