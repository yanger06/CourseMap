"""页面共用的小组件。"""
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QFrame, QHBoxLayout, QLabel, QPushButton, QTableWidget,
    QHeaderView, QVBoxLayout, QWidget, QSizePolicy,
)


class Notice(QLabel):
    """空文本自动收起，使用 QSS 的 tone 属性统一反馈颜色。"""
    def setText(self, text):
        super().setText(text)
        self.setVisible(bool(text))

    def clear(self):
        self.setText("")


def feedback(widget, text, tone="info"):
    widget.setProperty("tone", tone)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.setText(text)


def display_time(value, full=False):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo:
            parsed = parsed.astimezone(timezone(timedelta(hours=8)))
        return parsed.strftime("%Y-%m-%d %H:%M" if full else "%m-%d %H:%M")
    except (ValueError, TypeError):
        return value


def label(text, style="", wrap=True):
    widget = Notice(text) if style == "feedback" else QLabel(text)
    widget.setWordWrap(wrap)
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setMinimumWidth(0)
    if style:
        widget.setObjectName(style)
    if style == "feedback":
        widget.setVisible(bool(text))
    return widget


def button(text, callback=None, primary=False):
    widget = QPushButton(text)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    if primary:
        widget.setProperty("primary", True)
    if callback:
        widget.clicked.connect(callback)
    return widget


def card():
    widget = QFrame()
    widget.setObjectName("card")
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(22, 20, 22, 20)
    layout.setSpacing(12)
    return widget, layout


class EmptyState(QFrame):
    def __init__(self, title, detail, action=None, callback=None):
        super().__init__()
        self.setObjectName("emptyState")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        box = QVBoxLayout(self)
        box.setContentsMargins(24, 30, 24, 30)
        box.setSpacing(12)
        box.addStretch()
        from .icons import glyph
        mark = label("", "emptyMark")
        mark.setPixmap(glyph("compass", "#68a898").pixmap(32, 32))
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(mark)
        self.title = label(title, "sectionTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail = label(detail, "muted")
        self.detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        box.addWidget(self.title)
        box.addWidget(self.detail)
        if action:
            row = QHBoxLayout()
            row.addStretch()
            row.addWidget(button(action, callback, True))
            row.addStretch()
            box.addLayout(row)
        box.addStretch()


def table(headers):
    widget = QTableWidget(0, len(headers))
    widget.setHorizontalHeaderLabels(headers)
    widget.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
    widget.verticalHeader().hide()
    widget.verticalHeader().setDefaultSectionSize(52)
    widget.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    widget.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    widget.setAlternatingRowColors(True)
    widget.setShowGrid(False)
    widget.setMinimumHeight(220)
    widget.horizontalHeader().setMinimumSectionSize(80)
    return widget


class Page(QWidget):
    navigate = Signal(str, object)
    changed = Signal()
    message = Signal(str)

    def __init__(self, service, title, subtitle):
        super().__init__()
        self.service = service
        self.setMinimumWidth(0)
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(22, 18, 22, 20)
        self.body.setSpacing(12)
        self.header = QWidget(self)
        self.tools = QHBoxLayout(self.header)
        self.tools.setContentsMargins(0, 0, 0, 0)
        self.tools.setSpacing(9)
        headings = QVBoxLayout()
        headings.setSpacing(2)
        self.page_title = label(title, 'pageTitle', False)
        self.page_hint = label(subtitle, 'pageHint')
        headings.addWidget(self.page_title)
        headings.addWidget(self.page_hint)
        self.tools.addLayout(headings, 1)
        self.body.addWidget(self.header)

    def go(self, page, payload=None):
        self.navigate.emit(page, payload)

    def refresh(self, payload=None):
        pass


class TrailBanner(QFrame):
    """标题区的山径，视图内文字和操作仍使用原生控件。"""
    def __init__(self, portrait=False):
        super().__init__()
        self.portrait = portrait

    def paintEvent(self, event):
        from .landscape import paint_trail
        paint_trail(self, self.portrait)


def brand():
    from PySide6.QtGui import QPixmap
    logo = QHBoxLayout()
    logo.setSpacing(8)
    icon = label('', wrap=False)
    mark = QPixmap('cm:icon.png').scaled(80, 80, Qt.AspectRatioMode.KeepAspectRatio,
                                        Qt.TransformationMode.SmoothTransformation)
    mark.setDevicePixelRatio(2)
    icon.setPixmap(mark)
    logo.addWidget(icon)
    logo.addWidget(label('循图', 'brand', False))
    logo.addWidget(label('CourseMap', 'wordmark', False))
    logo.addStretch()
    return logo


def divider():
    line = QFrame()
    line.setObjectName('line')
    line.setFixedHeight(1)
    return line
