from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QFrame, QHBoxLayout, QPlainTextEdit, QProgressBar, QScrollArea,
    QStackedWidget, QTabWidget, QVBoxLayout, QWidget,
)

from copy import deepcopy

from ..icons import glyph
from ..tasks import AsyncTask
from ..chat import ChatBubble
from ._reading import Reader, show_report
from ..widgets import Page, TrailBanner, button, card, feedback, label


class InterviewPage(Page):
    def __init__(self, service):
        super().__init__(service, "面试练习", "")
        self.body.setSpacing(12)
        self.task = AsyncTask(self)
        self.last_result = None
        self.session = None
        self.target_point = None
        self.draft_timer = QTimer(self)
        self.draft_timer.setSingleShot(True)
        self.draft_timer.setInterval(500)
        self.draft_timer.timeout.connect(self.save_draft)
        self.bubbles = []
        self.target = self.page_hint
        self.stack = QStackedWidget()
        self.body.addWidget(self.stack, 1)
        setup = QWidget()
        layout = QVBoxLayout(setup)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)
        banner = TrailBanner()
        banner.setMinimumHeight(174)
        banner.setMaximumHeight(232)
        intro = QHBoxLayout(banner)
        intro.setContentsMargins(28, 22, 24, 22)
        copy = QVBoxLayout()
        copy.setSpacing(10)
        copy.addStretch()
        copy.addWidget(label("岗位专项练习", "accent"))
        self.focus_title = label("", "heroTitle")
        copy.addWidget(self.focus_title)
        self.focus_detail = label("", "heroDetail")
        copy.addWidget(self.focus_detail)
        self.change_job = button("调整目标岗位", lambda: self.go("job"))
        self.change_job.setIcon(glyph("switch"))
        copy.addWidget(self.change_job, 0, Qt.AlignmentFlag.AlignLeft)
        copy.addStretch()
        intro.addLayout(copy, 1)
        intro.addStretch(1)
        layout.addWidget(banner, 2)

        self.config, box = card()
        box.setSpacing(16)
        box.addWidget(label("练习设置", "sectionTitle"))
        form = QHBoxLayout()
        form.setSpacing(14)
        self.difficulty = QComboBox()
        self.difficulty.addItems(["基础"])
        self.count = QComboBox()
        self.count.addItems(["1", "2", "3"])
        self.count.setCurrentText("3")
        for caption, combo in (("练习难度", self.difficulty), ("题目数量", self.count)):
            combo.setAccessibleName(caption)
            form.addWidget(label(caption, "muted", False))
            form.addWidget(combo, 1)
            form.addSpacing(8)
        self.start_button = button("开始面试练习", self.start, True)
        self.start_button.setIcon(glyph("play", "#ffffff"))
        form.addWidget(self.start_button)
        box.addLayout(form)
        box.addWidget(label("每次提交都会保存回答，未提交的草稿不会计入评价。", "smallMuted"))
        layout.addWidget(self.config)
        self.setup_feedback = label("", "feedback")
        layout.addWidget(self.setup_feedback)
        scenario, box = card()
        row = QHBoxLayout()
        icon = label("")
        icon.setPixmap(glyph("compass").pixmap(24, 24))
        row.addWidget(icon)
        details = QVBoxLayout()
        details.setSpacing(5)
        details.addWidget(label("情境面试", "fieldTitle"))
        details.addWidget(label("模拟工作场景，可选三档难度。", "muted"))
        row.addLayout(details, 1)
        coach = button("进入情境面试", lambda: self.go("coach", {"practice": True}))
        coach.setObjectName("textButton")
        coach.setIcon(glyph("arrow"))
        coach.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        row.addWidget(coach)
        box.addLayout(row)
        layout.addWidget(scenario)
        layout.addStretch(1)
        self.stack.addWidget(setup)
        active, box = card()
        box.setContentsMargins(18, 16, 18, 16)
        box.setSpacing(9)
        heading = QHBoxLayout()
        heading.addWidget(label("循图面试官", "sectionTitle"))
        heading.addStretch()
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedWidth(112)
        self.progress.setStyleSheet("QProgressBar { min-height: 6px; max-height: 6px; border-radius: 3px; }"
                                    "QProgressBar::chunk { background: #087963; border-radius: 3px; }")
        self.progress_text = label("", "smallMuted", False)
        heading.addWidget(self.progress)
        heading.addWidget(self.progress_text)
        box.addLayout(heading)
        self.chat = QScrollArea()
        self.chat.setObjectName("chatScroll")
        self.chat.setWidgetResizable(True)
        self.chat.setFrameShape(QFrame.Shape.NoFrame)
        self.chat.setMinimumHeight(175)
        self.chat_content = QWidget()
        self.chat_content.setObjectName("chatCanvas")
        self.chat_layout = QVBoxLayout(self.chat_content)
        self.chat_layout.setContentsMargins(12, 12, 12, 12)
        self.chat_layout.setSpacing(14)
        self.chat_layout.addStretch()
        self.chat.setWidget(self.chat_content)
        self.chat.verticalScrollBar().rangeChanged.connect(self.scroll_to_latest)
        box.addWidget(self.chat, 1)
        self.question = label("")  # 最新问题的引用；首题展示时改为对应气泡中的文本控件。
        self.answer = QPlainTextEdit()
        self.answer.setObjectName("answerComposer")
        self.answer.setPlaceholderText("输入回答，可以结合项目经历说明思路…")
        self.answer.setTabChangesFocus(True)
        self.answer.setMinimumHeight(76)
        self.answer.setMaximumHeight(100)
        box.addWidget(self.answer)
        self.feedback = label("", "feedback")
        box.addWidget(self.feedback)
        row = QHBoxLayout()
        self.end_button = button("结束练习", self.request_end)
        self.end_button.setObjectName("quietButton")
        row.addWidget(self.end_button)
        row.addStretch()
        self.counter = label("0 / 20000 字", "smallMuted")
        row.addWidget(self.counter)
        self.submit_button = button("提交回答", self.submit, True)

        row.addWidget(self.submit_button)
        box.addLayout(row)
        self.answer.textChanged.connect(lambda: self.counter.setText(f"{len(self.answer.toPlainText())} / 20000 字"))
        self.answer.textChanged.connect(lambda: self.draft_timer.start() if self.active and not self.task.busy else None)
        self.send_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.answer)
        self.send_shortcut.activated.connect(self.submit)
        self.submit_button.setToolTip(self.send_shortcut.key().toString(QKeySequence.SequenceFormat.NativeText) + " 提交回答")
        self.stack.addWidget(active)
        report, box = card()
        box.setContentsMargins(16, 14, 16, 14)
        box.setSpacing(9)
        heading = QHBoxLayout()
        self.report_summary = label("", "accent")
        heading.addWidget(self.report_summary, 1)
        history = button("查看历史", lambda: self.go("history", {"tab": "interview"}))
        history.setObjectName("textButton")
        heading.addWidget(history)
        box.addLayout(heading)
        self.report_tabs = QTabWidget()
        self.report, self.transcript = Reader(), Reader()
        self.ai_review = Reader()
        self.report_tabs.addTab(self.report, "要点评分")
        self.report_tabs.addTab(self.ai_review, "AI 点评")
        self.report_tabs.addTab(self.transcript, "逐题回顾")
        self.report_tabs.setMinimumHeight(240)
        box.addWidget(self.report_tabs, 1)
        self.weak_selector = QComboBox()
        self.weak_selector.setAccessibleName("建议复习的知识点")
        self.weak_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        row = QHBoxLayout()
        self.review_button = button("复习知识点", self.open_review, True)
        row.addWidget(self.weak_selector, 1)
        row.addWidget(self.review_button)
        row.addWidget(button("再练一次", self.reset))
        row.addWidget(button("成长与复测", lambda: self.go('progress')))
        box.addLayout(row)
        self.stack.addWidget(report)
        self.target.hide()
        self.stack.currentChanged.connect(lambda index: self.target.setVisible(index != 0))

    @property
    def active(self):
        return self.session is not None and self.stack.currentIndex() == 1

    def refresh(self, payload=None):
        if self.task.busy or self.active:
            return
        job = self.service.job or {}
        target = payload if isinstance(payload, dict) else {}
        if 'point_id' in target or target.get('new'):
            self.target_point = target.get('point_id')
        from ..engine.topic_registry import can_interview
        points = [p for p in job.get('knowledge_points', []) if can_interview(p)
                  and (not self.target_point or self.target_point == p['id'])]
        title = job.get("title", "先确定目标岗位")
        self.focus_title.setToolTip(title)
        self.fit_title()
        self.target.setText(f"目标岗位 · {title}" if job else "")
        self.focus_detail.setText(f"围绕 {len(points)} 个知识点出题，答完查看评价。" if points else
                                  "暂无配套面试题和评分量表，可先阅读课件。" if job else "分析招聘信息，生成针对岗位的练习题。")
        self.change_job.setText("调整目标岗位" if job else "去分析岗位")
        self.config.setVisible(bool(points))
        self.setup_feedback.clear()
        if target.get("new") or target.get("job_id") or (self.session and self.session["job_id"] != job.get("id")):
            self.reset()
        self.start_button.setEnabled(bool(points))
        record_id = target.get("resume_id") or target.get("evaluation_id") or target.get("report_id")
        if not record_id:
            return
        if target.get("report_id") and self.last_result and self.last_result["id"] == record_id:
            self.stack.setCurrentIndex(2)
            return
        self.reset()
        try:
            record = self.service.get_interview_record(record_id)
            if record["job_id"] != job.get("id"):
                raise ValueError("本场面试与当前岗位不同，请在历史记录中查看。")
        except ValueError as exc:
            feedback(self.setup_feedback, str(exc), "error")
            return
        if record.get('job_context') and record['status'] == '进行中':
            self.session = record
            self.stack.setCurrentIndex(1)
            for i, answer in enumerate(record['answers']):
                self.append_bubble(record['questions'][i], caption=f'循图面试官 · 第 {i + 1} 题')
                self.append_bubble(answer, user=True)
            if len(record['questions']) > len(record['answers']):
                self.show_question()
            else:
                self.finish()
        elif record.get("evaluation_pending"):
            self.session = record
            self.stack.setCurrentIndex(1)
            for question, answer in zip(record["questions"], record["answers"]):
                self.append_bubble(question)
                self.append_bubble(answer, user=True)
            self.show_progress()
            self.finish()
        elif record.get("report"):
            self.report_ready(record)

    def run_request(self, function, success, location, message, failure=None):
        if self.task.busy:
            return
        self.start_button.setEnabled(False)
        self.end_button.setEnabled(False)
        self.submit_button.setEnabled(False)
        self.answer.setReadOnly(True)
        feedback(location, message)
        self.task.start(function, success,
                        failure or (lambda code, text: feedback(location, f"{text} [{code}]", "error")), self.restore_controls)

    def restore_controls(self):
        self.start_button.setEnabled(True)
        self.end_button.setEnabled(True)
        self.submit_button.setEnabled(True)
        self.answer.setReadOnly(False)

    def start(self):
        if self.active or self.task.busy:
            return
        difficulty, count = self.difficulty.currentText(), int(self.count.currentText())
        self.run_request(lambda: self.service.start_interview(difficulty, count, point_id=self.target_point), self.started,
                         self.setup_feedback, "正在准备本场面试与首题…")

    def started(self, session):
        self.session = session
        self.clear_chat()
        self.stack.setCurrentIndex(1)
        self.show_question()

    def append_bubble(self, text, user=False, caption=""):
        bubble = ChatBubble(text, user, caption)
        self.chat_layout.insertWidget(self.chat_layout.count() - 1, bubble)
        self.bubbles.append(bubble)
        bubble.fit_width(self.chat.viewport().width())
        QTimer.singleShot(0, self.scroll_to_latest)
        return bubble

    def scroll_to_latest(self, *args):
        self.chat.verticalScrollBar().setValue(self.chat.verticalScrollBar().maximum())

    def fit_title(self):
        width = max(260, (self.width() - 116) // 2)
        self.focus_title.setText(self.focus_title.fontMetrics().elidedText(
            self.focus_title.toolTip(), Qt.TextElideMode.ElideRight, width))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.fit_title()
        QTimer.singleShot(0, self.resize_bubbles)

    def resize_bubbles(self):
        for bubble in self.bubbles:
            bubble.fit_width(self.chat.viewport().width())

    def show_progress(self):
        index = len(self.session["answers"])
        total = self.session.get("max_turns", len(self.session["questions"]))
        self.progress.setRange(0, total)
        self.progress.setValue(index)
        self.progress.setFormat(f"已作答 {index} / {total} 题")
        self.progress_text.setText(self.progress.format())
        return index, total

    def show_question(self):
        index, total = self.show_progress()
        bubble = self.append_bubble(self.session["questions"][index], caption=f"循图面试官 · 第 {index + 1} 题")
        self.question = bubble.text
        self.answer.clear()
        self.feedback.clear()
        self.submit_button.setText("提交并查看反馈" if index == total - 1 else "发送回答")
        self.answer.setFocus()
        try:
            draft = self.service.interview_draft(self.session['id'])
            if draft:
                self.answer.setPlainText(draft)
                feedback(self.feedback, '已恢复本题草稿；提交前请核对文本。')
        except ValueError:
            pass

    def save_draft(self):
        if self.active and not self.task.busy:
            try:
                self.service.save_interview_draft(self.session['id'], self.answer.toPlainText())
            except ValueError:
                feedback(self.feedback, '草稿未保存，请核对登录和面试状态。', 'error')

    def submit(self):
        if not self.active or self.task.busy:
            return
        if self.session.get("evaluation_pending") or len(self.session["answers"]) == len(self.session["questions"]):
            self.finish()
            return
        answer = self.answer.toPlainText().strip()
        if not answer or len(answer) > 20_000:
            feedback(self.feedback, "请输入 1～20000 字的回答。", "error")
            return
        snapshot = deepcopy(self.session)
        self.draft_timer.stop()
        self.service.save_interview_draft(snapshot['id'], answer)
        self.run_request(lambda: self.service.advance_interview(snapshot, answer),
                         lambda result: self.answer_saved(result, answer), self.feedback, "正在提交回答并准备下一轮…")

    def answer_saved(self, result, answer):
        self.append_bubble(answer, user=True)
        self.session = result
        stored = result['answers'][-1]
        receipt = self.service.input_receipt(stored)
        feedback(self.feedback, f"已回读保存 {receipt['characters']} 字 · 文本摘要 {receipt['sha256'][:12]}", 'success')
        self.answer.clear()
        if len(result["questions"]) > len(result["answers"]):
            self.show_question()

        else:
            self.finish()

    def request_end(self):
        if self.session.get("evaluation_pending"):
            self.go("history", {"tab": "interview"})
            return
        from PySide6.QtWidgets import QMessageBox
        choice = QMessageBox.question(self, "结束面试", "将保存已提交回答，当前未提交内容不计入评价。是否结束？",
                                      QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                      QMessageBox.StandardButton.No)
        if choice == QMessageBox.StandardButton.Yes:
            self.finish()

    def finish(self, on_done=None):
        if not self.active or self.task.busy:
            return
        snapshot = deepcopy(self.session)
        self.show_progress()
        self.run_request(lambda: self.service.finish_interview(snapshot),
                         lambda result: self.report_ready(result, on_done), self.feedback,
                         "正在生成本场评价，已提交的回答会保留…", self.evaluation_failed)

    def evaluation_failed(self, code, text):
        try:
            saved = self.service.get_interview_record(self.session["id"])
        except ValueError:
            saved = None
        if saved and saved.get("evaluation_pending"):
            self.session = saved
            self.answer.clear()
            self.answer.setReadOnly(True)
            self.submit_button.setText("重试生成评价")
            self.end_button.setText("查看历史")
            text = f"回答已保存，可在此重试或稍后从历史记录生成评价。{text}"
        feedback(self.feedback, f"{text} [{code}]", "error")

    def report_ready(self, result, on_done=None):
        self.session = result
        self.last_result = result
        self.report_summary.setText(f"练习已保存 · {len(result['answers'])} 题 · {result['status']}")
        for reader in (self.report, self.transcript, self.ai_review):
            reader.set_size(self.service.user["font_size"])
        show_report(self.report_tabs, self.report, self.ai_review, result["report"])
        self.transcript.show_interview(result)
        self.weak_selector.clear()
        for point in result.get("weak_points", []):
            self.weak_selector.addItem(point["title"], point["id"])
        self.review_button.setVisible(self.weak_selector.count() > 0)
        self.review_button.setEnabled(self.weak_selector.count() > 0)
        if not self.weak_selector.count():
            self.weak_selector.addItem("本场没有指定复习知识点")
        self.stack.setCurrentIndex(2)
        self.changed.emit()
        self.message.emit("面试评价已保存，可在历史记录中查看。")
        if on_done:
            on_done()

    def open_review(self):
        if not self.last_result or not self.weak_selector.currentData():
            return
        try:
            target = self.service.review_target(self.last_result["id"], self.weak_selector.currentData())
        except ValueError as exc:
            self.report_summary.setText(str(exc))
            return
        self.go("learning", target)

    def clear_chat(self):
        self.bubbles.clear()
        while self.chat_layout.count() > 1:
            item = self.chat_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def reset(self):
        self.draft_timer.stop()
        self.task.invalidate()
        self.restore_controls()
        self.last_result = None
        self.weak_selector.clear()
        self.session = None
        self.answer.clear()
        self.answer.setReadOnly(False)
        self.end_button.setText("结束练习")
        self.setup_feedback.clear()
        self.feedback.clear()
        self.report.clear()
        self.ai_review.clear()
        self.transcript.clear()
        self.report_summary.clear()
        self.clear_chat()
        self.stack.setCurrentIndex(0)
