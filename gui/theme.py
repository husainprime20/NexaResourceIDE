"""NexaResource IDE — Design System v3.

One file, two layers:
* palette + metrics — plain constants imported by main_pyside.
* stylesheet() — the whole application QSS generated from those constants.

v3 changes vs v2:
- Deeper, richer graphite (more contrast between floor / panel / card)
- Cyan→violet gradient accent system (brand tile, progress, hero)
- Card, chip, kbd, stat, empty-state and hero styles for the new widgets
- Taller tree rows, pill tabs, focus rings, and hover lifts everywhere
"""

from __future__ import annotations

from string import Template

# ─── Type ────────────────────────────────────────────────────────────
FONT_UI = "Segoe UI Variable Text"
FONT_DISPLAY = "Segoe UI Variable Display"
FONT_MONO = "JetBrains Mono"

SIZE_MICRO = 10
SIZE_SMALL = 11
SIZE_BODY = 12
SIZE_TITLE = 14
SIZE_HERO = 28

# ─── Palette: surfaces, low to high ──────────────────────────────────
BG = "#0B0E13"          # window floor
BG2 = "#12161D"         # sidebars, chrome, menubar
BG3 = "#171D27"         # elevated panels, cards, editors
BG4 = "#1F2733"         # inputs, wells, hover fill
BG5 = "#28323F"         # pressed / strong hover

BORDER = "#26303D"
BORDER_SOFT = "#1C242F"
BORDER_STRONG = "#334155"
HOVER = "#1B2430"

TEXT = "#EAF0F7"
TEXT2 = "#9FB0C3"
TEXT3 = "#6B7D92"
TEXT_FAINT = "#4A5A6E"

ACCENT = "#22D3EE"      # electric cyan — primary interactive
ACCENT_HOVER = "#67E8F9"
ACCENT_PRESS = "#0891B2"
ACCENT_2 = "#8B7CF6"    # violet — brand / secondary
ACCENT_3 = "#F472B6"    # pink — tertiary pop
ACCENT_DIM = "#0E2A33"

SUCCESS = "#34D399"
WARNING = "#FBBF24"
ERROR = "#FB7185"
INFO = "#60A5FA"

SELECTION = "#14384A"
SELECTION_BORDER = "#22D3EE"

# File-type colours (tree dots, inspector tile, outline)
FT_QML = "#22D3EE"
FT_JS = "#FACC15"
FT_IMG = "#A78BFA"
FT_SVG = "#34D399"
FT_JSON = "#FBBF24"
FT_QSS = "#F472B6"
FT_TXT = "#94A3B8"
FT_BIN = "#64748B"
FT_DIR = "#60A5FA"

# rgba shorthands used across QSS
A_SOFT = "rgba(34, 211, 238, 0.10)"
A_MED = "rgba(34, 211, 238, 0.18)"
A_GLOW = "rgba(34, 211, 238, 0.45)"
W_SOFT = "rgba(255, 255, 255, 0.035)"
W_MED = "rgba(255, 255, 255, 0.07)"
G_TINT = "rgba(255, 255, 255, 0.08)"

# ─── Metrics ─────────────────────────────────────────────────────────
RADIUS_LG = 14
RADIUS = 10
RADIUS_SM = 7
RAIL_W = 60
SIDEBAR_W = 300
INSPECTOR_W = 320
TOOLBAR_H = 48
TITLEBAR_H = 32
MENUBAR_H = 26
STATUSBAR_H = 26
ACTIVITY_BAR_W = 60
BOTTOM_PANEL_H = 200


def mix(a: str, b: str, t: float) -> str:
    """Linear blend of two #rrggbb strings; t=0 -> a, t=1 -> b."""
    t = max(0.0, min(1.0, t))
    a = a.lstrip("#")
    b = b.lstrip("#")
    out = []
    for i in (0, 2, 4):
        av = int(a[i:i + 2], 16)
        bv = int(b[i:i + 2], 16)
        out.append(f"{round(av + (bv - av) * t):02x}")
    return "#" + "".join(out)


def alpha(hex_color: str, a: float) -> str:
    """#rrggbb -> rgba() string at the given 0..1 alpha."""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r}, {g}, {b}, {a:.2f})"


def file_type_color(name: str) -> str:
    n = (name or "").lower()
    if n.endswith(".qml"):
        return FT_QML
    if n.endswith((".js", ".mjs", ".ts")):
        return FT_JS
    if n.endswith((".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".ico")):
        return FT_IMG
    if n.endswith(".svg"):
        return FT_SVG
    if n.endswith((".json", ".xml", ".qmldir")):
        return FT_JSON
    if n.endswith((".qss", ".css")):
        return FT_QSS
    if n.endswith((".txt", ".md", ".qmldir", ".conf")):
        return FT_TXT
    return FT_BIN


def fmt_size(n) -> str:
    try:
        n = float(n or 0)
    except (TypeError, ValueError):
        return "0 B"
    for unit in ("B", "KB", "MB", "GB"):
        if abs(n) < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


# ─── QSS ─────────────────────────────────────────────────────────────
_QSS = Template("""
* { outline: 0; }

QWidget {
    color: $TEXT;
    font-family: '$FONT_UI';
    font-size: ${SIZE_BODY}px;
}

QMainWindow, QDialog { background: $BG; }
QLabel { background: transparent; }
QWidget#central_container { background: $BG; }

/* ── menu bar ─────────────────────────────────────────────────────── */
QMenuBar {
    background: $BG2;
    color: $TEXT2;
    border: none;
    border-bottom: 1px solid $BORDER_SOFT;
    padding: 2px 8px;
    font-size: 12px;
    min-height: 24px;
}
QMenuBar::item { background: transparent; padding: 4px 10px; border-radius: 5px; }
QMenuBar::item:selected { background: $HOVER; color: $TEXT; }
QMenuBar::item:pressed  { background: $BG4; color: $TEXT; }

QMenu {
    background: $BG3;
    border: 1px solid $BORDER;
    border-radius: $RADIUS;
    padding: 5px;
    color: $TEXT;
    font-size: 12px;
}
QMenu::item { padding: 6px 28px 6px 12px; border-radius: 5px; background: transparent; }
QMenu::item:selected { background: $A_SOFT; color: $TEXT; }
QMenu::item:disabled { color: $TEXT3; }
QMenu::separator { height: 1px; background: $BORDER; margin: 5px 10px; }
QMenu::shortcut { color: $TEXT3; font-size: 11px; }

/* ── main toolbar ─────────────────────────────────────────────────── */
QToolBar#main_toolbar {
    background: $BG2;
    border: none;
    border-bottom: 1px solid $BORDER_SOFT;
    spacing: 6px;
    padding: 6px 10px;
    min-height: 44px;
}
QToolBar#main_toolbar::separator { background: $BORDER; width: 1px; margin: 6px 8px; }
QToolBar QToolButton {
    background: transparent; color: $TEXT2; border: 1px solid transparent;
    border-radius: $RADIUS_SM; padding: 6px 10px; font-size: 12px;
}
QToolBar QToolButton:hover { background: $HOVER; color: $TEXT; border-color: $BORDER; }
QToolBar QToolButton:pressed { background: $BG4; }

/* ── activity bar ─────────────────────────────────────────────────── */
QFrame#activity_bar {
    background: $BG2; border: none; border-right: 1px solid $BORDER_SOFT;
    min-width: 60px; max-width: 60px;
}
QLabel#brand_tile {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 $ACCENT, stop:1 $ACCENT_2);
    color: #06121C; border-radius: 10px;
    font-family: '$FONT_DISPLAY'; font-size: 18px; font-weight: 800; padding: 8px;
}
QPushButton#rail_button {
    background: transparent; border: none; border-radius: 8px; color: $TEXT3;
    font-size: 18px; padding: 10px; min-width: 36px; max-width: 36px;
    min-height: 36px; max-height: 36px;
}
QPushButton#rail_button:hover { background: $W_SOFT; color: $TEXT; }
QPushButton#rail_button:checked { background: $A_SOFT; color: $ACCENT; }
QPushButton#rail_button:checked:hover { background: $A_MED; }
QLabel#rail_label { color: $TEXT3; font-size: 9px; background: transparent; }
QLabel#activity_badge {
    color: #06121C; background: $ACCENT; border-radius: 8px; padding: 0 5px;
    font-size: 9px; font-weight: 700; min-width: 16px; max-height: 16px;
}

/* ── sidebars ─────────────────────────────────────────────────────── */
QFrame#sidebar { background: $BG2; border: none; border-right: 1px solid $BORDER_SOFT; }
QFrame#right_sidebar { background: $BG2; border: none; border-left: 1px solid $BORDER_SOFT; }
QFrame#section_header { background: transparent; border: none; border-top: 1px solid $BORDER_SOFT; }
QLabel#section_chevron { color: $TEXT3; font-size: ${SIZE_MICRO}px; background: transparent; }
QFrame#section_header:hover QLabel#section_chevron { color: $ACCENT; }
QLabel#section_title { color: $TEXT2; font-size: ${SIZE_MICRO}px; font-weight: 700; }
QLabel#section_count {
    color: $TEXT2; background: $BG3; border: 1px solid $BORDER;
    border-radius: 8px; padding: 0 6px; font-size: ${SIZE_MICRO}px;
}
QLabel#panel_title {
    color: $TEXT2; font-family: '$FONT_DISPLAY'; font-size: 11px; font-weight: 700;
}
QPushButton#icon_button {
    background: transparent; border: none; border-radius: 5px; color: $TEXT3;
    font-size: 12px; padding: 4px;
}
QPushButton#icon_button:hover { background: $HOVER; color: $TEXT; }
QPushButton#icon_button:checked { background: $A_SOFT; color: $ACCENT; }

/* file chip in sidebar / toolbar */
QLabel#file_chip {
    color: $TEXT2; background: $BG3; border: 1px solid $BORDER;
    border-radius: 10px; padding: 3px 10px; font-size: 11px; font-family: '$FONT_MONO';
}
QLabel#badge {
    color: $ACCENT; background: $A_SOFT; border: 1px solid $A_MED;
    border-radius: 8px; padding: 1px 7px; font-size: 10px; font-weight: 700;
    font-family: '$FONT_MONO';
}
QLabel#badge_violet {
    color: $ACCENT_2; background: rgba(139,124,246,0.12); border: 1px solid rgba(139,124,246,0.30);
    border-radius: 8px; padding: 1px 7px; font-size: 10px; font-weight: 700; font-family: '$FONT_MONO';
}
QLabel#badge_green {
    color: $SUCCESS; background: rgba(52,211,153,0.10); border: 1px solid rgba(52,211,153,0.28);
    border-radius: 8px; padding: 1px 7px; font-size: 10px; font-weight: 700; font-family: '$FONT_MONO';
}

/* ── trees and lists ──────────────────────────────────────────────── */
QTreeWidget, QListWidget, QTableWidget, QListView, QTreeView {
    background: transparent; alternate-background-color: transparent; border: none;
    color: $TEXT; font-size: 12px; show-decoration-selected: 1; outline: none;
}
QTreeView::item, QListView::item {
    padding: 5px 8px; border-radius: 5px; border-left: 2px solid transparent; margin: 1px 4px;
}
QTreeView::item:hover, QListView::item:hover { background: $W_SOFT; }
QTreeView::item:selected, QListView::item:selected {
    background: $SELECTION; color: $TEXT; border-left: 2px solid $SELECTION_BORDER;
}
QTreeView::branch { background: transparent; }
QHeaderView::section {
    background: $BG2; color: $TEXT3; border: none; border-bottom: 1px solid $BORDER;
    padding: 6px 8px; font-size: ${SIZE_MICRO}px; font-weight: 700;
}
QTableWidget { gridline-color: $BORDER_SOFT; }
QTableWidget::item { padding: 5px; }

/* pool list — rich rows */
QListWidget#pool_list::item { padding: 8px 10px; margin: 2px 6px; border-radius: 7px; }
QListWidget#pool_list::item:selected { background: $A_SOFT; border-left: 3px solid $ACCENT; }

/* ── tabs: pill style ─────────────────────────────────────────────── */
QTabWidget::pane { background: $BG; border: none; top: -1px; }
QTabWidget::tab-bar { left: 8px; }
QTabBar { background: transparent; }
QTabBar::tab {
    background: transparent; color: $TEXT2; padding: 7px 12px 6px 12px; margin: 5px 2px 0 2px;
    border: 1px solid transparent; border-radius: 7px 7px 0 0; font-size: 12px; min-width: 56px;
}
QTabBar::tab:hover { color: $TEXT; background: $W_SOFT; }
QTabBar::tab:selected { color: $TEXT; border-color: $BORDER; border-bottom: 2px solid $ACCENT; background: $BG3; }
QTabBar::tab:selected:hover { background: $BG3; }
QPushButton#tab_close {
    background: transparent; border: none; border-radius: 4px; color: $TEXT3;
    font-size: 11px; padding: 0; min-width: 16px; max-width: 16px; min-height: 16px; max-height: 16px;
}
QPushButton#tab_close:hover { background: $G_TINT; color: $TEXT; }

/* bottom panel tabs */
QTabWidget#bottom_tabs QTabBar::tab { padding: 5px 12px; margin: 4px 1px 0 1px; font-size: 11px; }
QTabWidget#bottom_tabs QTabBar::tab:selected { border-bottom: 2px solid $ACCENT; }

/* ── text surfaces ────────────────────────────────────────────────── */
QTextEdit, QPlainTextEdit {
    background: $BG3; border: none; color: $TEXT;
    selection-background-color: $A_MED; selection-color: $TEXT;
    font-family: '$FONT_MONO'; font-size: 12px; padding: 8px;
}
QTextEdit#output_log, QTextEdit#term_output, QTextEdit#debug_output {
    background: $BG2; font-size: 11px; padding: 10px 12px;
}
QTextEdit#inspector_hex, QTextEdit#hex_text {
    background: #0D1117; font-size: 11px; padding: 10px 12px; color: #C9D6E3;
}

/* ── inputs ───────────────────────────────────────────────────────── */
QLineEdit {
    background: $BG4; border: 1px solid $BORDER; border-radius: $RADIUS_SM;
    color: $TEXT; padding: 6px 10px; min-height: 20px;
    selection-background-color: $A_MED; selection-color: $TEXT; font-size: 12px;
}
QLineEdit:hover { border-color: $BORDER_STRONG; }
QLineEdit:focus { border-color: $ACCENT; background: $BG3; }
QLineEdit:disabled { color: $TEXT3; background: $BG2; }
QLineEdit#command_field {
    background: $BG3; border: 1px solid $BORDER; border-radius: 18px;
    padding: 7px 16px; min-height: 24px; color: $TEXT;
}
QLineEdit#command_field:focus { border-color: $ACCENT; background: $BG4; }
QLineEdit#sidebar_search {
    background: $BG3; border: 1px solid $BORDER; border-radius: $RADIUS_SM;
    padding: 7px 10px; min-height: 22px;
}
QLineEdit#sidebar_search:focus { border-color: $ACCENT; }

/* ── buttons ──────────────────────────────────────────────────────── */
QPushButton {
    background: $BG3; border: 1px solid $BORDER; border-radius: $RADIUS_SM;
    color: $TEXT; padding: 6px 14px; font-size: 12px; min-height: 20px;
}
QPushButton:hover { background: $HOVER; border-color: $BORDER_STRONG; }
QPushButton:pressed { background: $BG2; }
QPushButton:disabled { color: $TEXT3; border-color: $BORDER_SOFT; background: transparent; }

QPushButton#primary_button {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 $ACCENT, stop:1 $ACCENT_2);
    color: #06121B; border: 1px solid $ACCENT_PRESS; border-radius: $RADIUS_SM;
    font-family: '$FONT_DISPLAY'; font-weight: 700; font-size: 12px; padding: 7px 18px;
}
QPushButton#primary_button:hover { background: $ACCENT_HOVER; }
QPushButton#primary_button:pressed { background: $ACCENT_PRESS; }

QPushButton#ghost_button {
    background: transparent; border: 1px solid $BORDER; color: $TEXT2;
    border-radius: $RADIUS_SM; padding: 7px 16px;
}
QPushButton#ghost_button:hover { border-color: $ACCENT; color: $TEXT; background: $A_SOFT; }

QPushButton#danger_button {
    background: rgba(251,113,133,0.10); border: 1px solid rgba(251,113,133,0.35);
    color: $ERROR; border-radius: $RADIUS_SM; padding: 7px 14px; font-weight: 600;
}
QPushButton#danger_button:hover { background: rgba(251,113,133,0.18); color: #FDA4AF; }

QPushButton#toolbar_button {
    background: transparent; border: 1px solid transparent; color: $TEXT2;
    border-radius: $RADIUS_SM; padding: 7px 12px; font-size: 12px;
}
QPushButton#toolbar_button:hover { background: $HOVER; color: $TEXT; border-color: $BORDER; }
QPushButton#toolbar_button:checked { background: $A_SOFT; color: $ACCENT; border-color: $A_MED; }

/* ── form controls ────────────────────────────────────────────────── */
QComboBox {
    background: $BG4; border: 1px solid $BORDER; border-radius: $RADIUS_SM;
    padding: 5px 10px; color: $TEXT; min-height: 20px;
}
QComboBox:hover { border-color: $BORDER_STRONG; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: $BG3; border: 1px solid $BORDER; border-radius: $RADIUS_SM;
    padding: 4px; selection-background-color: $A_MED;
}
QCheckBox { spacing: 8px; color: $TEXT2; }
QCheckBox::indicator {
    width: 16px; height: 16px; border-radius: 4px; border: 1px solid $BORDER; background: $BG4;
}
QCheckBox::indicator:hover { border-color: $ACCENT; }
QCheckBox::indicator:checked { background: $ACCENT; border-color: $ACCENT; }
QSlider::groove:horizontal { height: 4px; background: $BG4; border-radius: 2px; }
QSlider::sub-page:horizontal { background: $ACCENT; border-radius: 2px; }
QSlider::handle:horizontal {
    width: 14px; height: 14px; margin: -6px 0; border-radius: 7px;
    background: $TEXT; border: 3px solid $ACCENT;
}
QProgressBar {
    background: $BG4; border: none; border-radius: 5px; height: 10px;
    text-align: center; color: $TEXT2; font-size: 10px;
}
QProgressBar::chunk {
    border-radius: 5px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 $ACCENT, stop:1 $ACCENT_2);
}
QGroupBox {
    border: 1px solid $BORDER; border-radius: $RADIUS; margin-top: 14px;
    padding: 14px 10px 10px 10px; color: $TEXT2;
}
QGroupBox::title {
    subcontrol-origin: margin; subcontrol-position: top left; left: 10px;
    padding: 0 6px; color: $TEXT3; font-size: ${SIZE_MICRO}px; font-weight: 700; background: $BG;
}

/* ── scrollbars ───────────────────────────────────────────────────── */
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #232D3C; min-height: 32px; border-radius: 4px; }
QScrollBar::handle:vertical:hover { background: #33425A; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: #232D3C; min-width: 32px; border-radius: 4px; }
QScrollBar::handle:horizontal:hover { background: #33425A; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

/* ── splitters ────────────────────────────────────────────────────── */
QSplitter::handle { background: transparent; }
QSplitter::handle:horizontal { width: 6px; }
QSplitter::handle:vertical { height: 6px; }
QSplitter::handle:hover { background: $BORDER; }

/* ── status bar ───────────────────────────────────────────────────── */
QStatusBar {
    background: $BG2; color: $TEXT3; border-top: 1px solid $BORDER_SOFT;
    min-height: 26px; font-size: ${SIZE_SMALL}px;
}
QStatusBar::item { border: none; }
QLabel#status_pill {
    color: $SUCCESS; background: rgba(52,211,153,0.10);
    border: 1px solid rgba(52,211,153,0.28); border-radius: 9px;
    padding: 2px 9px; font-size: ${SIZE_MICRO}px; font-weight: 700;
}
QLabel#status_pill_busy {
    color: $WARNING; background: rgba(251,191,36,0.10);
    border: 1px solid rgba(251,191,36,0.30); border-radius: 9px;
    padding: 2px 9px; font-size: ${SIZE_MICRO}px; font-weight: 700;
}
QLabel#status_pill_error {
    color: $ERROR; background: rgba(248,113,113,0.10);
    border: 1px solid rgba(248,113,113,0.30); border-radius: 9px;
    padding: 2px 9px; font-size: ${SIZE_MICRO}px; font-weight: 700;
}
QLabel#status_text { color: $TEXT3; font-size: ${SIZE_SMALL}px; }
QLabel#status_sep { color: $BORDER; padding: 0 2px; }

/* ── dock / dialogs / tooltips ────────────────────────────────────── */
QDockWidget { background: $BG2; }
QDockWidget::title {
    background: $BG2; color: $TEXT2; padding: 4px 8px; font-size: 11px;
    font-weight: 600; border-bottom: 1px solid $BORDER_SOFT;
}
QDockWidget::close-button, QDockWidget::float-button {
    background: transparent; border: none; padding: 2px; border-radius: 3px;
}
QDockWidget::close-button:hover, QDockWidget::float-button:hover { background: $HOVER; }
QToolTip {
    background: $BG4; color: $TEXT; border: 1px solid $BORDER; border-radius: 6px;
    padding: 5px 8px; font-size: 11px;
}
QMessageBox, QDialog, QFileDialog, QInputDialog { background: $BG2; color: $TEXT; }
QMessageBox QLabel { color: $TEXT; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QProgressDialog { background: $BG2; }
QProgressDialog QLabel { color: $TEXT; }

/* ── breadcrumb bar ───────────────────────────────────────────────── */
QWidget#breadcrumb_bar { background: $BG2; border-bottom: 1px solid $BORDER_SOFT; }
QPushButton#breadcrumb_button {
    background: transparent; border: none; color: $TEXT2; padding: 4px 8px;
    border-radius: 4px; font-size: 11px;
}
QPushButton#breadcrumb_button:hover { background: $HOVER; color: $TEXT; }
QPushButton#breadcrumb_button:last-child { color: $TEXT; font-weight: 600; }
QLabel#breadcrumb_separator { color: $TEXT3; padding: 0 4px; }

/* ── welcome page ─────────────────────────────────────────────────── */
QWidget#welcome_page { background: $BG; }
QLabel#welcome_title { color: $TEXT; font-family: '$FONT_DISPLAY'; font-size: 28px; font-weight: 700; }
QLabel#welcome_subtitle { color: $TEXT2; font-size: 13px; }
QFrame#welcome_band { background: $BG3; border: 1px solid $BORDER; border-radius: $RADIUS_LG; }
QFrame#shortcut_rail { background: $BG2; border: 1px solid $BORDER_SOFT; border-radius: $RADIUS; }
QFrame#stat_card { background: $BG3; border: 1px solid $BORDER; border-radius: $RADIUS; }
QFrame#workflow_card { background: $BG2; border: 1px solid $BORDER_SOFT; border-radius: $RADIUS; }
QFrame#recent_card { background: $BG2; border: 1px solid $BORDER_SOFT; border-radius: $RADIUS; }
QLabel#kbd {
    color: $TEXT2; background: $BG4; border: 1px solid $BORDER; border-radius: 4px;
    padding: 2px 7px; font-family: '$FONT_MONO'; font-size: 10px;
}
QLabel#stat_value { color: $TEXT; font-family: '$FONT_DISPLAY'; font-size: 20px; font-weight: 700; }
QLabel#stat_label { color: $TEXT3; font-size: 10px; font-weight: 700; }
QLabel#hero_eyebrow { color: $ACCENT; font-family: '$FONT_DISPLAY'; font-size: 10px; font-weight: 700; }
QLabel#hero_title { color: $TEXT; font-family: '$FONT_DISPLAY'; font-size: 24px; font-weight: 700; }
QLabel#hero_sub { color: $TEXT2; font-size: 12px; }
QLabel#step_num {
    color: #06121B; background: $ACCENT; border-radius: 11px;
    font-family: '$FONT_DISPLAY'; font-size: 11px; font-weight: 800;
    min-width: 22px; max-width: 22px; min-height: 22px; max-height: 22px;
}
QLabel#step_title { color: $TEXT; font-size: 12px; font-weight: 700; }
QLabel#step_hint { color: $TEXT3; font-size: 11px; }
QLabel#recent_item { color: $TEXT2; font-size: 12px; padding: 6px 8px; border-radius: 5px; }
QLabel#recent_item:hover { background: $W_SOFT; color: $TEXT; }
QLabel#format_chip {
    color: $TEXT2; background: $BG3; border: 1px solid $BORDER; border-radius: 9px;
    padding: 2px 8px; font-size: 10px; font-family: '$FONT_MONO';
}

/* ── empty states ─────────────────────────────────────────────────── */
QLabel#pool_empty, QLabel#tree_empty, QLabel#inspector_empty {
    color: $TEXT3; font-size: 12px; background: transparent; padding: 18px;
}
QLabel#empty_title { color: $TEXT2; font-size: 13px; font-weight: 700; background: transparent; }
QLabel#empty_sub { color: $TEXT3; font-size: 11px; background: transparent; }
QLabel#empty_icon { color: $TEXT_FAINT; font-size: 36px; background: transparent; }
QFrame#bottom_header { background: $BG2; border: none; border-top: 1px solid $BORDER_SOFT; }
QLabel#empty_state { color: $TEXT3; font-size: 13px; padding: 32px; }
QLabel#empty_state_icon { color: $TEXT3; font-size: 48px; }

/* command palette (Ctrl+K) */
QDialog#command_palette { background: transparent; }
QFrame#palette_frame {
    background: $BG2; border: 1px solid $BORDER_STRONG; border-radius: $RADIUS_LG;
}
QLineEdit#palette_input {
    background: $BG4; color: $TEXT; border: 1px solid $BORDER; border-radius: $RADIUS;
    padding: 10px 12px; font-size: 13px; font-family: '$FONT_UI';
}
QLineEdit#palette_input:focus { border: 1px solid $ACCENT; }
QListWidget#palette_list {
    background: transparent; border: none; color: $TEXT2; font-size: 12px;
    outline: none;
}
QListWidget#palette_list::item { padding: 9px 10px; border-radius: 6px; }
QListWidget#palette_list::item:selected {
    background: $SELECTION; color: $TEXT; border: 1px solid $SELECTION_BORDER;
}
QLabel#palette_empty { color: $TEXT3; font-size: 12px; padding: 24px; }

/* inspector file card */
QFrame#file_card { background: $BG3; border: 1px solid $BORDER; border-radius: $RADIUS; }
QLabel#file_card_name { color: $TEXT; font-size: 13px; font-weight: 700; font-family: '$FONT_MONO'; }
QLabel#file_card_path { color: $TEXT3; font-size: 10px; font-family: '$FONT_MONO'; }
QLabel#prop_key { color: $TEXT3; font-size: 11px; font-family: '$FONT_MONO'; }
QLabel#prop_val { color: $TEXT; font-size: 11px; font-family: '$FONT_MONO'; }
""")


def stylesheet() -> str:
    return _QSS.substitute(
        BG=BG, BG2=BG2, BG3=BG3, BG4=BG4, BG5=BG5,
        BORDER=BORDER, BORDER_SOFT=BORDER_SOFT, BORDER_STRONG=BORDER_STRONG, HOVER=HOVER,
        TEXT=TEXT, TEXT2=TEXT2, TEXT3=TEXT3, TEXT_FAINT=TEXT_FAINT,
        ACCENT=ACCENT, ACCENT_HOVER=ACCENT_HOVER, ACCENT_PRESS=ACCENT_PRESS,
        ACCENT_2=ACCENT_2, ACCENT_3=ACCENT_3,
        SUCCESS=SUCCESS, WARNING=WARNING, ERROR=ERROR, INFO=INFO,
        SELECTION=SELECTION, SELECTION_BORDER=SELECTION_BORDER,
        A_SOFT=A_SOFT, A_MED=A_MED, A_GLOW=A_GLOW, W_SOFT=W_SOFT, W_MED=W_MED,
        G_TINT=G_TINT,
        RADIUS=RADIUS, RADIUS_SM=RADIUS_SM, RADIUS_LG=RADIUS_LG,
        FONT_UI=FONT_UI, FONT_DISPLAY=FONT_DISPLAY, FONT_MONO=FONT_MONO,
        SIZE_MICRO=SIZE_MICRO, SIZE_SMALL=SIZE_SMALL, SIZE_BODY=SIZE_BODY,
    )


def palette(app) -> None:
    """Match Qt's native palette to the sheet so dialogs/drag feedback agree."""
    from PySide6.QtGui import QColor, QPalette

    p = QPalette()
    p.setColor(QPalette.Window, QColor(BG))
    p.setColor(QPalette.WindowText, QColor(TEXT))
    p.setColor(QPalette.Base, QColor(BG3))
    p.setColor(QPalette.AlternateBase, QColor(BG2))
    p.setColor(QPalette.Text, QColor(TEXT))
    p.setColor(QPalette.Button, QColor(BG3))
    p.setColor(QPalette.ButtonText, QColor(TEXT))
    p.setColor(QPalette.Highlight, QColor(ACCENT))
    p.setColor(QPalette.HighlightedText, QColor("#04131C"))
    p.setColor(QPalette.ToolTipBase, QColor(BG4))
    p.setColor(QPalette.ToolTipText, QColor(TEXT))
    p.setColor(QPalette.PlaceholderText, QColor(TEXT3))
    p.setColor(QPalette.Disabled, QPalette.Text, QColor(TEXT3))
    p.setColor(QPalette.Disabled, QPalette.ButtonText, QColor(TEXT3))
    app.setPalette(p)
