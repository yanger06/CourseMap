from PySide6.QtCore import Qt, QSignalBlocker, QSize, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QComboBox, QHBoxLayout, QLineEdit, QListWidget, QListWidgetItem, QPlainTextEdit,
    QProgressBar, QSplitter, QTabWidget, QVBoxLayout, QWidget, QStyle, QStyledItemDelegate,
)

from ..coach import Coach
from ..icons import glyph
from ..tasks import AsyncTask
from ..widgets import Page, button, card, label, feedback, EmptyState
from ._reading import Reader, text_html
from .pdf_reader import PdfReader
from .chapter_reader import ChapterReader
from .reading_panel import ReadingPanel
from ..engine.topic_registry import can_interview


class CourseRow(QStyledItemDelegate):
    """保留原始课程文本供搜索，按目录实际宽度分别排版标题和学习状态。"""
    def sizeHint(self, option, index):
        return QSize(0, 68)

    def paint(self, painter, option, index):
        painter.save()
        rect = option.rect.adjusted(0, 2, -2, -2)
        selected = option.state & QStyle.StateFlag.State_Selected
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            painter.setRenderHint(painter.RenderHint.Antialiasing)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("#e3f3ee" if selected else "#f5f8f7"))
            painter.drawRoundedRect(rect, 9, 9)
        title, _, meta = index.data().partition("\n")
        font = option.font
        for line, text in enumerate((title, meta)):
            font.setPixelSize(12 if line else 14)
            font.setBold(not line)
            painter.setFont(font)
            painter.setPen(QColor("#087963" if selected else "#647873" if line else "#162e2c"))
            bounds = rect.adjusted(11, 9 + 23 * line, -9, 0)
            bounds.setHeight(22)
            painter.drawText(bounds, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                             painter.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, bounds.width()))
        painter.restore()


class LearningPage(ChapterReader, Page):
    def __init__(self, service):
        super().__init__(service, "课程学习", "")
        self.body.setSpacing(10)
        self.target = self.page_hint
        self.task = AsyncTask(self)
        self.task.settled.connect(self.update_controls)
        self.context = self.selected = self.coach_context = None
        self.lecture_markdown = ''
        self.lecture_previews_loaded = False
        self.points = {}
        self.completed = False
        self.turns = None

        review = QHBoxLayout()
        self.review_banner = label("", "feedback")
        self.lesson_button = button('今日学习目标', lambda: self.tabs.setCurrentIndex(self.lesson_index))
        self.lesson_button.hide()
        review.addWidget(self.review_banner, 1)
        review.addWidget(self.lesson_button)
        self.body.addLayout(review)
        self.point_bar = QWidget()
        point_row = QHBoxLayout(self.point_bar)
        point_row.setContentsMargins(0, 0, 0, 0)
        self.point_selector = QComboBox()
        self.point_selector.setAccessibleName("岗位知识点")
        self.point_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.point_selector.setMinimumWidth(160)
        self.point_selector.setMaximumWidth(220)
        self.keywords = QLineEdit()
        self.keywords.setPlaceholderText('搜索课件内容')
        self.keywords.setMaxLength(1000)
        self.keywords.setClearButtonEnabled(True)
        self.keywords.setAccessibleName('课件检索关键词')
        self.keywords.returnPressed.connect(self.retrieve_materials)
        self.keywords.textChanged.connect(self.update_controls)
        self.retrieve = button("检索", self.retrieve_materials)
        self.retrieve.setIcon(glyph("search"))
        point_row.addWidget(self.keywords, 1)
        self.scope = QComboBox()
        for title, key in (('当前知识点', 'point'), ('当前课程', 'course'), ('全部课程', 'all')):
            self.scope.addItem(title, key)
        self.scope.setCurrentIndex(2)
        self.scope.setToolTip('检索与问答使用所选范围；无结果时可以手动扩大范围。')
        point_row.addWidget(self.scope)
        point_row.addWidget(self.retrieve)

        self.split = QSplitter()
        self.split.setHandleWidth(16)
        left, box = card()
        box.setContentsMargins(14, 16, 14, 14)
        box.setSpacing(9)
        left.setMinimumWidth(220)
        left.setMaximumWidth(328)
        heading = QHBoxLayout()
        heading.addWidget(label("课程目录", "sectionTitle"), 1)
        self.course_count = label("", "smallMuted", False)
        heading.addWidget(self.course_count)
        box.addLayout(heading)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索课程或标签")
        self.search.setClearButtonEnabled(True)
        self.search.addAction(glyph("search", "#647873"), QLineEdit.ActionPosition.LeadingPosition)
        box.addWidget(self.search)
        self.courses = QListWidget()
        self.courses.setMinimumWidth(166)
        self.courses.setItemDelegate(CourseRow(self.courses))
        self.courses.setMouseTracking(True)
        self.courses.setUniformItemSizes(True)
        self.courses.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        box.addWidget(self.courses, 1)
        self.course_empty = label("没有匹配的课程，请换个关键词。", "muted")
        self.course_empty.hide()
        box.addWidget(self.course_empty)
        self.view_job = button("查看岗位分析", lambda: self.go("job"))
        self.view_job.setObjectName("textButton")
        box.addWidget(self.view_job)
        directory = box

        right, box = card()
        box.setContentsMargins(16, 16, 16, 14)
        box.setSpacing(9)
        right.setMinimumWidth(402)
        self.course_title = label("选择一门课程", "sectionTitle")
        title_row = QHBoxLayout()
        title_row.addWidget(self.course_title, 1)
        title_row.addWidget(self.point_selector)
        self.search_toggle = button("检索课件", self.toggle_search)
        self.search_toggle.setObjectName("textButton")
        self.search_toggle.setIcon(glyph('search'))
        self.search_toggle.setCheckable(True)
        title_row.addWidget(self.search_toggle)
        box.addLayout(title_row)
        box.addWidget(self.point_bar)
        self.point_bar.hide()
        self.tabs = QTabWidget()
        self.tabs.setObjectName("readingTabs")
        self.tabs.setMinimumHeight(186)
        self.content = PdfReader()
        pdf_tab = QWidget()
        pdf_layout = QVBoxLayout(pdf_tab)
        pdf_layout.setContentsMargins(0, 0, 0, 0)
        self.document_selector = QComboBox()
        self.document_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.document_selector.setMinimumContentsLength(10)
        self.document_selector.setAccessibleName('PDF 课件选择')
        self.document_selector.currentIndexChanged.connect(self.open_pdf)
        chapter_bar = self.chapter_bar = QHBoxLayout()
        chapter_bar.addWidget(self.document_selector, 1)
        self.assistant_button = button('双语助手', self.toggle_assistant)
        self.assistant_button.setCheckable(True)
        chapter_bar.addWidget(self.content.fit)
        chapter_bar.addWidget(self.assistant_button)
        pdf_layout.addLayout(chapter_bar)
        self.assistant = self.content.assistant = ReadingPanel(self)
        self.content.spread.addWidget(self.assistant, 1)
        self.content.page.valueChanged.connect(self.assistant.load)
        pdf_layout.addWidget(self.content, 1)
        self.lecture, self.materials_browser = Reader(), Reader()
        self.originals, self.lecture_originals = {}, {}
        self.materials_browser.anchorClicked.connect(self.preview_original)
        self.lecture.anchorClicked.connect(self.preview_original)
        self.tabs.addTab(pdf_tab, "PDF 原页")
        self.tabs.addTab(self.lecture, "学习讲义")
        self.tabs.addTab(self.materials_browser, "检索资料")
        qa = QWidget()
        chat = QVBoxLayout(qa)
        chat.setContentsMargins(0, 0, 0, 0)
        self.qa_browser = Reader()
        chat.addWidget(self.qa_browser, 1)
        composer = QHBoxLayout()
        self.question = QPlainTextEdit()
        self.question.setPlaceholderText("针对当前知识点提问，或继续追问…")
        self.question.setFixedHeight(68)
        self.question.setTabChangesFocus(True)
        self.ask_button = button("发送提问", self.ask_question, True)
        self.send_shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.question)
        self.send_shortcut.activated.connect(self.ask_question)
        self.ask_button.setToolTip(self.send_shortcut.key().toString(QKeySequence.SequenceFormat.NativeText) + " 发送")
        composer.addWidget(self.question, 1)
        composer.addWidget(self.ask_button)
        chat.addLayout(composer)
        self.qa_index = self.tabs.addTab(qa, "课件问答")
        lesson = QWidget()
        lesson_box = QVBoxLayout(lesson)
        lesson_box.setContentsMargins(0, 0, 0, 0)
        self.lesson_reader = Reader()
        self.lesson_reader.anchorClicked.connect(self.open_lesson_source)
        lesson_box.addWidget(self.lesson_reader, 1)
        lesson_actions = QHBoxLayout()
        self.lesson_original = button('打开课件原页', self.open_lesson_page)
        self.lesson_ai = button('生成 AI 课外讲解', self.generate_extension)
        self.lesson_done = button('完成并返回今日计划', self.finish_lesson, True)
        lesson_actions.addWidget(self.lesson_original)
        lesson_actions.addWidget(self.lesson_ai)
        lesson_actions.addStretch()
        lesson_actions.addWidget(self.lesson_done)
        lesson_box.addLayout(lesson_actions)
        self.lesson_index = self.tabs.addTab(lesson, '今日学习')
        self.tabs.setTabVisible(self.lesson_index, False)
        box.addWidget(self.tabs, 1)
        self.empty_state = EmptyState('从左侧选择一门课程', '打开后可切换章节、查看原页或开始测验。',
                                      '打开第一门课', self.open_first)
        self.no_job = EmptyState("先确定目标岗位", "分析岗位后，即可学习课程并保存进度。",
                                 "去分析岗位", lambda: self.go("job"))
        box.addWidget(self.no_job, 1)
        box.addWidget(self.empty_state, 1)
        self.loading = QProgressBar()
        self.loading.setRange(0, 0)
        self.loading.setTextVisible(False)
        self.loading.hide()
        box.addWidget(self.loading)
        self.feedback = label("", "feedback")
        box.addWidget(self.feedback)
        self.actions = QHBoxLayout()
        self.generate = button("生成讲义", self.generate_lecture)
        self.complete = button("标记已完成", self.complete_course, True)
        self.practice = button("面试练习", lambda: self.go("interview", {"new": True}))
        self.practice.setObjectName("textButton")
        directory.addWidget(self.practice)
        self.audit = button('核验建议', lambda: self.go('progress', {'audit': True}))
        self.audit.setObjectName('textButton')
        directory.addWidget(self.audit)
        self.actions.addWidget(self.content.pager)
        self.actions.addStretch()
        self.actions.addWidget(self.generate)
        self.actions.addWidget(self.complete)
        box.addLayout(self.actions)
        self.split.addWidget(left)
        self.split.addWidget(right)
        self.split.setChildrenCollapsible(False)
        self.split.setSizes([268, 706])
        self.body.addWidget(self.split, 1)
        self.setup_chapters(directory, review)
        self.map_button = button('知识地图', lambda: self.go('progress', {'course_view': True, 'course_id': self.selected}))
        self.exam_button = button('课程测验', self.new_exam)
        for control, icon in ((self.switch_mode, 'switch'), (self.map_button, 'map'), (self.exam_button, 'edit')):
            control.setIcon(glyph(icon))
            control.setObjectName('routeTool')
            self.tools.addWidget(control)
        self.search.textChanged.connect(self.filter_courses)
        self.courses.currentItemChanged.connect(self.select_course)
        self.point_selector.currentIndexChanged.connect(self.point_changed)
        self.tabs.currentChanged.connect(self.load_questions)
        self.tabs.tabBarClicked.connect(self.sync_read_tools)
        self.tabs.currentChanged.connect(self.load_lecture_previews)
        self.task.settled.connect(self.load_lecture_previews)
        self.tabs.currentChanged.connect(self.update_controls)

    def sync_read_tools(self, index):
        if index != 0 and self.assistant_button.isChecked():
            self.assistant_button.setChecked(False)
            self.toggle_assistant()
        if index == 2 and self.tabs.isVisible() and not self.originals and not self.search_toggle.isChecked():
            self.search_toggle.click()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.assistant_button.isChecked():
            self.split.widget(0).setVisible(self.width() >= 1360)

    def toggle_search(self):
        self.point_bar.setVisible(self.search_toggle.isChecked())
        if self.search_toggle.isChecked():
            if not self.selected:
                self.scope.setCurrentIndex(self.scope.findData('all'))
            self.keywords.setFocus()

    def reading_location(self):
        data = dict(mode=self.mode, course_id=self.selected, point_id=self.point_selector.currentData(),
                    filters=(self.search.text(), self.source_filter.currentData(), self.keywords.text(),
                             self.scope.currentData(), self.search_toggle.isChecked()),
                    assistant=self.assistant_button.isChecked(), draft=self.question.toPlainText())
        if self.chapter:
            for key in ('source_key', 'source_kind', 'digest'):
                data[key] = self.chapter[key]
            data['page_number'] = self.content.page.value()
        if self.coach_context:
            data.update(job_id=self.context[1], coach_lesson_id=self.coach_context[2]['id'])
        if self.mode == 'job':
            data['job_id'] = self.context[1]
        return data

    def open_first(self):
        for row in range(self.courses.count()):
            item = self.courses.item(row)
            if not item.isHidden():
                self.select_course(item)
                return
        feedback(self.feedback, '没有可打开的课程，请修改左侧筛选条件。')

    def new_exam(self):
        self.go('exam', {'course_id': self.selected, 'source_key': self.chapter['source_key'] if self.chapter else None})

    def toggle_assistant(self):
        active = self.assistant_button.isChecked() and self.content.document is not None
        self.assistant.setVisible(active)
        self.split.widget(0).setVisible(not active or self.width() >= 1360)
        self.search_toggle.setVisible(not active)
        self.point_bar.setVisible(not active and self.search_toggle.isChecked())
        self.point_selector.setVisible(not active and self.mode == 'job')
        self.course_title.setVisible(not active and bool(self.selected))
        if active:
            self.feedback.clear()
        self.assistant_button.setText('收起助手' if active else '双语助手')
        self.content.arrange()
        self.assistant.load()

    def reset_session(self):
        self.clear_coach_lesson()
        self.assistant_button.setChecked(False)
        self.assistant.hide()
        self.flush_position()
        self.slide_cache = None
        self.source_filter.setCurrentIndex(0)
        self.expand.setChecked(True)
        self.originals.clear()
        self.task.invalidate()
        self.loading.hide()
        self.context = None
        self.points.clear()
        self.search.clear()
        self.keywords.clear()
        with QSignalBlocker(self.courses), QSignalBlocker(self.point_selector):
            self.courses.clear()
            self.point_selector.clear()
        self.clear_reader()
        self.target.clear()
        self.feedback.clear()
        self.course_count.clear()

    def clear_reader(self):
        self.split.widget(0).show()
        self.search_toggle.show()
        self.point_bar.setVisible(self.search_toggle.isChecked())
        self.target.show()
        self.flush_position()
        self.chapter = self.reader_owner = None
        self.chapters.clear()
        self.open_file.hide()
        self.selected = self.turns = None
        self.originals.clear()
        self.completed = False
        self.review_banner.clear()
        self.feedback.clear()
        self.question.clear()
        self.content.clear()
        with QSignalBlocker(self.document_selector):
            self.document_selector.clear()
        self.lecture_markdown = ''
        self.lecture_previews_loaded = False
        self.lecture_originals.clear()
        for browser in (self.lecture, self.materials_browser, self.qa_browser):
            browser.clear()
        self.tabs.setCurrentIndex(0)
        self.tabs.hide()
        self.course_title.show()
        has_job = bool(self.context and self.context[1])
        self.no_job.setVisible(not has_job and self.mode == 'job')
        self.empty_state.setVisible(has_job or self.mode == 'course')
        self.view_job.setVisible(has_job and self.mode == 'job')
        self.course_title.setText("课程预览")
        self.update_controls()

    def refresh(self, payload=None):
        target = dict(payload) if isinstance(payload, dict) else {}
        self.flush_position()
        lesson_id = target.get('coach_lesson_id')
        if lesson_id:
            coach = Coach(self.service)
            _, coach_item = coach.learning_item(target.get('job_id'), lesson_id)
            target.update(coach_item['course'] or {}, mode='job')
            if coach_item['course']:
                point = next((p for p in self.service.require_job()['knowledge_points']
                              if p['id'] == coach_item['point_id'] and coach_item['course']['course_id'] in p['course_ids']), None)
                if point:
                    target['point_id'] = point['id']
        mode = target.get('mode') or ('job' if self.service.job else 'course')
        study = mode == 'course'
        job = {} if study else self.service.job or {}
        context = (self.service.current_user, job.get("id"), mode)
        same = context == self.context
        if self.task.busy and same and not (target.keys() - {'mode'}):
            return
        self.mode = mode
        self.page_title.setText('课程学习' if study else '岗位学习')
        self.switch_mode.setVisible(bool(self.service.job))
        self.switch_mode.setText(('岗位学习' if self.service.job else '分析岗位') if study else '自主学习')
        self.search_toggle.setChecked(bool(target.get('query')))
        self.assistant_button.setChecked(bool(target.get('assistant')))
        self.resume.setVisible(study)
        if not same and study:
            self.source_filter.setToolTip('默认优先展示导入课件，可切换到内置示例或正文。')
        self.audit.setVisible(not study)
        self.point_selector.setVisible(not study)
        if not same or target.get('source_key') or target.get('query'):
            self.source_filter.setCurrentIndex(0)
            self.keywords.setText(target.get('query', ''))
            self.scope.clear()
            if not study:
                self.scope.addItem('当前知识点', 'point')
            self.scope.addItem('当前课程', 'course')
            self.scope.addItem('查本章', 'chapter')
            self.scope.addItem('全部课程', 'all')
            self.scope.setCurrentIndex(self.scope.findData('course' if study and not target.get('query') else 'all'))
        previous = self.selected if same else None
        selected = target.get('course_id', None if lesson_id else previous)
        origin = target.get('source_kind') or (self.chapter['source_kind'] if self.chapter and same and selected == previous else None)
        if target.get('source_key') and not origin:
            origin = target['source_key'].partition(':')[0]
        point_id = target.get("knowledge_point_id") or target.get("point_id")
        if study:
            point_id = None
        if not point_id and same and selected == previous and not lesson_id:
            point_id = self.point_selector.currentData()
        tab = self.tabs.currentIndex() if same and not target else 0
        draft = self.question.toPlainText() if same and not target else ""
        if not same or target:
            self.search.clear()
        self.task.invalidate()
        self.loading.hide()
        self.context = context
        self.points = {p["id"]: p for p in job.get("knowledge_points", [])}
        self.target.setText('自动保存阅读位置' if study else
                            self.target.fontMetrics().elidedText(job['title'], Qt.TextElideMode.ElideRight, 162)
                            if job else '请先选择岗位。')
        with QSignalBlocker(self.point_selector):
            self.point_selector.clear()
            self.point_selector.setPlaceholderText("可选：岗位知识点" if self.points else "暂无岗位知识点")
            for p in self.points.values():
                self.point_selector.addItem(p["title"], p["id"])
            self.point_selector.setCurrentIndex(self.point_selector.findData(point_id) if point_id else -1)
        self.clear_coach_lesson()
        self.clear_reader()
        available = self.service.list_study_courses()
        if study and not same and not target.get('query') and any(c['source_kind'] == 'imported' for c in available):
            self.source_filter.setCurrentIndex(self.source_filter.findData(origin or 'imported'))
        records = {} if study else {r['course_id']: r for r in self.service.own_learning() if r['job_id'] == context[1]}
        if study and 'course_id' not in target and available and not target.get('query'):
            latest = max(available, key=lambda c: c['updated_at'])
            if latest['updated_at']:
                selected, origin = latest['id'], latest['source_kind']
                self.source_filter.setCurrentIndex(self.source_filter.findData(origin))
        recommended = set(job.get("course_ids", []))
        self.course_count.setText(f"{len(available)} 门")
        # 建目录不触发阅读，只有明确选择的课程才写入学习记录。
        with QSignalBlocker(self.courses):
            self.courses.clear()
            for course in available:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, course)
                item.setToolTip(course["title"] + "\n" + course.get("summary", ""))
                status = records.get(course["id"], {}).get("status", "未开始")
                self.set_item_text(item, '' if study else status, course['id'] in recommended)
                self.courses.addItem(item)
        self.filter_courses()
        if not study and target.get("job_id") and target["job_id"] != context[1]:
            feedback(self.review_banner, "记录与当前岗位不同。请返回历史记录查看原始内容。", "error")
            return
        if point_id and point_id not in self.points:
            feedback(self.review_banner, "岗位知识点已更新，请重新选择。", "error")
            return
        if point_id and not target.get("course_id") and (target or not selected):
            selected = self.match_course(point_id)
        if selected:
            item = self.find_course(selected, origin)
            if item and item.isHidden():
                self.source_filter.setCurrentIndex(0)
            if item is None:
                feedback(self.feedback, "课程已下架，请在历史记录中查看学习时的内容。", "error")
                return
            if point_id and selected not in self.points[point_id]["course_ids"]:
                feedback(self.feedback, "该课程已不属于指定知识点，请重新选择。", "error")
                return
            self.open_item(item, point_id, self.qa_index if target.get("tab") == "qa" else tab, target)
            if self.selected and draft:
                self.question.setPlainText(draft)
        elif point_id:
            feedback(self.feedback, "该知识点没有已发布的课程，可以先检索资料。")
        elif not available:
            feedback(self.feedback, "暂无已发布的课程，请联系管理员。")
        if target.get('filters'):
            query, origin, keywords, scope, expanded = target['filters']
            self.search.setText(query)
            self.source_filter.setCurrentIndex(self.source_filter.findData(origin))
            self.keywords.setText(keywords)
            self.scope.setCurrentIndex(self.scope.findData(scope))
            self.search_toggle.setChecked(expanded)
            self.point_bar.setVisible(expanded and self.assistant.isHidden())
            self.question.setPlainText(target['draft'])
        if target.get('query'):
            self.retrieve_materials()
        if lesson_id:
            self.show_coach_lesson(coach, target, coach_item)
        elif target.get("interview_id") or target.get("from_history") or target.get("review_title"):
            source = "历史记录" if target.get("from_history") else "面试复习"
            title = target.get("review_title") or self.point_selector.currentText() or self.course_title.text()
            feedback(self.review_banner, f"{source}：{title}")

    def clear_coach_lesson(self):
        self.coach_context = None
        self.lesson_reader.clear()
        self.lesson_button.hide()
        self.tabs.setTabVisible(self.lesson_index, False)

    def show_coach_lesson(self, coach, target, item):
        self.coach_context = (coach, target['job_id'], item)
        self.lesson_button.show()
        feedback(self.review_banner, '今日目标：' + item['title'])
        self.lesson_reader.set_size(self.service.user['font_size'])
        self.render_coach_lesson()
        self.empty_state.hide()
        self.tabs.setTabVisible(self.lesson_index, True)
        self.tabs.show()
        self.update_controls()
        if ((target.get('coach_open_page') or item['kind'] == 'direct' and item['coverage'] == 'direct')
                and self.chapter and item['course'] and self.chapter['source_key'] == item['course']['source_key']):
            self.tabs.setCurrentIndex(0)
        else:
            self.tabs.setCurrentIndex(self.lesson_index)

    def render_coach_lesson(self, extension=None):
        _, _, item = self.coach_context
        outside = item['kind'] == 'extension'
        title = '课外拓展' if outside else '课内学习'
        parts = [f'<p class="source">{title} · {item["minutes"]} 分钟 · {text_html(item["reason"])}</p>',
                 f'<h2>{text_html(item["title"])}</h2><p>{text_html(item["objective"])}</p>',
                 f'<h3>1. 课内基础：{text_html(item["foundation"])}</h3>']
        if item['course']:
            page = item['course'].get('page_number')
            page_text = f' · 第 {page} 页' if page else ''
            qualifier = '（关联阅读）' if item['coverage'] == 'related' else ''
            parts.append(f'<p>先读 {text_html(item["course_name"] or "课程正文")}{page_text}{qualifier}。</p>')
        else:
            parts.append('<p>当前课程库没有可定位的原页，可先读下方学习卡。</p>')
        parts.append(f'<h3>2. {"课外应用" if outside else "学习要点"}</h3><p>{text_html(item["lesson"])}</p>')
        if extension:
            parts.append('<h3><a name="lesson-ai"></a>AI 课外讲解 · 自拟内容</h3>')
            for key, caption in (('explanation', '过渡原理'), ('example', '自拟例子'), ('check', '再想一步')):
                parts.append(f'<p><b>{caption}：</b>{text_html(extension[key])}</p>')
        parts.append(f'<h3>3. 自检</h3><p>{text_html(item["check"])}</p>')
        source = item.get('source')
        if source:
            parts.append(f'<p class="source">面经线索：<a href="interview-source:original">'
                         f'{text_html(source["platform"])} · {text_html(source["title"])}</a>。'
                         f'学习目标为项目整理。{text_html(source["note"])}</p>')
        self.lesson_reader.setHtml(''.join(parts))
        if extension:
            self.lesson_reader.scrollToAnchor('lesson-ai')

    def open_lesson_source(self, link):
        if self.coach_context and link == QUrl('interview-source:original'):
            source = self.coach_context[2].get('source')
            if source:
                url = QUrl(source['url'])
                if url.scheme() == 'https' and url.host() and not url.userInfo():
                    QDesktopServices.openUrl(url)

    def open_lesson_page(self):
        if self.coach_context:
            _, job_id, item = self.coach_context
            c = item['course']
            if not c:
                return
            if self.chapter and self.chapter['source_key'] == c['source_key'] and self.chapter['digest'] == c['digest']:
                if c['page_number']:
                    self.content.page.setValue(c['page_number'])
                self.tabs.setCurrentIndex(0)
            else:
                self.refresh({'job_id': job_id, 'coach_lesson_id': item['id'], 'coach_open_page': True})

    def finish_lesson(self):
        if not self.coach_context:
            return
        coach, job_id, item = self.coach_context
        try:
            coach.complete_learning(job_id, item['id'])
        except ValueError as exc:
            feedback(self.feedback, str(exc), 'error')
            return
        self.changed.emit()
        self.go('coach', {'plan': True})

    def generate_extension(self):
        if not self.coach_context:
            return
        coach, job_id, item = self.coach_context

        def ready(result):
            if result:
                self.render_coach_lesson(result)
                feedback(self.feedback, 'AI 讲解已生成，可继续自检。', 'success')
            else:
                feedback(self.feedback, 'AI 未完成，仍可阅读本地课外讲解并自检。')

        self.start_request(lambda: coach.explain_extension(job_id, item['id']), ready, '正在生成课外讲解…')

    def find_course(self, course_id, origin=None):
        for row in range(self.courses.count()):
            item = self.courses.item(row)
            data = item.data(Qt.ItemDataRole.UserRole)
            if data['id'] == course_id and (not origin or origin == data['source_kind']):
                return item
        return None

    def match_course(self, point_id):
        candidates = self.points[point_id]["course_ids"]
        if self.selected in candidates:
            return self.selected
        return next((cid for cid in candidates if self.find_course(cid)), None)

    def point_changed(self):
        point_id = self.point_selector.currentData()
        if point_id not in self.points:
            return
        self.search.clear()
        item = self.find_course(self.match_course(point_id))
        if item is None:
            with QSignalBlocker(self.courses):
                self.courses.setCurrentRow(-1)
            self.clear_reader()
            feedback(self.feedback, "该知识点没有已发布的课程，可以先检索资料。")
            return
        # 多个知识点可能指向同一行。不能依赖 currentItemChanged 重新加载上下文。
        self.open_item(item, point_id, self.tabs.currentIndex() if self.selected else 0)

    def filter_courses(self):
        query = self.search.text().strip().casefold()
        visible = 0
        for index in range(self.courses.count()):
            item = self.courses.item(index)
            origin = self.source_filter.currentData()
            item.setHidden(query not in item.text().casefold() or
                           (origin != 'all' and item.data(Qt.ItemDataRole.UserRole)['source_kind'] != origin))
            visible += not item.isHidden()
        self.course_empty.setVisible(visible == 0)
        self.course_count.setText(f"{visible} 门")
        self.resume.setVisible(self.mode == 'course' and any(
            self.courses.item(i).data(Qt.ItemDataRole.UserRole)['updated_at'] for i in range(self.courses.count())))
        self.resume.setEnabled(bool(visible) and not self.task.busy)

    def select_course(self, item, previous=None):
        if item is None:
            return
        course_id = item.data(Qt.ItemDataRole.UserRole)["id"]
        matches = [pid for pid, p in self.points.items() if course_id in p["course_ids"]]
        point_id = self.point_selector.currentData()
        if point_id not in matches:
            point_id = matches[0] if matches else None
        self.open_item(item, point_id)

    @staticmethod
    def set_item_text(item, status, recommended):
        course = item.data(Qt.ItemDataRole.UserRole)
        suffix = " · 推荐" if recommended else ""
        origin = {'imported': '课程课件', 'builtin': '内置示例', 'text': '正文'}[course['source_kind']]
        prefix = f'{status}{suffix} · ' if status else ''
        item.setText(f"{course['title']} · {origin}\n{prefix}{course['summary']}")

    def open_item(self, item, point_id, tab=0, target=None):
        self.clear_reader()
        course = item.data(Qt.ItemDataRole.UserRole)
        with QSignalBlocker(self.courses), QSignalBlocker(self.point_selector):
            self.courses.setCurrentItem(item)
            self.point_selector.setCurrentIndex(self.point_selector.findData(point_id) if point_id else -1)
        self.courses.scrollToItem(item)
        try:
            if self.mode == 'course':
                job, record = {'course_ids': []}, {'status': '', 'lecture': ''}
            else:
                job = self.service.job
                if not job or job['id'] != self.context[1]:
                    raise ValueError('请返回岗位分析，确认当前目标岗位。')
                record = self.service.open_course(course['id'], point_id)
            size = self.service.user["font_size"]
        except ValueError as exc:
            feedback(self.feedback, str(exc), "error")
            self.update_controls()
            return
        self.selected = course["id"]
        self.completed = record["status"] == "已完成"
        self.set_item_text(item, record["status"], self.selected in job["course_ids"])
        self.course_title.setText(course["title"])
        self.empty_state.hide()
        self.tabs.show()
        for browser in (self.lecture, self.materials_browser, self.qa_browser):
            browser.set_size(size)
        self.course_title.show()
        self.point_selector.setVisible(self.mode == 'job')
        evidence = next((e for e in self.points.get(point_id, {}).get('course_evidence', [])
                         if e['course_id'] == self.selected and e['grade'] == '直接讲解'
                         and e.get('source_kind') == course['source_kind']), None)
        try:
            self.populate_chapters(course, target if target and target.get('source_key') else evidence)
        except ValueError as exc:
            feedback(self.feedback, str(exc), 'error')
            return
        self.set_lecture(record['lecture'])
        self.materials_browser.setPlainText("点击右上方「检索课件」，输入关键词查看原文和出处。")
        self.update_controls()
        self.tabs.setCurrentIndex(tab if point_id else 0)
        if self.coach_context:
            feedback(self.review_banner, '今日目标：' + self.coach_context[2]['title'])
        if self.mode == 'job':
            self.changed.emit()

    def update_controls(self):
        ready = not self.task.busy
        point = self.point_selector.currentData()
        matched = self.selected is not None and point in self.points
        study = self.mode == 'course'
        self.courses.setEnabled(ready and (study or bool(self.context and self.context[1])))
        for widget in (self.expand, self.scope, self.source_filter, self.document_selector, self.resume):
            widget.setEnabled(ready)
        self.content.pager.setVisible(bool(self.chapter) and self.tabs.currentIndex() == 0)
        self.generate.setVisible(matched and self.tabs.currentIndex() == 1)
        self.practice.setVisible(bool(self.selected and any(map(can_interview, self.points.values())) and self.completed))
        item = self.coach_context[2] if self.coach_context else None
        self.lesson_original.setVisible(bool(item and item['course']))
        self.lesson_original.setEnabled(ready)
        self.lesson_done.setEnabled(ready and bool(item))
        self.lesson_done.setText('返回今日计划' if item and item['done'] else '完成并返回今日计划')
        self.lesson_ai.setVisible(bool(item and item['kind'] == 'extension'))
        self.lesson_ai.setEnabled(ready and bool(self.service.ai))
        self.lesson_ai.setToolTip('' if self.service.ai else '可在设置中启用 AI；本地课外讲解已可阅读。')
        self.complete.setVisible(bool(self.selected) and not item and self.tabs.currentIndex() != self.qa_index)
        self.search.setEnabled(ready)
        self.point_selector.setEnabled(ready and bool(self.points))
        self.keywords.setEnabled(ready)
        self.retrieve.setEnabled(ready and bool(self.keywords.text().strip() or point))
        self.generate.setEnabled(ready and matched)
        self.complete.setEnabled(ready and bool(self.selected) and not self.completed)
        self.complete.setText("已完成" if self.completed else "标记已完成")
        if study:
            self.complete.setEnabled(ready and self.chapter is not None)
            self.complete.setText('取消读完' if self.chapter and self.chapter['completed'] else '标记读完')
        self.question.setReadOnly(not ready or not matched)
        self.ask_button.setEnabled(ready and matched)
        for index in (1, 2, self.qa_index):
            self.tabs.setTabVisible(index, matched or index == 2)
        self.tabs.setTabEnabled(self.qa_index, matched)
        self.tabs.setTabEnabled(0, bool(self.selected))
        if study:
            self.complete.setVisible(bool(self.selected) and self.tabs.currentIndex() == 0)
        self.tabs.setTabEnabled(1, bool(self.selected))

    def start_request(self, function, success, message):
        if self.task.busy:
            return
        self.task.start(function, success,
                        lambda code, text: feedback(self.feedback, f"{text} [{code}]", "error"), self.loading.hide)
        self.loading.show()
        self.update_controls()
        feedback(self.feedback, message)

    def retrieve_materials(self):
        if self.task.busy:
            return
        point_id = self.point_selector.currentData()
        query = self.keywords.text().strip() or (self.point_selector.currentText() if point_id else '')
        if not query:
            feedback(self.feedback, '请输入搜索关键词。', 'error')
            return
        scope, course_id = self.scope.currentData(), self.selected
        if scope == 'point' and not point_id:
            feedback(self.feedback, '请先选择知识点，或将检索范围切换为全部课程。', 'error')
            return
        options = dict(scope=scope, course_id=course_id, expand=self.expand.isChecked(),
                       source=self.source_filter.currentData(), source_key=self.document_selector.currentData())
        if scope != 'all' and not course_id:
            feedback(self.feedback, '请先选择左侧课程，或切换到全部课程。')
            return
        if scope == 'course' and self.chapter and options['source'] == 'all':
            options['source'] = self.chapter['source_kind']
        if self.mode == 'course':
            search = self.service.search_study
        else:
            search = self.service.search_knowledge
            options['point_id'] = point_id
        self.start_request(lambda: search(query, **options), self.materials_ready, '正在检索课件原页…')

    def materials_ready(self, result):
        self.empty_state.hide()
        self.tabs.show()
        self.tabs.setCurrentIndex(2)
        if not self.selected:
            self.course_title.setText(result['query'])
            self.course_title.show()
        self.point_selector.setVisible(self.mode == 'job')
        self.originals.clear()
        plan = result['expansion']
        sections = []
        if plan['aliases']:
            sections.append('<p><b>同时检索：</b>' + text_html(' / '.join(plan['aliases'])) + '</p>')
        sections.extend(f'<p>{text_html(msg)}</p>' for msg in plan['hints'])
        if not result['materials']:
            sections.append(f'<p>{text_html(result["message"])}</p>')
        for i, m in enumerate(result['materials'], 1):
            uri = f'coursemap:page-{i}'
            self.originals[uri] = m
            hits = text_html(' / '.join(m.get('matched_terms', [])))
            action = '定位原页' if m['grade'] == '直接讲解' else '查看上下文'
            sections.append(f'<h3>{i}. {text_html(m["source"])}</h3>'
                            f'<p><b>{m["grade"]}</b> · {text_html(m["reason"])}　<a href="{uri}">{action}</a></p>'
                            f'<p class="source">命中：{hits}</p><blockquote>{text_html(m["quote"])}</blockquote>')
        self.materials_browser.setHtml(''.join(sections))
        feedback(self.feedback, f"找到 {len(self.originals)} 条资料 · {self.scope.currentText()}")

    def preview_original(self, url):
        m = self.lecture_originals.get(url.toString()) or self.originals.get(url.toString())
        if not m:
            return
        item = self.find_course(m['course_id'], m['source_kind'])
        if item is None:
            feedback(self.feedback, '课件已下架，请重新检索。', 'error')
            return
        if self.courses.currentItem() is not item:
            self.open_item(item, None, target=m)
        else:
            entry = self.chapters.get(m['source_key'])
            if not entry or entry['digest'] != m['digest']:
                feedback(self.feedback, '课件版本已变化，请重新检索。', 'error')
                return
            with QSignalBlocker(self.document_selector):
                self.document_selector.setCurrentIndex(self.document_selector.findData(m['source_key']))
            self.open_pdf(page=m['page_number'])

    def set_lecture(self, markdown):
        self.lecture_markdown = markdown
        self.lecture_previews_loaded = False
        self.lecture_originals.clear()
        if markdown:
            self.lecture.show_course_lecture(markdown)
        else:
            self.lecture.setPlainText('点击下方的「生成讲义」，从课件知识学到岗位应用。')

    def load_lecture_previews(self, *_):
        markdown = self.lecture_markdown
        course_id, point_id = self.selected, self.point_selector.currentData()
        if (self.tabs.currentIndex() != 1 or self.task.busy or self.lecture_previews_loaded
                or not course_id or not point_id or '来源：' not in markdown):
            return
        self.lecture_previews_loaded = True

        def ready(previews):
            if self.lecture_markdown != markdown or self.selected != course_id:
                return
            self.lecture_originals = {f'coursemap:lecture-{i}': p for i, p in enumerate(previews, 1)
                                      if p.get('source_key')}
            self.lecture.show_course_lecture(markdown, previews)

        self.task.start(lambda: self.service.lecture_previews(course_id, point_id, markdown),
                        ready, lambda *_: ready([]), lambda: None)
        self.update_controls()

    def generate_lecture(self):
        course_id, point_id = self.selected, self.point_selector.currentData()
        lesson_id = None
        if self.coach_context and self.coach_context[2]['point_id'] == point_id:
            lesson_id = self.coach_context[2]['id']
        if course_id and point_id:
            self.start_request(lambda: self.service.generate_lecture(course_id, point_id, lesson_id=lesson_id),
                               self.lecture_ready, '正在从课件生成讲解、岗位案例和自检题…')

    def lecture_ready(self, markdown):
        self.set_lecture(markdown)
        self.tabs.setCurrentIndex(1)
        self.load_lecture_previews()
        self.feedback.clear()

    def load_questions(self, index):
        if index != self.qa_index or not self.selected or self.turns is not None:
            return
        course_id, point_id = self.selected, self.point_selector.currentData()
        if point_id:
            self.start_request(lambda: self.service.qa_history(course_id, point_id), self.questions_ready, "正在读取问答记录…")

    def questions_ready(self, turns):
        self.turns = turns
        self.qa_browser.show_turns(turns)
        self.feedback.clear()

    def ask_question(self):
        course_id, point_id = self.selected, self.point_selector.currentData()
        if self.task.busy or not course_id or not point_id:
            return
        question = self.question.toPlainText().strip()
        if not question:
            feedback(self.feedback, "请先输入要问的内容。", "error")
            self.question.setFocus()
            return

        def ask():
            answer = self.service.ask_question(course_id, point_id, question, scope=scope, **options)
            return answer

        def answered(answer):
            self.question.clear()
            self.turns = [*(self.turns or []), {"question": question, "answer": answer}]
            self.tabs.setCurrentIndex(self.qa_index)
            self.qa_browser.show_turns(self.turns)
            self.feedback.clear()
            self.question.setFocus()

        scope = self.scope.currentData()
        options = dict(expand=self.expand.isChecked(), source=self.source_filter.currentData(),
                       source_key=self.document_selector.currentData())
        if scope == 'course' and self.chapter and options['source'] == 'all':
            options['source'] = self.chapter['source_kind']
        self.start_request(ask, answered, f'正在根据课件查找答案 · 范围：{self.scope.currentText()}…')

    def complete_course(self):
        if self.mode == 'course':
            return self.toggle_read()
        if not self.selected or self.task.busy:
            return
        try:
            job = self.service.job
            if not job or job["id"] != self.context[1]:
                raise ValueError("目标岗位已变更，请重新打开课程。")
            self.service.complete_course(self.selected)
        except ValueError as exc:
            feedback(self.feedback, str(exc), "error")
            return
        self.completed = True
        self.set_item_text(self.courses.currentItem(), "已完成", self.selected in job["course_ids"])
        self.update_controls()
        feedback(self.feedback, "课程已标记完成，学习进度已更新。", "success")
        self.changed.emit()
