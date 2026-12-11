# NexaResource IDE

**Qt Resource Workbench — Decompile · Inspect · Rebuild.**

NexaResource IDE is a desktop workbench for exploring, extracting and patching
Qt resource pools embedded in PE (`.exe` / `.dll`) binaries. Point it at a Qt
application, and it will discover the `qres` pools, list every file inside
them (QML, JavaScript, images, SVGs, JSON, QSS…), and let you inspect, edit,
extract and patch them. It also includes a read-only static-analysis workbench
for general PE and .NET binaries, whether or not they contain Qt resources.

Built with **pywebview + WebView2** · HTML/CSS/JS frontend · glass & neon design system
(legacy PySide6 UI still ships in-repo — see *Legacy UI*).

---

## Features

- **Frameless glass window** — custom title bar, near-black gradient,
  translucent blurred cards, ambient rain-on-glass canvas FX, custom glow
  cursor and a settings popup (rain / light bands / edge comet / cursor
  spotlight / reduced-motion toggle that also respects the OS preference).
- **Responsive workspace** — Explorer and Inspector widths are independently
  resizable by dragging their dividers or using arrow keys; sizes persist.
  The editor gets the remaining space, with responsive sizing at compact
  desktop resolutions.
- **Menu bar + toolbar** — File / Edit / View / Themes / Tools / Help with a
  known keymap, plus one-click toolbar for open, re-scan, filter, extract,
  save-patch-as and a prominent **Rebuild** action.
- **Themes** — Mono Glass (default), Graphite and Midnight, with
  per-theme CSS variable overrides; panel visibility toggles (Explorer /
  Inspector / Output dock) persist.
- **Binary loading** — open a PE file (Ctrl+O or drag & drop); scanned on a
  background thread with live Output-panel logging and PE architecture
  detection. Non-Qt PEs remain available to the static analysis views; resource
  browsing, extraction and patching require a recognized Qt pool. Resource
  decoding, extraction and text editing have no arbitrary
  50 MB / 512 KB byte caps. The inspector's small hex preview stays lightweight;
  the dedicated Hex workspace reads larger files in bounded pages.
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
  - **Hex workspace** — open the loaded PE or any selected resource as bytes;
    4 KiB paged rows show absolute offsets, hexadecimal bytes and ASCII, with
    go-to-offset navigation and next/previous find across the complete file.
    Search supports hex patterns (for example `DE AD BE EF`) and UTF-8 text.
  - Always-on inspector card: type chip, properties table, 96-byte hex preview
    and a one-click **Hex view** action
- **Static reverse-engineering workbench** (`Ctrl+Shift+A`) — read-only analysis
  inspired by Ghidra and dnSpy: PE headers, section map/permissions/entropy,
  imports, exports, overlay and SHA-256; searchable ASCII/UTF-16 strings with
  jumps into Hex; bounded x86/x64/ARM disassembly at the entry point or an RVA;
  CLR runtime/assembly/table metadata, TypeDef/MethodDef search and managed IL
  listings by token. It does **not** execute binaries, reconstruct C# source,
  or replace a full disassembler/decompiler. Native disassembly uses Capstone;
  CLR metadata/IL uses dnfile and dncil.
- **Patch & Rebuild** — edits are tracked per tab (dirty dot). `F7` writes
  the active resource into the selected executable; `Ctrl+F7` / **Rebuild**
  stages all edited tabs in a temporary image, verifies them together, then
  commits the finished image once. A failed stage leaves the target unchanged;
  the first `.bak` is preserved. The backend refuses a patch while the target
  executable is running and never renames a locked target out of the way.
  Rebuild refreshes only matching Qt QML runtime caches and does **not** strip
  unrelated QV4 units: doing so can prevent startup when the binary does not
  contain the corresponding source files. Compressed
  writes use Qt's actual `qCompress` envelope (big-endian uncompressed-size
  prefix plus a zlib stream, refit levels 9/6/3/1)—never a Python-only codec
  that the emulator cannot decode. If the Qt-compatible payload cannot fit,
  it is **relocated** into a new appended PE section (`.nres0`) when header
  room exists, or into a safely grown mapped section when it does not. For
  QML/JS, the engine advances resource timestamps, invalidates matching
  embedded QV4 cache resources/units and removes only identified source units
  from BlueStacks' on-disk `qmlcache`. The writer independently parses the
  candidate PE/resource pool and checks edited aliases, matching cache
  invalidation and unchanged unrelated resources before commit; the bridge
  then reopens the exact selected path, rescans, reads the edited resource
  back and reports its disk SHA-256. First `.bak` kept, atomic replace. A
  locked target is refused—no reboot-time replacement is queued. **Disk
  verification is not a runtime launch test**: edited QML/JS is not compiled
  or syntax-checked, and BlueStacks is not launched. Restore the `.bak` if the
  application fails; verify the UI yourself. Editing a genuinely
  signed PE invalidates its Authenticode signature. The writer conservatively
  refuses PEs with a structurally plausible certificate record; that check does
  **not** validate the PKCS#7 data or publisher signature, and does not diagnose
  any particular launch failure. NexaResource IDE cannot re-sign an executable
  or preserve its publisher signature; use an unsigned test build or a supported
  customization path when working with signed binaries.
- **Strip ALL AOT (advanced)** — manually invalidates every embedded QV4
  bytecode unit and may prevent startup if matching QML/JS sources are absent.
  It is deliberately separate from Patch/Rebuild and should only be used with
  a tested recovery plan. The `.bak` and on-disk bytes are verified, but the
  emulator is not launched.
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
Windows 10/11), `pywebview`, `pefile`, `zstandard`, Capstone, dnfile and dncil.

### Legacy Qt UI

The previous PySide6 interface is still available:

```bash
venv/Scripts/pip install -r requirements-qt.txt
python run_gui.py --legacy-qt
```

## Building the Windows EXE

**Option A — pre-built (CI):** every push to the development branch runs
`.github/workflows/windows-exe.yml` on `windows-latest`. Grab the
`NexaResourceIDE-Windows-3.3.2` artifact from the **Windows EXE** workflow run
(GitHub → Actions). It contains a single, windowed `NexaResourceIDE.exe`
(icon, version metadata 3.3.2.0). The frozen exe boots the webview UI;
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
| `Ctrl+Shift+H` | Open the loaded binary in Hex view |
| `Ctrl+F` | Filter resources, or find in the active Hex tab |
| `F3` / `Shift+F3` | Find next / previous in Hex view |
| `F5` | Analyze / rescan current binary |
| `Ctrl+/` | Focus the resource filter |
| `Ctrl+K` | Command palette |
| `Ctrl+S` | “Save a copy…” of the active editor |
| `F7` / `Ctrl+F7` | Patch active resource / Rebuild edited resources |
| `Ctrl+W` | Close the active tab |
| `Ctrl+\`` | Toggle the bottom dock |
| `Ctrl+1` / `Ctrl+2` | Toggle Explorer / Inspector |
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

The scanner reads explicit `qres` headers and validated
`qRegisterResourceData` call sites (PE32 x86 and PE32+ x64), then parses each
pool's tree of names and payload offsets. In compiled PE resources, compressed
records use Qt's `qCompress` format: a BE32 stored-size word followed by a
qCompress payload (BE32 uncompressed size + zlib stream). The standalone qres
parser can also read externally flagged zstd payloads, but the PE patcher only
writes formats Qt's runtime can load. See `core/qt_resources.py` and the C++
reference files for the byte-level details.

## License

Proprietary — internal tooling.
