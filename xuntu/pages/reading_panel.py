"""原页与双语助手共用翻页栏，窄屏单独显示助手页签。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QTabWidget, QPlainTextEdit, QSizePolicy,
                               QLineEdit, QListWidget, QMessageBox, QComboBox)

from ..engine.reading_assistant import limited, extract_terms
from ..tasks import AsyncTask
from ..widgets import label, button, display_time
from ._reading import Reader, text_html


def inline(layout, *controls):
    bar = QHBoxLayout()
    bar.setSpacing(4)
    for control in controls:
        bar.addWidget(control)
    layout.addLayout(bar)


class ReadingPanel(QWidget):
    def __init__(self, page):
        super().__init__()
        self.host = page
        self.service = page.service
        self.task = AsyncTask(self)
        self.ref = self.owner = None
        self.raw = ''
        box = QVBoxLayout(self)
        box.setContentsMargins(4, 0, 0, 0)
        box.setSpacing(4)
        self.tabs = QTabWidget()
        self.tabs.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.tabs.setMinimumHeight(140)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.setMinimumHeight(252)
        box.addWidget(self.tabs, 1)
        self.original_page = Reader()
        self.image_index = self.tabs.addTab(self.original_page, '课件原页')
        self.original = QPlainTextEdit()
        self.original.setReadOnly(True)
        self.tabs.addTab(self.original, '选择文字')
        self.translation, self.explanation = Reader(), Reader()
        self.histories = {}
        for reader, title in ((self.translation, '翻译'), (self.explanation, '讲解')):
            pane = QWidget()
            column = QVBoxLayout(pane)
            column.setContentsMargins(0, 0, 0, 0)
            history = QComboBox()
            history.setAccessibleName('本页' + title + '记录')
            history.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.histories[reader] = history
            history.currentIndexChanged.connect(lambda _, r=reader: self.show_record(r))
            column.addWidget(history)
            column.addWidget(reader, 1)
            reader.anchorClicked.connect(self.open_original_page)
            self.tabs.addTab(pane, title)
        self.tabs.currentChanged.connect(self.show_original_page)
        self.original.selectionChanged.connect(self.invalidate)
        self.original.setAccessibleName('选择本页原文')
        self.note = QPlainTextEdit()
        self.note.setPlaceholderText('记录想法，翻页时自动保存')
        self.note.setMaximumHeight(90)
        self.notebook = QListWidget()
        self.notebook.itemActivated.connect(lambda i: QMessageBox.information(self, '本页记录', i.toolTip()))
        notes = QWidget()
        layout = QVBoxLayout(notes)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.notebook)
        layout.addWidget(self.note)
        inline(layout, button('保存', self.save), button('收藏', self.bookmark), button('删除', self.delete))
        self.tabs.addTab(notes, '笔记')
        self.hint = label('', 'smallMuted')
        self.configure = button('AI 设置', self.open_settings)
        self.configure.setObjectName('textButton')
        bar = QHBoxLayout()
        bar.addWidget(self.hint, 1)
        bar.addWidget(self.configure)
        box.addLayout(bar)
        self.question = QLineEdit()
        self.question.setMaxLength(1000)
        self.question.setPlaceholderText('针对本页或选段提问')
        self.question.returnPressed.connect(lambda: self.request('question'))
        self.translate = button('翻译本页', lambda: self.request('translate'))
        self.explain = button('解释本页', lambda: self.request('explain'))
        inline(box, self.translate, self.explain, button('随堂题', self.quiz))
        self.ask = button('提问', lambda: self.request('question'), True)
        inline(box, self.question, self.ask)
        self.task.settled.connect(self.unlock)
        self.status = label('', 'feedback')
        box.addWidget(self.status)
        self.hide()

    def open_original_page(self, url):
        if url.toString() == 'coursemap:reading-original':
            self.tabs.setCurrentIndex(self.image_index)

    def show_original_page(self, index):
        if index == self.image_index and self.ref and self.host.content.image is not None:
            self.original_page.clear()
            self.original_page.insert_page_image(self.original_page.textCursor(), self.host.content.image,
                                                 'reading-original')

    def open_settings(self):
        if self.ref:
            self.host.go('settings', {'reader': {
                **self.ref, 'mode': self.host.mode, 'source_kind': self.host.chapter['source_kind'],
                'point_id': self.host.point_selector.currentData(),
            }})

    def unlock(self):
        for b in (self.translate, self.explain, self.ask):
            b.setEnabled(True)

    def invalidate(self):
        self.task.invalidate()
        selected = self.original.textCursor().hasSelection()
        self.translate.setText('翻译选段' if selected else '翻译本页')
        self.explain.setText('只解释这一段' if selected else '解释本页')
        self.status.clear()

    def selection(self):
        cursor = self.original.textCursor()
        if not cursor.hasSelection():
            return None
        # Qt 文本位置以 UTF-16 代码单元计数，原文和数据库偏移使用 Python 字符数。
        raw = self.raw.encode('utf-16-le')
        a, b = (len(raw[:2*i].decode('utf-16-le')) for i in (cursor.selectionStart(), cursor.selectionEnd()))
        return a, b, self.raw[a:b]

    def clear(self):
        self.save()
        self.invalidate()
        self.ref = self.owner = None
        self.raw = ''
        for history in self.histories.values():
            history.clear()
        for w in (self.original_page, self.original, self.translation, self.explanation, self.note,
                  self.notebook, self.question, self.hint, self.status):
            w.clear()

    def load(self):
        self.clear()
        chapter = self.host.chapter
        reader = self.host.content
        if not chapter or reader.document is None or self.isHidden():
            return
        number = reader.page.value()
        self.ref = {k: chapter[k] for k in ('source_key', 'course_id', 'digest')}
        self.ref['page_number'] = number
        self.owner = self.service.session
        try:
            self.raw = reader.document[number-1].get_text('text')
            self.original.setPlainText(self.raw)
            terms = extract_terms(self.raw, self.ref['course_id'])
            glossary = '  ·  '.join(f'{k} {v}' for k, v in terms.items())
            ai = self.service.ai
            blocked = ai and ai.is_cloud and chapter['source_kind'] == 'imported' and not ai.allow_imported
            self.configure.setVisible(not ai or bool(blocked))
            if not ai or blocked:
                tip = '导入课件未授权' if ai else '离线 · 翻译和讲解需启用 AI'
                if glossary:
                    tip += '  ·  ' + glossary[:48]
            else:
                tip = '可读文字有限，请核对图示。' if limited(self.raw) else glossary[:80] or '可在「选择文字」中处理选段'
            self.hint.setText(f'第 {number} 页 · {tip}')
            self.hint.setToolTip(glossary)
            self.tabs.setCurrentIndex(2 if reader.width() >= 720 else self.image_index)
            self.show_original_page(self.tabs.currentIndex())
            self.reload()
        except (ValueError, RuntimeError) as exc:
            self.status.setText(str(exc))

    def reload(self):
        notes, dialogues = self.service.reading_records(self.ref)
        self.notebook.clear()
        for r in notes:
            self.notebook.addItem('★ 本页已收藏' if r['kind'] == 'bookmark' else r['body'])
            item = self.notebook.item(self.notebook.count()-1)
            item.setToolTip(r['quote'] + '\n' + r['body'])
            item.setData(Qt.ItemDataRole.UserRole, r['id'])
        for translation, target in ((True, self.translation), (False, self.explanation)):
            history = self.histories[target]
            history.blockSignals(True)
            history.clear()
            target.set_size(self.service.user['font_size'])
            for r in dialogues:
                if (r['task'] == 'translate') == translation:
                    caption = r['question'] or ('翻译' if translation else '讲解')
                    history.addItem(display_time(r['created_at']) + '  ·  ' + caption[:42], r)
            history.blockSignals(False)
            history.setVisible(history.count() > 1)
            self.show_record(target)

    def show_record(self, reader):
        r = self.histories[reader].currentData()
        if not r:
            reader.clear()
            reader.setPlaceholderText('直接点击下方按钮可处理整页，也可到「选择文字」指定选段。')
            return
        parts = r['evidence']
        quotes = ''.join(p['quote'] for p in parts)
        scope = '整页' if quotes.strip() == self.raw.strip() else '选段'
        title = {'translate': '中文译文', 'explain': '要点讲解', 'question': '本页问答'}[r['task']]
        reader.clear()
        cursor = reader.textCursor()
        cursor.insertHtml(f"<h3>第 {r['page_number']} 页　·　{scope}　·　{title}</h3>")
        if r['question']:
            cursor.insertHtml(f"<h2>{text_html(r['question'])}</h2>")
        for p in parts:
            reader.paragraph(cursor)
            if r['task'] == 'translate':
                for line in p['answer'].splitlines():
                    if line.strip() in ('概念', '原理', '注意点', '例子', '思考题', '总结', '定义'):
                        cursor.insertHtml(f'<h3>{text_html(line)}</h3>')
                    else:
                        cursor.insertText(line)
                    reader.paragraph(cursor)
            else:
                reader.insert_teaching(cursor, p['answer'])
        reader.paragraph(cursor)
        cursor.insertHtml('<p><a href="coursemap:reading-original">查看对应课件原页</a></p>')
        reader.format_blocks()

    def save(self, bookmark=False):
        if not self.ref or self.service.session is not self.owner or not (bookmark or self.note.toPlainText().strip()):
            return
        try:
            selection = self.selection()
            self.service.save_study_note(self.ref, '' if bookmark else self.note.toPlainText(),
                                         selection[2] if selection else '', bookmark=bookmark)
            if not bookmark:
                self.note.clear()
            self.reload()
        except ValueError as exc:
            self.host.message.emit(str(exc))

    def bookmark(self):
        self.save(True)

    def delete(self):
        item = self.notebook.currentItem()
        if not item or not self.ref:
            return
        ref, nid = self.ref, item.data(Qt.ItemDataRole.UserRole)
        if QMessageBox.question(self, '确认删除', '删除这条笔记或收藏？') == QMessageBox.StandardButton.Yes and ref is self.ref:
            try:
                self.service.delete_study_note(ref, nid)
                self.reload()
            except ValueError as exc:
                self.status.setText(str(exc))

    def quiz(self):
        if self.ref:
            self.host.go('exam', {**self.ref, 'single': True})

    def request(self, kind):
        if self.task.busy:
            self.status.setText('上一请求尚未结束，请稍候。')
            return
        if not self.ref:
            return
        ref, model, owner = self.ref, self.service.ai, self.owner
        selection = self.selection()
        question = self.question.text() if kind == 'question' else ''
        focus = self.host.point_selector.currentText() if self.host.point_selector.currentData() else ''
        token = self.task.version + 1

        def active():
            return (self.task.version == token and self.ref is ref and self.service.ai is model
                    and self.service.session is owner)

        def received(_):
            if active():
                try:
                    self.reload()
                    self.tabs.setCurrentIndex(2 if kind == 'translate' else 3)
                    if kind == 'question' and self.question.text() == question:
                        self.question.clear()
                except ValueError as exc:
                    self.status.setText(str(exc))

        action = {'translate': '翻译', 'explain': '讲解', 'question': '回答问题'}[kind]
        self.status.setText(f"正在{action} · {'选段' if selection else '整页'}…")
        for b in (self.translate, self.explain, self.ask):
            b.setEnabled(False)
        self.task.start(lambda: self.service.reading_request(ref, kind, selection, question, active, focus=focus),
                        received, lambda _, msg: self.status.setText(msg) if active() else None, self.status.clear)
