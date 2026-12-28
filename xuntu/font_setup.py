"""仅在 Qt 离屏后端没有字体时注册本机已有字体；不安装或改系统设置。"""
import os
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication


def ensure_fonts():
    app = QApplication.instance()
    if app is None or QFontDatabase.families():
        return
    if os.name == 'nt':
        candidate = Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts/msyh.ttc'
        if candidate.is_file():
            font_id = QFontDatabase.addApplicationFont(str(candidate))
            families = QFontDatabase.applicationFontFamilies(font_id)
            if families:
                app.setFont(QFont(families[0], 10))
