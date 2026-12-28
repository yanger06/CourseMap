"""课程测验：确认题量后计时，离开时仅保存，不重置截止时间。"""
from datetime import datetime, timezone
from math import ceil

from PySide6.QtCore import Qt, QTimer, QSignalBlocker
from PySide6.QtWidgets import (QWidget, QPushButton, QHBoxLayout, QComboBox, QSpinBox,
                               QPlainTextEdit, QListWidget, QListWidgetItem, QCheckBox, QMessageBox,
                               QInputDialog, QStackedWidget)

from ._reading import Reader, text_html
from ..engine.exam import POINTS, PRESETS, TYPES
from ..tasks import AsyncTask
from ..widgets import Page, button, card, label


def row(box, *widgets):
    line = QHBoxLayout()
    if all(isinstance(w, QPushButton) for w in widgets):
        line.addStretch()
    for w in widgets:
        if isinstance(w, QPushButton):
            w.setMaximumWidth(172)
        line.addWidget(w, int(isinstance(w, (QComboBox, QSpinBox))))
    box.addLayout(line)


def spin(maximum, minimum=0):
    field = QSpinBox()
    field.setRange(minimum, maximum)
    return field


class ExamPage(Page):
    def __init__(self, service):
        super().__init__(service, '课程测验', '先确认题量与分值再计时。离开后仍计时，可从历史记录继续。')
        self.task = AsyncTask(self)
        self.clock = QTimer(self, interval=500)
        self.clock.timeout.connect(self.tick)
        self.view = None
        self.stack = QStackedWidget()
        self.body.addWidget(self.stack, 1)
        panel, layout = card()
        panel.setMaximumHeight(654)
        self.stack.addWidget(panel)
        self.course = QComboBox()
        self.preset = QComboBox()
        self.preset.addItems(PRESETS)
        self.course.currentIndexChanged.connect(self.relist)
        self.preset.currentTextChanged.connect(self.configure)
        row(layout, label('课程'), self.course, label('预设'), self.preset)
        self.chapters = QListWidget()
        self.chapters.setMinimumHeight(125)
        self.chapters.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.chapters.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.chapters.setStyleSheet("""
            QListWidget::indicator { width: 14px; height: 14px; border: 1px solid #91aca5;
                                     background: white; border-radius: 4px; }
            QListWidget::indicator:checked { background: #087963; border: 2px solid #bce2d7; }
            QListWidget::item { padding: 6px; }
        """)
        chapters_bar = QHBoxLayout()
        chapters_bar.addWidget(label('选择章节', 'sectionTitle'), 1)
        for title, check in [('全选', True), ('清空', False)]:
            pick = button(title, lambda _, value=check: self.select_all(value))
            pick.setObjectName('textButton')
            chapters_bar.addWidget(pick)
        layout.addLayout(chapters_bar)
        layout.addWidget(self.chapters, 1)
        self.scope = label('', 'feedback')
        layout.addWidget(self.scope)
        self.counts = {k: spin(50) for k in TYPES}
        self.minutes = spin(180, 1)
        self.count_labels = {k: label(v) for k, v in TYPES.items()}
        row(layout, *(w for k, s in self.counts.items() for w in (self.count_labels[k], s)), label('分钟'), self.minutes)
        self.level, self.language = QComboBox(), QComboBox()
        self.level.addItems(['混合', '基础', '进阶', '挑战'])
        self.language.addItems(['中文', 'English'])
        self.ai = QCheckBox('允许 AI 补题')
        self.ai.setToolTip('优先使用预置题。题量不足时，仅发送选中章节的少量片段。')
        row(layout, label('难度'), self.level, label('题干'), self.language, self.ai)
        self.build = button('核对题量', self.prepare, True)
        self.task.settled.connect(lambda: self.build.setEnabled(True))
        self.task.settled.connect(lambda: self.advice.setEnabled(True))
        row(layout, button('试卷记录', lambda: self.go('history', {'tab': 'exam'})), self.build)

        panel, layout = card()
        self.stack.addWidget(panel)
        self.heading = label('', 'sectionTitle')
        self.number = QComboBox()
        self.number.currentIndexChanged.connect(self.jump)
        self.marked = QCheckBox('待查')
        row(layout, self.heading, self.number, self.marked)
        self.question = Reader()
        self.question.setOpenExternalLinks(False)
        layout.addWidget(self.question, 1)
        self.choice = QComboBox()
        self.answer = QPlainTextEdit()
        self.answer.setPlaceholderText('输入答案，自动保存。自由 SQL 仅按量表反馈。')
        self.answer.setMaximumHeight(135)
        self.answer.textChanged.connect(self.edit)
        self.choice.currentIndexChanged.connect(self.edit)
        self.marked.toggled.connect(self.edit)
        layout.addWidget(self.choice)
        layout.addWidget(self.answer)
        self.timer = QTimer(self, singleShot=True, interval=280)
        self.dirty = False
        self.timer.timeout.connect(self.save)
        self.source = button('查看原页', self.locate)
        self.dispute = button('标记争议', lambda: self.review(True))
        self.review_btn = button('个人复核', lambda: self.review(False))
        self.other = button('换题练习', self.change)
        self.retry = button('重做', self.redo)
        self.advice = button('AI 建议', self.request_advice)
        self.results = QWidget()
        actions = QHBoxLayout(self.results)
        actions.setContentsMargins(0, 0, 0, 0)
        for w in (self.source, self.dispute, self.advice, self.review_btn, self.other, self.retry):
            actions.addWidget(w)
        layout.addWidget(self.results)
        self.prev = button('上一题', lambda: self.number.setCurrentIndex(self.index - 1))
        self.next = button('下一题', lambda: self.number.setCurrentIndex(self.index + 1))
        self.submit_btn = button('交卷', self.submit, True)
        row(layout, self.prev, self.next, button('试卷记录', lambda: self.go('history', {'tab': 'exam'})), self.submit_btn)
        self.status = label('', 'feedback')
        self.body.addWidget(self.status)
        self.body.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.target = {}

    def configure(self, title):
        use_sql = self.course.currentData() == 'database'
        self.count_labels['sql'].setVisible(use_sql)
        self.counts['sql'].setVisible(use_sql)
        values = PRESETS[title]
        if not use_sql and values[2]:
            values = (10, 6, 0, 60)
        for field, n in zip([*self.counts.values(), self.minutes], values):
            field.setValue(n)

    def select_all(self, checked):
        for j in range(self.chapters.count()):
            self.chapters.item(j).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)

    def relist(self):
        self.chapters.clear()
        if not self.course.currentData():
            return
        self.configure(self.preset.currentText())
        entries = self.service.exam_chapters(self.course.currentData())
        chosen = self.target.get('source_key')
        choose_default = not any(e['source_key'] == chosen for e in entries)
        for e in entries:
            counts = ' · '.join(f'{TYPES[k]} {n}' for k, n in e['counts'].items() if n) or '无预置题'
            item = QListWidgetItem(f"{e['title']}　·　{counts}")
            item.setToolTip(e['file_name'] + ' · ' + counts)
            item.setData(Qt.ItemDataRole.UserRole, e['source_key'])
            checked = e['source_key'] == chosen or (choose_default and bool(sum(e['counts'].values())))
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            self.chapters.addItem(item)
            if e['source_key'] == chosen:
                self.chapters.scrollToItem(item)
        self.scope.clear()
        if self.target.get('page_number') and self.course.currentData() == self.target.get('course_id'):
            self.scope.setText(f"仅第 {self.target['page_number']} 页 · 勾选其他章节可扩大范围")

    def setup_state(self):
        return dict(target=self.target, cid=self.course.currentData(), preset=self.preset.currentIndex(),
                    checked=[self.chapters.item(i).checkState() for i in range(self.chapters.count())],
                    counts=[w.value() for w in (*self.counts.values(), self.minutes)],
                    level=self.level.currentIndex(), language=self.language.currentIndex(), ai=self.ai.isChecked())

    def leave(self):
        self.save()
        self.clock.stop()
        self.task.invalidate()

    def reset_session(self):
        self.dirty = False
        self.clock.stop()
        self.timer.stop()
        self.task.invalidate()
        self.view = None
        self.target = {}
        self.course.clear()
        self.chapters.clear()
        self.item_html = ''
        self.question.clear()
        self.answer.clear()
        self.choice.clear()
        self.ai.setChecked(False)

    def refresh(self, payload=None):
        self.leave()
        setup = (payload or {}).get('setup')
        self.target = setup['target'] if setup else payload or {}
        self.status.clear()
        if self.target.get('attempt_id'):
            self.show_view(self.service.exam_attempt(self.target['attempt_id']), self.target.get('index', 0))
            return
        self.view = None
        self.stack.setMaximumHeight(654)
        self.stack.setCurrentIndex(0)
        with QSignalBlocker(self.course):
            self.course.clear()
            for c in self.service.list_study_courses():
                if self.course.findData(c['id']) < 0:
                    self.course.addItem(c['title'], c['id'])
            self.course.setCurrentIndex(max(0, self.course.findData(self.target.get('course_id', 'database'))))
        self.relist()
        self.preset.setCurrentIndex(0)
        self.configure(self.preset.currentText())
        self.level.setCurrentIndex(0)
        self.ai.setChecked(self.service.ai is not None)
        if setup:
            self.course.setCurrentIndex(max(0, self.course.findData(setup['cid'])))
            self.preset.setCurrentIndex(setup['preset'])
            for i, checked in zip(range(self.chapters.count()), setup['checked']):
                self.chapters.item(i).setCheckState(checked)
            for w, count in zip((*self.counts.values(), self.minutes), setup['counts']):
                w.setValue(count)
            self.level.setCurrentIndex(setup['level'])
            self.language.setCurrentIndex(setup['language'])
            self.ai.setChecked(setup['ai'] and self.service.ai is not None)
        elif self.target.get('single'):
            self.counts['choice'].setValue(1)

    def prepare(self):
        cid = self.course.currentData()
        keys = [i.data(Qt.ItemDataRole.UserRole) for i in
                (self.chapters.item(j) for j in range(self.chapters.count())) if i.checkState() == Qt.CheckState.Checked]
        cfg = dict(keys=keys, minutes=self.minutes.value(), difficulty=self.level.currentIndex(),
                   counts={k: s.value() for k, s in self.counts.items()}, language=self.language.currentText(),
                   ai=self.ai.isChecked(), exclude=self.target.get('exclude', []))
        if keys == [self.target.get('source_key')]:
            cfg['page'] = self.target.get('page_number')
        self.build.setEnabled(False)
        self.status.setText('正在核对课件和题目…')
        version = self.task.version + 1
        self.task.start(lambda: self.service.prepare_exam(cid, cfg, lambda: self.task.version == version),
                        self.confirm, lambda _, msg: self.status.setText(msg), lambda: None)

    def confirm(self, plan):
        breakdown = ' · '.join(f'{TYPES[k]} {n} × {POINTS[k]}' for k, n in plan['counts'].items() if n)
        msg = f"{plan['message']} 可用 {plan['available']}/{plan['requested']} 题，合计 {plan['total']} 分。"
        self.status.setText(msg)
        if not plan['available']:
            self.status.setText(msg + '请扩大选章范围，或更改题型与难度。')
            return
        if QMessageBox.question(self, '确认题量和分值', msg + '\n' + breakdown +
                                '\n按以上分值开始计时？选择“否”可调整范围或取消。') == QMessageBox.StandardButton.Yes:
            self.start(plan['paper_id'], plan['total'])

    def start(self, pid, total):
        try:
            self.show_view(self.service.start_exam(pid, total))
        except ValueError as exc:
            self.status.setText(str(exc))

    def show_view(self, view, index=0):
        self.dirty = False
        self.timer.stop()
        self.clock.stop()
        self.stack.setMaximumHeight(16777215)
        self.view = view
        self.status.clear()
        self.stack.setCurrentIndex(1)
        self.live = view['state'] == 'in_progress'
        self.results.setVisible(not self.live)
        self.marked.setVisible(self.live)
        self.submit_btn.setVisible(self.live)
        with QSignalBlocker(self.number):
            self.number.clear()
            for i, item in enumerate(view['items']):
                self.number.addItem(self.caption(i))
            self.number.setCurrentIndex(index)
        self.render(index)
        if self.live:
            self.clock.start()
            self.tick()
        else:
            self.heading.setText(view['summary'])

    def caption(self, index):
        item = self.view['items'][index]
        saved = self.view['answers'].get(item['item_id'], {})
        return f"第 {index+1} 题 " + ('已答' if saved.get('answer', '').strip() else '未答') + (' · 待查' if saved.get('marked') else '')

    def tick(self):
        deadline = datetime.fromisoformat(self.view['deadline_at'].replace('Z', '+00:00'))
        sec = ceil((deadline - datetime.now(timezone.utc)).total_seconds())
        self.heading.setText(f'剩余 {max(sec, 0)//60:02}:{max(sec, 0)%60:02}')
        if sec <= 0:
            self.clock.stop()
            self.finish()

    def jump(self, index):
        if index >= 0 and self.view:
            self.save()
            self.render(index)

    def render(self, index):
        self.task.invalidate()
        self.status.clear()
        self.index = index
        self.prev.setEnabled(index > 0)
        self.next.setEnabled(index + 1 < len(self.view['items']))
        item = self.view['items'][index]
        key = item['item_id']
        saved = self.view['answers'].get(key, {})
        options = item['options']
        self.advice.setVisible(not self.live and not options and bool(saved.get('answer', '').strip()))
        parts = [f'<p class="source">{TYPES[item["type"]]}　·　{item["points"]} 分</p>',
                 f'<h2>{text_html(item["stem"])}</h2>']
        for k, v in options.items():
            parts.append(f'<p><b>{text_html(k)}.</b>　{text_html(v)}</p>')
        self.choice.setVisible(self.live and bool(options))
        self.answer.setVisible(self.live and not options)
        if self.live:
            with QSignalBlocker(self.choice), QSignalBlocker(self.marked), QSignalBlocker(self.answer):
                self.marked.setChecked(saved.get('marked', False))
                self.choice.clear()
                self.choice.addItem('请选择', '')
                for k, v in options.items():
                    self.choice.addItem(f'{k}   {v}', k)
                value = saved.get('answer', '')
                self.choice.setCurrentIndex(max(0, self.choice.findData(value)))
                self.answer.setPlainText(value)
        else:
            grade = self.view['grades'][key]
            ref = item['source_refs'][0]
            score = '待复核' if grade['score'] is None else f"{grade['score']} / {item['points']} 分"
            answer = saved.get('answer') or '未作答'
            ref_answer = item['answer_key']
            def choice_text(value):
                return text_html(f"{value}　{options[value]}" if value in options else str(value))

            correct = grade['score'] == item['points']
            tone = '#087963' if correct else '#a3441e'
            parts.insert(0, f'<h3 style="color:{tone}">本题 {score}　·　{text_html(grade["reason"])}</h3>')
            parts.append(f'<p><b>我的答案</b>　<span style="color:{tone}">{choice_text(answer)}</span></p>'
                         f'<p><b>参考答案</b>　{choice_text(ref_answer)}</p>'
                         f'<h3>解析</h3><p>{text_html(item["explanation"])}</p>')
            if not options:
                parts.append('<h3>评分要点</h3>' + ''.join(f'<p>• {text_html(v)}</p>' for v in item['rubric']))
            parts.append(f'<h3>课件依据</h3><p class="source">{text_html(ref["file_name"])} · 第 {ref["page_number"]} 页</p>'
                         f'<p>{text_html(ref["quote"])}</p>')
            if item['mode'] == 'ai':
                parts.append('<p class="source">AI 出题 · 引文已核对，答案可提出争议。</p>')
            for r in self.view['reviews']:
                if r['item_id'] == key:
                    parts.append(f'<p>复核记录：{r["created_at"][:10]} · {text_html(r["reason"])}</p>')
        self.question.set_size(self.service.user['font_size'])
        self.item_html = ''.join(parts)
        self.question.setHtml(self.item_html)

    def edit(self):
        if self.view and self.live:
            item = self.view['items'][self.index]
            answer = self.choice.currentData() if item['options'] else self.answer.toPlainText()
            self.view['answers'][item['item_id']] = dict(answer=answer, marked=self.marked.isChecked())
            self.number.setItemText(self.index, self.caption(self.index))
            self.dirty = True
            self.timer.start()

    def save(self):
        if self.dirty:
            self.timer.stop()
            item = self.view['items'][self.index]
            try:
                self.service.save_exam_answer(self.view['id'], item['item_id'], **self.view['answers'][item['item_id']])
                self.dirty = False
            except ValueError as exc:
                self.status.setText(str(exc))

    def submit(self):
        self.save()
        missing = len(self.view['items']) - sum(bool(a['answer'].strip()) for a in self.view['answers'].values())
        if QMessageBox.question(self, '确认交卷', f'还有 {missing} 题未答。确定交卷？') == QMessageBox.StandardButton.Yes:
            if self.view and self.live:
                self.finish()

    def finish(self):
        try:
            self.show_view(self.service.exam_attempt(self.view['id'], submit=True))
        except ValueError as exc:
            self.status.setText(str(exc))

    def redo(self):
        self.start(self.view['paper_id'], sum(i['points'] for i in self.view['items']))

    def locate(self):
        ref = self.view['items'][self.index]['source_refs'][0]
        self.go('learning', {**ref, 'mode': 'course', 'return_to': 'exam', 'return_payload': {'attempt_id': self.view['id'], 'index': self.index}})

    def change(self):
        item = self.view['items'][self.index]
        ref = item['source_refs'][0]
        self.refresh(dict(course_id=ref['course_id'], source_key=ref['source_key'], single=True, exclude=[item['stem']]))

    def request_advice(self):
        if self.task.busy:
            return
        aid, iid = self.view['id'], self.view['items'][self.index]['item_id']
        token, model = self.task.version + 1, self.service.ai
        active = lambda: self.task.version == token and self.service.ai is model
        self.advice.setEnabled(False)
        self.status.setText('正在对照量表与答句…')

        def display(msg):
            if active():
                self.question.show_markdown('## AI 建议（不计分）\n\n' + '\n\n'.join(msg.splitlines()))
                cursor = self.question.textCursor()
                cursor.movePosition(cursor.MoveOperation.End)
                self.question.paragraph(cursor)
                cursor.insertHtml(self.item_html)
                self.question.verticalScrollBar().setValue(0)

        self.task.start(lambda: self.service.exam_advice(aid, iid, active), display,
                        lambda _, msg: self.status.setText(msg), self.status.clear)

    def review(self, dispute):
        item = self.view['items'][self.index]
        aid = self.view['id']
        score = None
        if not dispute:
            score, ok = QInputDialog.getInt(self, '个人复核', '确认得分', 0, 0, item['points'])
            if not ok:
                return
        reason, ok = QInputDialog.getMultiLineText(self, '争议待复核' if dispute else '个人复核', '请填写对应答句、缺失项或争议理由')
        if ok and self.view and self.view['id'] == aid:
            try:
                self.show_view(self.service.review_exam_item(aid, item['item_id'], score, reason), self.index)
            except ValueError as exc:
                self.status.setText(str(exc))
