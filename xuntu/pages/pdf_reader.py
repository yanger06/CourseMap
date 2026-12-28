"""逐页渲染数据库中的 PDF 原件，不依赖外部阅读器。"""
import pymupdf
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel, QScrollArea, QSpinBox

from ..widgets import button


class PdfReader(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.document = None
        self.image = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.pager = QWidget()
        self.pager.setObjectName('pager')
        row = QHBoxLayout(self.pager)
        row.setSpacing(6)
        row.setContentsMargins(0, 0, 0, 0)
        self.fit = button('整页', self.fit_page)
        self.fit.setCheckable(True)
        self.fit.setToolTip('切换整页与适合宽度')
        self.fit.setChecked(False)
        self.fit.setObjectName('fitPage')
        self.fit.setAccessibleName('显示完整页面')
        self.previous = button('上一页', lambda: self.page.setValue(self.page.value() - 1))
        self.next = button('下一页', lambda: self.page.setValue(self.page.value() + 1))
        self.page = QSpinBox()
        self.page.setAccessibleName('PDF 页码')
        self.page.setPrefix('第 ')
        self.page.setSuffix(' 页')
        self.total = QLabel('/ 0 页')
        row.addWidget(self.previous)
        row.addWidget(self.page)
        row.addWidget(self.total)
        row.addWidget(self.next)
        self.page.setFixedWidth(96)
        self.scroll_margin = 8
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.viewport().installEventFilter(self)
        self.scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.scroll.setObjectName('paper')
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.canvas = QLabel('请选择 PDF 课件')
        self.canvas.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.scroll.setWidget(self.canvas)
        self.spread = QHBoxLayout()
        self.spread.addWidget(self.scroll, 1)
        layout.addLayout(self.spread, 1)
        self.assistant = None
        self.page.valueChanged.connect(self.render_page)
        self.clear()

    def clear(self):
        if self.assistant:
            self.assistant.clear()
        if self.document is not None:
            self.document.close()
        self.document = self.image = None
        self.pages = {}
        self.fit.hide()
        self.canvas.setTextFormat(Qt.TextFormat.PlainText)
        self.canvas.setWordWrap(False)
        self.page.setPrefix('第 ')
        self.page.setSuffix(' 页')
        self.canvas.clear()
        self.canvas.setText('请选择 PDF 课件')
        self.page.setEnabled(False)
        self.previous.setEnabled(False)
        self.next.setEnabled(False)
        self.total.setText('/ 0 页')

    def load_pdf(self, data, page=1):
        self.clear()
        document = pymupdf.open(stream=data, filetype='pdf')
        if document.needs_pass or not document.page_count:
            document.close()
            raise ValueError('PDF 已加密或没有可阅读页面。')
        self.document = document
        self.fit.show()
        self.page.blockSignals(True)
        self.page.setRange(1, document.page_count)
        self.page.setValue(max(1, min(page, document.page_count)))
        self.page.blockSignals(False)
        self.page.setEnabled(True)
        self.total.setText(f'/ {document.page_count} 页')
        self.render_page()

    def load_text(self, pages, page, count, slides=False):
        self.clear()
        self.pages = pages
        self.canvas.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.canvas.setWordWrap(True)
        self.page.blockSignals(True)
        self.page.setRange(1, count)
        self.page.setValue(page)
        self.page.setPrefix('幻灯片 ' if slides else '第 ')
        self.page.setSuffix('' if slides else ' 页')
        self.page.blockSignals(False)
        self.page.setEnabled(count > 1)
        self.total.setText(f'/ {count}')
        self.render_page()

    def render_page(self):
        if self.pages:
            self.canvas.setText(self.pages.get(self.page.value()) or '本页无可提取文字，请打开原件。')
            self.previous.setEnabled(self.page.value() > 1)
            self.next.setEnabled(self.page.value() < self.page.maximum())
            self.scroll.verticalScrollBar().setValue(0)
            return
        if self.document is None:
            return
        try:
            page = self.document[self.page.value() - 1]
            zoom = 1800 / max(page.rect.width, page.rect.height)
            pixels = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False)
            self.image = QImage(pixels.samples, pixels.width, pixels.height, pixels.stride,
                                QImage.Format.Format_RGB888).copy()
            self.fit_page()
            self.scroll.verticalScrollBar().setValue(0)
        except (RuntimeError, ValueError, IndexError):
            self.image = None
            self.canvas.clear()
            self.canvas.setText('该页无法渲染，请尝试其他页。')
        self.previous.setEnabled(self.page.value() > 1)
        self.next.setEnabled(self.page.value() < self.document.page_count)

    def fit_page(self):
        if self.image is not None:
            width = min(1020, max(100, self.scroll.viewport().width() - self.scroll_margin))
            height = max(80, self.scroll.viewport().height() - self.scroll_margin)
            full = self.fit.isChecked()
            self.fit.setText('适合宽度' if full else '查看整页')
            self.fit.setAccessibleName(self.fit.text())
            pixmap = QPixmap.fromImage(self.image)
            smooth = Qt.TransformationMode.SmoothTransformation
            self.canvas.setAlignment(Qt.AlignmentFlag.AlignCenter if full else
                                     Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
            self.canvas.setPixmap(pixmap.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio, smooth)
                                  if full else pixmap.scaledToWidth(width, smooth))

    def eventFilter(self, watched, event):
        if event.type() == event.Type.Resize and watched is self.scroll.viewport():
            QTimer.singleShot(0, self.fit_page)
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.arrange()

    def arrange(self):
        self.scroll.setVisible(not self.assistant or self.assistant.isHidden() or self.width() >= 720)
