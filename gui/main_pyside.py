import sys
import os
import math

# Ensure we're using the venv's PySide6 AND project root is in path
# Must happen BEFORE any local imports
project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(project_root, 'venv', 'Lib', 'site-packages'))
sys.path.insert(0, project_root)

import traceback
import pefile
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QSplitter, QTreeWidget, QTreeWidgetItem, QTextEdit,
    QVBoxLayout, QWidget, QFileDialog, QLabel, QStatusBar, QMessageBox, QMenu,
    QTabWidget, QGroupBox, QFormLayout, QLineEdit, QPushButton, QHBoxLayout,
    QListWidget, QListWidgetItem, QSlider, QProgressBar, QCheckBox, QComboBox,
    QFrame, QScrollArea, QSizePolicy, QGraphicsOpacityEffect, QToolBar,
    QMenuBar, QTableWidget, QTableWidgetItem, QHeaderView,
    QStackedWidget, QProgressDialog, QInputDialog, QColorDialog, QFontDialog,
    QSplitterHandle, QScrollBar, QStyle, QStyleOption, QAbstractItemView, QTabBar
)
from PySide6.QtCore import (
    Qt, QSize, QTimer, QUrl, QSettings, Signal, QPropertyAnimation, QEasingCurve,
    QEvent, QMargins, QRect, QRectF, QPointF, Property, QThread, QObject,
    QThreadPool, QRunnable, QByteArray
)
from PySide6.QtGui import (
    QAction, QIcon, QColor, QPalette, QFont, QTextCursor, QCursor, QPainter, QBrush,
    QTextCharFormat, QSyntaxHighlighter, QTextDocument, QFontMetrics, QPixmap,
    QKeySequence, QTextBlock, QPen, QLinearGradient, QRadialGradient,
    QFontDatabase, QPainterPath
)

from core.binary import find_qres_in_pe
from core.qt_resources import scan_resources, read_file, extract_pool_resources, files_in_pool

try:
    from gui import theme as ui
except ImportError:  # running with gui/ itself on sys.path
    import theme as ui

# ─── Application Constants ───────────────────────────────────────────
# All visual values live in gui/theme.py. These aliases keep the rest of
# the file (and any external skin) reading the same names as before.

APP_NAME = "NexaResource IDE"
APP_VERSION = "2.1.0"

COLOR_BG_MAIN = ui.BG
COLOR_BG_SECONDARY = ui.BG2
COLOR_BG_ELEVATED = ui.BG3
COLOR_BORDER = ui.BORDER
COLOR_TEXT_PRIMARY = ui.TEXT
COLOR_TEXT_SECONDARY = ui.TEXT2
COLOR_TEXT_MUTED = ui.TEXT3
COLOR_ACCENT = ui.ACCENT
COLOR_ACCENT_HOVER = ui.ACCENT_HOVER
COLOR_ACCENT_2 = ui.ACCENT_2
COLOR_HOVER = ui.HOVER
COLOR_SELECTION = ui.A_SOFT
COLOR_SUCCESS = ui.SUCCESS
COLOR_WARNING = ui.WARNING
COLOR_ERROR = ui.ERROR
COLOR_INFO = ui.INFO

FONT_INTERFACE = ui.FONT_UI
FONT_HEADINGS = ui.FONT_DISPLAY
FONT_CODE = ui.FONT_MONO

# ─── Worker Thread System for Backend Processing ──────────────────────

class WorkerSignals(QObject):
    """Signals for worker thread communication"""
    finished = Signal(object)
    error = Signal(str)
    progress = Signal(int, str)
    result = Signal(object)

class ScanWorker(QRunnable):
    """Worker for scanning Qt resources in background"""
    def __init__(self, file_path):
        super().__init__()
        self.file_path = file_path
        self.signals = WorkerSignals()

    def run(self):
        try:
            self.signals.progress.emit(10, "Opening binary...")
            import pefile
            pe = pefile.PE(self.file_path)

            self.signals.progress.emit(30, "Reading binary data...")
            with open(self.file_path, "rb") as f:
                data = f.read()

            self.signals.progress.emit(50, "Scanning for Qt resource pools...")
            pools = scan_resources(self.file_path)

            self.signals.progress.emit(80, "Processing pool metadata...")
            for pool in pools:
                files = pool.get('files', [])
                pool['file_count'] = len(files)
                pool['total_size'] = sum(f.get('size', 0) for f in files)

            self.signals.progress.emit(100, "Scan complete")
            self.signals.finished.emit({
                'pe': pe,
                'data': data,
                'pools': pools,
                'file_path': self.file_path
            })
        except Exception as e:
            self.signals.error.emit(traceback.format_exc())

class ReadWorker(QRunnable):
    """Worker for reading resource data in background"""
    def __init__(self, data, file_info):
        super().__init__()
        self.data = data
        self.file_info = file_info
        self.signals = WorkerSignals()

    def run(self):
        try:
            self.signals.progress.emit(30, "Reading resource data...")
            raw_data = read_file(self.data, self.file_info)
            self.signals.progress.emit(100, "Done")
            self.signals.finished.emit(raw_data)
        except Exception as e:
            self.signals.error.emit(str(e))

# ─── Syntax Highlighter for QML/QSS/Code ─────────────────────────────

class CodeHighlighter(QSyntaxHighlighter):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.highlighting_rules = []

        # QML Keywords
        keyword_format = QTextCharFormat()
        keyword_format.setForeground(QColor("#7FB4FF"))
        keyword_format.setFontWeight(QFont.Bold)
        keywords = ["import", "function", "var", "property", "readonly", "signal", "if", "else", "return", "true", "false", "null", "for", "while", "in", "new", "delete", "this"]
        for word in keywords:
            self.highlighting_rules.append((rf"\b{word}\b", keyword_format))

        # QML Types / Components
        type_format = QTextCharFormat()
        type_format.setForeground(QColor(COLOR_ACCENT))
        type_format.setFontWeight(QFont.DemiBold)
        types = ["Rectangle", "Item", "Text", "Image", "MouseArea", "ListView", "Column", "Row", "Grid", "ScrollBar", "Component", "ListModel", "ListElement", "Timer", "Switch", "Slider", "TextField", "TextArea", "Button", "CheckBox", "RadioButton", "ComboBox", "Frame", "Pane", "ToolTip", "Popup", "Dialog", "ApplicationWindow", "Window", "Page", "StackView", "SwipeView", "TabBar", "ToolBar", "StatusBar", "Menu", "MenuBar", "Action", "FolderListModel", "XmlListModel", "VisualModel", "VisualDataModel"]
        for t in types:
            self.highlighting_rules.append((rf"\b{t}\b", type_format))

        # Properties
        prop_format = QTextCharFormat()
        prop_format.setForeground(QColor("#9CDCFE"))
        self.highlighting_rules.append((r"\b[a-z][A-Za-z0-9_]*(?=\s*:)", prop_format))

        # Strings
        string_format = QTextCharFormat()
        string_format.setForeground(QColor("#CE9178"))
        self.highlighting_rules.append((r'"[^"]*"', string_format))
        self.highlighting_rules.append((r"'[^']*'", string_format))

        # Numbers
        number_format = QTextCharFormat()
        number_format.setForeground(QColor("#D19A66"))
        self.highlighting_rules.append((r"\b\d+(\.\d+)?\b", number_format))

        # Comments
        comment_format = QTextCharFormat()
        comment_format.setForeground(QColor("#6A9955"))
        self.highlighting_rules.append((r"//[^\n]*", comment_format))
        self.highlighting_rules.append((r"/\*.*\*/", comment_format))

        # Function calls
        func_format = QTextCharFormat()
        func_format.setForeground(QColor("#C586C0"))
        self.highlighting_rules.append((r"\b[a-zA-Z_][a-zA-Z0-9_]*(?=\s*\()", func_format))

    def highlightBlock(self, text):
        import re
        for pattern, fmt in self.highlighting_rules:
            for match in re.finditer(pattern, text):
                self.setFormat(match.start(), match.end() - match.start(), fmt)

# ─── Editor with Line Numbers ────────────────────────────────────────

class LineNumberArea(QWidget):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.line_number_area_width(), 0)

    def paintEvent(self, event):
        self.editor.lineNumberAreaPaintEvent(event)

class QMLEditor(QTextEdit):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.line_number_area = LineNumberArea(self)
        self.document().blockCountChanged.connect(self.update_line_number_area_width)
        self.verticalScrollBar().valueChanged.connect(self.update_line_number_area)
        self.textChanged.connect(self.update_line_number_area)
        self.cursorPositionChanged.connect(self.update_line_number_area)
        self.update_line_number_area_width(0)

    def line_number_area_width(self):
        digits = 1
        max_value = max(1, self.document().blockCount())
        while max_value >= 10:
            max_value //= 10
            digits += 1
        space = 20 + self.fontMetrics().horizontalAdvance('9') * digits
        return space

    def update_line_number_area_width(self, _):
        self.setViewportMargins(self.line_number_area_width(), 0, 0, 0)

    def update_line_number_area(self):
        self.line_number_area.update()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        cr = self.contentsRect()
        self.line_number_area.setGeometry(QRect(cr.left(), cr.top(), self.line_number_area_width(), cr.height()))

    def lineNumberAreaPaintEvent(self, event):
        painter = QPainter(self.line_number_area)
        painter.fillRect(event.rect(), QColor(COLOR_BG_MAIN))

        block = self.document().begin()
        block_number = block.blockNumber()
        top = int(self.document().documentLayout().blockBoundingRect(block).translated(0, -self.verticalScrollBar().value()).top())
        bottom = top + int(self.document().documentLayout().blockBoundingRect(block).height())

        while block.isValid() and top <= event.rect().bottom():
            if block.isVisible() and bottom >= event.rect().top():
                number = str(block_number + 1)
                painter.setPen(QColor(COLOR_TEXT_SECONDARY))
                painter.setFont(self.font())
                painter.drawText(0, top, self.line_number_area.width() - 5, self.fontMetrics().height(), Qt.AlignRight, number)

            block = block.next()
            top = bottom
            bottom = top + int(self.document().documentLayout().blockBoundingRect(block).height())
            block_number += 1

# ─── Custom Widgets ──────────────────────────────────────────────────

class ActivityButton(QPushButton):
    """Rail button. Glyphs are painted, not typed: no font fallback roulette."""

    def __init__(self, icon, parent=None):
        super().__init__(parent)
        self.icon_name = icon
        self.setObjectName("rail_button")
        self.setFixedSize(38, 38)
        self.setCheckable(True)
        self.setFlat(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)

    def enterEvent(self, event):
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)  # QSS: rail fill, hover, checked tint
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        if self.isChecked():
            color = QColor(COLOR_ACCENT)
        elif self.underMouse():
            color = QColor(COLOR_TEXT_PRIMARY)
        else:
            color = QColor(COLOR_TEXT_MUTED)

        pen = QPen(color, 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)

        cx, cy = self.width() / 2.0, self.height() / 2.0
        name = self.icon_name

        if name == "explorer":
            p.drawRoundedRect(QRectF(cx - 7, cy - 7, 11, 13), 2.5, 2.5)
            p.drawRoundedRect(QRectF(cx - 3, cy - 9, 10, 13), 2.5, 2.5)
        elif name == "search":
            p.drawEllipse(QPointF(cx - 1.5, cy - 1.5), 5.0, 5.0)
            p.drawLine(QPointF(cx + 2.5, cy + 2.5), QPointF(cx + 7, cy + 7))
        elif name == "branch":
            p.drawEllipse(QPointF(cx - 5, cy - 6), 2.2, 2.2)
            p.drawEllipse(QPointF(cx - 5, cy + 6), 2.2, 2.2)
            p.drawEllipse(QPointF(cx + 5, cy - 6), 2.2, 2.2)
            p.drawLine(QPointF(cx - 5, cy - 4), QPointF(cx - 5, cy + 4))
            p.drawLine(QPointF(cx + 5, cy - 4), QPointF(cx + 5, cy - 2))
            p.drawLine(QPointF(cx - 5, cy - 1), QPointF(cx + 5, cy - 2))
        elif name == "play":
            path = QPainterPath()
            path.moveTo(cx - 3.0, cy - 6.5)
            path.lineTo(cx + 7.0, cy)
            path.lineTo(cx - 3.0, cy + 6.5)
            path.closeSubpath()
            p.drawPath(path)
        elif name == "grid":
            for dx in (-6.5, 1.5):
                for dy in (-6.5, 1.5):
                    p.drawRoundedRect(QRectF(cx + dx, cy + dy, 5.0, 5.0), 1.4, 1.4)
        elif name == "settings":
            p.drawEllipse(QPointF(cx, cy), 6.2, 6.2)
            p.drawEllipse(QPointF(cx, cy), 2.2, 2.2)
            for k in range(6):
                a = math.radians(k * 60.0)
                p.drawLine(
                    QPointF(cx + math.cos(a) * 7.6, cy + math.sin(a) * 7.6),
                    QPointF(cx + math.cos(a) * 9.4, cy + math.sin(a) * 9.4),
                )

class StatusIndicator(QFrame):
    """Animated status indicator with loading state"""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(8, 8)
        self._status = "idle"  # idle, loading, success, error
        self._opacity = 0
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._animate)
        self.setStyleSheet(f"background-color: {COLOR_TEXT_SECONDARY}; border-radius: 4px;")

    def setStatus(self, status):
        self._status = status
        if status == "loading":
            self.timer.start(100)
        else:
            self.timer.stop()
            self._opacity = 255 if status != "idle" else 0
        self.update()

    def _animate(self):
        self._opacity = (self._opacity + 50) % 256
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)

        color_map = {
            "idle": COLOR_TEXT_SECONDARY,
            "loading": COLOR_ACCENT,
            "success": COLOR_SUCCESS,
            "error": COLOR_ERROR
        }

        color = QColor(color_map.get(self._status, COLOR_TEXT_SECONDARY))
        color.setAlpha(self._opacity)
        painter.setBrush(QBrush(color))
        painter.setPen(Qt.NoPen)
        painter.drawRoundedRect(self.rect(), 4, 4)

# ─── Icon Helper ─────────────────────────────────────────────────────

def icon_char(char, size=16, color=COLOR_TEXT_SECONDARY):
    """Return a QIcon-like label with a character (used as icon placeholder)"""
    return char


def section_header(title, on_close=None, parent=None):
    """Collapsible-looking section header: chevron, tracked title, close."""
    frame = QFrame(parent)
    frame.setObjectName("section_header")
    frame.setFixedHeight(34)
    row = QHBoxLayout(frame)
    row.setContentsMargins(12, 0, 8, 0)
    row.setSpacing(6)

    chevron = QLabel("▾")
    chevron.setObjectName("section_chevron")
    chevron.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; font-size: 10px; background: transparent;")
    row.addWidget(chevron)

    label = QLabel(title.upper())
    label.setObjectName("section_title")
    row.addWidget(label)
    row.addStretch()

    if on_close is not None:
        close = QPushButton("✕")
        close.setObjectName("icon_button")
        close.setFixedSize(18, 18)
        close.setCursor(Qt.PointingHandCursor)
        close.setToolTip(f"Hide {title.lower()}")
        close.clicked.connect(on_close)
        row.addWidget(close)

    # Store reference to chevron for rotation
    frame.chevron = chevron
    frame._expanded = True

    # Add hover effect
    frame.setAttribute(Qt.WA_StyledBackground, True)

    # Toggle function
    def toggle():
        frame._expanded = not frame._expanded
        if frame._expanded:
            chevron.setText("▾")
        else:
            chevron.setText("▸")
        if on_close is not None:
            on_close()

    frame.mousePressEvent = lambda e: toggle() if e.button() == Qt.LeftButton else None

    return frame


class RailItem(QWidget):
    """Rail anatomy: glyph on top, 9 px caption under it."""

    def __init__(self, button, caption, parent=None):
        super().__init__(parent)
        self.setObjectName("rail_item")
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 2, 0, 2)
        col.setSpacing(2)
        col.addWidget(button, 0, Qt.AlignHCenter)

        self.label = QLabel(caption)
        self.label.setObjectName("rail_label")
        self.label.setAlignment(Qt.AlignCenter)
        col.addWidget(self.label)

        button.toggled.connect(self._sync)
        self._sync(button.isChecked())

    def _sync(self, checked):
        color = COLOR_ACCENT if checked else COLOR_TEXT_MUTED
        self.label.setStyleSheet(
            f"color: {color}; font-size: 9px; background: transparent;"
        )


class ActionCard(QFrame):
    """Compact quick action: glyph, title, one-line hint. Clickable."""

    clicked = Signal()

    def __init__(self, glyph, title, hint, accent=COLOR_ACCENT, parent=None):
        super().__init__(parent)
        self.setObjectName("action_card")
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedHeight(74)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._glyph = glyph
        self._title = title
        self._hint = hint
        self._accent = QColor(accent)
        self._hover = 0.0

        self._anim = QPropertyAnimation(self, b"hoverT", self)
        self._anim.setDuration(120)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    def _get_hover(self):
        return self._hover

    def _set_hover(self, value):
        self._hover = float(value)
        self.update()

    hoverT = Property(float, _get_hover, _set_hover)

    def enterEvent(self, event):
        self._anim.stop()
        self._anim.setEndValue(1.0)
        self._anim.start()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._anim.stop()
        self._anim.setEndValue(0.0)
        self._anim.start()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        h = self._hover
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

        p.setBrush(QColor(ui.mix(ui.BG3, ui.BG4, h)))
        p.setPen(QPen(QColor(ui.mix(ui.BORDER, ui.ACCENT, 0.45 * h)), 1.0))
        p.drawRoundedRect(r, 8, 8)

        tile = QRectF(r.x() + 14, r.y() + 22, 28, 28)
        tile_bg = QColor(self._accent)
        tile_bg.setAlpha(int(20 + 22 * h))
        p.setBrush(tile_bg)
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(tile, 7, 7)

        p.setPen(QPen(self._accent, 1.0))
        f = QFont(ui.FONT_DISPLAY)
        f.setPixelSize(12)
        f.setBold(True)
        p.setFont(f)
        p.drawText(tile, Qt.AlignCenter, self._glyph)

        tx = tile.right() + 12
        tw = r.right() - tx - 26

        f = QFont(ui.FONT_UI)
        f.setPixelSize(12)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(ui.TEXT))
        p.drawText(QRectF(tx, r.y() + 16, tw, 16), Qt.AlignLeft | Qt.AlignVCenter, self._title)

        f.setPixelSize(10)
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(ui.TEXT2))
        p.drawText(
            QRectF(tx, r.y() + 34, tw, 24),
            Qt.AlignLeft | Qt.AlignTop,
            self._hint,
        )

        f.setPixelSize(13)
        p.setFont(f)
        p.setPen(QColor(ui.mix(ui.TEXT3, ui.ACCENT, h)))
        p.drawText(QRectF(r.right() - 30, r.y() + 22, 18, 16), Qt.AlignCenter, "→")


# ─── Main Window ──────────────────────────────────────────────────────
# ─── Main Window ──────────────────────────────────────────────────────

class NexaResourceIDE(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.resize(1700, 1050)
        self.setMinimumSize(1300, 850)

        # State
        self.file_path = None
        self.pe = None
        self.data = None
        self.pools = []
        self.selected_file = None
        self.is_loading = False
        self.worker_pool = QThreadPool()

        # Settings
        self.settings = QSettings(APP_NAME, "NexaResourceIDE")

        # Persistence defaults
        self.default_main_sizes = [280, 850, 320]
        self.default_bottom_height = 250

        # Initialize UI elements that may be referenced before creation
        self.inspector_tab = None
        self.hex_text = None
        self.qml_editor_tab = None
        self.image_viewer_tab = None
        self.welcome_tab = None

        self.init_ui()
        self.apply_global_styles()
        self.log("NexaResource IDE initialized. Ready to load a binary.")

    def init_ui(self):
        # ── Main container ──────────────────────────────────────────
        central_widget = QWidget()
        central_widget.setObjectName("central_container")
        self.setCentralWidget(central_widget)
        self.main_layout = QHBoxLayout(central_widget)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        # ── Activity rail ───────────────────────────────────────────
        self.activity_bar = QFrame()
        self.activity_bar.setObjectName("activity_bar")
        self.activity_bar.setFixedWidth(ui.RAIL_W)
        activity_layout = QVBoxLayout(self.activity_bar)
        activity_layout.setContentsMargins(0, 12, 0, 12)
        activity_layout.setSpacing(6)

        self.logo_label = QLabel("Q")
        self.logo_label.setObjectName("brand_tile")
        self.logo_label.setAlignment(Qt.AlignCenter)
        self.logo_label.setFixedSize(36, 36)
        self.logo_label.setToolTip(f"{APP_NAME} {APP_VERSION}")
        activity_layout.addWidget(self.logo_label, 0, Qt.AlignHCenter)
        activity_layout.addSpacing(18)

        self.btn_explorer = ActivityButton("explorer")
        self.btn_search = ActivityButton("search")
        self.btn_source = ActivityButton("branch")
        self.btn_debug = ActivityButton("play")
        self.btn_extensions = ActivityButton("grid")
        self.btn_settings = ActivityButton("settings")

        self.btn_explorer.setChecked(True)

        rail_items = (
            (self.btn_explorer, "Explorer", "Explorer"),
            (self.btn_search, "Search", "Search resources"),
            (self.btn_source, "Resources", "Source control"),
            (self.btn_debug, "Debug", "Run & Debug"),
            (self.btn_extensions, "Extensions", "Extensions"),
        )
        for btn, caption, tip in rail_items:
            btn.setToolTip(tip)
            btn.clicked.connect(self.on_activity_changed)
            activity_layout.addWidget(RailItem(btn, caption), 0, Qt.AlignHCenter)

        activity_layout.addStretch()

        self.btn_settings.setToolTip("Settings")
        self.btn_settings.clicked.connect(self.on_activity_changed)
        activity_layout.addWidget(RailItem(self.btn_settings, "Settings"), 0, Qt.AlignHCenter)

        self.activity_grp = [
            self.btn_explorer, self.btn_search, self.btn_source,
            self.btn_debug, self.btn_extensions, self.btn_settings,
        ]

        # ── Main splitter ───────────────────────────────────────────
        self.main_splitter = QSplitter(Qt.Horizontal)
        self.main_splitter.setObjectName("main_splitter")
        self.main_splitter.setHandleWidth(4)
        self.main_splitter.setChildrenCollapsible(False)

        # ── Sidebar ─────────────────────────────────────────────────
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setMinimumWidth(220)
        self.sidebar.setMaximumWidth(500)
        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(0)

        self.sidebar_header = QFrame()
        self.sidebar_header.setFixedHeight(46)
        header_layout = QHBoxLayout(self.sidebar_header)
        header_layout.setContentsMargins(16, 0, 10, 0)
        header_layout.setSpacing(8)

        self.sidebar_title = QLabel("EXPLORER")
        self.sidebar_title.setObjectName("panel_title")
        header_layout.addWidget(self.sidebar_title)
        header_layout.addStretch()

        self.sidebar_status = StatusIndicator()
        header_layout.addWidget(self.sidebar_status)

        close_sidebar_btn = QPushButton("✕")
        close_sidebar_btn.setObjectName("icon_button")
        close_sidebar_btn.setFixedSize(20, 20)
        close_sidebar_btn.setCursor(Qt.PointingHandCursor)
        close_sidebar_btn.setToolTip("Hide sidebar")
        close_sidebar_btn.clicked.connect(self.toggle_sidebar)
        header_layout.addWidget(close_sidebar_btn)

        sidebar_layout.addWidget(self.sidebar_header)

        self.sidebar_stack = QStackedWidget()

        # --- Explorer page ---
        self.explorer_page = QWidget()
        exp_layout = QVBoxLayout(self.explorer_page)
        exp_layout.setContentsMargins(0, 0, 0, 0)
        exp_layout.setSpacing(0)

        exp_layout.addWidget(section_header("Resource pools", lambda: self.toggle_section("pools")))
        self.pool_hint = QLabel("No pools loaded. Open a binary to scan.")
        self.pool_hint.setContentsMargins(16, 6, 16, 6)
        self.pool_hint.setStyleSheet(
            f"color: {COLOR_TEXT_MUTED}; font-size: 11px; background: transparent;"
        )
        exp_layout.addWidget(self.pool_hint)
        self.pool_list = QListWidget()
        self.pool_list.setObjectName("pool_list")
        self.pool_list.setFixedHeight(96)
        self.pool_list.currentRowChanged.connect(self.on_pool_selected)

        # Style the pool list
        self.pool_list.setStyleSheet(f"""
            QListWidget#pool_list {{
                background: transparent;
                border: none;
                color: {ui.TEXT};
                font-size: 12px;
                outline: none;
            }}
            QListWidget#pool_list::item {{
                padding: 6px 10px;
                border-radius: 4px;
                border-left: 2px solid transparent;
            }}
            QListWidget#pool_list::item:hover {{
                background: {ui.W_SOFT};
            }}
            QListWidget#pool_list::item:selected {{
                background: {ui.A_SOFT};
                color: {ui.TEXT};
                border-left: 2px solid {ui.ACCENT};
            }}
        """)

        exp_layout.addWidget(self.pool_list)

        # Empty state for pool list
        self.pool_empty_state = QLabel("No Qt resource pools found\n\nOpen a binary and scan to discover pools.")
        self.pool_empty_state.setObjectName("pool_empty")
        self.pool_empty_state.setAlignment(Qt.AlignCenter)
        self.pool_empty_state.setVisible(False)
        self.pool_empty_state.setFixedHeight(80)
        self.pool_empty_state.setStyleSheet(
            f"color: {COLOR_TEXT_MUTED}; "
            f"font-size: 12px; line-height: 1.5; "
            f"background: transparent;"
        )
        exp_layout.addWidget(self.pool_empty_state)

        exp_layout.addWidget(section_header("Resource tree", lambda: self.toggle_section("tree")))
        self.tree_hint = QLabel("Open a binary to list its Qt resource pools.")
        self.tree_hint.setWordWrap(True)
        self.tree_hint.setContentsMargins(16, 8, 16, 0)
        self.tree_hint.setStyleSheet(
            f"color: {COLOR_TEXT_MUTED}; font-size: 11px; background: transparent;"
        )
        exp_layout.addWidget(self.tree_hint)

        # Empty state for resource tree
        self.tree_empty_state = QLabel("No resources loaded\n\nOpen a binary and analyze to view Qt resource pools.")
        self.tree_empty_state.setObjectName("tree_empty")
        self.tree_empty_state.setAlignment(Qt.AlignCenter)
        self.tree_empty_state.setVisible(False)
        self.tree_empty_state.setStyleSheet(
            f"color: {COLOR_TEXT_MUTED}; "
            f"padding: 32px; font-size: 13px; line-height: 1.6; "
            f"background: transparent;"
        )
        exp_layout.addWidget(self.tree_empty_state)

        self.resource_tree = QTreeWidget()
        self.resource_tree.setObjectName("resource_tree")
        self.resource_tree.setHeaderHidden(True)
        self.resource_tree.setIndentation(16)
        self.resource_tree.itemSelectionChanged.connect(self.on_resource_selected)
        self.resource_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.resource_tree.customContextMenuRequested.connect(self.on_resource_context_menu)

        # Style the resource tree
        self.resource_tree.setStyleSheet(f"""
            QTreeWidget#resource_tree {{
                background: transparent;
                border: none;
                color: {ui.TEXT};
                font-size: 12px;
                outline: none;
                show-decoration-selected: 1;
            }}
            QTreeWidget#resource_tree::item {{
                padding: 5px 8px;
                border-radius: 4px;
                border-left: 2px solid transparent;
            }}
            QTreeWidget#resource_tree::item:hover {{
                background: {ui.W_SOFT};
            }}
            QTreeWidget#resource_tree::item:selected {{
                background: {ui.A_SOFT};
                color: {ui.TEXT};
                border-left: 2px solid {ui.ACCENT};
            }}
            QTreeWidget#resource_tree::branch {{
                background: transparent;
                image: none;
            }}
            QTreeWidget#resource_tree::branch:has-children:!has-siblings:closed,
            QTreeWidget#resource_tree::branch:has-children:has-siblings:closed {{
                image: none;
            }}
            QTreeWidget#resource_tree::branch:has-children:!has-siblings:open,
            QTreeWidget#resource_tree::branch:has-children:has-siblings:open {{
                image: none;
            }}
        """)

        exp_layout.addWidget(self.resource_tree, 1)

        exp_layout.addWidget(section_header("Outline", lambda: self.toggle_section("outline")))
        self.outline_tree = QTreeWidget()
        self.outline_tree.setFixedHeight(128)
        self.outline_tree.setHeaderHidden(True)
        no_outline = QTreeWidgetItem(["No outline available"])
        no_outline.setForeground(0, QBrush(QColor(COLOR_TEXT_MUTED)))
        self.outline_tree.addTopLevelItem(no_outline)
        exp_layout.addWidget(self.outline_tree)

        self.sidebar_stack.addWidget(self.explorer_page)

        # --- Search page ---
        self.search_page = QWidget()
        search_layout = QVBoxLayout(self.search_page)
        search_layout.setContentsMargins(14, 12, 14, 12)
        search_layout.setSpacing(10)

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Filter resources…")
        self.search_input.textChanged.connect(self.search_resources)
        search_layout.addWidget(self.search_input)

        self.search_results = QListWidget()
        search_layout.addWidget(self.search_results)
        self.sidebar_stack.addWidget(self.search_page)

        # --- Source control page ---
        self.source_page = QWidget()
        source_layout = QVBoxLayout(self.source_page)
        source_layout.setContentsMargins(14, 12, 14, 12)
        source_layout.setSpacing(10)

        source_label = QLabel("SOURCE CONTROL")
        source_label.setObjectName("section_title")
        source_layout.addWidget(source_label)

        self.source_changes = QTreeWidget()
        self.source_changes.setHeaderLabels(["File", "Status"])
        source_layout.addWidget(self.source_changes)
        self.sidebar_stack.addWidget(self.source_page)

        # --- Run & debug page ---
        self.debug_page = QWidget()
        debug_layout = QVBoxLayout(self.debug_page)
        debug_layout.setContentsMargins(14, 12, 14, 12)
        debug_layout.setSpacing(10)

        debug_label = QLabel("RUN & DEBUG CONFIGURATIONS")
        debug_label.setObjectName("section_title")
        debug_layout.addWidget(debug_label)

        self.debug_configs = QListWidget()
        self.debug_configs.addItems(["Attach to Process", "Launch Binary", "Debug QML"])
        debug_layout.addWidget(self.debug_configs)

        debug_btns = QHBoxLayout()
        debug_btns.setSpacing(8)
        btn_run = QPushButton("▶  Run")
        btn_run.setObjectName("primary_button")
        btn_debug = QPushButton("⬤  Debug")
        btn_debug.setStyleSheet(
            f"QPushButton {{ background: {COLOR_ERROR}; color: #1A0508; border: none;"
            f" border-radius: {ui.RADIUS_SM}px; padding: 9px 16px; font-weight: 700; }}"
            f"QPushButton:hover {{ background: #FF8A9C; }}"
        )
        debug_btns.addWidget(btn_run)
        debug_btns.addWidget(btn_debug)
        debug_layout.addLayout(debug_btns)
        debug_layout.addStretch()
        self.sidebar_stack.addWidget(self.debug_page)

        # --- Extensions page ---
        self.extensions_page = QWidget()
        ext_layout = QVBoxLayout(self.extensions_page)
        ext_layout.setContentsMargins(14, 12, 14, 12)
        ext_layout.setSpacing(10)

        ext_label = QLabel("INSTALLED EXTENSIONS")
        ext_label.setObjectName("section_title")
        ext_layout.addWidget(ext_label)

        self.extensions_list = QListWidget()
        self.extensions_list.addItems(
            ["Qt Resource Scanner", "QML Formatter", "Binary Diff", "Hex Editor Pro"]
        )
        ext_layout.addWidget(self.extensions_list)

        ext_btn = QPushButton("Browse marketplace")
        ext_btn.setObjectName("ghost_button")
        ext_layout.addWidget(ext_btn)
        self.sidebar_stack.addWidget(self.extensions_page)

        sidebar_layout.addWidget(self.sidebar_stack, 1)
        self.main_splitter.addWidget(self.sidebar)

        # ── Central workspace ───────────────────────────────────────
        self.central_area = QWidget()
        self.central_area.setMinimumWidth(560)
        central_layout = QVBoxLayout(self.central_area)
        central_layout.setContentsMargins(0, 0, 0, 0)
        central_layout.setSpacing(0)

        self.main_splitter.addWidget(self.central_area)

        # Breadcrumb bar
        self.breadcrumb_bar = QFrame()
        self.breadcrumb_bar.setFixedHeight(34)
        self.breadcrumb_bar.setStyleSheet(
            f"background: {COLOR_BG_SECONDARY}; border-bottom: 1px solid {ui.BORDER_SOFT};"
        )
        breadcrumb_layout = QHBoxLayout(self.breadcrumb_bar)
        breadcrumb_layout.setContentsMargins(14, 0, 12, 0)
        breadcrumb_layout.setSpacing(6)

        self.breadcrumb_icon = QLabel("◇")
        self.breadcrumb_icon.setFixedWidth(16)
        self.breadcrumb_icon.setStyleSheet(f"color: {COLOR_ACCENT}; font-size: 12px;")
        breadcrumb_layout.addWidget(self.breadcrumb_icon)

        self.breadcrumb_label = QLabel("Welcome")
        self.breadcrumb_label.setStyleSheet(f"color: {COLOR_TEXT_SECONDARY}; font-size: 12px;")
        breadcrumb_layout.addWidget(self.breadcrumb_label)
        breadcrumb_layout.addStretch()

        refresh_btn = QPushButton("↻")
        refresh_btn.setObjectName("icon_button")
        refresh_btn.setFixedSize(22, 22)
        refresh_btn.setCursor(Qt.PointingHandCursor)
        refresh_btn.setToolTip("Reload view")
        breadcrumb_layout.addWidget(refresh_btn)

        central_layout.addWidget(self.breadcrumb_bar)

        # Workspace tabs
        self.workspace_tabs = QTabWidget()
        self.workspace_tabs.setObjectName("workspace_tabs")
        self.workspace_tabs.setDocumentMode(True)
        self.workspace_tabs.setMovable(True)
        self.workspace_tabs.setTabsClosable(True)
        self.workspace_tabs.tabCloseRequested.connect(self.close_workspace_tab)
        self.workspace_tabs.currentChanged.connect(self.on_tab_changed)

        central_layout.addWidget(self.workspace_tabs, 1)

        # Bottom panel with collapse/expand functionality
        self.bottom_panel = QTabWidget()
        self.bottom_panel.setObjectName("bottom_tabs")
        self.bottom_panel.setDocumentMode(True)

        self.output_log = QTextEdit()
        self.output_log.setObjectName("output_log")
        self.output_log.setReadOnly(True)
        self.output_log.setFont(QFont(FONT_CODE, 10))
        self.bottom_panel.addTab(self.output_log, "OUTPUT")

        self.terminal = QWidget()
        term_layout = QVBoxLayout(self.terminal)
        term_layout.setContentsMargins(0, 0, 0, 0)
        term_layout.setSpacing(0)
        self.term_output = QTextEdit()
        self.term_output.setObjectName("term_output")
        self.term_output.setReadOnly(True)
        self.term_output.setFont(QFont(FONT_CODE, 10))
        self.term_input = QLineEdit()
        self.term_input.setPlaceholderText("nexaresource> ")
        self.term_input.returnPressed.connect(self.run_terminal_cmd)
        term_layout.addWidget(self.term_output)
        term_layout.addWidget(self.term_input)
        self.bottom_panel.addTab(self.terminal, "TERMINAL")

        self.debug_console = QWidget()
        dc_layout = QVBoxLayout(self.debug_console)
        dc_layout.setContentsMargins(0, 0, 0, 0)
        dc_layout.setSpacing(0)

        self.debug_output = QTextEdit()
        self.debug_output.setObjectName("debug_output")
        self.debug_output.setReadOnly(True)
        self.debug_output.setFont(QFont(FONT_CODE, 10))

        self.debug_input = QLineEdit()
        self.debug_input.setPlaceholderText("Debug Console> ")
        self.debug_input.returnPressed.connect(self.run_debug_cmd)

        dc_layout.addWidget(self.debug_output)
        dc_layout.addWidget(self.debug_input)
        self.bottom_panel.addTab(self.debug_console, "DEBUG CONSOLE")

        self.problems_list = QTreeWidget()
        self.problems_list.setHeaderLabels(["File", "Description", "Line"])
        self.bottom_panel.addTab(self.problems_list, "PROBLEMS (0)")

        # Bottom panel container with header for collapse button
        self.bottom_container = QWidget()
        bottom_container_layout = QVBoxLayout(self.bottom_container)
        bottom_container_layout.setContentsMargins(0, 0, 0, 0)
        bottom_container_layout.setSpacing(0)

        # Bottom panel header with collapse button
        self.bottom_header = QFrame()
        self.bottom_header.setFixedHeight(28)
        self.bottom_header.setObjectName("bottom_header")
        bh_layout = QHBoxLayout(self.bottom_header)
        bh_layout.setContentsMargins(8, 0, 8, 0)
        bh_layout.setSpacing(8)

        self.bottom_title = QLabel("BOTTOM PANEL")
        self.bottom_title.setObjectName("panel_title")
        bh_layout.addWidget(self.bottom_title)
        bh_layout.addStretch()

        self.bottom_collapse_btn = QPushButton("▲")
        self.bottom_collapse_btn.setObjectName("icon_button")
        self.bottom_collapse_btn.setFixedSize(20, 20)
        self.bottom_collapse_btn.setCursor(Qt.PointingHandCursor)
        self.bottom_collapse_btn.setToolTip("Collapse bottom panel")
        self.bottom_collapse_btn.clicked.connect(self.toggle_bottom_panel)
        bh_layout.addWidget(self.bottom_collapse_btn)

        close_bottom_btn = QPushButton("✕")
        close_bottom_btn.setObjectName("icon_button")
        close_bottom_btn.setFixedSize(20, 20)
        close_bottom_btn.setCursor(Qt.PointingHandCursor)
        close_bottom_btn.setToolTip("Hide bottom panel")
        close_bottom_btn.clicked.connect(lambda: self.bottom_container.setVisible(False))
        bh_layout.addWidget(close_bottom_btn)

        bottom_container_layout.addWidget(self.bottom_header)
        bottom_container_layout.addWidget(self.bottom_panel, 1)

        self.inner_splitter = QSplitter(Qt.Vertical)
        self.inner_splitter.setChildrenCollapsible(False)
        self.inner_splitter.addWidget(self.workspace_tabs)
        self.inner_splitter.addWidget(self.bottom_container)
        central_layout.addWidget(self.inner_splitter, 1)

        self.init_feature_tabs()

        # ── Inspector ───────────────────────────────────────────────
        self.right_sidebar = QFrame()
        self.right_sidebar.setObjectName("right_sidebar")
        self.right_sidebar.setMinimumWidth(220)
        self.right_sidebar.setMaximumWidth(500)
        right_layout = QVBoxLayout(self.right_sidebar)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        right_header = QFrame()
        right_header.setFixedHeight(46)
        rh_layout = QHBoxLayout(right_header)
        rh_layout.setContentsMargins(16, 0, 10, 0)
        rh_layout.setSpacing(8)
        rh_label = QLabel("INSPECTOR")
        rh_label.setObjectName("panel_title")
        rh_layout.addWidget(rh_label)
        rh_layout.addStretch()

        close_right_btn = QPushButton("✕")
        close_right_btn.setObjectName("icon_button")
        close_right_btn.setFixedSize(20, 20)
        close_right_btn.setCursor(Qt.PointingHandCursor)
        close_right_btn.setToolTip("Hide inspector")
        close_right_btn.clicked.connect(self.toggle_right_sidebar)
        rh_layout.addWidget(close_right_btn)
        right_layout.addWidget(right_header)

        self.prop_tab = QWidget()
        prop_layout = QVBoxLayout(self.prop_tab)
        prop_layout.setContentsMargins(0, 0, 0, 0)
        prop_layout.setSpacing(0)
        prop_layout.addWidget(section_header("Properties"))

        self.prop_tree = QTreeWidget()
        self.prop_tree.setObjectName("prop_tree")
        self.prop_tree.setHeaderLabels(["Property", "Value"])
        self.prop_tree.setColumnWidth(0, 128)
        self.prop_tree.setIndentation(12)
        self.prop_tree.setAlternatingRowColors(True)
        prop_layout.addWidget(self.prop_tree)

        # Empty state for inspector
        self.inspector_empty_state = QLabel("No resource selected\n\nSelect a resource from the tree to view its properties.")
        self.inspector_empty_state.setObjectName("inspector_empty")
        self.inspector_empty_state.setAlignment(Qt.AlignCenter)
        self.inspector_empty_state.setVisible(True)
        self.inspector_empty_state.setWordWrap(True)
        self.inspector_empty_state.setContentsMargins(24, 24, 24, 24)
        self.inspector_empty_state.setStyleSheet(
            f"color: {COLOR_TEXT_MUTED}; "
            f"padding: 24px; font-size: 12px; "
            f"background: transparent;"
        )
        prop_layout.addWidget(self.inspector_empty_state)

        # Hide tree when showing empty state
        self.prop_tree.itemSelectionChanged.connect(self.on_prop_selection_changed)

        # Style the property tree for better readability
        self.prop_tree.setStyleSheet(f"""
            QTreeWidget#prop_tree {{
                background: transparent;
                alternate-background-color: {ui.BG3};
                border: none;
                color: {ui.TEXT};
                font-size: 12px;
                outline: none;
            }}
            QTreeWidget#prop_tree::item {{
                padding: 6px 8px;
                border-radius: 4px;
                border-left: 2px solid transparent;
            }}
            QTreeWidget#prop_tree::item:hover {{
                background: {ui.W_SOFT};
            }}
            QTreeWidget#prop_tree::item:selected {{
                background: {ui.A_SOFT};
                color: {ui.TEXT};
                border-left: 2px solid {ui.ACCENT};
            }}
            QTreeWidget#prop_tree::branch {{ background: transparent; }}
            QHeaderView::section {{
                background: {ui.BG2};
                color: {ui.TEXT3};
                border: none;
                border-bottom: 1px solid {ui.BORDER};
                padding: 6px 8px;
                font-size: 10px;
                font-weight: 700;
            }}
        """)

        right_layout.addWidget(self.prop_tab, 3)

        # Hex well
        hex_panel = QWidget()
        hex_layout = QVBoxLayout(hex_panel)
        hex_layout.setContentsMargins(0, 0, 0, 0)
        hex_layout.setSpacing(0)
        hex_layout.addWidget(section_header("Hex preview"))

        self.inspector_hex = QTextEdit()
        self.inspector_hex.setObjectName("inspector_hex")
        self.inspector_hex.setReadOnly(True)
        self.inspector_hex.setFont(QFont(FONT_CODE, 10))
        self.inspector_hex.setPlaceholderText("Hex data appears here when a resource is selected.")
        hex_layout.addWidget(self.inspector_hex, 1)
        right_layout.addWidget(hex_panel, 2)

        self.hex_info_label = QLabel("No resource selected for hex view")
        self.hex_info_label.setObjectName("status_text")
        self.hex_info_label.setStyleSheet(
            f"color: {COLOR_TEXT_MUTED}; padding: 4px 12px; font-size: 10px;"
            f" border-top: 1px solid {ui.BORDER_SOFT};"
        )
        self.hex_info_label.setFixedHeight(24)
        right_layout.addWidget(self.hex_info_label)

        self.main_splitter.addWidget(self.right_sidebar)
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)

        self.main_layout.addWidget(self.activity_bar)
        self.main_layout.addWidget(self.main_splitter, 1)

        # ── Menu, toolbar, status ───────────────────────────────────
        self.init_menu_bar()
        self.init_toolbar()

        self.status_bar = QStatusBar()
        self.status_bar.setSizeGripEnabled(False)
        self.setStatusBar(self.status_bar)

        pill = QLabel("●  READY")
        pill.setObjectName("status_pill")
        pill.setContentsMargins(8, 0, 8, 0)
        self.status_bar.addPermanentWidget(pill)

        encoding = QLabel("UTF-8")
        encoding.setObjectName("status_text")
        encoding.setContentsMargins(10, 0, 10, 0)
        self.status_bar.addPermanentWidget(encoding)

        version = QLabel(f"v{APP_VERSION}")
        version.setObjectName("status_text")
        version.setContentsMargins(4, 0, 10, 0)
        self.status_bar.addPermanentWidget(version)

        self.status_bar.showMessage("Ready")

    def showEvent(self, event):
        super().showEvent(event)
        # Apply stored layout sizes after window is shown
        if not hasattr(self, '_layout_initialized'):
            self._layout_initialized = True

            # Default sizes
            self.default_main_sizes = [280, 850, 320]
            self.default_inner_sizes = [750, 250]

            # Load persistent splitter sizes
            main_sizes = self.settings.value("main_splitter_sizes")
            if main_sizes and len(main_sizes) == 3:
                try:
                    sizes = [int(x) for x in main_sizes]
                    self.main_splitter.setSizes(sizes)
                except (ValueError, TypeError):
                    self.main_splitter.setSizes(self.default_main_sizes)
            else:
                self.main_splitter.setSizes(self.default_main_sizes)

            # Load inner (vertical) splitter sizes
            inner_sizes = self.settings.value("inner_splitter_sizes")
            if inner_sizes and len(inner_sizes) == 2:
                try:
                    sizes = [int(x) for x in inner_sizes]
                    self.inner_splitter.setSizes(sizes)
                except (ValueError, TypeError):
                    self.inner_splitter.setSizes(self.default_inner_sizes)
            else:
                self.inner_splitter.setSizes(self.default_inner_sizes)

            # Restore bottom panel collapsed state
            bottom_collapsed = self.settings.value("bottom_panel_collapsed", False, type=bool)
            if bottom_collapsed:
                self._bottom_collapsed = True
                self._bottom_expanded_size = self.inner_splitter.sizes()[1] if self.inner_splitter.sizes()[1] > 150 else 250
                self.inner_splitter.setSizes([self.inner_splitter.sizes()[0], 150])
                self.bottom_collapse_btn.setText("▼")
                self.bottom_collapse_btn.setToolTip("Expand bottom panel")
                self.bottom_panel.setVisible(False)

            # Restore sidebar collapsed sections
            collapsed_sections = self.settings.value("collapsed_sections", [])
            if isinstance(collapsed_sections, list):
                for section in collapsed_sections:
                    if section == "pools":
                        self.pool_list.setVisible(False)
                        self.pool_empty_state.setVisible(False)
                    elif section == "tree":
                        self.resource_tree.setVisible(False)
                        self.tree_empty_state.setVisible(False)
                    elif section == "outline":
                        self.outline_tree.setVisible(False)

            # Restore right sidebar visibility
            right_sidebar_visible = self.settings.value("right_sidebar_visible", True, type=bool)
            self.right_sidebar.setVisible(right_sidebar_visible)

            # Restore sidebar visibility
            sidebar_visible = self.settings.value("sidebar_visible", True, type=bool)
            self.sidebar.setVisible(sidebar_visible)

    def closeEvent(self, event):
        # Save layout dimensions on exit
        self.settings.setValue("main_splitter_sizes", self.main_splitter.sizes())
        self.settings.setValue("inner_splitter_sizes", self.inner_splitter.sizes())
        self.settings.setValue("bottom_panel_collapsed", self._bottom_collapsed if hasattr(self, '_bottom_collapsed') else False)

        # Save collapsed sections
        collapsed_sections = []
        if hasattr(self, 'pool_list') and not self.pool_list.isVisible():
            collapsed_sections.append("pools")
        if hasattr(self, 'resource_tree') and not self.resource_tree.isVisible():
            collapsed_sections.append("tree")
        if hasattr(self, 'outline_tree') and not self.outline_tree.isVisible():
            collapsed_sections.append("outline")
        self.settings.setValue("collapsed_sections", collapsed_sections)

        # Save sidebar visibility
        self.settings.setValue("sidebar_visible", self.sidebar.isVisible())
        self.settings.setValue("right_sidebar_visible", self.right_sidebar.isVisible())

        super().closeEvent(event)

    def toggle_section(self, section_name):
        """Toggle a sidebar section visibility"""
        if section_name == "pools":
            visible = not self.pool_list.isVisible()
            self.pool_list.setVisible(visible)
            self.pool_empty_state.setVisible(visible and not self.pool_list.count())
        elif section_name == "tree":
            visible = not self.resource_tree.isVisible()
            self.resource_tree.setVisible(visible)
            self.tree_empty_state.setVisible(visible and self.resource_tree.topLevelItemCount() == 0)
        elif section_name == "outline":
            self.outline_tree.setVisible(not self.outline_tree.isVisible())

    def toggle_right_sidebar(self):
        self.right_sidebar.setVisible(not self.right_sidebar.isVisible())

    def toggle_bottom_panel(self):
        """Toggle bottom panel collapse/expand with animation"""
        if not hasattr(self, '_bottom_collapsed'):
            self._bottom_collapsed = False

        if not self._bottom_collapsed:
            # Collapse
            self._bottom_collapsed = True
            self._bottom_expanded_size = self.inner_splitter.sizes()[1]
            self.inner_splitter.setSizes([self.inner_splitter.sizes()[0], 150])
            self.bottom_collapse_btn.setText("▼")
            self.bottom_collapse_btn.setToolTip("Expand bottom panel")
            self.bottom_panel.setVisible(False)
        else:
            # Expand
            self._bottom_collapsed = False
            expanded_size = getattr(self, '_bottom_expanded_size', 250)
            self.inner_splitter.setSizes([self.inner_splitter.sizes()[0], expanded_size])
            self.bottom_collapse_btn.setText("▲")
            self.bottom_collapse_btn.setToolTip("Collapse bottom panel")
            self.bottom_panel.setVisible(True)

    def init_menu_bar(self):
        menubar = self.menuBar()
        menubar.setObjectName("main_menu_bar")

        file_menu = menubar.addMenu("&File")
        open_act = QAction("&Open Binary...", self)
        open_act.setShortcut("Ctrl+O")
        open_act.triggered.connect(self.open_file)
        file_menu.addAction(open_act)

        save_act = QAction("&Save Project...", self)
        save_act.setShortcut("Ctrl+S")
        file_menu.addAction(save_act)

        file_menu.addSeparator()
        exit_act = QAction("E&xit", self)
        exit_act.triggered.connect(self.close)
        file_menu.addAction(exit_act)

        edit_menu = menubar.addMenu("&Edit")
        find_act = QAction("&Find in Resources...", self)
        find_act.setShortcut("Ctrl+F")
        find_act.triggered.connect(self.show_search)
        edit_menu.addAction(find_act)

        view_menu = menubar.addMenu("&View")
        toggle_sidebar = QAction("Toggle Sidebar", self)
        toggle_sidebar.setShortcut("Ctrl+B")
        toggle_sidebar.triggered.connect(self.toggle_sidebar)
        view_menu.addAction(toggle_sidebar)

        tools_menu = menubar.addMenu("&Tools")
        analyze_act = QAction("Analyze Binary", self)
        analyze_act.setShortcut("F5")
        analyze_act.triggered.connect(self.analyze_current_file)
        tools_menu.addAction(analyze_act)

        patch_menu = menubar.addMenu("&Patch")
        patch_action = QAction("Apply Resource Patch", self)
        patch_action.triggered.connect(self.apply_patch)
        patch_menu.addAction(patch_action)

        window_menu = menubar.addMenu("&Window")
        tile_horiz_act = QAction("Tile Horizontally", self)
        tile_horiz_act.triggered.connect(self.tile_windows_horizontally)
        window_menu.addAction(tile_horiz_act)

        tile_vert_act = QAction("Tile Vertically", self)
        tile_vert_act.triggered.connect(self.tile_windows_vertically)
        window_menu.addAction(tile_vert_act)

        cascade_act = QAction("Cascade", self)
        cascade_act.triggered.connect(self.cascade_windows)
        window_menu.addAction(cascade_act)

        window_menu.addSeparator()

        close_all_act = QAction("Close All", self)
        close_all_act.triggered.connect(self.close_all_tabs)
        window_menu.addAction(close_all_act)

        help_menu = menubar.addMenu("&Help")
        about_act = QAction("About NexaResource", self)
        about_act.triggered.connect(self.show_about)
        help_menu.addAction(about_act)

    def init_toolbar(self):
        toolbar = QToolBar("Command")
        toolbar.setObjectName("main_toolbar")
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.setIconSize(QSize(16, 16))
        self.addToolBar(toolbar)
        self.toolbar = toolbar

        brand = QLabel("Q-RAY")
        brand.setStyleSheet(
            f"color: {COLOR_TEXT_PRIMARY}; font-family: '{FONT_HEADINGS}';"
            f" font-size: 13px; font-weight: 700; padding-right: 12px;"
            f" letter-spacing: 1px; background: transparent;"
        )
        toolbar.addWidget(brand)

        open_btn = QPushButton("⤒  Open binary")
        open_btn.setObjectName("primary_button")
        open_btn.setCursor(Qt.PointingHandCursor)
        open_btn.clicked.connect(self.open_file)
        toolbar.addWidget(open_btn)

        for label, slot, tip in (
            ("Analyze", self.analyze_current_file, "Scan pools and resource entries (F5)"),
            ("Patch", self.apply_patch, "Write resource edits back to the image"),
            ("Save", lambda: self.save_qml_file(), "Save the active editor (Ctrl+S)"),
        ):
            btn = QPushButton(label)
            btn.setObjectName("ghost_button")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(tip)
            btn.clicked.connect(slot)
            toolbar.addWidget(btn)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        spacer.setStyleSheet("background: transparent;")
        toolbar.addWidget(spacer)

        search_box = QLineEdit()
        search_box.setObjectName("command_field")
        search_box.setPlaceholderText("Search resources…")
        search_box.setFixedWidth(280)
        search_box.textChanged.connect(self.search_resources)
        toolbar.addWidget(search_box)

    # ── Feature Tab Initializers ──
    def add_workspace_tab(self, widget, title, closable=True):
        """Add a workspace tab with a real close button (not a style-drawn one)."""
        index = self.workspace_tabs.addTab(widget, title)
        self.workspace_tabs.setCurrentIndex(index)
        if closable:
            close = QPushButton("✕", self.workspace_tabs)
            close.setObjectName("tab_close")
            close.setFixedSize(16, 16)
            close.setCursor(Qt.PointingHandCursor)
            close.setFocusPolicy(Qt.NoFocus)
            close.setToolTip("Close tab")
            close.clicked.connect(lambda _=False, b=close: self._close_tab_from_button(b))
            self.workspace_tabs.tabBar().setTabButton(index, QTabBar.RightSide, close)
        return index

    def _close_tab_from_button(self, button):
        bar = self.workspace_tabs.tabBar()
        for i in range(bar.count()):
            if bar.tabButton(i, QTabBar.RightSide) is button:
                self.close_workspace_tab(i)
                return

    def init_feature_tabs(self):
        """Initialize default workspace tabs"""
        # Welcome tab
        self.welcome_tab = QWidget()
        self.init_welcome_view()
        self.add_workspace_tab(self.welcome_tab, "Welcome", closable=False)

        # Hex Inspector tab
        self.inspector_tab = QWidget()
        self.init_inspector_view()
        self.add_workspace_tab(self.inspector_tab, "Hex Inspector")

    def init_welcome_view(self):
        """Compact landing: brand strip, three actions, shortcut rail."""
        outer = QVBoxLayout(self.welcome_tab)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)

        page = QWidget()
        page.setObjectName("welcome_page")
        scroll.setWidget(page)

        col = QVBoxLayout(page)
        col.setContentsMargins(26, 22, 26, 22)
        col.setSpacing(14)

        # ── Brand strip ─────────────────────────────────────────────
        band = QFrame()
        band.setObjectName("welcome_band")
        band.setFixedHeight(112)
        band.setStyleSheet(
            f"QFrame#welcome_band {{ background: {COLOR_BG_ELEVATED};"
            f" border: 1px solid {COLOR_BORDER}; border-radius: 8px; }}"
        )
        row = QHBoxLayout(band)
        row.setContentsMargins(22, 16, 18, 16)
        row.setSpacing(16)

        mark = QLabel("N")
        mark.setFixedSize(46, 46)
        mark.setAlignment(Qt.AlignCenter)
        mark.setStyleSheet(
            f"background: {COLOR_ACCENT}; color: #06121B; border-radius: 9px;"
            f" font-family: '{FONT_HEADINGS}'; font-size: 24px; font-weight: 700;"
        )
        row.addWidget(mark, 0, Qt.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        text_col.setContentsMargins(0, 0, 0, 0)

        eyebrow = QLabel("NEXARESOURCE IDE")
        eyebrow.setStyleSheet(
            f"color: {COLOR_ACCENT}; font-family: '{FONT_HEADINGS}';"
            f" font-size: 10px; font-weight: 700; background: transparent;"
        )
        text_col.addWidget(eyebrow)

        title = QLabel("Qt resource workbench")
        title.setStyleSheet(
            f"color: {COLOR_TEXT_PRIMARY}; font-family: '{FONT_HEADINGS}';"
            f" font-size: 22px; font-weight: 600; background: transparent;"
        )
        text_col.addWidget(title)

        sub = QLabel("Open a binary to scan resource pools, inspect entries and edit QML in place.")
        sub.setStyleSheet(f"color: {COLOR_TEXT_SECONDARY}; font-size: 11px; background: transparent;")
        text_col.addWidget(sub)
        text_col.addStretch()
        row.addLayout(text_col, 1)

        action_col = QVBoxLayout()
        action_col.setSpacing(6)
        action_col.setContentsMargins(0, 0, 0, 0)
        btn_open = QPushButton("Open binary")
        btn_open.setObjectName("primary_button")
        btn_open.setCursor(Qt.PointingHandCursor)
        btn_open.setFixedHeight(32)
        btn_open.setMinimumWidth(150)
        btn_open.clicked.connect(self.open_file)
        action_col.addWidget(btn_open)

        btn_find = QPushButton("Search resources")
        btn_find.setObjectName("ghost_button")
        btn_find.setCursor(Qt.PointingHandCursor)
        btn_find.setFixedHeight(32)
        btn_find.clicked.connect(self.show_search)
        action_col.addWidget(btn_find)
        action_col.addStretch()
        row.addLayout(action_col)

        col.addWidget(band)

        # ── Quick actions ───────────────────────────────────────────
        quick = QLabel("QUICK ACTIONS")
        quick.setObjectName("section_title")
        col.addWidget(quick)

        cards = QHBoxLayout()
        cards.setSpacing(10)
        card_specs = (
            ("⤒", "Open a binary", "Load a PE and scan its pools.", COLOR_ACCENT, self.open_file),
            ("◈", "Analyze pools", "Walk sizes, counts, compression.", COLOR_ACCENT_2,
             self.analyze_current_file),
            ("⇩", "Extract all", "Dump every payload to a folder.", COLOR_SUCCESS, self.extract_all),
        )
        for glyph, card_title, hint, tone, slot in card_specs:
            card = ActionCard(glyph, card_title, hint, accent=tone)
            card.clicked.connect(slot)
            cards.addWidget(card)
        col.addLayout(cards)

        # ── Shortcut rail ───────────────────────────────────────────
        rail = QFrame()
        rail.setObjectName("shortcut_rail")
        rail.setFixedHeight(36)
        rail.setStyleSheet(
            f"QFrame#shortcut_rail {{ background: transparent;"
            f" border: 1px solid {ui.BORDER_SOFT}; border-radius: 6px; }}"
        )
        rail_row = QHBoxLayout(rail)
        rail_row.setContentsMargins(12, 0, 12, 0)
        rail_row.setSpacing(8)

        def kbd(keys, label):
            key = QLabel(keys)
            key.setStyleSheet(
                f"color: {COLOR_TEXT_SECONDARY}; background: {COLOR_BG_ELEVATED};"
                f" border: 1px solid {COLOR_BORDER}; border-radius: 4px;"
                f" padding: 1px 6px; font-family: '{FONT_CODE}'; font-size: 10px;"
            )
            text = QLabel(label)
            text.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; font-size: 10px; padding-right: 8px;")
            rail_row.addWidget(key)
            rail_row.addWidget(text)

        kbd("Ctrl+O", "open")
        kbd("Ctrl+F", "find")
        kbd("F5", "analyze")
        rail_row.addStretch()
        version = QLabel(f"v{APP_VERSION}")
        version.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; font-size: 10px;")
        rail_row.addWidget(version)
        col.addWidget(rail)

        col.addStretch()

    def init_inspector_view(self):
        layout = QVBoxLayout(self.inspector_tab)
        self.hex_text = QTextEdit()
        self.hex_text.setReadOnly(True)
        self.hex_text.setFont(QFont(FONT_CODE, 10))
        self.hex_text.setStyleSheet(f"background: {COLOR_BG_MAIN}; border: none; color: {COLOR_TEXT_PRIMARY};")
        self.hex_text.setPlaceholderText("Select a resource to view its hex data...")
        layout.addWidget(self.hex_text)

    def open_qml_in_editor(self, f, raw_data):
        """Open QML file in code editor (creates a new tab per file)"""
        try:
            text = raw_data.decode('utf-8')
        except UnicodeDecodeError:
            try:
                text = raw_data.decode('utf-16')
            except UnicodeDecodeError:
                text = raw_data.decode('latin-1')

        # Create a new editor tab for this file
        editor_tab = QWidget()
        layout = QVBoxLayout(editor_tab)
        layout.setContentsMargins(0, 0, 0, 0)

        # Toolbar for QML editor
        toolbar = QToolBar("QML Editor")
        toolbar.setStyleSheet(f"background: {COLOR_BG_SECONDARY}; border-bottom: 1px solid {COLOR_BORDER};")

        save_act = QAction("Save", self)
        save_act.setShortcut("Ctrl+S")
        save_act.triggered.connect(lambda: self.save_qml_file(editor_tab))
        toolbar.addAction(save_act)

        format_act = QAction("Format", self)
        format_act.triggered.connect(lambda: self.format_qml(editor_tab))
        toolbar.addAction(format_act)

        toolbar.addSeparator()

        search_act = QAction("Find", self)
        search_act.setShortcut("Ctrl+F")
        search_act.triggered.connect(lambda: self.find_in_editor(editor_tab))
        toolbar.addAction(search_act)

        layout.addWidget(toolbar)

        # QML Editor with line numbers & syntax highlighting
        qml_editor = QMLEditor()
        qml_editor.setFont(QFont(FONT_CODE, 11))
        qml_editor.setStyleSheet(f"""
            QTextEdit {{
                background: {COLOR_BG_MAIN};
                border: none;
                color: {COLOR_TEXT_PRIMARY};
                selection-background-color: {COLOR_SELECTION};
            }}
        """)

        # Apply QML syntax highlighter
        highlighter = CodeHighlighter(qml_editor.document())

        layout.addWidget(qml_editor)

        # Status bar for editor
        qml_status = QLabel("Ln 1, Col 1 | UTF-8 | QML")
        qml_status.setStyleSheet(f"color: {COLOR_TEXT_SECONDARY}; padding: 2px 8px; font-size: 10px;")
        qml_status.setFixedHeight(22)
        layout.addWidget(qml_status)

        # Store file info on the tab
        editor_tab.setProperty("file_info", f)
        editor_tab.setProperty("qml_editor", qml_editor)
        editor_tab.setProperty("qml_status", qml_status)
        editor_tab.setProperty("highlighter", highlighter)

        qml_editor.setPlainText(text)
        qml_editor.cursorPositionChanged.connect(lambda: self.update_qml_status(editor_tab))

        tab_name = f"📄 {f.get('name', 'untitled.qml')}"
        self.add_workspace_tab(editor_tab, tab_name)
        self.workspace_tabs.setCurrentWidget(editor_tab)
        self.breadcrumb_label.setText(f"Resources / QML / {f.get('name', '')}")
        self.breadcrumb_icon.setText("📄")
        self.log(f"Opened QML: {f.get('name')}")

    def init_qml_editor_widget(self):
        self.qml_editor_tab = QWidget()
        layout = QVBoxLayout(self.qml_editor_tab)
        layout.setContentsMargins(0, 0, 0, 0)

        # Toolbar for QML editor
        toolbar = QToolBar("QML Editor")
        toolbar.setStyleSheet(f"background: {COLOR_BG_SECONDARY}; border-bottom: 1px solid {COLOR_BORDER};")

        save_act = QAction("Save", self)
        save_act.setShortcut("Ctrl+S")
        save_act.triggered.connect(self.save_qml_file)
        toolbar.addAction(save_act)

        format_act = QAction("Format", self)
        format_act.triggered.connect(self.format_qml)
        toolbar.addAction(format_act)

        toolbar.addSeparator()

        search_act = QAction("Find", self)
        search_act.setShortcut("Ctrl+F")
        search_act.triggered.connect(self.find_in_editor)
        toolbar.addAction(search_act)

        layout.addWidget(toolbar)

        # QML Editor with line numbers & syntax highlighting
        self.qml_editor = QMLEditor()
        self.qml_editor.setFont(QFont(FONT_CODE, 11))
        self.qml_editor.setStyleSheet(f"""
            QTextEdit {{
                background: {COLOR_BG_MAIN};
                border: none;
                color: {COLOR_TEXT_PRIMARY};
                selection-background-color: {COLOR_SELECTION};
            }}
        """)

        # Apply QML syntax highlighter
        self.qml_highlighter = CodeHighlighter(self.qml_editor.document())

        layout.addWidget(self.qml_editor)

        # Status bar for editor
        self.qml_status = QLabel("Ln 1, Col 1 | UTF-8 | QML")
        self.qml_status.setStyleSheet(f"color: {COLOR_TEXT_SECONDARY}; padding: 2px 8px; font-size: 10px;")
        self.qml_status.setFixedHeight(22)
        layout.addWidget(self.qml_status)

        self.qml_editor.cursorPositionChanged.connect(self.update_qml_status)

    def init_image_viewer(self):
        """Initialize image viewer for PNG, JPG, SVG, etc."""
        if self.image_viewer_tab is not None:
            return self.image_viewer_tab

        self.image_viewer_tab = QWidget()
        layout = QVBoxLayout(self.image_viewer_tab)
        layout.setContentsMargins(0, 0, 0, 0)

        # Toolbar for image viewer
        toolbar = QToolBar("Image Viewer")
        toolbar.setStyleSheet(f"background: {COLOR_BG_SECONDARY}; border-bottom: 1px solid {COLOR_BORDER};")

        save_act = QAction("Save As...", self)
        save_act.triggered.connect(self.save_image)
        toolbar.addAction(save_act)

        toolbar.addSeparator()

        zoom_in_act = QAction("Zoom In", self)
        zoom_in_act.setShortcut("Ctrl+=")
        zoom_in_act.triggered.connect(lambda: self.zoom_image(1.25))
        toolbar.addAction(zoom_in_act)

        zoom_out_act = QAction("Zoom Out", self)
        zoom_out_act.setShortcut("Ctrl+-")
        zoom_out_act.triggered.connect(lambda: self.zoom_image(0.8))
        toolbar.addAction(zoom_out_act)

        reset_zoom_act = QAction("Reset Zoom", self)
        reset_zoom_act.setShortcut("Ctrl+0")
        reset_zoom_act.triggered.connect(lambda: self.zoom_image(1.0, True))
        toolbar.addAction(reset_zoom_act)

        toolbar.addSeparator()

        fit_act = QAction("Fit to Window", self)
        fit_act.setShortcut("Ctrl+F")
        fit_act.setCheckable(True)
        fit_act.setChecked(True)
        fit_act.toggled.connect(self.toggle_fit_image)
        toolbar.addAction(fit_act)
        self.fit_action = fit_act

        layout.addWidget(toolbar)

        # Image display area with scroll
        self.image_scroll = QScrollArea()
        self.image_scroll.setWidgetResizable(True)
        self.image_scroll.setAlignment(Qt.AlignCenter)
        self.image_scroll.setStyleSheet(f"background: {COLOR_BG_MAIN}; border: none;")

        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_label.setStyleSheet(f"background: {COLOR_BG_MAIN};")
        self.image_scroll.setWidget(self.image_label)

        layout.addWidget(self.image_scroll)

        # Image info bar
        self.image_info = QLabel("No image loaded")
        self.image_info.setStyleSheet(f"color: {COLOR_TEXT_SECONDARY}; padding: 2px 8px; font-size: 10px;")
        self.image_info.setFixedHeight(22)
        layout.addWidget(self.image_info)

        self.image_data = None
        self.image_scale = 1.0
        self.fit_to_window = True

        self.add_workspace_tab(self.image_viewer_tab, "Image Viewer")
        return self.image_viewer_tab

    # ── Worker-based File Loading ──
    def open_file(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self, "Open Qt Binary",
            self.settings.value("last_dir", ""),
            "Executables (*.exe *.dll *.bin);;All Files (*.*)"
        )
        if not file_path:
            return

        self.settings.setValue("last_dir", os.path.dirname(file_path))
        self.start_scan(file_path)

    def start_scan(self, file_path):
        """Start background scan with loading UI"""
        self.is_loading = True
        self.sidebar_status.setStatus("loading")
        self.status_bar.showMessage("Scanning binary...")
        self.log(f"Starting scan: {file_path}")

        # Show progress dialog
        self.progress_dialog = QProgressDialog("Scanning Qt resources...", "Cancel", 0, 100, self)
        self.progress_dialog.setWindowTitle("NexaResource IDE")
        self.progress_dialog.setWindowModality(Qt.WindowModal)
        self.progress_dialog.show()

        worker = ScanWorker(file_path)
        worker.signals.progress.connect(self.on_scan_progress)
        worker.signals.finished.connect(self.on_scan_finished)
        worker.signals.error.connect(self.on_scan_error)
        self.worker_pool.start(worker)

    def on_scan_progress(self, value, message):
        self.progress_dialog.setValue(value)
        self.status_bar.showMessage(message)
        self.log(message)

    def on_scan_finished(self, result):
        self.progress_dialog.close()
        self.is_loading = False
        self.sidebar_status.setStatus("success")

        self.pe = result['pe']
        self.data = result['data']
        self.pools = result['pools']
        self.file_path = result['file_path']

        self.status_bar.showMessage(f"Loaded: {os.path.basename(self.file_path)}")
        self.log(f"Scan complete: {len(self.pools)} pool(s) found")

        # Update UI
        self.update_pool_list()
        self.update_pe_info()

        # Ensure inspector tab exists
        if self.inspector_tab is None:
            self.inspector_tab = QWidget()
            self.init_inspector_view()
        if self.workspace_tabs.indexOf(self.inspector_tab) == -1:
            self.add_workspace_tab(self.inspector_tab, "Hex Inspector")

        # Select first pool
        if self.pools:
            self.pool_list.setCurrentRow(0)

        self.sidebar_status.setStatus("idle")

    def on_scan_error(self, error_msg):
        self.progress_dialog.close()
        self.is_loading = False
        self.sidebar_status.setStatus("error")
        self.log(f"Scan error: {error_msg}")
        QMessageBox.critical(self, "Scan Error", f"Failed to scan binary:\n{error_msg}")

    # ── Core Logic ──
    def update_pool_list(self):
        self.pool_list.clear()
        for i, pool in enumerate(self.pools):
            version = pool.get('version', 3)
            count = pool.get('file_count', len(pool.get('files', [])))
            item = QListWidgetItem(f"Pool {i+1} (v{version}) · {count} files")
            item.setData(Qt.UserRole, i)
            self.pool_list.addItem(item)

        has_pools = len(self.pools) > 0
        if has_pools:
            self.pool_list.setCurrentRow(0)
        if getattr(self, "tree_hint", None) is not None:
            self.tree_hint.setVisible(not has_pools)

        # Update pool empty state
        self.pool_list.setVisible(has_pools)
        self.pool_empty_state.setVisible(not has_pools)

        # Update tree empty state
        self.update_tree_empty_state(has_pools)

    def update_pe_info(self):
        # Update PE info in inspector if available
        if not self.pe:
            return
        info_lines = [
            f"File: {self.file_path}",
            f"Machine: {hex(self.pe.FILE_HEADER.Machine)}",
            f"Sections: {self.pe.FILE_HEADER.NumberOfSections}",
            f"Timestamp: {self.pe.FILE_HEADER.TimeDateStamp}",
            "",
            "=== Sections ==="
        ]
        for s in self.pe.sections:
            name = s.Name.decode().strip('\x00')
            info_lines.append(f"{name:8} VA: {hex(s.VirtualAddress):10} Raw: {hex(s.SizeOfRawData)}")
        self.output_log.append("\n".join(info_lines))

    def on_pool_selected(self, row):
        if row < 0: return
        pool = self.pools[row]
        self.resource_tree.clear()
        files = pool.get('files', [])

        root = QTreeWidgetItem(["Qt Resources"])
        self.resource_tree.addTopLevelItem(root)

        dirs = {}
        for f in files:
            path = f.get('path', '')
            parts = path.split('/')
            current = root
            for i, part in enumerate(parts):
                if not part: continue
                if i == len(parts) - 1:
                    item = QTreeWidgetItem([part])
                    item.setData(0, Qt.UserRole, f)
                    current.addChild(item)
                else:
                    d_path = "/".join(parts[:i+1])
                    if d_path not in dirs:
                        d_item = QTreeWidgetItem([part])
                        current.addChild(d_item)
                        dirs[d_path] = d_item
                    current = dirs[d_path]
        root.setExpanded(True)
        self.log(f"Pool {row+1}: {len(files)} resources loaded")

    def on_resource_selected(self):
        items = self.resource_tree.selectedItems()
        if not items: return
        f = items[0].data(0, Qt.UserRole)
        if not f: return

        self.selected_file = f
        self.update_properties(f)
        self.open_resource_in_editor(f)
        self.analyze_resource(f)

    def update_tree_empty_state(self, has_resources: bool):
        """Show/hide tree empty state based on whether resources are loaded"""
        self.resource_tree.setVisible(has_resources)
        self.tree_empty_state.setVisible(not has_resources)

    def update_properties(self, f):
        self.prop_tree.clear()
        rows = 0
        if f:
            for k, v in f.items():
                if k == 'path':
                    continue
                item = QTreeWidgetItem([str(k), str(v)])
                item.setToolTip(0, str(k))
                item.setToolTip(1, str(v))
                self.prop_tree.addTopLevelItem(item)
                rows += 1

        header = self.prop_tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)

        self.prop_tree.setVisible(rows > 0)
        self.inspector_empty_state.setVisible(rows == 0)

    def on_prop_selection_changed(self):
        """Empty state follows whether properties exist, not whether a row is clicked."""
        has_rows = self.prop_tree.topLevelItemCount() > 0
        self.prop_tree.setVisible(has_rows)
        self.inspector_empty_state.setVisible(not has_rows)

    def analyze_resource(self, f):
        """Analyze resource for problems (syntax issues, etc.)"""
        name = f.get('name', '').lower()
        path = f.get('path', '').lower()

        if not self.data:
            return

        raw_data = read_file(self.data, f)
        if not raw_data:
            return

        problems = []

        # QML syntax check
        if name.endswith('.qml') or path.endswith('.qml'):
            try:
                text = raw_data.decode('utf-8')
                # Basic syntax checks
                lines = text.split('\n')
                for i, line in enumerate(lines):
                    stripped = line.strip()
                    if stripped and not stripped.startswith('//') and not stripped.startswith('/*'):
                        # Check for common issues
                        if stripped.count('{') != stripped.count('}'):
                            problems.append({
                                'file': f.get('name', 'unknown'),
                                'description': f'Unbalanced braces on line {i+1}',
                                'line': i+1,
                                'severity': 'warning'
                            })
                        if 'import' in stripped and not stripped.startswith('import '):
                            problems.append({
                                'file': f.get('name', 'unknown'),
                                'description': f'Invalid import statement on line {i+1}',
                                'line': i+1,
                                'severity': 'error'
                            })
            except UnicodeDecodeError:
                problems.append({
                    'file': f.get('name', 'unknown'),
                    'description': 'Failed to decode QML as UTF-8',
                    'line': 1,
                    'severity': 'error'
                })

        # Update problems tab
        self.update_problems_tab(problems)

    def update_problems_tab(self, problems):
        """Update the Problems tab with new issues"""
        self.problems_list.clear()
        for p in problems:
            item = QTreeWidgetItem([p['file'], p['description'], str(p['line'])])
            if p['severity'] == 'error':
                item.setForeground(1, QColor(COLOR_ERROR))
            elif p['severity'] == 'warning':
                item.setForeground(1, QColor(COLOR_WARNING))
            self.problems_list.addTopLevelItem(item)

        # Update tab title with count
        count = len(problems)
        self.bottom_panel.setTabText(self.bottom_panel.indexOf(self.problems_list), f"PROBLEMS ({count})")

        # Also log to debug console
        for p in problems:
            self.debug_output.append(f"[{p['severity'].upper()}] {p['file']}:{p['line']} - {p['description']}")

    def update_hex_view(self, f):
        if not self.data:
            return
        self.log(f"Reading resource: {f.get('name', 'unknown')}")

        worker = ReadWorker(self.data, f)
        worker.signals.progress.connect(self.on_read_progress)
        worker.signals.finished.connect(self.on_read_finished)
        worker.signals.error.connect(self.on_read_error)
        self.worker_pool.start(worker)

    def on_read_progress(self, value, message):
        self.status_bar.showMessage(message)

    def on_read_finished(self, raw_data):
        if raw_data:
            preview = raw_data[:8192]
            lines = []
            for i in range(0, len(preview), 16):
                chunk = preview[i:i+16]
                hex_part = " ".join(f"{b:02x}" for b in chunk)
                asc_part = "".join(chr(b) if 32 <= b <= 126 else "." for b in chunk)
                lines.append(f"{i:08x}  {hex_part:<48}  |{asc_part}|")
            hex_text_content = "\n".join(lines)

            # Update hex views if they exist
            if self.hex_text is not None:
                self.hex_text.setPlainText(hex_text_content)
            if self.inspector_hex is not None:
                self.inspector_hex.setPlainText(hex_text_content)
            self.log(f"Displayed {len(raw_data)} bytes")

            # Switch to inspector tab if available
            if self.inspector_tab is not None and \
               self.workspace_tabs.indexOf(self.inspector_tab) != -1:
                self.workspace_tabs.setCurrentWidget(self.inspector_tab)

            # Add to debug console
            self.debug_output.append(f"[READ] {self.selected_file.get('name', 'unknown')} - {len(raw_data)} bytes")
        else:
            if self.hex_text is not None:
                self.hex_text.setPlainText("Failed to read resource data.")

    def on_read_error(self, error_msg):
        self.log(f"Read error: {error_msg}")
        QMessageBox.warning(self, "Read Error", f"Could not read resource:\n{error_msg}")

    def open_resource_in_editor(self, f):
        """Open a resource in the appropriate editor/viewer based on file type"""
        name = f.get('name', '').lower()
        path = f.get('path', '').lower()

        # Read the resource data
        if not self.data:
            return
        raw_data = read_file(self.data, f)
        if not raw_data:
            self.log(f"Failed to read resource: {f.get('name')}")
            return

        # QML files
        if name.endswith('.qml') or path.endswith('.qml'):
            self.open_qml_in_editor(f, raw_data)
        # Image files
        elif any(name.endswith(ext) for ext in ('.png', '.jpg', '.jpeg', '.bmp', '.gif', '.webp')) or \
             any(path.endswith(ext) for ext in ('.png', '.jpg', '.jpeg', '.bmp', '.gif', '.webp')):
            self.open_image_in_viewer(f, raw_data)
        # SVG files
        elif name.endswith('.svg') or path.endswith('.svg'):
            self.open_svg_in_viewer(f, raw_data)
        # Default: hex view
        else:
            self.show_hex_data(raw_data)

    def open_image_in_viewer(self, f, raw_data):
        """Open image file in viewer"""
        tab = self.init_image_viewer()

        pixmap = QPixmap()
        if not pixmap.loadFromData(raw_data):
            self.log(f"Failed to load image: {f.get('name')}")
            return

        self.current_image_file = f
        self.image_data = raw_data
        self.original_pixmap = pixmap
        self.image_scale = 1.0
        self.update_image_display()
        self.workspace_tabs.setCurrentWidget(tab)
        self.workspace_tabs.setTabText(self.workspace_tabs.indexOf(tab), f"🖼 {f.get('name', 'untitled.png')}")
        self.log(f"Opened image: {f.get('name')} ({pixmap.width()}x{pixmap.height()})")

    def open_svg_in_viewer(self, f, raw_data):
        """Open SVG file in viewer (rendered as pixmap)"""
        tab = self.init_image_viewer()
        from PySide6.QtSvg import QSvgRenderer
        from PySide6.QtCore import QByteArray
        from PySide6.QtGui import QPainter

        renderer = QSvgRenderer(QByteArray(raw_data))
        if not renderer.isValid():
            self.log(f"Invalid SVG: {f.get('name')}")
            return

        # Render SVG to pixmap at a reasonable size
        size = renderer.defaultSize()
        if size.width() == 0 or size.height() == 0:
            size = size.scaled(800, 600, Qt.KeepAspectRatio)

        pixmap = QPixmap(size)
        pixmap.fill(Qt.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()

        self.current_image_file = f
        self.image_data = raw_data
        self.original_pixmap = pixmap
        self.image_scale = 1.0
        self.update_image_display()
        self.workspace_tabs.setCurrentWidget(tab)
        self.workspace_tabs.setTabText(self.workspace_tabs.indexOf(tab), f"🖼 {f.get('name', 'untitled.svg')}")
        self.log(f"Opened SVG: {f.get('name')} ({pixmap.width()}x{pixmap.height()})")

    def show_hex_data(self, raw_data):
        """Show hex data in inspector tab"""
        preview = raw_data[:8192]
        lines = []
        for i in range(0, len(preview), 16):
            chunk = preview[i:i+16]
            hex_part = " ".join(f"{b:02x}" for b in chunk)
            asc_part = "".join(chr(b) if 32 <= b <= 126 else "." for b in chunk)
            lines.append(f"{i:08x}  {hex_part:<48}  |{asc_part}|")
        self.hex_text.setPlainText("\n".join(lines))
        self.inspector_hex.setPlainText("\n".join(lines))
        self.workspace_tabs.setCurrentWidget(self.inspector_tab)

    def update_image_display(self):
        """Update the image display with current scale"""
        if not hasattr(self, 'original_pixmap') or self.original_pixmap is None or self.original_pixmap.isNull():
            return

        if self.fit_to_window:
            # Scale to fit scroll area
            avail = self.image_scroll.viewport().size()
            scaled = self.original_pixmap.scaled(avail, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        else:
            scaled = self.original_pixmap.scaled(
                int(self.original_pixmap.width() * self.image_scale),
                int(self.original_pixmap.height() * self.image_scale),
                Qt.KeepAspectRatio, Qt.SmoothTransformation
            )

        self.image_label.setPixmap(scaled)
        self.image_info.setText(
            f"{self.original_pixmap.width()} x {self.original_pixmap.height()} | "
            f"Scale: {int(self.image_scale * 100)}% | "
            f"Size: {len(self.image_data)} bytes"
        )

    def zoom_image(self, factor, reset=False):
        """Zoom image in/out"""
        if reset:
            self.image_scale = factor
            self.fit_to_window = False
            self.fit_action.setChecked(False)
        else:
            self.image_scale *= factor
            self.fit_to_window = False
            self.fit_action.setChecked(False)
        self.update_image_display()

    def toggle_fit_image(self, checked):
        """Toggle fit-to-window mode"""
        self.fit_to_window = checked
        if checked:
            self.image_scale = 1.0
        self.update_image_display()

    def save_qml_file(self, editor_tab=None):
        """Save QML file back to disk (export)"""
        if editor_tab is None:
            editor_tab = self.workspace_tabs.currentWidget()
        if not editor_tab:
            return

        qml_editor = editor_tab.property("qml_editor")
        file_info = editor_tab.property("file_info")
        if not qml_editor or not file_info:
            return

        path, _ = QFileDialog.getSaveFileName(self, "Save QML", file_info.get('name', 'file.qml'), "QML Files (*.qml)")
        if path:
            with open(path, 'w', encoding='utf-8') as out:
                out.write(qml_editor.toPlainText())
            self.log(f"Saved QML to {path}")

    def format_qml(self, editor_tab=None):
        """Format QML code (basic indentation)"""
        if editor_tab is None:
            editor_tab = self.workspace_tabs.currentWidget()
        if not editor_tab:
            return

        qml_editor = editor_tab.property("qml_editor")
        if not qml_editor:
            return

        # Basic formatting - could be enhanced with a proper QML formatter
        text = qml_editor.toPlainText()
        lines = text.split('\n')
        formatted = []
        indent = 0
        for line in lines:
            stripped = line.strip()
            if stripped.startswith('}') or stripped.startswith(']'):
                indent = max(0, indent - 1)
            formatted.append('    ' * indent + stripped)
            if stripped.endswith('{') or stripped.endswith('['):
                indent += 1
        qml_editor.setPlainText('\n'.join(formatted))

    def find_in_editor(self, editor_tab=None):
        """Show find dialog for editor"""
        if editor_tab is None:
            editor_tab = self.workspace_tabs.currentWidget()
        if not editor_tab:
            return

        qml_editor = editor_tab.property("qml_editor")
        if not qml_editor:
            return

        text, ok = QInputDialog.getText(self, "Find", "Search for:")
        if ok and text:
            qml_editor.find(text)

    def update_qml_status(self, editor_tab=None):
        """Update editor status bar"""
        if editor_tab is None:
            editor_tab = self.workspace_tabs.currentWidget()
        if not editor_tab:
            return

        qml_editor = editor_tab.property("qml_editor")
        qml_status = editor_tab.property("qml_status")

        if qml_editor and qml_status:
            cursor = qml_editor.textCursor()
            line = cursor.blockNumber() + 1
            col = cursor.columnNumber() + 1
            qml_status.setText(f"Ln {line}, Col {col} | UTF-8 | QML")

    def save_image(self):
        """Save image to disk"""
        if not hasattr(self, 'current_image_file') or not self.current_image_file or not self.image_data:
            return
        name = self.current_image_file.get('name', 'image.png')
        path, _ = QFileDialog.getSaveFileName(self, "Save Image", name, "Images (*.png *.jpg *.bmp *.webp)")
        if path:
            with open(path, 'wb') as out:
                out.write(self.image_data)
            self.log(f"Saved image to {path}")

    # ── Activity Switching ──
    def on_activity_changed(self):
        btn = self.sender()
        for b in self.activity_grp:
            b.setChecked(False)
        btn.setChecked(True)

        if btn == self.btn_explorer:
            self.sidebar_title.setText("EXPLORER")
            self.sidebar_stack.setCurrentIndex(0)
        elif btn == self.btn_search:
            self.sidebar_title.setText("SEARCH")
            self.sidebar_stack.setCurrentIndex(1)
        elif btn == self.btn_source:
            self.sidebar_title.setText("SOURCE CONTROL")
            self.sidebar_stack.setCurrentIndex(2)
        elif btn == self.btn_debug:
            self.sidebar_title.setText("RUN & DEBUG")
            self.sidebar_stack.setCurrentIndex(3)
        elif btn == self.btn_extensions:
            self.sidebar_title.setText("EXTENSIONS")
            self.sidebar_stack.setCurrentIndex(4)
        elif btn == self.btn_settings:
            self.sidebar_title.setText("SETTINGS")

    # ── Actions ──
    def analyze_current_file(self):
        if not self.file_path:
            QMessageBox.warning(self, "No File", "Please open a binary first.")
            return
        self.log(f"Running analysis on {self.file_path}")
        # Ensure inspector tab exists
        if self.inspector_tab is None:
            self.inspector_tab = QWidget()
            self.init_inspector_view()
        if self.workspace_tabs.indexOf(self.inspector_tab) != -1:
            self.workspace_tabs.setCurrentWidget(self.inspector_tab)
        else:
            self.add_workspace_tab(self.inspector_tab, "Hex Inspector")
            self.workspace_tabs.setCurrentWidget(self.inspector_tab)

    def apply_patch(self):
        if not self.selected_file:
            QMessageBox.warning(self, "No Selection", "Select a resource to patch.")
            return
        QMessageBox.information(self, "Patch", "Patching functionality ready for implementation.")

    def extract_all(self):
        if not self.file_path or not self.pools:
            QMessageBox.warning(self, "No File", "Open a binary first.")
            return
        out_dir = QFileDialog.getExistingDirectory(self, "Select Output Directory")
        if out_dir:
            total = 0
            for i, pool in enumerate(self.pools):
                pool_dir = os.path.join(out_dir, f"pool_{i+1}")
                os.makedirs(pool_dir, exist_ok=True)
                count = extract_pool_resources(self.data, pool, pool_dir)
                total += count
                self.log(f"Pool {i+1}: extracted {count} files")
            QMessageBox.information(self, "Success", f"Extracted {total} files to {out_dir}")

    def run_terminal_cmd(self):
        cmd = self.term_input.text()
        self.term_output.append(f">>> {cmd}")
        self.term_input.clear()
        self.term_output.append("[NexaResource] Command processed (mock mode)")

    def run_debug_cmd(self):
        cmd = self.debug_input.text()
        self.debug_output.append(f">>> {cmd}")
        self.debug_input.clear()

        # Handle debug commands
        if cmd.strip().lower() == "help":
            self.debug_output.append("Available commands: help, pools, resources, clear")
        elif cmd.strip().lower() == "pools":
            for i, pool in enumerate(self.pools):
                count = pool.get('file_count', len(pool.get('files', [])))
                self.debug_output.append(f"Pool {i+1} [v{pool.get('version', 3)}]: {count} files")
        elif cmd.strip().lower() == "resources":
            for i, pool in enumerate(self.pools):
                self.debug_output.append(f"Pool {i+1}:")
                for f in pool.get('files', [])[:10]:
                    self.debug_output.append(f"  {f.get('path', 'unknown')}")
                if len(pool.get('files', [])) > 10:
                    self.debug_output.append(f"  ... and {len(pool.get('files', [])) - 10} more")
        elif cmd.strip().lower() == "clear":
            self.debug_output.clear()
        else:
            self.debug_output.append(f"[NexaResource] Unknown command: {cmd}. Type 'help' for available commands.")

    def search_resources(self, text):
        if not text or not self.pools:
            return
        self.search_results.clear()
        for i, pool in enumerate(self.pools):
            for f in pool.get('files', []):
                if text.lower() in f.get('path', '').lower():
                    item = QListWidgetItem(f"Pool {i+1} › {f.get('path', '')}")
                    item.setData(Qt.UserRole, f)
                    self.search_results.addItem(item)

    def show_search(self):
        self.btn_search.setChecked(True)
        self.on_activity_changed()

    def toggle_sidebar(self):
        self.sidebar.setVisible(not self.sidebar.isVisible())

    def tile_windows_horizontally(self):
        self.log("Window layout tiled horizontally")

    def tile_windows_vertically(self):
        self.log("Window layout tiled vertically")

    def cascade_windows(self):
        self.log("Window layout cascaded")

    def close_all_tabs(self):
        # Close all tabs except Welcome tab
        count = self.workspace_tabs.count()
        for index in reversed(range(count)):
            widget = self.workspace_tabs.widget(index)
            if widget != self.welcome_tab:
                self.workspace_tabs.removeTab(index)
        self.log("Closed all tabs")

    def close_workspace_tab(self, index):
        widget = self.workspace_tabs.widget(index)
        if widget != self.welcome_tab:
            self.workspace_tabs.removeTab(index)

    def log(self, msg):
        self.output_log.append(f"[NexaResource] {msg}")
        print(f"[NexaResource] {msg}")

    def show_about(self):
        QMessageBox.about(self, "About NexaResource IDE",
            f"{APP_NAME} v{APP_VERSION}\n\n"
            "Advanced Qt Binary Inspection & Patching IDE\n"
            "Features: Binary exploration, Qt resource discovery, "
            "QML source workspace, resource patching, and more.\n\n"
            "Built with PySide6")

    def apply_global_styles(self):
        self.setStyleSheet(ui.stylesheet())

    def on_resource_context_menu(self, pos):
        item = self.resource_tree.itemAt(pos)
        if not item: return
        f = item.data(0, Qt.UserRole)
        if not f: return

        menu = QMenu()
        edit_act = QAction("Open in Editor", self)
        edit_act.triggered.connect(lambda: self.open_resource_in_editor(f))
        menu.addAction(edit_act)

        menu.addSeparator()

        extract_act = QAction("Extract Resource...", self)
        extract_act.triggered.connect(lambda: self.extract_selected(item))
        menu.addAction(extract_act)

        hex_act = QAction("View Hex Data", self)
        hex_act.triggered.connect(lambda: self.update_hex_view(f))
        menu.addAction(hex_act)

        patch_act = QAction("Patch Resource...", self)
        menu.addAction(patch_act)

        menu.addSeparator()

        copy_path_act = QAction("Copy Path", self)
        copy_path_act.triggered.connect(lambda: QApplication.clipboard().setText(f.get('path', '')))
        menu.addAction(copy_path_act)

        menu.exec(self.resource_tree.viewport().mapToGlobal(pos))

    def extract_selected(self, item):
        f = item.data(0, Qt.UserRole)
        if not f: return
        path, _ = QFileDialog.getSaveFileName(self, "Extract Resource", f.get('name', 'file.bin'))
        if path:
            try:
                raw = read_file(self.data, f)
                if raw:
                    with open(path, "wb") as out:
                        out.write(raw)
                    self.log(f"Extracted {f.get('name')} to {path}")
                    QMessageBox.information(self, "Success", f"Extracted to {path}")
            except Exception as e:
                QMessageBox.critical(self, "Error", f"Extraction failed:\n{e}")

    def on_tab_changed(self, index):
        """Handle tab change events"""
        widget = self.workspace_tabs.widget(index)
        if widget == self.welcome_tab:
            self.breadcrumb_label.setText("Welcome")
            self.breadcrumb_icon.setText("◇")
        elif widget == self.inspector_tab:
            self.breadcrumb_label.setText("Hex Inspector")
            self.breadcrumb_icon.setText("◈")
        elif widget and widget.property("file_info") is not None:
            # Per-file QML editor tab
            f = widget.property("file_info")
            self.breadcrumb_label.setText(f"Resources / QML / {f.get('name', '')}")
            self.breadcrumb_icon.setText("▤")
        elif widget == self.image_viewer_tab:
            self.breadcrumb_label.setText("Image Viewer")
            self.breadcrumb_icon.setText("▣")


def create_app(argv=None):
    """One place to build the QApplication: Fusion + matching palette."""
    app = QApplication.instance() or QApplication(argv or sys.argv)
    app.setApplicationName(APP_NAME)
    app.setStyle("Fusion")
    ui.palette(app)
    return app


if __name__ == "__main__":
    app = create_app(sys.argv)
    window = NexaResourceIDE()
    window.show()
    sys.exit(app.exec())