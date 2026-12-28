from PySide6.QtCore import QSignalBlocker, Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QHeaderView, QLineEdit, QTableWidgetItem, QTabWidget,
    QVBoxLayout, QWidget,
)

from ..icons import glyph
from ..tasks import AsyncTask
from ..widgets import Page, button, card, label, table, EmptyState, display_time, feedback
from ._reading import Reader, show_report


class HistoryPage(Page):
    def __init__(self, service):
        super().__init__(service, "历史记录", "回看课程与面试记录，继续上次的学习。")
        self.task = AsyncTask(self)
        self.records = []
        self.search = QLineEdit()
        self.search.setPlaceholderText("按岗位、课程、时间或状态筛选")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(glyph("search", "#647873"), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setFixedWidth(284)
        content, box = card()
        box.setContentsMargins(16, 12, 16, 16)
        self.body.addWidget(content, 1)
        self.tabs = QTabWidget()
        search_box = QWidget()
        search_row = QHBoxLayout(search_box)
        search_row.setContentsMargins(0, 0, 0, 0)
        search_row.addWidget(self.search)
        self.tabs.setCornerWidget(search_box)
        self.learning_table = table(["最近学习时间", "岗位", "课程", "状态", "详情"])
        self.interview_table = table(["开始时间", "岗位", "已答 / 总题数", "状态", "详情"])
        self.empty_states = []
        for name, widget, target in (("学习记录", self.learning_table, "learning"), ("面试记录", self.interview_table, "interview")):
            header = widget.horizontalHeader()
            header.setMinimumSectionSize(64)
            header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            for column, width in ((0, 162), (3, 106), (4, 70)):
                header.setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
                widget.setColumnWidth(column, width)
            widget.horizontalHeaderItem(4).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            widget.verticalHeader().setDefaultSectionSize(62)
            container = QWidget()
            layout = QVBoxLayout(container)
            layout.setContentsMargins(0, 12, 0, 0)
            layout.addWidget(widget, 1)
            empty = EmptyState("没有匹配的记录", "可清空筛选条件，或开始一次学习与练习。",
                               "开始学习" if target == "learning" else "开始面试",
                               lambda checked=False, t=target: self.go(t, {"new": True}))
            layout.addWidget(empty, 1)
            self.empty_states.append(empty)
            self.tabs.addTab(container, name)
        box.addWidget(self.tabs, 1)
        exams = QWidget()
        exam_box = QVBoxLayout(exams)
        self.exam_table = table(['开始时间', '课程', '题数', '成绩与状态', '操作'])
        exam_box.addWidget(self.exam_table)
        exam_box.addWidget(button('新建课程测验', lambda: self.go('exam')))
        self.tabs.addTab(exams, '试卷记录')
        self.empty = label("", "feedback")
        self.body.addWidget(self.empty)
        self.search.textChanged.connect(self.populate)

    def reset_session(self):
        self.task.invalidate()
        for dialog in self.findChildren(QDialog):
            dialog.reject()
        self.records.clear()
        self.search.clear()
        self.learning_table.setRowCount(0)
        self.interview_table.setRowCount(0)
        self.exam_table.setRowCount(0)
        self.empty.clear()
        self.tabs.setCurrentIndex(0)

    def refresh(self, payload=None):
        with QSignalBlocker(self.search):
            self.search.clear()
        if isinstance(payload, dict):
            self.tabs.setCurrentIndex({'interview': 1, 'exam': 2}.get(payload.get('tab'), 0))
        self.empty.clear()
        # 搜索只过滤当前账号的列表摘要，不随每个按键重新读取全部课件和答案。
        self.records.clear()
        for widget, records, kind in ((self.learning_table, self.service.own_learning(), "learning"),
                                      (self.interview_table, self.service.own_interviews(), "interview")):
            rows = []
            for record in sorted(records, key=lambda r: r["time"], reverse=True):
                title = record["title"] if kind == "learning" else f"{len(record['answers'])} / {record.get('max_turns', len(record['questions']))}"
                status = "待生成评价" if record.get("evaluation_pending") else record["status"]
                values = [display_time(record["time"], full=True), record["job"], title, status]
                rows.append((record["id"], values, " ".join(values + [record["time"]]).casefold()))
            self.records.append((widget, kind, rows))
        rows = []
        for exam in self.service.exam_history():
            values = [display_time(exam['time'], full=True), exam['title'], str(exam['count']), exam['result']]
            rows.append((exam['id'], values, ' '.join(values).casefold()))
        self.records.append((self.exam_table, 'exam', rows))
        self.populate()

    def populate(self):
        query = self.search.text().strip().casefold()
        for position, (widget, kind, rows) in enumerate(self.records):
            widget.setRowCount(0)
            for record_id, values, searchable in rows:
                if query and query not in searchable:
                    continue
                row = widget.rowCount()
                widget.insertRow(row)
                for column, value in enumerate(values):
                    item = QTableWidgetItem(value)
                    item.setToolTip(value)
                    widget.setItem(row, column, item)
                detail = button("查看", lambda checked=False, rid=record_id, k=kind:
                                self.go('exam', {'attempt_id': rid}) if k == 'exam' else self.show_detail({"id": rid}, k))
                detail.setObjectName("textButton")
                widget.setCellWidget(row, 4, detail)
            if kind == 'exam':
                continue
            widget.setVisible(widget.rowCount() > 0)
            empty = self.empty_states[position]
            empty.title.setText("没有匹配的记录" if query else "还没有" + self.tabs.tabText(position))
            empty.detail.setText("换个关键词试试，或清空搜索框。" if query else
                                 "打开课程后，学习进度会保存在这里。" if kind == "learning" else
                                 "开始面试后，可在这里回顾问答和评价。")
            empty.setVisible(widget.rowCount() == 0)

    def show_detail(self, record, kind):
        try:
            record = (self.service.get_learning_record(record["id"]) if kind == "learning"
                      else self.service.get_interview_record(record["id"]))
            job = self.service.job or {}
            size = self.service.user["font_size"]
        except ValueError as exc:
            feedback(self.empty, str(exc), "error")
            return
        dialog = QDialog(self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setWindowTitle("学习记录详情" if kind == "learning" else "面试记录详情")
        dialog.resize(800, 610)
        box = QVBoxLayout(dialog)
        box.setContentsMargins(20, 20, 20, 18)
        box.setSpacing(12)
        box.addWidget(label(record.get("title", "面试练习"), "sectionTitle"))
        box.addWidget(label(f"{record['job']}    {display_time(record['time'], full=True)}    {record['status']}", "muted"))
        tabs = QTabWidget()
        box.addWidget(tabs, 1)
        notice = label("", "feedback")
        box.addWidget(notice)
        actions = QHBoxLayout()
        box.addLayout(actions)
        current = job.get("id") == record["job_id"]
        if not current:
            feedback(notice, "这条记录属于之前的岗位，仅展示保存的内容。")

        def jump(page, target):
            dialog.accept()
            self.go(page, target)

        if kind == "learning":
            content, lecture = Reader(), Reader()
            tabs.addTab(content, "课程快照")
            tabs.addTab(lecture, "最近讲义")
            content.show_markdown(record["content"])
            lecture.show_lesson(record["lecture"] or "这门课程还没有保存过讲义。")
            if current:
                points = [p for p in job.get("knowledge_points", []) if record["course_id"] in p["course_ids"]]
                selector = QComboBox()
                if points:
                    for point in points:
                        selector.addItem(point["title"], point["id"])
                    actions.addWidget(label("知识点", "smallMuted", False))
                    actions.addWidget(selector, 1)
                    qa = Reader()
                    tabs.addTab(qa, "课件问答")
                    self.setup_questions(dialog, tabs, selector, qa, record)

                def resume():
                    target = {"job_id": record["job_id"], "course_id": record["course_id"],
                              "knowledge_point_id": selector.currentData(), "from_history": "learning"}
                    if points and tabs.currentWidget() is qa:
                        target["tab"] = "qa"
                    jump("learning", target)

                actions.addWidget(button("继续学习", resume, True))
        else:
            report, replies = Reader(), Reader()
            advice = Reader()
            tabs.addTab(report, "要点评分")
            tabs.addTab(advice, "AI 点评")
            tabs.addTab(replies, "逐题回顾")
            show_report(tabs, report, advice, record["report"] or "本场尚未生成评价，可在“逐题回顾”中查看已提交的回答。")
            replies.show_interview(record)
            if current and record['status'] == '进行中' and record.get('job_context'):
                actions.addWidget(button('继续本场面试', lambda: jump('interview', {'resume_id': record['id']}), True))
            if current and record.get("evaluation_pending"):
                actions.addWidget(button("重新生成评价", lambda: jump("interview", {"evaluation_id": record["id"]}), True))
            if current and record.get("weak_points"):
                selector = QComboBox()
                for point in record["weak_points"]:
                    selector.addItem(point["title"], point["id"])
                actions.addWidget(selector, 1)

                def review():
                    try:
                        target = self.service.review_target(record["id"], selector.currentData())
                    except ValueError as exc:
                        feedback(notice, str(exc), "error")
                        return
                    jump("learning", {**target, "from_history": "interview"})

                actions.addWidget(button("复习选中知识点", review, True))
        for reader in tabs.findChildren(Reader):
            reader.set_size(size)
        actions.addStretch()
        actions.addWidget(button("关闭", dialog.accept))
        dialog.open()

    def setup_questions(self, dialog, tabs, selector, browser, record):
        # 只读详情不调用 open_course，避免查看历史时改写最近学习时间。
        def load():
            if tabs.currentWidget() is not browser:
                return
            if self.task.busy:
                browser.setPlainText("上一条记录仍在读取，请稍后重新打开问答。")
                return
            point_id = selector.currentData()
            selector.setEnabled(False)
            browser.setPlainText("正在读取问答记录…")

            def read():
                if (self.service.job or {}).get("id") != record["job_id"]:
                    raise ValueError("目标岗位已更改，请重新打开历史记录。")
                return self.service.qa_history(record["course_id"], point_id)

            self.task.start(read, browser.show_turns, lambda code, text: browser.setPlainText(text),
                            lambda: selector.setEnabled(True))

        tabs.currentChanged.connect(load)
        selector.currentIndexChanged.connect(load)
        dialog.finished.connect(self.task.invalidate)
