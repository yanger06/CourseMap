import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QHBoxLayout, QLineEdit,
    QMessageBox, QPlainTextEdit, QProgressBar, QSplitter, QTabWidget, QVBoxLayout, QWidget,
)

from ..icons import glyph
from ..tasks import AsyncTask
from ..engine.analysis import LEVELS
from ..engine.topic_registry import can_interview
from ..engine.planning import profile
from ..coach import ROLES
from ..example_jds import EXAMPLE_JOBS
from ._reading import Reader, text_html
from ..widgets import Page, button, card, label, feedback


class JobPage(Page):
    def __init__(self, service):
        super().__init__(service, "岗位分析", "粘贴招聘信息，分析后将该岗位设为当前目标。")
        self.body.setSpacing(12)
        split = QSplitter()
        split.setHandleWidth(16)
        entry, box = card()
        entry.setMinimumWidth(274)
        box.setContentsMargins(20, 18, 20, 20)
        heading = QHBoxLayout()
        heading.addWidget(label("招聘信息", "sectionTitle"), 1)
        box.addLayout(heading)
        examples = QHBoxLayout()
        examples.addWidget(label('示例岗位', 'muted', False))
        self.example_selector = QComboBox()
        self.example_selector.setAccessibleName('选择示例岗位')
        self.example_selector.setMinimumWidth(0)
        self.example_selector.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.example_selector.setMinimumContentsLength(6)
        for job in EXAMPLE_JOBS:
            self.example_selector.addItem(job['title'], job['id'])
        self.example_selector.setCurrentIndex(1)
        self.example_selector.setToolTip('选择后点击“填入示例”；只替换输入，点击开始分析后才更新当前岗位。')
        examples.addWidget(self.example_selector, 1)
        self.sample_button = button("填入示例", self.fill_sample)
        self.sample_button.setObjectName("textButton")
        examples.addWidget(self.sample_button)
        box.addLayout(examples)
        self.title = QLineEdit()
        self.title.setPlaceholderText("例如：Python 开发工程师")
        self.title.setClearButtonEnabled(True)
        self.description = QPlainTextEdit()
        self.description.setPlaceholderText("粘贴岗位职责、任职要求和加分项…")
        self.description.setMinimumHeight(136)
        self.description.setTabChangesFocus(True)
        for caption, field in (("岗位名称", self.title), ("岗位描述", self.description)):
            name = label(caption)
            name.setBuddy(field)
            box.addWidget(name)
            box.addWidget(field, int(field is self.description))
        self.analyze_button = button("开始分析", self.analyze, True)
        self.analyze_button.setIcon(glyph("spark", "#ffffff"))
        box.addWidget(self.analyze_button)

        result, box = card()
        box.setContentsMargins(18, 18, 18, 20)
        result.setMinimumWidth(354)
        heading = QHBoxLayout()
        heading.addWidget(label("分析结果", "sectionTitle"), 1)
        self.review_button = button("复核优先级", self.review)
        self.review_button.setObjectName("textButton")
        self.review_button.setIcon(glyph("edit"))
        heading.addWidget(self.review_button)
        box.addLayout(heading)
        self.placeholder = QWidget()
        empty = QVBoxLayout(self.placeholder)
        empty.setSpacing(12)
        empty.addStretch()
        mark = label("")
        mark.setPixmap(glyph("compass").pixmap(32, 32))
        mark.setFixedSize(72, 72)
        mark.setStyleSheet("background: #e3f3ee; border-radius: 36px;")
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty.addWidget(mark, 0, Qt.AlignmentFlag.AlignHCenter)
        self.empty_title = label("", "sectionTitle")
        self.empty_detail = label("", "muted")
        for line in (self.empty_title, self.empty_detail):
            line.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.addWidget(line)
        self.loading = QProgressBar()
        self.loading.setRange(0, 0)
        self.loading.setTextVisible(False)
        self.loading.setFixedWidth(164)
        self.loading.setStyleSheet("QProgressBar { min-height: 5px; max-height: 5px; border-radius: 2px; }")
        self.loading.hide()
        empty.addWidget(self.loading, 0, Qt.AlignmentFlag.AlignHCenter)
        empty.addStretch()
        box.addWidget(self.placeholder, 1)
        self.result = Reader()
        self.quotes = []
        self.result.anchorClicked.connect(self.locate)
        self.insight = Reader()
        self.views = QTabWidget()
        self.views.addTab(self.result, '知识点与课件')
        self.views.addTab(self.insight, 'AI 岗位解读')
        box.addWidget(self.views, 1)
        self.status = label("", "feedback")
        box.addWidget(self.status)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.direct_search = button('直接查课件', lambda: self.go('learning', {'mode': 'course', 'return_to': 'job', 'return_payload': {'preserve_draft': True}}))
        row.addWidget(self.direct_search)
        self.sources = []
        self.has_rubric = False
        self.to_learning = button("前往学习", lambda: self.open_target("learning"))
        self.to_interview = button("面试练习", lambda: self.open_target("interview"))
        for action in (self.to_learning, self.to_interview):
            action.setObjectName('quietButton')
        self.to_coach = button("设定学习计划", lambda: self.open_target("coach"), True)
        self.to_coach.setIcon(glyph('compass', '#ffffff'))
        self.to_coach.setToolTip("在备考教练中制定个人计划、参加情境面试")
        row.addWidget(self.to_learning)
        row.addWidget(self.to_interview)
        row.addStretch()
        row.addWidget(self.to_coach)
        box.addLayout(row)
        split.addWidget(entry)
        split.addWidget(result)
        split.setChildrenCollapsible(False)
        split.setSizes([420, 560])
        self.body.addWidget(split, 1)
        self.snapshot = None
        self.owner = None
        self.has_points = False
        self.task = AsyncTask(self)
        self.title.textChanged.connect(self.check_dirty)
        self.description.textChanged.connect(self.check_dirty)
        self.check_dirty()

    def refresh(self, payload=None):
        if self.task.busy and self.owner == self.service.current_user:
            return
        job = self.service.job
        saved = (job["title"], job["description"]) if job else None
        if self.owner != self.service.current_user or (self.snapshot != saved and not (payload or {}).get('preserve_draft')):
            self.owner = self.service.current_user
            self.snapshot = None
            self.title.setText(job["title"] if job else "")
            self.description.setPlainText(job["description"] if job else "")
            self.result.clear()
            self.insight.clear()
            self.quotes.clear()
            self.has_points = False
            if job:
                self.render_result(job)
        elif job and self.snapshot == (self.title.text().strip(), self.description.toPlainText().strip()):
            self.render_result(job)
        example = payload.get("example") if isinstance(payload, dict) else None
        if (isinstance(example, (tuple, list)) and len(example) == 2
                and all(isinstance(value, str) for value in example)):
            self.apply_example(*example)
        self.check_dirty()

    def fill_sample(self):
        if self.task.busy:
            return
        selected = next((j for j in EXAMPLE_JOBS if j['id'] == self.example_selector.currentData()), None)
        if selected:
            self.apply_example(selected['title'], selected['description'])

    def apply_example(self, title, description):
        if self.task.busy:
            return
        draft = (self.title.text(), self.description.toPlainText())
        if draft == (title, description):
            return
        if any(value.strip() for value in draft) and draft != self.snapshot:
            answer = QMessageBox.question(
                self, "替换岗位草稿", "已有未分析的岗位信息，是否用示例替换？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.title.setText(title)
        self.description.setPlainText(description)
        match = next((i for i, job in enumerate(EXAMPLE_JOBS) if job['description'] == description), None)
        if match is not None:
            self.example_selector.setCurrentIndex(match)

    def check_dirty(self):
        current = (self.title.text().strip(), self.description.toPlainText().strip())
        valid = self.snapshot == current and not self.task.busy
        self.direct_search.setVisible(not valid and not self.task.busy)
        self.views.setVisible(valid)
        self.placeholder.setVisible(not valid)
        if not valid and not self.task.busy:
            self.empty_title.setText("岗位信息已修改" if self.snapshot else "等待分析")
            self.empty_detail.setText("重新分析以更新岗位要求和推荐课程。" if self.snapshot else
                                      "分析后可查看岗位要求、知识点和推荐课程。")
        self.status.clear()
        for action, enabled in (
            (self.review_button, valid and self.has_points and self.service.mode != "mock"),
            (self.to_learning, valid), (self.to_coach, valid), (self.to_interview, valid and self.has_rubric),
        ):
            action.setVisible(enabled)
            action.setEnabled(enabled)
        self.analyze_button.setText("重新分析" if valid else "开始分析")
        if self.analyze_button.property("primary") != (not valid):
            self.analyze_button.setProperty("primary", not valid)
            self.analyze_button.setIcon(glyph("spark", "#087963" if valid else "#ffffff"))
            self.analyze_button.style().unpolish(self.analyze_button)
            self.analyze_button.style().polish(self.analyze_button)

    def analyze(self):
        if self.task.busy:
            return
        if not self.title.text().strip() or not self.description.toPlainText().strip():
            feedback(self.status, "请填写岗位名称和岗位描述。", "error")
            return
        self.pending = (self.title.text(), self.description.toPlainText())
        self.analyze_button.setEnabled(False)
        self.sample_button.setEnabled(False)
        self.example_selector.setEnabled(False)
        self.loading.show()
        self.title.setEnabled(False)
        self.description.setEnabled(False)
        self.empty_title.setText("正在分析岗位")
        self.empty_detail.setText("提取岗位要求，匹配相关课程…")
        pending = self.pending
        self.task.start(lambda: self.service.analyze_job(*pending), self.analysis_ready,
                        lambda code, message: feedback(self.status, f"{message} [{code}]", "error"), self.restore_controls)
        self.check_dirty()
        self.analyze_button.setText("正在分析…")

    def restore_controls(self):
        self.analyze_button.setEnabled(True)
        self.sample_button.setEnabled(True)
        self.example_selector.setEnabled(True)
        self.loading.hide()
        self.title.setEnabled(True)
        self.description.setEnabled(True)
        self.check_dirty()

    def analysis_ready(self, job):
        self.render_result(job)
        self.check_dirty()
        self.changed.emit()
        self.message.emit("目标岗位已更新。")

    def review(self):
        job = self.service.job
        if self.task.busy or not job or (job['title'], job['description']) != self.snapshot:
            feedback(self.status, '请先分析并确认当前岗位。', 'error')
            return
        dialog = QDialog(self)
        dialog.setWindowTitle('个人复核 · 学习优先级')
        dialog.setMinimumWidth(470)
        form = QFormLayout(dialog)
        points, levels, reason = QComboBox(), QComboBox(), QLineEdit()
        reason.setMaxLength(300)
        reason.setPlaceholderText('核对原文后说明理由，例如：该项只在加分项中出现')
        quote = label('')
        for point in job['knowledge_points']:
            points.addItem(point['title'], point['id'])
        for level in ('required', 'preferred', 'mentioned'):
            levels.addItem(LEVELS[level], level)

        def show_point(index):
            point = job['knowledge_points'][index]
            quote.setText('当前：' + LEVELS.get(point.get('requirement_level'), '未分级') + '  ·  '
                          + (point.get('evidence_quote') or '模型推测，没有明确原文'))
            levels.setCurrentIndex(max(0, levels.findData(point.get('requirement_level'))))
            reason.clear()

        points.currentIndexChanged.connect(show_point)
        show_point(0)
        form.addRow(label('只修改个人学习顺序，保留原文、初始判断与历次复核记录。', 'muted'))
        form.addRow('知识点', points)
        form.addRow('依据', quote)
        form.addRow('优先级', levels)
        form.addRow('复核理由', reason)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save = buttons.button(QDialogButtonBox.StandardButton.Save)
        save.setText('保存复核')
        save.setEnabled(False)
        reason.textChanged.connect(lambda text: save.setEnabled(bool(text.strip())))
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText('取消')
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec():
            try:
                result = self.service.review_analysis(job['id'], points.currentData(), levels.currentData(), reason.text())
                self.render_result(result)
                self.changed.emit()
                feedback(self.status, '已保存个人复核，导出学习记录可查阅变更。', 'success')
            except ValueError as exc:
                feedback(self.status, str(exc), 'error')

    def open_target(self, page):
        job = self.service.job
        if job:
            payload = {'job_id': job['id'], 'mode': 'job'}
            if page == 'coach':
                payload['plan'] = True
            self.go(page, payload)

    def locate(self, url):
        if url.scheme() == 'study' and url.path().isdigit():
            index = int(url.path())
            if index < len(self.sources):
                self.go('learning', {'mode': 'course', 'return_to': 'job', **self.sources[index]})
            return
        if url.scheme() != 'quote' or not url.path().isdigit():
            return
        i = int(url.path())
        if self.snapshot != (self.title.text().strip(), self.description.toPlainText().strip()) or i >= len(self.quotes):
            feedback(self.status, '内容已变化，请先重新分析。', 'error')
            return
        cursor = self.description.document().find(self.quotes[i])
        if cursor.isNull():
            feedback(self.status, '原句经过分词或来自标题，请对照左侧输入。')
        else:
            self.description.setTextCursor(cursor)
            self.description.setFocus()
            self.description.centerCursor()

    def render_result(self, job):
        self.snapshot = (job["title"], job["description"])
        courses = {c['id']: c['title'] for c in self.service.list_study_courses()}
        points = job.get("knowledge_points", [])
        self.has_points = bool(points)
        self.has_rubric = any(map(can_interview, points))
        self.sources.clear()
        levels = {"required": "必需", "preferred": "加分项", "mentioned": "仅提及",
                  "inferred": "推测相关，岗位未明确要求"}
        parts = []
        self.quotes = []
        jd = profile(job['title'] + '\n' + job['description'])
        parts.append(f'<h2 style="margin-top:0">{text_html(job["title"])}</h2>')
        parts.append(f'<p class="source">{ROLES[jd["role"]]}　·　{len(points)} 个知识点　·　{len(job["course_ids"])} 门课程</p>')
        if job.get('ai_status') == 'fallback':
            parts.append('<p style="color:#985315">本次 AI 解读未完成，以下为本地分析。</p>')
        for key, caption in [('required', '必需'), ('preferred', '加分'), ('excluded', '明确排除'),
                             ('uncovered', '目录外'), ('inferred', '建议先诊断')]:
            if jd[key]:
                parts.append(f'<p><b>{caption}</b>　{text_html("、".join(jd[key]))}</p>')
        classified = {skill for key in ("required", "preferred", "excluded", "uncovered", "inferred") for skill in jd[key]}
        other_skills = [skill for skill in job["skills"] if skill not in classified]
        if other_skills:
            parts.append(f"<p><b>相关词</b>　{text_html(' / '.join(other_skills))}</p>")
        duties = dict.fromkeys(d.strip() for d in job.get("duties", []) if isinstance(d, str) and d.strip())
        evidence = {}
        if points:
            parts.append('<h3>知识点与课程</h3><p class="source">岗位要求与教学依据分别标注；仅提及不计入覆盖。</p>')
        else:
            parts.append("<p>未识别到知识点，请补充具体的技能要求。</p>")
        if job.get("summary") and not any(p.get("requirement_level") for p in points):
            parts.append(f"<p>{text_html(job['summary'])}</p>")
        for i, point in enumerate(points, 1):
            level = levels.get(point.get("requirement_level"), "")
            parts.append(f'<h3>{i}. {text_html(point["title"])}　<span class="source">{level}</span></h3>')
            if point.get('review_reason'):
                initial = LEVELS.get(point.get('initial_level'), '未分级')
                parts.append(f"<p>个人复核（原判：{initial}）：{text_html(point['review_reason'])}</p>")
            quote = (point.get("evidence_quote") or "").strip()
            if quote and quote in job['description']:
                parts.append(f'<p><a href="quote:{len(self.quotes)}">定位原句</a>　{text_html(evidence.get(quote, quote))}</p>')
                self.quotes.append(quote)
                evidence.setdefault(quote, f"同第 {i} 个知识点")
            elif quote in evidence:
                parts.append(f"<p>依据：{evidence[quote]}</p>")
            elif quote:
                parts.append(f"<p>岗位原文：{text_html(quote)}</p>")
                evidence[quote] = f"同第 {i} 个知识点"
            sources = point.get('course_evidence', [])
            if not sources:
                self.sources.append({'query': point['title']})
                parts.append(f'<p>暂无资料 · 建议补充资料　<a href="study:{len(self.sources)-1}">查全部课程</a></p>')
            for source in sources[:2]:
                grade = source['grade']
                action = '定位原页' if grade == '直接讲解' else '查看上下文'
                self.sources.append(source)
                name = text_html(source['file_name'] or '课程正文')
                page = f" · 第 {source['page_number']} 页" if source.get('page_number') else ''
                course = text_html(courses.get(source['course_id'], '课程'))
                parts.append(f'<p><b>{grade}</b> · {text_html(source["reason"])}　'
                             f'<a href="study:{len(self.sources)-1}">{action}</a></p>'
                             f'<p class="source">{course} · {name}{page}</p>')
        if duties:
            parts.append("<h2>岗位职责</h2>")
            for i, duty in enumerate(duties, 1):
                parts.append(f"<p>{i}. {text_html(duty)}</p>")
        if job.get('bias_notice'):
            parts.append(f"<p class='source'>{text_html(job['bias_notice'])}</p>")
        insight = job.get('ai_explanation')
        self.insight.clear()
        self.views.setTabVisible(1, bool(insight))
        if insight:
            if '\n' not in insight:
                insight = re.sub(r'。(?=.)', '。\n\n', insight)
            sections = ['## 岗位解读', insight]
            if duties:
                sections.extend(['### 岗位职责', '\n'.join('- ' + duty for duty in duties)])
            sections.append("模型：" + job.get('ai_model', ''))
            self.insight.show_markdown('\n\n'.join(sections))
        self.views.setCurrentIndex(1 if insight else 0)
        self.result.setHtml("".join(parts))

    def reset_session(self):
        self.insight.clear()
        self.quotes.clear()
        self.sources.clear()
        self.has_rubric = False
        self.task.invalidate()
        self.pending = None
        self.status.clear()
        self.owner = None
        self.has_points = False
        self.analyze_button.setEnabled(True)
        self.sample_button.setEnabled(True)
        self.example_selector.setEnabled(True)
        self.example_selector.setCurrentIndex(1)
        self.loading.hide()
        self.title.setEnabled(True)
        self.description.setEnabled(True)
