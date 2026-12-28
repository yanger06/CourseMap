"""课程学习页的独立复习与共用章节阅读控件。"""
from PySide6.QtCore import QSignalBlocker, QTimer, Qt, QUrl, QTemporaryDir
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QComboBox
from pathlib import Path

from ..widgets import button, feedback


class ChapterReader:
    def setup_chapters(self, box, review):
        self.mode = 'job'
        self.chapter = self.reader_owner = None
        self.chapters = {}
        self.pending_position = None
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.timeout.connect(self.flush_position)
        self.content.page.valueChanged.connect(self.schedule_save)
        self.switch_mode = button('课程复习', self.toggle_mode)
        self.tools.addWidget(self.switch_mode)
        self.expand = QCheckBox('双语扩展')
        self.expand.setChecked(True)
        self.source_filter = QComboBox()
        for name, key in [('全部来源','all'), ('导入课件','imported'), ('内置示例','builtin'), ('课程正文','text')]:
            self.source_filter.addItem(name, key)
        self.source_filter.currentIndexChanged.connect(self.filter_courses)
        bar = QHBoxLayout()
        bar.addWidget(self.source_filter, 1)
        self.point_bar.layout().insertWidget(2, self.expand)
        box.insertLayout(1, bar)
        self.resume = button('继续阅读', self.resume_chapter)
        box.addWidget(self.resume)
        self.open_file = button('打开 PPTX 原件', self.open_slides)
        self.open_file.hide()
        self.chapter_bar.addWidget(self.open_file)
        self.slide_cache = None

    def toggle_mode(self):
        if self.mode == 'course' and not self.service.job:
            self.go('job')
            return
        self.go('learning', {'mode': 'course' if self.mode == 'job' else 'job'})

    def resume_chapter(self):
        candidates = [self.courses.item(i) for i in range(self.courses.count()) if not self.courses.item(i).isHidden()]
        if candidates:
            latest = max(candidates, key=lambda item: item.data(Qt.ItemDataRole.UserRole)['updated_at'])
            self.open_item(latest, None)

    def open_slides(self):
        if not self.chapter or self.chapter['kind'] != 'pptx':
            return
        try:
            current = self.service.open_chapter(self.chapter['source_key'], digest=self.chapter['digest'])
            if not self.slide_cache:
                self.slide_cache = QTemporaryDir()
            if not self.slide_cache.isValid():
                raise ValueError('无法创建临时目录。')
            path = Path(self.slide_cache.path()) / (current['digest'] + '.pptx')
            path.write_bytes(current['data'])
            if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
                raise ValueError('请安装可打开 PPTX 的应用。')
        except (ValueError, OSError) as exc:
            feedback(self.feedback, str(exc), 'error')

    def schedule_save(self, *_):
        if self.mode == 'course' and self.chapter:
            self.pending_position = (self.reader_owner, self.chapter, self.content.page.value())
            self.save_timer.start(650)

    def flush_position(self):
        self.save_timer.stop()
        if not self.pending_position:
            return
        owner, chapter, page = self.pending_position
        self.pending_position = None
        if owner is not self.service.session:
            return
        try:
            result = self.service.save_position(chapter['source_key'], page, digest=chapter['digest'],
                                                course_id=chapter['course_id'])
            chapter.update(last_page=page, updated_at=result.get('updated_at', ''))
            item = self.find_course(chapter['course_id'], chapter['source_kind'])
            if item:
                data = item.data(Qt.ItemDataRole.UserRole)
                data['updated_at'] = chapter['updated_at']
                item.setData(Qt.ItemDataRole.UserRole, data)
        except ValueError as exc:
            feedback(self.feedback, str(exc), 'error')

    def populate_chapters(self, course, target=None):
        self.flush_position()
        entries = self.service.list_chapters(course['id'], course['source_kind'])
        self.chapters = {e['source_key']: e for e in entries}
        if not entries:
            raise ValueError('此课程当前没有可读章节。')
        target = target or {}
        key = target.get('source_key') or max(entries, key=lambda e: e['updated_at'])['source_key']
        if key not in self.chapters or target.get('digest', self.chapters[key]['digest']) != self.chapters[key]['digest']:
            raise ValueError('章节已撤回或版本已变化，请重新检索。')
        with QSignalBlocker(self.document_selector):
            self.document_selector.clear()
            for e in entries:
                self.document_selector.addItem(self.chapter_caption(e), e['source_key'])
            self.document_selector.setCurrentIndex(self.document_selector.findData(key))
        self.open_pdf(page=target.get('page_number') or target.get('page'))

    def chapter_caption(self, entry):
        mark = '已读 · ' if self.mode == 'course' and entry['completed'] else ''
        return f"{mark}{entry['title']}  ·  {entry['file_name'] or '正文'}"

    def open_pdf(self, index=None, *, page=None):
        self.flush_position()
        self.chapter = None
        self.open_file.hide()
        self.content.clear()
        entry = self.chapters.get(self.document_selector.currentData())
        if not entry:
            return
        try:
            chapter = self.service.open_chapter(entry['source_key'], page if page else (1 if self.mode=='job' else None),
                                                digest=entry['digest'], course_id=self.selected)
            if chapter['kind'] == 'pdf':
                self.content.load_pdf(chapter['data'], chapter['page'])
            else:
                slides = chapter['kind'] == 'pptx'
                self.content.load_text(chapter['pages'], chapter['page'], chapter['page_count'], slides)
                self.open_file.setVisible(slides)
            self.chapter = chapter
            self.reader_owner = self.service.session
            self.assistant_button.setVisible(chapter['kind'] == 'pdf')
            self.toggle_assistant()
            self.document_selector.setToolTip(chapter['file_name'])
            self.tabs.setTabText(0, {'pdf':'PDF 原页','pptx':'幻灯片','text':'课程正文'}[chapter['kind']])
            self.tabs.setCurrentIndex(0)
            self.schedule_save()
            self.update_progress()
        except (ValueError, OSError, RuntimeError) as exc:
            feedback(self.feedback, str(exc), 'error')
        self.update_controls()

    def update_progress(self):
        if self.mode != 'course' or not self.chapter:
            return
        item = self.courses.currentItem()
        data = item.data(Qt.ItemDataRole.UserRole)
        data['completed'] = sum(e['completed'] for e in self.chapters.values())
        item.setData(Qt.ItemDataRole.UserRole, data)
        self.course_title.setText(f"{data['title']}　·　已读完 {data['completed']}/{len(self.chapters)} 章")
        self.set_item_text(item, '', False)

    def toggle_read(self):
        self.flush_position()
        entry = self.chapter
        if not entry or self.reader_owner is not self.service.session:
            return
        try:
            done = not entry['completed']
            self.service.set_read_complete(entry['source_key'], done, digest=entry['digest'], course_id=self.selected)
            entry['completed'] = self.chapters[entry['source_key']]['completed'] = done
            self.document_selector.setItemText(self.document_selector.currentIndex(), self.chapter_caption(entry))
            self.update_progress()
            self.update_controls()
            feedback(self.feedback, '已标记读完。' if done else '已取消读完标记。', 'success')
        except ValueError as exc:
            feedback(self.feedback, str(exc), 'error')
