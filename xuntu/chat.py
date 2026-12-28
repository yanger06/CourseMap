"""聊天消息组件，文本始终按纯文本显示，宽度随会话区调整。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QVBoxLayout, QWidget, QSizePolicy

from .widgets import label


class ChatBubble(QWidget):
    def __init__(self, text, user=False, caption=""):
        super().__init__()
        self.user = user
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 3, 0, 3)
        row.setSpacing(10)
        self.bubble = QFrame()
        self.bubble.setObjectName("userBubble" if user else "interviewerBubble")
        box = QVBoxLayout(self.bubble)
        box.setContentsMargins(16, 12, 16, 14)
        box.setSpacing(7)
        self.caption = label(caption or ("我的回答" if user else "循图面试官"), "bubbleCaption")
        box.addWidget(self.caption)
        self.text = label(text, "bubbleText")
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.text.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        box.addWidget(self.text)
        avatar = label("我" if user else "面", "userAvatar" if user else "interviewerAvatar")
        avatar.setFixedSize(34, 34)
        avatar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if user:
            row.addStretch()
            row.addWidget(self.bubble)
            row.addWidget(avatar, 0, Qt.AlignmentFlag.AlignTop)
        else:
            row.addWidget(avatar, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(self.bubble)
            row.addStretch()

    def fit_width(self, available):
        self.ensurePolished()
        self.text.ensurePolished()
        self.caption.ensurePolished()
        limit = max(120, min(680, int((available - 48) * 0.85)))
        desired = self.text.fontMetrics().horizontalAdvance(self.text.text()) + 36
        width = min(limit, max(190, desired))
        self.bubble.setFixedWidth(width)
        # 依据实际换行宽度计算消息高度，防止 QLabel 的保守最小高度让
        # 会话画布留下空白，导致滚动到底部后把刚提交的回答推到屏幕外。
        body_height = max(self.text.fontMetrics().height(), self.text.heightForWidth(width - 34)) + 2
        caption_height = max(self.caption.fontMetrics().height(), self.caption.heightForWidth(width - 34))
        self.text.setFixedHeight(body_height)
        self.caption.setFixedHeight(caption_height)
        height = body_height + caption_height + 35
        self.bubble.setFixedHeight(height)
        self.setFixedHeight(height + 6)
        self.bubble.updateGeometry()
        self.updateGeometry()
