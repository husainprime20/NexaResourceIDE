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
    QSplitterHandle, QScrollBar, QStyle, QStyleOption, QAbstractItemView, QTabBar,
    QDialog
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

try:
    from gui.version import APP_NAME, APP_VERSION  # single source of truth
except Exception:
    APP_NAME, APP_VERSION = "NexaResource IDE", "3.3.2"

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

EDITABLE_TEXT_EXTS = frozenset({
    '.qml', '.js', '.mjs', '.es6', '.json', '.txt', '.md', '.xml', '.qrc', '.html', '.htm',
    '.css', '.qss', '.ini', '.cfg', '.conf', '.ui', '.cpp', '.h', '.hpp', '.c',
    '.ts', '.yaml', '.yml', '.csv', '.log', '.frag', '.vert', '.glsl',
})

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
            with open(self.file_path, "rb") as f:
                data = f.read()

            # Parse the in-memory image rather than keeping a file-backed PE
            # mmap alive. Windows can otherwise refuse the later atomic write.
            pe = pefile.PE(data=data, fast_load=True)
            try:
                pe_info = {
                    'machine': int(pe.FILE_HEADER.Machine),
                    'section_count': int(pe.FILE_HEADER.NumberOfSections),
                    'timestamp': int(pe.FILE_HEADER.TimeDateStamp),
                    'sections': [
                        {
                            'name': s.Name.decode('latin-1', errors='replace').rstrip(chr(0)),
                            'va': int(s.VirtualAddress),
                            'raw_size': int(s.SizeOfRawData),
                        }
                        for s in pe.sections
                    ],
                }
            finally:
                pe.close()

            self.signals.progress.emit(40, "Reading binary data...")
            self.signals.progress.emit(55, "Scanning for Qt resource pools...")
            pools = scan_resources(self.file_path)

            self.signals.progress.emit(80, "Processing pool metadata...")
            for pool in pools:
                files = pool.get('files', [])
                pool['file_count'] = len(files)
                pool['total_size'] = sum(f.get('size', 0) for f in files)

            self.signals.progress.emit(100, "Scan complete")
            self.signals.finished.emit({
                'pe_info': pe_info,
                'data': data,
                'pools': pools,
                'file_path': self.file_path
            })
        except Exception:
            self.signals.error.emit(traceback.format_exc())


class PatchWorker(QRunnable):
    """Run the shared verified patch engine without blocking the Qt UI."""
    def __init__(self, file_path, data, pools, pool_index, file_index, content):
        super().__init__()
        self.file_path = file_path
        self.data = data
        self.pools = pools
        self.pool_index = pool_index
        self.file_index = file_index
        self.content = content
        self.signals = WorkerSignals()

    def run(self):
        try:
            self.signals.progress.emit(15, "Fresh-scanning the selected executable…")
            from gui.webapi import Api
            api = Api()
            api._path = self.file_path
            api._data = self.data
            api._pools = self.pools
            self.signals.progress.emit(45, "Writing, backing up, and verifying the resource…")
            result = api.patch_resource(self.pool_index, self.file_index, self.content)
            self.signals.progress.emit(100, "Patch operation finished")
            self.signals.finished.emit(result)
        except Exception:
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
        self.setFixedSize(44, 44)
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



# ─── v3 Widgets ──────────────────────────────────────────────────────

class HeroBand(QFrame):
    """Gradient hero with painted wave + stats slots."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("welcome_band")
        self.setMinimumHeight(168)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        grad = QLinearGradient(r.topLeft(), r.bottomRight())
        grad.setColorAt(0, QColor("#13202E"))
        grad.setColorAt(0.55, QColor("#1A1B3A"))
        grad.setColorAt(1, QColor("#0E2A33"))
        p.setBrush(grad)
        p.setPen(QPen(QColor(ui.BORDER), 1.0))
        p.drawRoundedRect(r, 14, 14)
        # wave lines
        import math as _m
        w, h = self.width(), self.height()
        for idx, (col, amp, ph) in enumerate([
            (QColor(34, 211, 238, 90), 18, 0.0),
            (QColor(139, 124, 246, 70), 26, 1.4),
            (QColor(34, 211, 238, 40), 34, 2.8),
        ]):
            path = QPainterPath()
            for x in range(0, int(w), 8):
                y = h - 28 + _m.sin(x / w * 6.28 + ph) * amp * (x / max(w,1))
                if x == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            p.setPen(QPen(col, 1.4))
            p.setBrush(Qt.NoBrush)
            p.drawPath(path)
        # dots row
        p.setPen(Qt.NoPen)
        for i in range(28):
            x = 24 + i * (w - 48) / 27
            p.setBrush(QColor(255,255,255, 18))
            p.drawEllipse(QPointF(x, h - 10), 1.2, 1.2)


class StatCard(QFrame):
    def __init__(self, label, value="0", accent=COLOR_ACCENT, parent=None):
        super().__init__(parent)
        self.setObjectName("stat_card")
        self.setMinimumHeight(64)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        col = QVBoxLayout(self)
        col.setContentsMargins(14, 10, 14, 10)
        col.setSpacing(2)
        self._accent = QColor(accent)
        self.value_label = QLabel(value)
        self.value_label.setObjectName("stat_value")
        self.value_label.setStyleSheet(f"color: {accent};")
        col.addWidget(self.value_label)
        lab = QLabel(label.upper())
        lab.setObjectName("stat_label")
        col.addWidget(lab)
    def set_value(self, v):
        self.value_label.setText(str(v))


class EmptyState(QWidget):
    """Icon + title + subtitle + optional action button, centered."""
    def __init__(self, icon, title, subtitle, action_text=None, on_action=None, parent=None):
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setContentsMargins(20, 24, 20, 24)
        col.setSpacing(6)
        col.setAlignment(Qt.AlignCenter)
        ic = QLabel(icon)
        ic.setObjectName("empty_icon")
        ic.setAlignment(Qt.AlignCenter)
        col.addWidget(ic)
        t = QLabel(title)
        t.setObjectName("empty_title")
        t.setAlignment(Qt.AlignCenter)
        col.addWidget(t)
        s = QLabel(subtitle)
        s.setObjectName("empty_sub")
        s.setAlignment(Qt.AlignCenter)
        s.setWordWrap(True)
        col.addWidget(s)
        if action_text and on_action:
            btn = QPushButton(action_text)
            btn.setObjectName("ghost_button")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(on_action)
            row = QHBoxLayout()
            row.addStretch()
            row.addWidget(btn)
            row.addStretch()
            col.addLayout(row)


def make_section_header(title, count_text=None, parent=None):
    frame = QFrame(parent)
    frame.setObjectName("section_header")
    frame.setFixedHeight(36)
    row = QHBoxLayout(frame)
    row.setContentsMargins(14, 0, 10, 0)
    row.setSpacing(8)
    label = QLabel(title.upper())
    label.setObjectName("section_title")
    row.addWidget(label)
    if count_text is not None:
        badge = QLabel(str(count_text))
        badge.setObjectName("section_count")
        row.addWidget(badge)
        frame.count_badge = badge
    row.addStretch()
    return frame


def file_glyph(name):
    n = (name or "").lower()
    if n.endswith(".qml"): return "◆"
    if n.endswith((".js", ".mjs")): return "JS"
    if n.endswith((".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp")): return "▣"
    if n.endswith(".svg"): return "◈"
    if n.endswith((".json", ".xml")): return "{}"
    if n.endswith((".qss", ".css")): return "#"
    if n.endswith((".txt", ".md")): return "≡"
    return "▤"



# ─── Main Window ──────────────────────────────────────────────────────

class CommandPalette(QDialog):
    """Ctrl+K quick command palette — type to filter, Enter to run."""

    def __init__(self, commands, parent=None):
        super().__init__(parent)
        self._commands = commands
        self.setObjectName("command_palette")
        self.setWindowFlags(Qt.Popup | Qt.FramelessWindowHint)
        self.setModal(True)
        self.resize(560, 400)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        frame = QFrame()
        frame.setObjectName("palette_frame")
        outer.addWidget(frame)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        self.input = QLineEdit()
        self.input.setObjectName("palette_input")
        self.input.setPlaceholderText("Type a command…")
        self.input.textChanged.connect(self._refilter)
        self.input.installEventFilter(self)
        layout.addWidget(self.input)

        self.list = QListWidget()
        self.list.setObjectName("palette_list")
        self.list.setUniformRowHeights(True)
        self.list.setFocusPolicy(Qt.NoFocus)
        self.list.itemDoubleClicked.connect(lambda _item: self._activate())
        layout.addWidget(self.list)

        self.empty = QLabel("No matching commands")
        self.empty.setObjectName("palette_empty")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.setVisible(False)
        layout.addWidget(self.empty)

        self._visible_rows = []
        self._refilter("")

    @staticmethod
    def _matches(needle, haystack):
        it = iter(haystack.lower())
        return all(ch in it for ch in needle.lower())

    def _refilter(self, text):
        needle = text.strip()
        self.list.clear()
        self._visible_rows = []
        for label, hint, slot in self._commands:
            if needle and not (self._matches(needle, label) or needle.lower() in label.lower()):
                continue
            row = QListWidgetItem(f"  {label}")
            row.setToolTip(hint)
            row.setData(Qt.UserRole, slot)
            self.list.addItem(row)
            self._visible_rows.append(slot)
        self.list.setVisible(bool(self.list.count()))
        self.empty.setVisible(not self.list.count())
        if self.list.count():
            self.list.setCurrentRow(0)

    def eventFilter(self, obj, event):
        if obj is self.input and event.type() == QEvent.KeyPress:
            if event.key() in (Qt.Key_Down, Qt.Key_Up):
                row = self.list.currentRow()
                row += 1 if event.key() == Qt.Key_Down else -1
                self.list.setCurrentRow(max(0, min(self.list.count() - 1, row)))
                return True
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                self._activate()
                return True
            if event.key() == Qt.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, event)

    def _activate(self):
        item = self.list.currentItem()
        if item is None:
            return
        slot = item.data(Qt.UserRole)
        self.close()
        if callable(slot):
            slot()

    def showEvent(self, event):
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is not None:
            geo = parent.geometry()
            self.move(geo.x() + (geo.width() - self.width()) // 2, geo.y() + 90)
        self.input.setFocus()


class NexaResourceIDE(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.resize(1680, 1020)
        self.setMinimumSize(1280, 820)
        self.setAcceptDrops(True)

        # State
        self.file_path = None
        self.pe_info = None
        self.data = None
        self.pools = []
        self.selected_file = None
        self.is_loading = False
        self.patch_running = False
        self.patch_actions = []
        self._active_patch_worker = None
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

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if url.toLocalFile() and os.path.isfile(url.toLocalFile()):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path and os.path.isfile(path):
                self.settings.setValue("last_dir", os.path.dirname(path))
                self.start_scan(path)
                self.status_msg.setText(f"Dropped: {os.path.basename(path)}")
                return

    def init_ui(self):
        # ── Main container ──────────────────────────────────────────
        central_widget = QWidget()
        central_widget.setObjectName("central_container")
        self.setCentralWidget(central_widget)
        self.main_layout = QHBoxLayout(central_widget)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        # ── Activity rail (60px, logo + 5 views + settings) ─────────
        self.activity_bar = QFrame()
        self.activity_bar.setObjectName("activity_bar")
        self.activity_bar.setFixedWidth(ui.RAIL_W)
        activity_layout = QVBoxLayout(self.activity_bar)
        activity_layout.setContentsMargins(0, 10, 0, 10)
        activity_layout.setSpacing(4)

        self.logo_label = QLabel("N")
        self.logo_label.setObjectName("brand_tile")
        self.logo_label.setAlignment(Qt.AlignCenter)
        self.logo_label.setFixedSize(38, 38)
        self.logo_label.setToolTip(f"{APP_NAME} {APP_VERSION} — Qt resource workbench")
        activity_layout.addWidget(self.logo_label, 0, Qt.AlignHCenter)
        activity_layout.addSpacing(14)

        self.btn_explorer = ActivityButton("explorer")
        self.btn_search = ActivityButton("search")
        self.btn_source = ActivityButton("branch")
        self.btn_debug = ActivityButton("play")
        self.btn_extensions = ActivityButton("grid")
        self.btn_settings = ActivityButton("settings")
        self.btn_explorer.setChecked(True)

        rail_items = (
            (self.btn_explorer, "Explorer", "Explorer — pools & resource tree (Ctrl+Shift+E)"),
            (self.btn_search, "Search", "Search resources (Ctrl+F)"),
            (self.btn_source, "Pools", "Pool overview"),
            (self.btn_debug, "Debug", "Run & debug console"),
            (self.btn_extensions, "Tools", "Tools & extensions"),
        )
        for btn, caption, tip in rail_items:
            btn.setToolTip(tip)
            btn.clicked.connect(self.on_activity_changed)
            activity_layout.addWidget(RailItem(btn, caption), 0, Qt.AlignHCenter)

        activity_layout.addStretch()
        self.btn_settings.setToolTip("Settings & about")
        self.btn_settings.clicked.connect(self.on_activity_changed)
        activity_layout.addWidget(RailItem(self.btn_settings, "Settings"), 0, Qt.AlignHCenter)
        self.activity_grp = [
            self.btn_explorer, self.btn_search, self.btn_source,
            self.btn_debug, self.btn_extensions, self.btn_settings,
        ]

        # ── Main splitter ───────────────────────────────────────────
        self.main_splitter = QSplitter(Qt.Horizontal)
        self.main_splitter.setObjectName("main_splitter")
        self.main_splitter.setHandleWidth(5)
        self.main_splitter.setChildrenCollapsible(False)

        # ── Sidebar ─────────────────────────────────────────────────
        self.sidebar = QFrame()
        self.sidebar.setObjectName("sidebar")
        self.sidebar.setMinimumWidth(260)
        self.sidebar.setMaximumWidth(520)
        sidebar_layout = QVBoxLayout(self.sidebar)
        sidebar_layout.setContentsMargins(0, 0, 0, 0)
        sidebar_layout.setSpacing(0)

        self.sidebar_header = QFrame()
        self.sidebar_header.setFixedHeight(48)
        header_layout = QHBoxLayout(self.sidebar_header)
        header_layout.setContentsMargins(14, 0, 8, 0)
        header_layout.setSpacing(8)
        self.sidebar_title = QLabel("EXPLORER")
        self.sidebar_title.setObjectName("panel_title")
        header_layout.addWidget(self.sidebar_title)
        header_layout.addStretch()
        self.sidebar_status = StatusIndicator()
        header_layout.addWidget(self.sidebar_status)
        close_sidebar_btn = QPushButton("✕")
        close_sidebar_btn.setObjectName("icon_button")
        close_sidebar_btn.setFixedSize(22, 22)
        close_sidebar_btn.setCursor(Qt.PointingHandCursor)
        close_sidebar_btn.setToolTip("Hide sidebar (Ctrl+B)")
        close_sidebar_btn.clicked.connect(self.toggle_sidebar)
        header_layout.addWidget(close_sidebar_btn)
        sidebar_layout.addWidget(self.sidebar_header)

        # Binary chip under header
        self.file_chip = QLabel("No binary loaded")
        self.file_chip.setObjectName("file_chip")
        self.file_chip.setContentsMargins(10, 4, 10, 4)
        self.file_chip.setToolTip("Currently loaded binary")
        sidebar_layout.addWidget(self.file_chip)
        chip_pad = QWidget()
        chip_pad.setFixedHeight(6)
        sidebar_layout.addWidget(chip_pad)

        self.sidebar_stack = QStackedWidget()

        # --- Explorer page ---
        self.explorer_page = QWidget()
        exp_layout = QVBoxLayout(self.explorer_page)
        exp_layout.setContentsMargins(0, 0, 0, 0)
        exp_layout.setSpacing(0)

        # Sidebar search (always visible in explorer)
        search_row = QHBoxLayout()
        search_row.setContentsMargins(12, 4, 12, 8)
        search_row.setSpacing(6)
        self.sidebar_search = QLineEdit()
        self.sidebar_search.setObjectName("sidebar_search")
        self.sidebar_search.setPlaceholderText("Filter resources…  ( / )")
        self.sidebar_search.textChanged.connect(self.search_resources)
        search_row.addWidget(self.sidebar_search)
        exp_layout.addLayout(search_row)

        _pool_hdr = make_section_header("Resource pools", "0")
        exp_layout.addWidget(_pool_hdr)
        self.pool_count_badge = _pool_hdr.count_badge
        self.pool_hint = QLabel("Open a binary to scan its Qt resource pools.")
        self.pool_hint.setVisible(False)
        self.pool_hint.setWordWrap(True)
        self.pool_hint.setContentsMargins(16, 6, 16, 6)
        self.pool_hint.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; font-size: 11px; background: transparent;")
        exp_layout.addWidget(self.pool_hint)
        self.pool_list = QListWidget()
        self.pool_list.setObjectName("pool_list")
        self.pool_list.setMinimumHeight(72)
        self.pool_list.setMaximumHeight(180)
        self.pool_list.currentRowChanged.connect(self.on_pool_selected)
        self.pool_list.setVisible(False)
        exp_layout.addWidget(self.pool_list)

        self.pool_empty_state = EmptyState(
            "▦", "No pools yet",
            "Open a .exe / .dll and press Analyze (F5) to discover its Qt resource pools.",
            "Open binary", self.open_file,
        )
        exp_layout.addWidget(self.pool_empty_state)

        _tree_hdr = make_section_header("Resource tree", "0")
        exp_layout.addWidget(_tree_hdr)
        self.tree_count_badge = _tree_hdr.count_badge
        self.tree_hint = QLabel("Select a pool to browse its files. Double-click a file to open it.")
        self.tree_hint.setVisible(False)
        self.tree_hint.setWordWrap(True)
        self.tree_hint.setContentsMargins(16, 6, 16, 6)
        self.tree_hint.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; font-size: 11px; background: transparent;")
        exp_layout.addWidget(self.tree_hint)

        self.tree_empty_state = EmptyState(
            "▤", "Nothing to show",
            "The resource tree appears here after a successful scan.",
        )
        exp_layout.addWidget(self.tree_empty_state)

        self.resource_tree = QTreeWidget()
        self.resource_tree.setObjectName("resource_tree")
        self.resource_tree.setHeaderLabels(["Name", "Size"])
        self.resource_tree.setColumnWidth(0, 190)
        self.resource_tree.setIndentation(14)
        self.resource_tree.setUniformRowHeights(True)
        self.resource_tree.itemSelectionChanged.connect(self.on_resource_selected)
        self.resource_tree.itemDoubleClicked.connect(lambda item, col: self.open_resource_in_editor(item.data(0, Qt.UserRole)) if item.data(0, Qt.UserRole) else None)
        self.resource_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.resource_tree.customContextMenuRequested.connect(self.on_resource_context_menu)
        self.resource_tree.setVisible(False)
        exp_layout.addWidget(self.resource_tree, 1)

        exp_layout.addWidget(make_section_header("Outline", None))
        self.outline_tree = QTreeWidget()
        self.outline_tree.setObjectName("outline_tree")
        self.outline_tree.setFixedHeight(110)
        self.outline_tree.setHeaderHidden(True)
        no_outline = QTreeWidgetItem(["No outline — open a binary to see the type breakdown"])
        no_outline.setForeground(0, QBrush(QColor(COLOR_TEXT_MUTED)))
        self.outline_tree.addTopLevelItem(no_outline)
        exp_layout.addWidget(self.outline_tree)

        # Sidebar footer stats
        self.sidebar_footer = QLabel("Ready — no binary loaded")
        self.sidebar_footer.setObjectName("status_text")
        self.sidebar_footer.setContentsMargins(14, 6, 14, 8)
        self.sidebar_footer.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; font-size: 10px; border-top: 1px solid {ui.BORDER_SOFT};")
        exp_layout.addWidget(self.sidebar_footer)

        self.sidebar_stack.addWidget(self.explorer_page)

        # --- Search page ---
        self.search_page = QWidget()
        search_layout = QVBoxLayout(self.search_page)
        search_layout.setContentsMargins(12, 10, 12, 12)
        search_layout.setSpacing(10)
        self.search_input = QLineEdit()
        self.search_input.setObjectName("sidebar_search")
        self.search_input.setPlaceholderText("Filter by name or path…")
        self.search_input.textChanged.connect(self.search_resources)
        search_layout.addWidget(self.search_input)
        self.search_results = QListWidget()
        self.search_results.itemDoubleClicked.connect(self._open_search_result)
        search_layout.addWidget(self.search_results, 1)
        self.search_hint = QLabel("Type to filter across all pools. Double-click a result to open it.")
        self.search_hint.setWordWrap(True)
        self.search_hint.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; font-size: 11px;")
        search_layout.addWidget(self.search_hint)
        self.sidebar_stack.addWidget(self.search_page)

        # --- Pools overview page ---
        self.source_page = QWidget()
        source_layout = QVBoxLayout(self.source_page)
        source_layout.setContentsMargins(12, 10, 12, 12)
        source_layout.setSpacing(10)
        source_layout.addWidget(make_section_header("Pool overview"))
        self.source_changes = QTreeWidget()
        self.source_changes.setHeaderLabels(["Pool", "Files", "Size"])
        self.source_changes.setColumnWidth(0, 110)
        source_layout.addWidget(self.source_changes, 1)
        self.pool_overview_hint = QLabel("Per-pool file counts and total payload size appear here after a scan.")
        self.pool_overview_hint.setWordWrap(True)
        self.pool_overview_hint.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; font-size: 11px;")
        source_layout.addWidget(self.pool_overview_hint)
        self.sidebar_stack.addWidget(self.source_page)

        # --- Run & debug page ---
        self.debug_page = QWidget()
        debug_layout = QVBoxLayout(self.debug_page)
        debug_layout.setContentsMargins(12, 10, 12, 12)
        debug_layout.setSpacing(10)
        debug_layout.addWidget(make_section_header("Run & debug"))
        self.debug_configs = QListWidget()
        self.debug_configs.addItems(["Attach to Process", "Launch Binary", "Debug QML"])
        debug_layout.addWidget(self.debug_configs)
        debug_btns = QHBoxLayout()
        debug_btns.setSpacing(8)
        btn_run = QPushButton("▶  Run")
        btn_run.setObjectName("primary_button")
        btn_run.clicked.connect(lambda: self.log("Run requested — launch the binary externally, then attach."))
        btn_debug = QPushButton("⬤  Debug")
        btn_debug.setObjectName("danger_button")
        btn_debug.clicked.connect(lambda: self.log("Debug console is live — type 'help' below."))
        debug_btns.addWidget(btn_run)
        debug_btns.addWidget(btn_debug)
        debug_layout.addLayout(debug_btns)
        _tip = QLabel("Tip: use the DEBUG CONSOLE tab in the bottom panel for pool/resource commands.")
        _tip.setWordWrap(True)
        _tip.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; font-size: 11px;")
        debug_layout.addWidget(_tip)
        debug_layout.addStretch()
        self.sidebar_stack.addWidget(self.debug_page)

        # --- Tools page ---
        self.extensions_page = QWidget()
        ext_layout = QVBoxLayout(self.extensions_page)
        ext_layout.setContentsMargins(12, 10, 12, 12)
        ext_layout.setSpacing(10)
        ext_layout.addWidget(make_section_header("Tools"))
        self.extensions_list = QListWidget()
        self.extensions_list.addItems([
            "Qt Resource Scanner — built in",
            "QML Formatter — built in (Format action)",
            "Binary Diff — coming soon",
            "Hex Editor Pro — built in (Hex Inspector)",
        ])
        ext_layout.addWidget(self.extensions_list, 1)
        ext_btn = QPushButton("Extract all resources…")
        ext_btn.setObjectName("ghost_button")
        ext_btn.clicked.connect(self.extract_all)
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
        self.breadcrumb_bar.setObjectName("breadcrumb_bar")
        self.breadcrumb_bar.setFixedHeight(36)
        breadcrumb_layout = QHBoxLayout(self.breadcrumb_bar)
        breadcrumb_layout.setContentsMargins(12, 0, 10, 0)
        breadcrumb_layout.setSpacing(6)
        self.breadcrumb_icon = QLabel("◇")
        self.breadcrumb_icon.setFixedWidth(18)
        self.breadcrumb_icon.setStyleSheet(f"color: {COLOR_ACCENT}; font-size: 13px;")
        breadcrumb_layout.addWidget(self.breadcrumb_icon)
        self.breadcrumb_label = QLabel("Welcome")
        self.breadcrumb_label.setStyleSheet(f"color: {COLOR_TEXT_SECONDARY}; font-size: 12px;")
        breadcrumb_layout.addWidget(self.breadcrumb_label)
        breadcrumb_layout.addStretch()
        self.breadcrumb_badge = QLabel("")
        self.breadcrumb_badge.setObjectName("badge")
        self.breadcrumb_badge.setVisible(False)
        breadcrumb_layout.addWidget(self.breadcrumb_badge)
        refresh_btn = QPushButton("↻")
        refresh_btn.setObjectName("icon_button")
        refresh_btn.setFixedSize(24, 24)
        refresh_btn.setCursor(Qt.PointingHandCursor)
        refresh_btn.setToolTip("Reload view")
        refresh_btn.clicked.connect(lambda: self.log("View reloaded."))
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

        # Bottom panel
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
        self.term_input.setPlaceholderText("nexaresource>  — try: help, pools, resources, clear")
        self.term_input.returnPressed.connect(self.run_terminal_cmd)
        term_layout.addWidget(self.term_output, 1)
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
        self.debug_input.setPlaceholderText("Debug Console>  — try: help, pools, resources, clear")
        self.debug_input.returnPressed.connect(self.run_debug_cmd)
        dc_layout.addWidget(self.debug_output, 1)
        dc_layout.addWidget(self.debug_input)
        self.bottom_panel.addTab(self.debug_console, "DEBUG CONSOLE")

        self.problems_list = QTreeWidget()
        self.problems_list.setHeaderLabels(["File", "Description", "Line"])
        self.bottom_panel.addTab(self.problems_list, "PROBLEMS (0)")

        self.bottom_container = QWidget()
        bottom_container_layout = QVBoxLayout(self.bottom_container)
        bottom_container_layout.setContentsMargins(0, 0, 0, 0)
        bottom_container_layout.setSpacing(0)
        self.bottom_header = QFrame()
        self.bottom_header.setFixedHeight(30)
        self.bottom_header.setObjectName("bottom_header")
        bh_layout = QHBoxLayout(self.bottom_header)
        bh_layout.setContentsMargins(10, 0, 8, 0)
        bh_layout.setSpacing(8)
        self.bottom_title = QLabel("PANEL")
        self.bottom_title.setObjectName("panel_title")
        bh_layout.addWidget(self.bottom_title)
        bh_layout.addStretch()
        clear_btn = QPushButton("Clear")
        clear_btn.setObjectName("icon_button")
        clear_btn.setCursor(Qt.PointingHandCursor)
        clear_btn.setToolTip("Clear output")
        clear_btn.clicked.connect(lambda: self.output_log.clear())
        bh_layout.addWidget(clear_btn)
        self.bottom_collapse_btn = QPushButton("▲")
        self.bottom_collapse_btn.setObjectName("icon_button")
        self.bottom_collapse_btn.setFixedSize(22, 22)
        self.bottom_collapse_btn.setCursor(Qt.PointingHandCursor)
        self.bottom_collapse_btn.setToolTip("Collapse bottom panel")
        self.bottom_collapse_btn.clicked.connect(self.toggle_bottom_panel)
        bh_layout.addWidget(self.bottom_collapse_btn)
        close_bottom_btn = QPushButton("✕")
        close_bottom_btn.setObjectName("icon_button")
        close_bottom_btn.setFixedSize(22, 22)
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
        # Global shortcuts
        from PySide6.QtGui import QShortcut as _QS
        _QS(QKeySequence("Ctrl+`"), self, activated=self.toggle_bottom_panel)
        _QS(QKeySequence("/"), self, activated=lambda: (self.btn_search.setChecked(True), self.sidebar_title.setText("SEARCH"), self.sidebar_stack.setCurrentIndex(1), self.search_input.setFocus()))

        # ── Inspector (right) ───────────────────────────────────────
        self.right_sidebar = QFrame()
        self.right_sidebar.setObjectName("right_sidebar")
        self.right_sidebar.setMinimumWidth(260)
        self.right_sidebar.setMaximumWidth(520)
        right_layout = QVBoxLayout(self.right_sidebar)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)

        right_header = QFrame()
        right_header.setFixedHeight(48)
        rh_layout = QHBoxLayout(right_header)
        rh_layout.setContentsMargins(14, 0, 8, 0)
        rh_layout.setSpacing(8)
        rh_label = QLabel("INSPECTOR")
        rh_label.setObjectName("panel_title")
        rh_layout.addWidget(rh_label)
        rh_layout.addStretch()
        close_right_btn = QPushButton("✕")
        close_right_btn.setObjectName("icon_button")
        close_right_btn.setFixedSize(22, 22)
        close_right_btn.setCursor(Qt.PointingHandCursor)
        close_right_btn.setToolTip("Hide inspector")
        close_right_btn.clicked.connect(self.toggle_right_sidebar)
        rh_layout.addWidget(close_right_btn)
        right_layout.addWidget(right_header)

        # File card (top of inspector)
        self.file_card = QFrame()
        self.file_card.setObjectName("file_card")
        self.file_card.setContentsMargins(0, 0, 0, 0)
        fc_layout = QHBoxLayout(self.file_card)
        fc_layout.setContentsMargins(12, 10, 12, 10)
        fc_layout.setSpacing(12)
        self.file_card_icon = QLabel("▤")
        self.file_card_icon.setFixedSize(44, 44)
        self.file_card_icon.setAlignment(Qt.AlignCenter)
        self.file_card_icon.setStyleSheet(
            f"background: {ui.A_SOFT}; color: {COLOR_ACCENT}; border-radius: 9px; font-size: 18px;"
        )
        fc_layout.addWidget(self.file_card_icon)
        fc_text = QVBoxLayout()
        fc_text.setSpacing(2)
        fc_text.setContentsMargins(0, 0, 0, 0)
        self.file_card_name = QLabel("No resource selected")
        self.file_card_name.setObjectName("file_card_name")
        self.file_card_name.setWordWrap(True)
        fc_text.addWidget(self.file_card_name)
        self.file_card_path = QLabel("Select a file in the tree to inspect it")
        self.file_card_path.setObjectName("file_card_path")
        self.file_card_path.setWordWrap(True)
        fc_text.addWidget(self.file_card_path)
        fc_layout.addLayout(fc_text, 1)
        right_layout.addWidget(self.file_card)
        card_pad = QWidget()
        card_pad.setFixedHeight(8)
        right_layout.addWidget(card_pad)

        # Inspector actions
        insp_actions = QHBoxLayout()
        insp_actions.setContentsMargins(12, 0, 12, 8)
        insp_actions.setSpacing(6)
        self.btn_insp_open = QPushButton("Open")
        self.btn_insp_open.setObjectName("primary_button")
        self.btn_insp_open.setCursor(Qt.PointingHandCursor)
        self.btn_insp_open.clicked.connect(lambda: self.open_resource_in_editor(self.selected_file) if self.selected_file else None)
        insp_actions.addWidget(self.btn_insp_open)
        self.btn_insp_extract = QPushButton("Extract")
        self.btn_insp_extract.setObjectName("ghost_button")
        self.btn_insp_extract.setCursor(Qt.PointingHandCursor)
        self.btn_insp_extract.clicked.connect(self._extract_selected_from_inspector)
        insp_actions.addWidget(self.btn_insp_extract)
        self.btn_insp_copy = QPushButton("Copy path")
        self.btn_insp_copy.setObjectName("ghost_button")
        self.btn_insp_copy.setCursor(Qt.PointingHandCursor)
        self.btn_insp_copy.clicked.connect(lambda: QApplication.clipboard().setText(self.selected_file.get("path", "") if self.selected_file else ""))
        insp_actions.addWidget(self.btn_insp_copy)
        right_layout.addLayout(insp_actions)

        self.prop_tab = QWidget()
        prop_layout = QVBoxLayout(self.prop_tab)
        prop_layout.setContentsMargins(0, 0, 0, 0)
        prop_layout.setSpacing(0)
        prop_layout.addWidget(make_section_header("Properties"))
        self.prop_tree = QTreeWidget()
        self.prop_tree.setObjectName("prop_tree")
        self.prop_tree.setHeaderLabels(["Property", "Value"])
        self.prop_tree.setColumnWidth(0, 120)
        self.prop_tree.setIndentation(10)
        self.prop_tree.setAlternatingRowColors(True)
        self.prop_tree.itemSelectionChanged.connect(self.on_prop_selection_changed)
        self.prop_tree.setVisible(False)
        prop_layout.addWidget(self.prop_tree, 1)

        self.inspector_empty_state = EmptyState(
            "◈", "No resource selected",
            "Select a resource from the tree to view its properties, hex preview and actions.",
        )
        prop_layout.addWidget(self.inspector_empty_state, 1)
        right_layout.addWidget(self.prop_tab, 3)

        hex_panel = QWidget()
        hex_layout = QVBoxLayout(hex_panel)
        hex_layout.setContentsMargins(0, 0, 0, 0)
        hex_layout.setSpacing(0)
        hex_layout.addWidget(make_section_header("Hex preview"))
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
            f"color: {COLOR_TEXT_MUTED}; padding: 5px 12px; font-size: 10px;"
            f" border-top: 1px solid {ui.BORDER_SOFT};"
        )
        self.hex_info_label.setFixedHeight(26)
        right_layout.addWidget(self.hex_info_label)

        self.main_splitter.addWidget(self.right_sidebar)
        self.main_splitter.setStretchFactor(0, 0)
        self.main_splitter.setStretchFactor(1, 1)
        self.main_splitter.setStretchFactor(2, 0)

        self.main_layout.addWidget(self.activity_bar)
        self.main_layout.addWidget(self.main_splitter, 1)

        self.init_menu_bar()
        self.init_toolbar()

        self.status_bar = QStatusBar()
        self.status_bar.setSizeGripEnabled(False)
        self.setStatusBar(self.status_bar)
        self.status_msg = QLabel("Ready")
        self.status_msg.setObjectName("status_text")
        self.status_bar.addWidget(self.status_msg, 1)
        self.status_counts = QLabel("0 pools · 0 files")
        self.status_counts.setObjectName("status_text")
        self.status_bar.addPermanentWidget(self.status_counts)
        self.status_file = QLabel("—")
        self.status_file.setObjectName("status_text")
        self.status_bar.addPermanentWidget(self.status_file)
        encoding = QLabel("UTF-8")
        encoding.setObjectName("status_text")
        self.status_bar.addPermanentWidget(encoding)
        version = QLabel(f"v{APP_VERSION}")
        version.setObjectName("status_text")
        self.status_bar.addPermanentWidget(version)
        self.status_pill = QLabel("●  READY")
        self.status_pill.setObjectName("status_pill")
        self.status_bar.addPermanentWidget(self.status_pill)
        self.status_bar.showMessage("Ready")

    def _open_search_result(self, item):
        f = item.data(Qt.UserRole)
        if f:
            # Jump to its pool + select in tree
            for i, pool in enumerate(self.pools):
                if f in pool.get("files", []):
                    self.pool_list.setCurrentRow(i)
                    break
            self.on_resource_selected()
            self.open_resource_in_editor(f)

    def _extract_selected_from_inspector(self):
        if not self.selected_file:
            return
        # Reuse extract_selected with a fake item lookup
        for item in self._iter_tree_items(self.resource_tree):
            if item.data(0, Qt.UserRole) is self.selected_file:
                self.extract_selected(item)
                return
        # Fallback: direct save
        path, _ = QFileDialog.getSaveFileName(self, "Extract Resource", self.selected_file.get("name", "file.bin"))
        if path:
            raw = read_file(self.data, self.selected_file)
            if raw:
                with open(path, "wb") as out:
                    out.write(raw)
                self.log(f"Extracted {self.selected_file.get('name')} to {path}")

    def _iter_tree_items(self, tree):
        stack = [tree.topLevelItem(i) for i in range(tree.topLevelItemCount())]
        while stack:
            item = stack.pop()
            yield item
            stack.extend([item.child(i) for i in range(item.childCount())])


    def showEvent(self, event):
        super().showEvent(event)
        # Apply stored layout sizes after window is shown
        if not hasattr(self, '_layout_initialized'):
            self._layout_initialized = True

            # Default sizes
            self.default_main_sizes = [300, 900, 320]
            self.default_inner_sizes = [700, 220]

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

            # v3: sections are pinned open — clear any legacy collapsed state
            self.settings.remove("collapsed_sections")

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

        # v3: no collapsible sections to persist
        self.settings.remove("collapsed_sections")

        # Save sidebar visibility
        self.settings.setValue("sidebar_visible", self.sidebar.isVisible())
        self.settings.setValue("right_sidebar_visible", self.right_sidebar.isVisible())

        super().closeEvent(event)

    def toggle_section(self, section_name):
        """Sections are always visible in v3; kept for API compatibility."""
        self.log(f"Section '{section_name}' is pinned open in v3.")

    def toggle_right_sidebar(self):
        self.right_sidebar.setVisible(not self.right_sidebar.isVisible())
        if hasattr(self, "btn_toggle_inspector"):
            self.btn_toggle_inspector.setChecked(self.right_sidebar.isVisible())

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
            if hasattr(self, "btn_toggle_panel"):
                self.btn_toggle_panel.setChecked(False)
        else:
            # Expand
            self._bottom_collapsed = False
            expanded_size = getattr(self, '_bottom_expanded_size', 250)
            self.inner_splitter.setSizes([self.inner_splitter.sizes()[0], expanded_size])
            self.bottom_collapse_btn.setText("▲")
            self.bottom_collapse_btn.setToolTip("Collapse bottom panel")
            self.bottom_panel.setVisible(True)
            if hasattr(self, "btn_toggle_panel"):
                self.btn_toggle_panel.setChecked(True)

    def init_toolbar(self):
        toolbar = QToolBar("Command")
        toolbar.setObjectName("main_toolbar")
        toolbar.setMovable(False)
        toolbar.setFloatable(False)
        toolbar.setIconSize(QSize(16, 16))
        self.addToolBar(toolbar)
        self.toolbar = toolbar

        brand = QLabel("◆  NexaResource")
        brand.setStyleSheet(
            f"color: {COLOR_TEXT_PRIMARY}; font-family: '{FONT_HEADINGS}';"
            f" font-size: 13px; font-weight: 700; padding-right: 10px; background: transparent;"
        )
        toolbar.addWidget(brand)
        ver = QLabel(f"v{APP_VERSION}")
        ver.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; font-size: 10px; font-family: '{FONT_CODE}'; padding-right: 8px;")
        toolbar.addWidget(ver)

        open_btn = QPushButton("⤒  Open binary")
        open_btn.setObjectName("primary_button")
        open_btn.setCursor(Qt.PointingHandCursor)
        open_btn.setToolTip("Open a Qt binary (.exe / .dll) — Ctrl+O")
        open_btn.clicked.connect(self.open_file)
        toolbar.addWidget(open_btn)

        for label, slot, tip in (
            ("Analyze", self.analyze_current_file, "Scan pools and resource entries (F5)"),
            ("Patch", self.apply_patch, "Write resource edits back to the image"),
            ("Save", lambda: self.save_qml_file(), "Save the active editor (Ctrl+S)"),
        ):
            btn = QPushButton(label)
            btn.setObjectName("toolbar_button")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setToolTip(tip)
            btn.clicked.connect(slot)
            toolbar.addWidget(btn)
            if label == "Patch":
                self.patch_actions.append(btn)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        spacer.setStyleSheet("background: transparent;")
        toolbar.addWidget(spacer)

        search_box = QLineEdit()
        search_box.setObjectName("command_field")
        search_box.setPlaceholderText("Search resources…  (Ctrl+F)")
        search_box.setFixedWidth(300)
        search_box.textChanged.connect(self.search_resources)
        search_box.returnPressed.connect(self.show_search)
        toolbar.addWidget(search_box)
        self.toolbar_search = search_box

        # Layout toggles (right side)
        self.btn_toggle_sidebar = QPushButton("◧")
        self.btn_toggle_sidebar.setObjectName("toolbar_button")
        self.btn_toggle_sidebar.setCheckable(True)
        self.btn_toggle_sidebar.setChecked(True)
        self.btn_toggle_sidebar.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_sidebar.setToolTip("Toggle sidebar (Ctrl+B)")
        self.btn_toggle_sidebar.clicked.connect(self.toggle_sidebar)
        toolbar.addWidget(self.btn_toggle_sidebar)

        self.btn_toggle_inspector = QPushButton("◨")
        self.btn_toggle_inspector.setObjectName("toolbar_button")
        self.btn_toggle_inspector.setCheckable(True)
        self.btn_toggle_inspector.setChecked(True)
        self.btn_toggle_inspector.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_inspector.setToolTip("Toggle inspector")
        self.btn_toggle_inspector.clicked.connect(self.toggle_right_sidebar)
        toolbar.addWidget(self.btn_toggle_inspector)

        self.btn_toggle_panel = QPushButton("⬓")
        self.btn_toggle_panel.setObjectName("toolbar_button")
        self.btn_toggle_panel.setCheckable(True)
        self.btn_toggle_panel.setChecked(True)
        self.btn_toggle_panel.setCursor(Qt.PointingHandCursor)
        self.btn_toggle_panel.setToolTip("Toggle bottom panel (Ctrl+`)")
        self.btn_toggle_panel.clicked.connect(self.toggle_bottom_panel)
        toolbar.addWidget(self.btn_toggle_panel)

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
        save_act.triggered.connect(lambda: self.save_qml_file())
        file_menu.addAction(save_act)
        file_menu.addSeparator()
        extract_act = QAction("Extract All Resources...", self)
        extract_act.triggered.connect(self.extract_all)
        file_menu.addAction(extract_act)
        file_menu.addSeparator()
        exit_act = QAction("E&xit", self)
        exit_act.setShortcut("Ctrl+Q")
        exit_act.triggered.connect(self.close)
        file_menu.addAction(exit_act)

        edit_menu = menubar.addMenu("&Edit")
        find_act = QAction("&Find in Resources...", self)
        find_act.setShortcut("Ctrl+F")
        find_act.triggered.connect(self.show_search)
        edit_menu.addAction(find_act)
        format_act = QAction("Format QML", self)
        format_act.setShortcut("Ctrl+Shift+F")
        format_act.triggered.connect(lambda: self.format_qml())
        edit_menu.addAction(format_act)
        edit_menu.addSeparator()
        palette_act = QAction("&Command Palette…", self)
        palette_act.setShortcut("Ctrl+K")
        palette_act.setStatusTip("Quick access to every action")
        palette_act.triggered.connect(self.show_command_palette)
        edit_menu.addAction(palette_act)

        view_menu = menubar.addMenu("&View")
        toggle_sidebar = QAction("Toggle Sidebar", self)
        toggle_sidebar.setShortcut("Ctrl+B")
        toggle_sidebar.triggered.connect(self.toggle_sidebar)
        view_menu.addAction(toggle_sidebar)
        toggle_panel = QAction("Toggle Bottom Panel", self)
        toggle_panel.setShortcut("Ctrl+`")
        toggle_panel.triggered.connect(self.toggle_bottom_panel)
        view_menu.addAction(toggle_panel)
        toggle_insp = QAction("Toggle Inspector", self)
        toggle_insp.setShortcut("Ctrl+Shift+I")
        toggle_insp.triggered.connect(self.toggle_right_sidebar)
        view_menu.addAction(toggle_insp)

        tools_menu = menubar.addMenu("&Tools")
        analyze_act = QAction("Analyze Binary", self)
        analyze_act.setShortcut("F5")
        analyze_act.triggered.connect(self.analyze_current_file)
        tools_menu.addAction(analyze_act)

        patch_menu = menubar.addMenu("&Patch")
        patch_action = QAction("Apply Resource Patch", self)
        patch_action.setShortcut("F7")
        patch_action.triggered.connect(self.apply_patch)
        patch_menu.addAction(patch_action)
        self.patch_actions.append(patch_action)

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
        close_all_act = QAction("Close All Tabs", self)
        close_all_act.triggered.connect(self.close_all_tabs)
        window_menu.addAction(close_all_act)

        help_menu = menubar.addMenu("&Help")
        about_act = QAction("About NexaResource", self)
        about_act.triggered.connect(self.show_about)
        help_menu.addAction(about_act)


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
        """v3 landing: hero + stats + workflow + actions + recent + shortcuts."""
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
        col.setContentsMargins(28, 24, 28, 24)
        col.setSpacing(16)

        # ── Hero ────────────────────────────────────────────────────
        hero = HeroBand()
        hero_row = QHBoxLayout(hero)
        hero_row.setContentsMargins(24, 20, 24, 20)
        hero_row.setSpacing(18)

        mark = QLabel("N")
        mark.setFixedSize(52, 52)
        mark.setAlignment(Qt.AlignCenter)
        mark.setStyleSheet(
            "background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #22D3EE, stop:1 #8B7CF6);"
            " color: #06121B; border-radius: 12px;"
            f" font-family: '{FONT_HEADINGS}'; font-size: 26px; font-weight: 800;"
        )
        hero_row.addWidget(mark, 0, Qt.AlignVCenter)

        text_col = QVBoxLayout()
        text_col.setSpacing(3)
        text_col.setContentsMargins(0, 0, 0, 0)
        eyebrow = QLabel("NEXARESOURCE IDE  ·  QT RESOURCE WORKBENCH")
        eyebrow.setObjectName("hero_eyebrow")
        text_col.addWidget(eyebrow)
        title = QLabel("Decompile · Inspect · Rebuild")
        title.setObjectName("hero_title")
        text_col.addWidget(title)
        sub = QLabel("Open a Qt binary — or drop one anywhere in this window — to scan resource pools, browse QML / images / JS, edit in place and patch back.")
        sub.setObjectName("hero_sub")
        sub.setWordWrap(True)
        text_col.addWidget(sub)
        text_col.addStretch()
        hero_row.addLayout(text_col, 1)

        action_col = QVBoxLayout()
        action_col.setSpacing(8)
        action_col.setContentsMargins(0, 0, 0, 0)
        btn_open = QPushButton("⤒  Open binary")
        btn_open.setObjectName("primary_button")
        btn_open.setCursor(Qt.PointingHandCursor)
        btn_open.setFixedHeight(36)
        btn_open.setMinimumWidth(160)
        btn_open.clicked.connect(self.open_file)
        action_col.addWidget(btn_open)
        btn_find = QPushButton("Search resources")
        btn_find.setObjectName("ghost_button")
        btn_find.setCursor(Qt.PointingHandCursor)
        btn_find.setFixedHeight(36)
        btn_find.clicked.connect(self.show_search)
        action_col.addWidget(btn_find)
        action_col.addStretch()
        hero_row.addLayout(action_col)
        col.addWidget(hero)

        # ── Stats row (live after scan) ─────────────────────────────
        stats_row = QHBoxLayout()
        stats_row.setSpacing(10)
        self.stat_pools = StatCard("Pools", "0", COLOR_ACCENT)
        self.stat_files = StatCard("Files", "0", COLOR_ACCENT_2)
        self.stat_size = StatCard("Payload", "0 B", COLOR_SUCCESS)
        self.stat_qml = StatCard("QML files", "0", "#F472B6")
        for card in (self.stat_pools, self.stat_files, self.stat_size, self.stat_qml):
            stats_row.addWidget(card)
        col.addLayout(stats_row)

        # ── Workflow ────────────────────────────────────────────────
        wf_title = QLabel("WORKFLOW")
        wf_title.setObjectName("section_title")
        col.addWidget(wf_title)
        wf_row = QHBoxLayout()
        wf_row.setSpacing(8)
        steps = [
            ("1", "Open", "Load a PE / DLL"),
            ("2", "Analyze", "Scan pools (F5)"),
            ("3", "Inspect", "Browse, edit QML, view hex"),
            ("4", "Patch / Extract", "Write back or dump files"),
        ]
        for num, t, hint in steps:
            card = QFrame()
            card.setObjectName("workflow_card")
            card.setMinimumHeight(62)
            card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            r = QHBoxLayout(card)
            r.setContentsMargins(12, 8, 12, 8)
            r.setSpacing(10)
            n = QLabel(num)
            n.setObjectName("step_num")
            n.setAlignment(Qt.AlignCenter)
            r.addWidget(n, 0, Qt.AlignVCenter)
            tc = QVBoxLayout()
            tc.setSpacing(1)
            tc.setContentsMargins(0, 0, 0, 0)
            tt = QLabel(t)
            tt.setObjectName("step_title")
            tc.addWidget(tt)
            th = QLabel(hint)
            th.setObjectName("step_hint")
            tc.addWidget(th)
            r.addLayout(tc, 1)
            wf_row.addWidget(card)
            if num != "4":
                arrow = QLabel("→")
                arrow.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; font-size: 14px;")
                arrow.setAlignment(Qt.AlignCenter)
                wf_row.addWidget(arrow)
        col.addLayout(wf_row)

        # ── Quick actions ───────────────────────────────────────────
        quick = QLabel("QUICK ACTIONS")
        quick.setObjectName("section_title")
        col.addWidget(quick)
        cards = QHBoxLayout()
        cards.setSpacing(10)
        card_specs = (
            ("⤒", "Open a binary", "Load a PE and scan its pools.", COLOR_ACCENT, self.open_file),
            ("◈", "Analyze pools", "Walk sizes, counts, compression.", COLOR_ACCENT_2, self.analyze_current_file),
            ("⇩", "Extract all", "Dump every payload to a folder.", COLOR_SUCCESS, self.extract_all),
            ("⌕", "Search", "Filter by name or path across pools.", "#F472B6", self.show_search),
        )
        for glyph, card_title, hint, tone, slot in card_specs:
            card = ActionCard(glyph, card_title, hint, accent=tone)
            card.clicked.connect(slot)
            cards.addWidget(card)
        col.addLayout(cards)

        # ── Bottom two columns: Recent + Shortcuts/Formats ──────────
        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(12)

        recent_card = QFrame()
        recent_card.setObjectName("recent_card")
        recent_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        rc_layout = QVBoxLayout(recent_card)
        rc_layout.setContentsMargins(16, 14, 16, 14)
        rc_layout.setSpacing(8)
        rc_layout.addWidget(make_section_header("Recent binaries"))
        self.recent_list = QListWidget()
        self.recent_list.setObjectName("recent_list")
        self.recent_list.itemClicked.connect(self._open_recent)
        self.recent_list.setMinimumHeight(96)
        rc_layout.addWidget(self.recent_list, 1)
        self.recent_empty = QLabel("No recent files yet — open a binary and it will appear here.")
        self.recent_empty.setWordWrap(True)
        self.recent_empty.setStyleSheet(f"color: {COLOR_TEXT_MUTED}; font-size: 11px;")
        rc_layout.addWidget(self.recent_empty)
        bottom_row.addWidget(recent_card, 3)

        side_card = QFrame()
        side_card.setObjectName("recent_card")
        side_card.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        sc_layout = QVBoxLayout(side_card)
        sc_layout.setContentsMargins(16, 14, 16, 14)
        sc_layout.setSpacing(10)
        sc_layout.addWidget(make_section_header("Keyboard shortcuts"))
        shortcuts = [
            ("Ctrl+O", "Open binary"),
            ("Ctrl+F", "Find / search"),
            ("F5", "Analyze"),
            ("Ctrl+S", "Save editor"),
            ("Ctrl+B", "Toggle sidebar"),
            ("Ctrl+`", "Toggle panel"),
            ("Ctrl+K", "Command palette"),
        ]
        for keys, label in shortcuts:
            row = QHBoxLayout()
            row.setSpacing(8)
            k = QLabel(keys)
            k.setObjectName("kbd")
            row.addWidget(k)
            t = QLabel(label)
            t.setStyleSheet(f"color: {COLOR_TEXT_SECONDARY}; font-size: 11px;")
            row.addWidget(t)
            row.addStretch()
            sc_layout.addLayout(row)
        sc_layout.addSpacing(4)
        sc_layout.addWidget(make_section_header("Supported formats"))
        fmt_row = QHBoxLayout()
        fmt_row.setSpacing(6)
        for fmt in (".qml", ".js", ".png", ".svg", ".json", ".qss", ".txt"):
            chip = QLabel(fmt)
            chip.setObjectName("format_chip")
            fmt_row.addWidget(chip)
        fmt_row.addStretch()
        sc_layout.addLayout(fmt_row)
        sc_layout.addStretch()
        bottom_row.addWidget(side_card, 2)

        col.addLayout(bottom_row, 1)
        col.addStretch()

        self._refresh_recent()

    def _refresh_recent(self):
        if not hasattr(self, "recent_list"):
            return
        self.recent_list.clear()
        recent = self.settings.value("recent_files", [])
        if isinstance(recent, str):
            recent = [recent]
        for path in recent[:8]:
            item = QListWidgetItem(f"▤  {os.path.basename(path)}")
            item.setData(Qt.UserRole, path)
            item.setToolTip(path)
            self.recent_list.addItem(item)
        self.recent_empty.setVisible(len(recent) == 0)
        self.recent_list.setVisible(len(recent) > 0)

    def _open_recent(self, item):
        path = item.data(Qt.UserRole)
        if path and os.path.isfile(path):
            self.start_scan(path)
        elif path:
            QMessageBox.warning(self, "Not found", f"File no longer exists:\n{path}")

    def _push_recent(self, path):
        recent = self.settings.value("recent_files", [])
        if isinstance(recent, str):
            recent = [recent]
        if path in recent:
            recent.remove(path)
        recent.insert(0, path)
        self.settings.setValue("recent_files", recent[:8])
        self._refresh_recent()

    def _update_stats(self):
        total_files = sum(len(p.get("files", [])) for p in self.pools)
        total_size = sum(p.get("total_size", sum(f.get("size", 0) for f in p.get("files", []))) for p in self.pools)
        qml_count = sum(1 for p in self.pools for f in p.get("files", []) if f.get("name", "").lower().endswith(".qml"))
        if hasattr(self, "stat_pools"):
            self.stat_pools.set_value(len(self.pools))
            self.stat_files.set_value(total_files)
            self.stat_size.set_value(ui.fmt_size(total_size))
            self.stat_qml.set_value(qml_count)
        if hasattr(self, "status_counts"):
            self.status_counts.setText(f"{len(self.pools)} pools · {total_files} files")
        if hasattr(self, "sidebar_footer"):
            self.sidebar_footer.setText(
                f"{os.path.basename(self.file_path)} — {len(self.pools)} pools · {total_files} files · {ui.fmt_size(total_size)}"
                if self.file_path else "Ready — no binary loaded"
            )


    def init_inspector_view(self):
        layout = QVBoxLayout(self.inspector_tab)
        self.hex_text = QTextEdit()
        self.hex_text.setObjectName("hex_text")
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
        language = os.path.splitext(f.get('path') or f.get('name', ''))[1].lstrip('.').upper() or 'TEXT'

        # Toolbar for editable text resources
        toolbar = QToolBar(f"{language} Editor")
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
        qml_status = QLabel(f"Ln 1, Col 1 | UTF-8 | {language}")
        qml_status.setStyleSheet(f"color: {COLOR_TEXT_SECONDARY}; padding: 2px 8px; font-size: 10px;")
        qml_status.setFixedHeight(22)
        layout.addWidget(qml_status)

        # Store the resource identity on the tab so Patch always targets the
        # editor that is visible, not whichever resource was last selected.
        editor_tab.setProperty("file_info", f)
        editor_tab.setProperty("target_path", os.path.abspath(self.file_path) if self.file_path else '')
        editor_tab.setProperty("language", language)
        resource_ref = self._find_resource_ref(f)
        editor_tab.setProperty("pool_index", resource_ref[0] if resource_ref else -1)
        editor_tab.setProperty("file_index", resource_ref[1] if resource_ref else -1)
        editor_tab.setProperty("qml_editor", qml_editor)
        editor_tab.setProperty("qml_status", qml_status)
        editor_tab.setProperty("highlighter", highlighter)

        qml_editor.setPlainText(text)
        qml_editor.document().setModified(False)
        qml_editor.cursorPositionChanged.connect(lambda: self.update_qml_status(editor_tab))

        tab_name = f"📄 {f.get('name', 'untitled.qml')}"
        self.add_workspace_tab(editor_tab, tab_name)
        self.workspace_tabs.setCurrentWidget(editor_tab)
        self.breadcrumb_label.setText(f"Resources / {language} / {f.get('name', '')}")
        self.breadcrumb_icon.setText("📄")
        self.log(f"Opened {language}: {f.get('name')}")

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
        if self.patch_running:
            QMessageBox.information(self, "Patch in progress", "Wait for the verified patch to finish before opening another binary.")
            return
        if self.is_loading:
            QMessageBox.information(self, "Scan in progress", "Wait for the current binary scan to finish first.")
            return
        self.is_loading = True
        self.sidebar_status.setStatus("loading")
        self.status_bar.showMessage("Scanning binary...")
        self.status_msg.setText("Scanning binary…")
        self.status_pill.setText("◌  SCANNING")
        self.status_pill.setObjectName("status_pill_busy")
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

        self.pe_info = result['pe_info']
        self.data = result['data']
        self.pools = result['pools']
        self.file_path = result['file_path']
        self.selected_file = None
        self._refresh_open_editor_refs()

        self.status_bar.showMessage(f"Loaded: {os.path.basename(self.file_path)}")
        self.status_msg.setText(f"Loaded {os.path.basename(self.file_path)} — {len(self.pools)} pool(s)")
        self.status_pill.setText("●  READY")
        self.status_pill.setObjectName("status_pill")
        self.file_chip.setText(f"▤  {os.path.basename(self.file_path)}")
        self.file_chip.setToolTip(self.file_path)
        self.status_file.setText(os.path.basename(self.file_path))
        self._push_recent(self.file_path)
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
            self.btn_explorer.setChecked(True)
            self.sidebar_title.setText("EXPLORER")
            self.sidebar_stack.setCurrentIndex(0)

        self.sidebar_status.setStatus("idle")

    def _find_resource_ref(self, file_info):
        """Resolve an editor's saved resource identity against the current scan."""
        if not isinstance(file_info, dict):
            return None
        wanted_path = str(file_info.get('path') or file_info.get('name') or '')
        wanted_path = wanted_path.replace(chr(92), '/').casefold()
        wanted_node = file_info.get('node_index')
        wanted_version = file_info.get('version')
        wanted_data_rva = file_info.get('pool_data_rva')
        matches = []
        strong = []
        for pool_index, pool in enumerate(self.pools):
            signature_matches = (
                wanted_version is not None and wanted_data_rva is not None
                and int(pool.get('version', -1)) == int(wanted_version)
                and int(pool.get('data_rva', -1)) == int(wanted_data_rva))
            for file_index, candidate in enumerate(pool.get('files', [])):
                if candidate is file_info:
                    return pool_index, file_index
                candidate_path = str(candidate.get('path') or candidate.get('name') or '')
                if candidate_path.replace(chr(92), '/').casefold() != wanted_path:
                    continue
                matches.append((pool_index, file_index))
                if (signature_matches and
                        (wanted_node is None or candidate.get('node_index') == wanted_node)):
                    strong.append((pool_index, file_index))
        if len(strong) == 1:
            return strong[0]
        if len(matches) == 1:
            return matches[0]
        return None

    def _refresh_open_editor_refs(self):
        """Update open editor tabs after a scan or a successful relocation."""
        for index in range(self.workspace_tabs.count()):
            widget = self.workspace_tabs.widget(index)
            file_info = widget.property('file_info') if widget else None
            if not isinstance(file_info, dict):
                continue
            bound_path = widget.property('target_path')
            if (bound_path and self.file_path
                    and os.path.normcase(os.path.abspath(str(bound_path))) !=
                    os.path.normcase(os.path.abspath(self.file_path))):
                continue
            ref = self._find_resource_ref(file_info)
            if ref is None:
                continue
            pool_index, file_index = ref
            latest = self.pools[pool_index]['files'][file_index]
            widget.setProperty('file_info', latest)
            widget.setProperty('pool_index', pool_index)
            widget.setProperty('file_index', file_index)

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
            files = pool.get('files', [])
            count = pool.get('file_count', len(files))
            total = pool.get('total_size', sum(f.get('size', 0) for f in files))
            item = QListWidgetItem(f"▦  Pool {i+1}   ·   v{version}   ·   {count} files   ·   {ui.fmt_size(total)}")
            item.setData(Qt.UserRole, i)
            item.setToolTip(f"Qt resource pool v{version} — {count} files, {ui.fmt_size(total)}")
            self.pool_list.addItem(item)

        has_pools = len(self.pools) > 0
        self.pool_list.setVisible(has_pools)
        self.pool_empty_state.setVisible(not has_pools)
        self.pool_hint.setVisible(False)  # empty-state card covers this
        if hasattr(self, "pool_count_badge"):
            self.pool_count_badge.setText(str(len(self.pools)))
        total_files = sum(len(p.get('files', [])) for p in self.pools)
        if hasattr(self, "tree_count_badge"):
            self.tree_count_badge.setText(str(total_files))

        # Pool overview page
        self.source_changes.clear()
        for i, pool in enumerate(self.pools):
            files = pool.get('files', [])
            total = pool.get('total_size', sum(f.get('size', 0) for f in files))
            row = QTreeWidgetItem([f"Pool {i+1} (v{pool.get('version', 3)})", str(len(files)), ui.fmt_size(total)])
            self.source_changes.addTopLevelItem(row)

        # Outline: type breakdown
        self.outline_tree.clear()
        if has_pools:
            from collections import Counter
            exts = Counter()
            for pool in self.pools:
                for f in pool.get('files', []):
                    name = f.get('name', '')
                    ext = '.' + name.rsplit('.', 1)[-1].lower() if '.' in name else '(no ext)'
                    exts[ext] += 1
            for ext, n in exts.most_common(8):
                item = QTreeWidgetItem([f"{ext}  —  {n} file{'s' if n != 1 else ''}"])
                item.setForeground(0, QBrush(QColor(ui.file_type_color('x' + ext))))
                self.outline_tree.addTopLevelItem(item)
        else:
            item = QTreeWidgetItem(["No outline — open a binary to see the type breakdown"])
            item.setForeground(0, QBrush(QColor(COLOR_TEXT_MUTED)))
            self.outline_tree.addTopLevelItem(item)

        self.update_tree_empty_state(has_pools)
        self._update_stats()

    def update_pe_info(self):
        # Display detached metadata; no file-backed PE mmap survives the scan.
        if not self.pe_info:
            return
        info_lines = [
            f"File: {self.file_path}",
            f"Machine: {hex(self.pe_info['machine'])}",
            f"Sections: {self.pe_info['section_count']}",
            f"Timestamp: {self.pe_info['timestamp']}",
            "",
            "=== Sections ==="
        ]
        for section in self.pe_info['sections']:
            name = section['name']
            info_lines.append(
                f"{name:8} VA: {hex(section['va']):10} Raw: {hex(section['raw_size'])}")
        self.output_log.append("\n".join(info_lines))

    def on_pool_selected(self, row):
        if row < 0 or row >= len(self.pools):
            return
        pool = self.pools[row]
        self.resource_tree.clear()
        files = pool.get('files', [])

        root = QTreeWidgetItem(["Qt Resources", ""])
        root.setForeground(0, QBrush(QColor(COLOR_TEXT_SECONDARY)))
        self.resource_tree.addTopLevelItem(root)

        dirs = {}
        for f in files:
            path = f.get('path', '')
            parts = path.split('/')
            current = root
            for i, part in enumerate(parts):
                if not part:
                    continue
                if i == len(parts) - 1:
                    glyph = file_glyph(part)
                    item = QTreeWidgetItem([f"{glyph}  {part}", ui.fmt_size(f.get('size', 0))])
                    item.setForeground(0, QBrush(QColor(ui.file_type_color(part))))
                    item.setForeground(1, QBrush(QColor(COLOR_TEXT_MUTED)))
                    item.setData(0, Qt.UserRole, f)
                    item.setToolTip(0, path)
                    current.addChild(item)
                else:
                    d_path = "/".join(parts[:i+1])
                    if d_path not in dirs:
                        d_item = QTreeWidgetItem([f"▸  {part}", ""])
                        d_item.setForeground(0, QBrush(QColor(ui.FT_DIR)))
                        current.addChild(d_item)
                        dirs[d_path] = d_item
                    current = dirs[d_path]
        root.setExpanded(True)
        self.tree_empty_state.setVisible(False)
        self.tree_hint.setVisible(False)
        self.resource_tree.setVisible(True)
        self.log(f"Pool {row+1}: {len(files)} resources loaded")

    def on_resource_selected(self):
        items = self.resource_tree.selectedItems()
        if not items: return
        f = items[0].data(0, Qt.UserRole)
        if not f: return

        self.selected_file = f
        self.update_properties(f)
        self.breadcrumb_label.setText(f"Resources / {f.get('path', f.get('name', ''))}")
        self.breadcrumb_icon.setText(file_glyph(f.get('name', '')))
        self.open_resource_in_editor(f)
        self.analyze_resource(f)

    def update_tree_empty_state(self, has_resources: bool):
        """Show/hide tree empty state based on whether resources are loaded"""
        self.resource_tree.setVisible(has_resources)
        self.tree_empty_state.setVisible(not has_resources)
        # Hint only makes sense once a pool is selected (handled in on_pool_selected)
        if not has_resources:
            self.tree_hint.setVisible(False)

    def update_properties(self, f):
        self.prop_tree.clear()
        rows = 0
        if f:
            # File card
            name = f.get('name', 'unknown')
            self.file_card_name.setText(name)
            self.file_card_path.setText(f.get('path', ''))
            self.file_card_icon.setText(file_glyph(name))
            col = ui.file_type_color(name)
            self.file_card_icon.setStyleSheet(
                f"background: {ui.alpha(col, 0.12)}; color: {col}; border-radius: 9px; font-size: 18px;"
            )
            self.breadcrumb_badge.setText(name.rsplit('.', 1)[-1].upper() if '.' in name else 'BIN')
            self.breadcrumb_badge.setVisible(True)
            for k, v in f.items():
                if k == 'path':
                    continue
                item = QTreeWidgetItem([str(k), str(v)])
                item.setToolTip(0, str(k))
                item.setToolTip(1, str(v))
                item.setForeground(0, QBrush(QColor(COLOR_TEXT_MUTED)))
                self.prop_tree.addTopLevelItem(item)
                rows += 1
        else:
            self.file_card_name.setText("No resource selected")
            self.file_card_path.setText("Select a file in the tree to inspect it")
            self.file_card_icon.setText("▤")
            self.breadcrumb_badge.setVisible(False)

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
            self.hex_info_label.setText(f"{self.selected_file.get('name', '')} — {len(raw_data)} bytes — showing first 8 KB")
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
        if raw_data is None:
            self.log(f"Failed to read resource: {f.get('name')}")
            return

        # QML, JavaScript, and plain-text resources share the editor and the
        # same verified patch engine. Binary assets keep their dedicated views.
        ext = os.path.splitext(path or name)[1].lower()
        if ext in EDITABLE_TEXT_EXTS:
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
        if self.selected_file:
            self.hex_info_label.setText(f"{self.selected_file.get('name', '')} — {len(raw_data)} bytes — showing first 8 KB")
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

        path, _ = QFileDialog.getSaveFileName(
            self, "Save Resource Copy", file_info.get('name', 'resource.txt'), "All Files (*.*)")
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
            language = editor_tab.property('language') or 'TEXT'
            qml_status.setText(f"Ln {line}, Col {col} | UTF-8 | {language}")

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
    def on_activity_changed(self, checked=None):
        btn = self.sender()
        if btn is None:
            return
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
            self.log("No binary loaded — opening file dialog.")
            self.open_file()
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
        """Patch the active text editor through the shared verified core engine."""
        if self.patch_running:
            QMessageBox.information(self, "Patch in progress", "The current patch is still running.")
            return
        if self.is_loading:
            QMessageBox.information(self, "Scan in progress", "Wait for the current binary scan to finish first.")
            return
        if not self.file_path or self.data is None:
            QMessageBox.warning(self, "No Binary", "Open and scan a Qt executable before patching.")
            return

        editor_tab = self.workspace_tabs.currentWidget()
        file_info = editor_tab.property('file_info') if editor_tab else None
        editor = editor_tab.property('qml_editor') if editor_tab else None
        if not isinstance(file_info, dict) or editor is None:
            QMessageBox.warning(
                self, "No Editable Resource",
                "Open a QML, JavaScript, or text resource in its editor tab, edit it, then choose Patch.")
            self.log("Patch requested with no editable resource tab active; target unchanged.")
            return
        bound_path = editor_tab.property('target_path')
        if (bound_path and os.path.normcase(os.path.abspath(str(bound_path))) !=
                os.path.normcase(os.path.abspath(self.file_path))):
            QMessageBox.warning(
                self, "Editor Belongs to Another Binary",
                "The active editor tab was opened from a different executable. "
                "Reopen the resource from the currently selected binary before patching.")
            self.log(f"Patch refused: editor target {bound_path} differs from selected binary {self.file_path}.")
            return

        ref = self._find_resource_ref(file_info)
        if ref is None:
            QMessageBox.critical(
                self, "Resource No Longer Available",
                "This editor tab no longer maps unambiguously to a resource in the selected executable. "
                "Rescan the binary and reopen the resource before patching.")
            self.log("Patch refused: active editor resource could not be resolved in the current scan.")
            return
        pool_index, file_index = ref

        content = editor.toPlainText()
        try:
            original = read_file(self.data, file_info)
            if original is None:
                raise ValueError("resource bytes could not be read from the scanned image")
            try:
                original_text = original.decode('utf-8')
            except UnicodeDecodeError:
                try:
                    original_text = original.decode('utf-16')
                except UnicodeDecodeError:
                    original_text = original.decode('latin-1')
        except Exception as exc:
            QMessageBox.critical(self, "Patch Refused", f"Cannot compare the current resource:\n{exc}")
            self.log(f"Patch refused: cannot read active editor resource: {exc}")
            return

        if content == original_text:
            QMessageBox.information(
                self, "No Changes", "The editor matches the embedded resource. No patch was written; the target is unchanged.")
            self.log(f"No patch needed for {file_info.get('path') or file_info.get('name')} — content is unchanged.")
            return

        name = file_info.get('path') or file_info.get('name') or 'resource'
        answer = QMessageBox.question(
            self, "Confirm Resource Patch",
            f"Write {name} into the selected executable?\n\n"
            f"Target: {self.file_path}\n\n"
            "The engine will re-scan this exact file, preserve the first .bak backup, "
            "write a Qt-compatible payload, and verify the bytes from disk. Restart the target app to load the edit.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
        if answer != QMessageBox.Yes:
            self.log(f"Patch cancelled for {name}; target unchanged.")
            return

        self.patch_running = True
        for action in self.patch_actions:
            action.setEnabled(False)
        self.sidebar_status.setStatus("loading")
        self.status_pill.setText("◌  PATCHING")
        self.status_pill.setObjectName("status_pill_busy")
        self.status_bar.showMessage(f"Patching {name}…")
        self.status_msg.setText(f"Patching {name} — scanning, writing backup, and verifying…")
        self.log(f"Patch started: {name} → {self.file_path}")

        worker = PatchWorker(self.file_path, self.data, self.pools,
                             pool_index, file_index, content)
        worker.signals.progress.connect(self.on_patch_progress)
        worker.signals.finished.connect(self.on_patch_finished)
        worker.signals.error.connect(self.on_patch_error)
        self._active_patch_worker = worker
        self.worker_pool.start(worker)

    def _finish_patch_ui(self):
        self.patch_running = False
        self._active_patch_worker = None
        for action in self.patch_actions:
            action.setEnabled(True)
        self.sidebar_status.setStatus("idle")

    def on_patch_progress(self, value, message):
        self.status_bar.showMessage(f"Patch {value}% — {message}")
        self.status_msg.setText(message)

    def on_patch_finished(self, result):
        self._finish_patch_ui()
        if not isinstance(result, dict):
            self.on_patch_error("Patch engine returned no result.")
            return

        target = result.get('target') or self.file_path or 'selected binary'
        if result.get('ok') and result.get('diskVerified'):
            message = result.get('msg') or 'Resource bytes and PE/resource structure verified from disk; runtime not tested.'
            backup = result.get('backup')
            details = f"{message}\n\nTarget: {target}"
            if backup:
                details += f"\nBackup: {backup}"
            details += ("\n\nThe edited resource bytes and PE/resource structure were verified on disk. "
                        "The emulator was not launched or runtime-tested. Close/restart it and test; "
                        "restore the .bak if startup or rendering fails.")
            self.status_pill.setText("●  DISK VERIFIED")
            self.status_pill.setObjectName("status_pill")
            self.status_bar.showMessage("Disk resource verified; runtime not tested")
            self.status_msg.setText(f"Disk verified: {os.path.basename(target)} — runtime not tested")
            self.log(f"DISK VERIFIED ONLY (runtime not tested): {message} — target: {target} — backup: {backup or 'existing/unchanged'}")
            QMessageBox.information(self, "Disk Patch Verified", details)
            self.start_scan(target)
            return

        staged = result.get('stagedPath') or result.get('staged')
        if staged:
            message = result.get('error') or 'The target was not changed; a staged copy was saved.'
            scheduled = bool(result.get('scheduledForReboot'))
            details = (f"{message}\n\nStaged copy: {staged}\n"
                       f"Target unchanged: yes\n"
                       + ("It is scheduled to apply on reboot." if scheduled
                          else "Close the target application and retry the patch."))
            self.status_pill.setText("◌  STAGED")
            self.status_pill.setObjectName("status_pill_busy")
            self.status_bar.showMessage("Target unchanged — patch staged")
            self.status_msg.setText(f"Target unchanged; staged patch: {staged}")
            self.log(f"PATCH STAGED: {message} — {staged}")
            QMessageBox.warning(self, "Patch Staged — Target Unchanged", details)
            return

        error = result.get('error') or 'Patch failed; the target was not reported as changed.'
        self.status_pill.setText("●  PATCH FAILED")
        self.status_pill.setObjectName("status_pill_error")
        self.status_bar.showMessage("Patch failed — see Output")
        self.status_msg.setText(f"Patch failed: {error}")
        self.log(f"PATCH FAILED: {error}")
        QMessageBox.critical(self, "Patch Failed", f"{error}\n\nTarget: {target}")

    def on_patch_error(self, error_message):
        self._finish_patch_ui()
        self.status_pill.setText("●  PATCH FAILED")
        self.status_pill.setObjectName("status_pill_error")
        self.status_bar.showMessage("Patch worker failed — see Output")
        self.status_msg.setText("Patch worker failed; details are in Output")
        self.log(f"PATCH WORKER ERROR: {error_message}")
        QMessageBox.critical(self, "Patch Engine Error", str(error_message))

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
                extracted = extract_pool_resources(self.file_path, pool, pool_dir)
                count = len(extracted)
                total += count
                self.log(f"Pool {i+1}: extracted {count} files")
            QMessageBox.information(self, "Success", f"Extracted {total} files to {out_dir}")

    def run_terminal_cmd(self):
        cmd = self.term_input.text().strip()
        self.term_output.append(f"nexaresource> {cmd}")
        self.term_input.clear()
        if not cmd:
            return
        low = cmd.lower()
        if low == "help":
            self.term_output.append("Commands: help, pools, resources, clear, open, analyze")
        elif low == "pools":
            for i, pool in enumerate(self.pools):
                self.term_output.append(f"Pool {i+1} [v{pool.get('version', 3)}]: {pool.get('file_count', len(pool.get('files', [])))} files")
            if not self.pools:
                self.term_output.append("No pools loaded — open a binary first.")
        elif low == "resources":
            for i, pool in enumerate(self.pools):
                self.term_output.append(f"Pool {i+1}:")
                for f in pool.get('files', [])[:10]:
                    self.term_output.append(f"  {f.get('path', 'unknown')}")
                if len(pool.get('files', [])) > 10:
                    self.term_output.append(f"  ... and {len(pool.get('files', [])) - 10} more")
        elif low == "open":
            self.open_file()
        elif low == "analyze":
            self.analyze_current_file()
        elif low == "clear":
            self.term_output.clear()
        else:
            self.term_output.append(f"Unknown command: {cmd}. Type 'help'.")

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
        # Keep the three search fields in sync without recursion loops
        for field in (getattr(self, "sidebar_search", None), getattr(self, "search_input", None), getattr(self, "toolbar_search", None)):
            if field is not None and field.text() != text:
                field.blockSignals(True)
                field.setText(text)
                field.blockSignals(False)
        if not text or not self.pools:
            self.search_results.clear()
            return
        self.search_results.clear()
        needle = text.lower()
        hits = 0
        for i, pool in enumerate(self.pools):
            for f in pool.get('files', []):
                if needle in f.get('path', '').lower() or needle in f.get('name', '').lower():
                    item = QListWidgetItem(f"Pool {i+1} › {f.get('path', '')}")
                    item.setData(Qt.UserRole, f)
                    self.search_results.addItem(item)
                    hits += 1
                    if hits >= 200:
                        break
            if hits >= 200:
                break
        if hits == 0:
            self.search_results.addItem(QListWidgetItem(f"No matches for '{text}'"))

    def show_command_palette(self):
        commands = [
            ("Open Binary…", "Open a Qt binary (.exe / .dll / .bin) — Ctrl+O", self.open_file),
            ("Analyze Current Binary", "Re-scan pools & entries — F5", self.analyze_current_file),
            ("Extract All Resources…", "Dump every payload to a folder", self.extract_all),
            ("Apply Resource Patch", "Write editor changes back to the image", self.apply_patch),
            ("Save Editor", "Save the active QML/JS editor — Ctrl+S", lambda: self.save_qml_file()),
            ("Format QML", "Reformat the active QML document — Ctrl+Shift+F", lambda: self.format_qml()),
            ("Search Resources…", "Filter by name or path — Ctrl+F", self.show_search),
            ("Toggle Sidebar", "Show / hide the explorer sidebar — Ctrl+B", self.toggle_sidebar),
            ("Toggle Inspector", "Show / hide the inspector panel", self.toggle_right_sidebar),
            ("Toggle Bottom Panel", "Show / hide output & terminal — Ctrl+`", self.toggle_bottom_panel),
            ("Close All Tabs", "Close every editor tab except Welcome", self.close_all_tabs),
            ("About NexaResource IDE", "Version & feature list", self.show_about),
        ]
        palette = CommandPalette(commands, self)
        palette.exec()

    def show_search(self):
        self.btn_search.setChecked(True)
        self.sidebar_title.setText("SEARCH")
        self.sidebar_stack.setCurrentIndex(1)
        self.search_input.setFocus()

    def toggle_sidebar(self):
        self.sidebar.setVisible(not self.sidebar.isVisible())
        if hasattr(self, "btn_toggle_sidebar"):
            self.btn_toggle_sidebar.setChecked(self.sidebar.isVisible())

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
        from datetime import datetime
        ts = datetime.now().strftime("%H:%M:%S")
        self.output_log.append(f"[{ts}]  {msg}")
        print(f"[NexaResource] {msg}")

    def show_about(self):
        QMessageBox.about(self, "About NexaResource IDE",
            f"{APP_NAME} v{APP_VERSION}\n\n"
            "Qt Resource Workbench — Decompile · Inspect · Rebuild\n\n"
            "• Scan PE binaries for Qt resource pools (v1/v2/v3)\n"
            "• Browse QML, JS, images, SVG, JSON and QSS in place\n"
            "• Hex inspector, syntax-highlighted QML editor, image viewer\n"
            "• Extract payloads and patch resources back into the image\n\n"
            "Built with PySide6 · Design System v3")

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
            language = widget.property('language') or 'TEXT'
            self.breadcrumb_label.setText(f"Resources / {language} / {f.get('name', '')}")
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