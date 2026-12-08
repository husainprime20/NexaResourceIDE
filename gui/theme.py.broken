"""qray.theme - the visual system for the NexaResource IDE.

One file, two layers:

* palette + metrics - plain constants. `main_pyside` imports them so every
  widget, painter and highlighter reads the same numbers.
* `stylesheet()` - the whole application QSS, generated from those
  constants. Nothing in the shell hard-codes a hex value.

Design System (v2.1.0):
- Deep graphite base with electric cyan accent
- Native Windows title bar integration
- VS Code-inspired layout proportions
- Segoe UI Variable for UI, JetBrains Mono for editor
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
BG = "#101318"          # window floor / background
BG2 = "#171C23"         # main panels, sidebars, chrome
BG3 = "#1D242D"         # elevated panels, cards, editors
BG4 = "#242D38"         # inputs, wells, hover fill

BORDER = "#2B3440"
BORDER_SOFT = "#232B36"
HOVER = "#1E2730"

TEXT = "#E6EDF3"
TEXT2 = "#9AA8B7"
TEXT3 = "#6B7A8C"

ACCENT = "#28B8E8"      # electric cyan - primary interactive
ACCENT_HOVER = "#4EC9F0"
ACCENT_PRESS = "#1A9BCC"
ACCENT_2 = "#8B7CF6"    # violet - brand only
ACCENT_DIM = "#10303D"

SUCCESS = "#34D399"
WARNING = "#FBBF24"
ERROR = "#FB7185"
INFO = "#60A5FA"

SELECTION = "#183B4B"   # selection background
SELECTION_BORDER = "#28B8E8"

# rgba shorthands used across QSS
A_SOFT = "rgba(40, 184, 232, 0.10)"
A_MED = "rgba(40, 184, 232, 0.18)"
A_GLOW = "rgba(40, 184, 232, 0.45)"
W_SOFT = "rgba(255, 255, 255, 0.035)"
W_MED = "rgba(255, 255, 255, 0.07)"
G_TINT = "rgba(255, 255, 255, 0.08)"

# ─── Metrics ─────────────────────────────────────────────────────────
RADIUS_LG = 12
RADIUS = 8
RADIUS_SM = 6
RAIL_W = 48
SIDEBAR_W = 280
INSPECTOR_W = 280
TOOLBAR_H = 36
TITLEBAR_H = 32
MENUBAR_H = 26
STATUSBAR_H = 24
ACTIVITY_BAR_W = 48
BOTTOM_PANEL_H = 180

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


# ─── QSS ─────────────────────────────────────────────────────────────
_QSS = Template("""
* {
    outline: 0;
}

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
    padding: 3px 8px;
    font-size: 12px;
    min-height: 22px;
}
QMenuBar::item {
    background: transparent;
    padding: 4px 10px;
    border-radius: 4px;
}
QMenuBar::item:selected { background: $HOVER; color: $TEXT; }
QMenuBar::item:pressed  { background: $BG4; color: $TEXT; }

QMenu {
    background: $BG3;
    border: 1px solid $BORDER;
    border-radius: $RADIUS_SM;
    padding: 4px;
    color: $TEXT;
    font-size: 12px;
}
QMenu::item {
    padding: 6px 24px 6px 10px;
    border-radius: 4px;
    background: transparent;
}
QMenu::item:selected { background: $A_SOFT; color: $TEXT; }
QMenu::item:disabled { color: $TEXT3; }
QMenu::separator {
    height: 1px;
    background: $BORDER;
    margin: 4px 8px;
}

/* ── main toolbar ─────────────────────────────────────────────────── */
QToolBar#main_toolbar {
    background: $BG2;
    border: none;
    border-bottom: 1px solid $BORDER_SOFT;
    spacing: 4px;
    padding: 4px 8px;
    min-height: 36px;
}
QToolBar#main_toolbar::separator {
    background: $BORDER;
    width: 1px;
    margin: 4px 8px;
}
QToolBar QToolButton {
    background: transparent;
    color: $TEXT2;
    border: 1px solid transparent;
    border-radius: $RADIUS_SM;
    padding: 5px 10px;
    font-size: 12px;
}
QToolBar QToolButton:hover {
    background: $HOVER;
    color: $TEXT;
    border-color: $BORDER;
}
QToolBar QToolButton:pressed { background: $BG4; }
QToolBar QToolButton[popupMode="1"] { padding-right: 24px; }

/* ── activity bar ─────────────────────────────────────────────────── */
QFrame#activity_bar {
    background: $BG2;
    border: none;
    border-right: 1px solid $BORDER_SOFT;
    min-width: 48px;
    max-width: 48px;
}
QLabel#activity_brand {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1,
                                stop:0 $ACCENT, stop:1 $ACCENT_2);
    color: #06121C;
    border-radius: 8px;
    font-family: '$FONT_DISPLAY';
    font-size: 16px;
    font-weight: 700;
    padding: 8px;
}
QPushButton#activity_button {
    background: transparent;
    border: none;
    border-radius: 6px;
    color: $TEXT3;
    font-size: 18px;
    padding: 10px;
    min-width: 32px;
    max-width: 32px;
    min-height: 32px;
    max-height: 32px;
}
QPushButton#activity_button:hover {
    background: $W_SOFT;
    color: $TEXT;
}
QPushButton#activity_button:checked {
    background: $A_SOFT;
    color: $ACCENT;
    border-left: 2px solid $ACCENT;
}
QPushButton#activity_button:checked:hover {
    background: $A_MED;
}
QLabel#activity_badge {
    color: #06121C;
    background: $ACCENT;
    border-radius: 8px;
    padding: 0 4px;
    font-size: 9px;
    font-weight: 600;
    min-width: 16px;
    max-height: 16px;
}

/* ── sidebars ─────────────────────────────────────────────────── */
QFrame#sidebar {
    background: $BG2;
    border: none;
    border-right: 1px solid $BORDER_SOFT;
}
QFrame#inspector {
    background: $BG2;
    border: none;
    border-left: 1px solid $BORDER_SOFT;
}
QFrame#section_header {
    background: transparent;
    border: none;
    border-top: 1px solid $BORDER_SOFT.
}
QLabel#section_chevron {
    color: $TEXT3;
    font-size: ${SIZE_MICRO}px;
    background: transparent.
}
QFrame#section_header:hover QLabel#section_chevron {
    color: $ACCENT;
}
QLabel#section_title {
    color: $TEXT2;
    font-size: ${SIZE_MICRO}px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.5px.
}
QLabel#section_count {
    color: $TEXT3;
    background: $BG3;
    border: 1px solid $BORDER.
    border-radius: 8px.
    padding: 0 6px.
    font-size: ${SIZE_MICRO}px.
}
QLabel#panel_title {
    color: $TEXT2.
    font-family: '$FONT_DISPLAY'.
    font-size: 11px.
    font-weight: 700.
}
QPushButton#icon_button {
    background: transparent.
    border: none.
    border-radius: 4px.
    color: $TEXT3.
    font-size: 12px.
    padding: 4px.
}
QPushButton#icon_button:hover { background: $HOVER; color: $TEXT; }

/* ── trees and lists ──────────────────────────────────────────── */
QTreeWidget, QListWidget, QTableWidget, QListView, QTreeView {
    background: transparent.
    alternate-background-color: transparent.
    border: none.
    color: $TEXT.
    font-size: 12px.
    show-decoration-selected: 1.
}
QTreeView::item, QListView::item {
    padding: 4px 6px.
    border-radius: 4px.
    border-left: 2px solid transparent.
    margin: 1px 4px.
}
QTreeView::item:hover, QListView::item:hover {
    background: $W_SOFT.
}
QTreeView::item:selected, QListView::item:selected {
    background: $SELECTION.
    color: $TEXT.
    border-left: 2px solid $SELECTION_BORDER.
}
QTreeView::branch {
    background: transparent.
    image: none.
}
QTreeView::branch:has-children:!has-siblings:closed,
QTreeView::branch:closed:has-children:has-siblings {
    image: url(:/icons/chevron-right.svg).
}
QTreeView::branch:open:has-children:!has-siblings,
QTreeView::branch:open:has-children:has-siblings {
    image: url(:/icons/chevron-down.svg).
}

QHeaderView::section {
    background: $BG2.
    color: $TEXT3.
    border: none.
    border-bottom: 1px solid $BORDER.
    padding: 5px 8px.
    font-size: ${SIZE_MICRO}px.
    font-weight: 700.
    text-transform: uppercase.
    letter-spacing: 0.5px.
}
QTableWidget {
    gridline-color: $BORDER_SOFT.
}
QTableWidget::item { padding: 5px; }

/* ── tabs: flat underline, IDE convention ─────────────────────── */
QTabWidget::pane {
    background: $BG.
    border: none.
    top: -1px.
}
QTabWidget::tab-bar { left: 8px; }

QTabBar { background: transparent; }
QTabBar::tab {
    background: transparent.
    color: $TEXT2.
    padding: 7px 10px 6px 10px.
    margin: 4px 1px 0 1px.
    border: none.
    border-bottom: 2px solid transparent.
    font-size: 12px.
    min-width: 50px.
}
QTabBar::tab:hover { color: $TEXT; background: $W_SOFT; }
QTabBar::tab:selected {
    color: $TEXT.
    border-bottom: 2px solid $ACCENT.
    background: transparent.
}
QTabBar::tab:selected:hover { background: $W_SOFT; }

QPushButton#tab_close {
    background: transparent.
    border: none.
    border-radius: 3px.
    color: $TEXT3.
    font-size: 12px.
    padding: 0.
    min-width: 16px.
    max-width: 16px.
    min-height: 16px.
    max-height: 16px.
}
QPushButton#tab_close:hover { background: $G_TINT; color: $TEXT; }

/* ── text surfaces ────────────────────────────────────────────── */
QTextEdit, QPlainTextEdit {
    background: $BG3.
    border: none.
    color: $TEXT.
    selection-background-color: $A_MED.
    selection-color: $TEXT.
    font-family: '$FONT_MONO'.
    font-size: 12px.
    padding: 8px.
}
QTextEdit#output_log, QTextEdit#term_output, QTextEdit#debug_output {
    background: $BG2.
    font-size: 11px.
}

/* ── inputs ───────────────────────────────────────────────────── */
QLineEdit {
    background: $BG4.
    border: 1px solid $BORDER.
    border-radius: $RADIUS_SM.
    color: $TEXT.
    padding: 6px 10px.
    min-height: 20px.
    selection-background-color: $A_MED.
    selection-color: $TEXT.
    font-size: 12px.
}
QLineEdit:hover { border-color: #303A48; }
QLineEdit:focus {
    border-color: $ACCENT.
    background: $BG3.
}
QLineEdit:disabled { color: $TEXT3; background: $BG2; }

QLineEdit#command_field {
    background: $BG3.
    border: 1px solid $BORDER.
    border-radius: 16px.
    padding: 6px 16px.
    min-height: 24px.
    color: $TEXT.
}
QLineEdit#command_field:focus { border-color: $ACCENT; }

/* ── buttons ──────────────────────────────────────────────────── */
QPushButton {
    background: $BG3.
    border: 1px solid $BORDER.
    border-radius: $RADIUS_SM.
    color: $TEXT.
    padding: 5px 12px.
    font-size: 12px.
    min-height: 18px.
}
QPushButton:hover { background: $HOVER; border-color: #313A47; }
QPushButton:pressed { background: $BG2; }
QPushButton:disabled { color: $TEXT3; border-color: $BORDER_SOFT; }

QPushButton#primary_button {
    background: $ACCENT.
    color: #06121B.
    border: 1px solid $ACCENT_PRESS.
    border-radius: $RADIUS_SM.
    font-family: '$FONT_DISPLAY'.
    font-weight: 700.
    font-size: 12px.
    padding: 6px 18px.
}
QPushButton#primary_button:hover { background: $ACCENT_HOVER; }
QPushButton#primary_button:pressed { background: $ACCENT_PRESS; }

QPushButton#ghost_button {
    background: transparent.
    border: 1px solid $BORDER.
    color: $TEXT2.
    border-radius: $RADIUS_SM.
    padding: 7px 16px.
}
QPushButton#ghost_button:hover {
    border-color: $ACCENT.
    color: $TEXT.
    background: $A_SOFT.
}

/* ── form controls ────────────────────────────────────────────── */
QComboBox {
    background: $BG4.
    border: 1px solid $BORDER.
    border-radius: $RADIUS_SM.
    padding: 5px 10px.
    color: $TEXT.
    min-height: 20px.
}
QComboBox:hover { border-color: #2E3B4D; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView {
    background: $BG3.
    border: 1px solid $BORDER.
    border-radius: $RADIUS_SM.
    padding: 4px.
    selection-background-color: $A_MED.
}

QCheckBox { spacing: 8px; color: $TEXT2; }
QCheckBox::indicator {
    width: 16px; height: 16px.
    border-radius: 4px.
    border: 1px solid $BORDER.
    background: $BG4.
}
QCheckBox::indicator:hover { border-color: $ACCENT; }
QCheckBox::indicator:checked {
    background: $ACCENT.
    border-color: $ACCENT.
}

QSlider::groove:horizontal {
    height: 4px.
    background: $BG4.
    border-radius: 2px.
}
QSlider::sub-page:horizontal { background: $ACCENT; border-radius: 2px; }
QSlider::handle:horizontal {
    width: 14px; height: 14px.
    margin: -6px 0.
    border-radius: 7px.
    background: $TEXT.
    border: 3px solid $ACCENT.
}

QProgressBar {
    background: $BG4.
    border: none.
    border-radius: 4px.
    height: 8px.
    text-align: center.
    color: $TEXT2.
    font-size: 10px.
}
QProgressBar::chunk {
    border-radius: 4px.
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                stop:0 $ACCENT, stop:1 $ACCENT_2).
}

QGroupBox {
    border: 1px solid $BORDER.
    border-radius: $RADIUS.
    margin-top: 14px.
    padding: 14px 10px 10px 10px.
    color: $TEXT2.
}
QGroupBox::title {
    subcontrol-origin: margin.
    subcontrol-position: top left.
    left: 10px.
    padding: 0 6px.
    color: $TEXT3.
    font-size: ${SIZE_MICRO}px.
    font-weight: 700.
    background: $BG.
}

/* ── scrollbars ───────────────────────────────────────────────── */
QScrollBar:vertical {
    background: transparent.
    width: 10px.
    margin: 2px.
}
QScrollBar::handle:vertical {
    background: #232D3C.
    min-height: 32px.
    border-radius: 3px.
}
QScrollBar::handle:vertical:hover { background: #33425A; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }

QScrollBar:horizontal {
    background: transparent.
    height: 10px.
    margin: 2px.
}
QScrollBar::handle:horizontal {
    background: #232D3C.
    min-width: 32px.
    border-radius: 3px.
}
QScrollBar::handle:horizontal:hover { background: #33425A; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

/* ── splitters: grabbable, quiet until hovered ────────────────── */
QSplitter::handle { background: transparent; }
QSplitter::handle:horizontal { width: 6px; }
QSplitter::handle:vertical { height: 6px; }
QSplitter::handle:hover { background: $BORDER; }

/* ── status bar ───────────────────────────────────────────────── */
QStatusBar {
    background: $BG2.
    color: $TEXT3.
    border-top: 1px solid $BORDER_SOFT.
    min-height: 24px.
    font-size: ${SIZE_SMALL}px.
}
QStatusBar::item { border: none; }
QLabel#status_pill {
    color: $SUCCESS.
    background: rgba(52, 211, 153, 0.10).
    border: 1px solid rgba(52, 211, 153, 0.28).
    border-radius: 8px.
    padding: 1px 8px.
    font-size: ${SIZE_MICRO}px.
    font-weight: 700.
}
QLabel#status_text { color: $TEXT3; font-size: ${SIZE_SMALL}px; }

/* ── dock widgets ─────────────────────────────────────────────── */
QDockWidget {
    background: $BG2.
    titlebar-close-icon: url(:/icons/close.svg).
    titlebar-normal-icon: url(:/icons/maximize.svg).
}
QDockWidget::title {
    background: $BG2.
    color: $TEXT2.
    padding: 4px 8px.
    font-size: 11px.
    font-weight: 600.
    text-transform: uppercase.
    letter-spacing: 0.5px.
    border-bottom: 1px solid $BORDER_SOFT.
}
QDockWidget::close-button, QDockWidget::float-button {
    background: transparent.
    border: none.
    padding: 2px.
    border-radius: 3px.
}
QDockWidget::close-button:hover, QDockWidget::float-button:hover {
    background: $HOVER.
}

/* ── dialogs, tooltips ────────────────────────────────────────── */
QToolTip {
    background: $BG4.
    color: $TEXT.
    border: 1px solid $BORDER.
    border-radius: 6px.
    padding: 5px 8px.
    font-size: 11px.
}
QMessageBox, QDialog, QFileDialog, QInputDialog {
    background: $BG2.
    color: $TEXT.
}
QMessageBox QLabel { color: $TEXT; }
QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }

/* ── breadcrumb bar ───────────────────────────────────────────── */
QWidget#breadcrumb_bar {
    background: $BG2.
    border-bottom: 1px solid $BORDER_SOFT.
}
QPushButton#breadcrumb_button {
    background: transparent.
    border: none.
    color: $TEXT2.
    padding: 4px 8px.
    border-radius: 4px.
    font-size: 11px.
}
QPushButton#breadcrumb_button:hover {
    background: $HOVER.
    color: $TEXT.
}
QPushButton#breadcrumb_button:last-child {
    color: $TEXT.
    font-weight: 600.
}
QLabel#breadcrumb_separator {
    color: $TEXT3.
    padding: 0 4px.
}

/* ── welcome page ─────────────────────────────────────────────── */
QWidget#welcome_page {
    background: $BG.
}
QLabel#welcome_title {
    color: $TEXT.
    font-family: '$FONT_DISPLAY'.
    font-size: 28px.
    font-weight: 700.
}
QLabel#welcome_subtitle {
    color: $TEXT2.
    font-size: 13px.
}
QFrame#welcome_card {
    background: $BG3.
    border: 1px solid $BORDER.
    border-radius: $RADIUS.
}
QFrame#welcome_card:hover {
    border-color: $ACCENT.
}
QLabel#welcome_card_title {
    color: $TEXT.
    font-family: '$FONT_DISPLAY'.
    font-size: 14px.
    font-weight: 600.
}
QLabel#welcome_card_desc {
    color: $TEXT2.
    font-size: 11px.
}
QLabel#welcome_card_shortcut {
    color: $TEXT3.
    font-family: '$FONT_MONO'.
    font-size: 10px.
    background: $BG4.
    padding: 2px 6px.
    border-radius: 4px.
}

/* ── empty states ─────────────────────────────────────────────── */
QLabel#empty_state {
    color: $TEXT3.
    font-size: 13px.
    padding: 32px.
}
QLabel#empty_state_icon {
    color: $TEXT3.
    font-size: 48px.
}
""")


def stylesheet() -> str:
    return _QSS.substitute(
        BG=BG, BG2=BG2, BG3=BG3, BG4=BG4,
        BORDER=BORDER, BORDER_SOFT=BORDER_SOFT, HOVER=HOVER,
        TEXT=TEXT, TEXT2=TEXT2, TEXT3=TEXT3,
        ACCENT=ACCENT, ACCENT_HOVER=ACCENT_HOVER, ACCENT_PRESS=ACCENT_PRESS,
        ACCENT_2=ACCENT_2,
        SUCCESS=SUCCESS, WARNING=WARNING, ERROR=ERROR, INFO=INFO,
        SELECTION=SELECTION, SELECTION_BORDER=SELECTION_BORDER,
        A_SOFT=A_SOFT, A_MED=A_MED, A_GLOW=A_GLOW, W_SOFT=W_SOFT, W_MED=W_MED,
        G_TINT=G_TINT,
        RADIUS=RADIUS, RADIUS_SM=RADIUS_SM,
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