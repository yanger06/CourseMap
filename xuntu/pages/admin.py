from difflib import unified_diff

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QInputDialog, QFormLayout, QHBoxLayout,
                               QHeaderView, QLineEdit, QMessageBox, QPlainTextEdit, QTableWidgetItem,
                               QTabWidget, QVBoxLayout, QWidget)

from .. import maintenance
from ..tasks import AsyncTask
from ._files import save_file
from ..widgets import Page, button, display_time, label, table, feedback


class AdminPage(Page):
    def __init__(self, service):
        super().__init__(service, "管理中心", "维护账号权限与课程内容，为学习者提供可用的资料。")
        self.tabs = QTabWidget()
        self.users = table(["账号", "昵称", "角色", "状态", "操作"])
        self.tabs.addTab(self.users, "用户管理")
        courses = QWidget()
        box = QVBoxLayout(courses)
        tools = QHBoxLayout()
        tools.addWidget(button("新增课程", lambda: self.edit_course(), True))
        self.check_button = button("校验并刷新", self.check_courses)
        tools.addWidget(self.check_button)
        tools.addWidget(button('导入授权 PDF / PPTX', self.import_materials))
        tools.addStretch()
        tools.addWidget(label('撤回后停止检索，已保存的学习记录不变。', 'muted'))
        box.addLayout(tools)
        self.courses = table(["课程名称", "标签", "版本", "状态", "操作"])
        for column, width in ((1, 118), (2, 80), (3, 100), (4, 262)):
            self.courses.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
            self.courses.setColumnWidth(column, width)
        box.addWidget(self.courses, 1)
        self.tabs.addTab(courses, "课程资料管理")
        self.task = AsyncTask(self)
        self.task.settled.connect(lambda: self.file_button.setEnabled(True))
        self.task.settled.connect(lambda: self.check_button.setEnabled(True))
        backup = QWidget()
        box = QVBoxLayout(backup)
        box.setContentsMargins(22, 22, 22, 22)
        box.setSpacing(14)
        box.addWidget(label("整库备份", "sectionTitle"))
        box.addWidget(label('备份包含所有账号、学习记录、课程历史、核验轨迹和已导入原件。内置课件随源码资源保存。请妥善保管。'))
        box.addWidget(label("选择新的 SQLite 文件，不会覆盖已有文件。恢复数据库需使用命令行。", "muted"))
        self.backup_button = self.file_button = button("备份数据库", lambda: save_file(self, backup=True), True)
        box.addWidget(self.backup_button, 0, Qt.AlignmentFlag.AlignLeft)
        self.file_feedback = label("", "feedback")
        self.file_feedback.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self.file_feedback)
        box.addStretch()
        self.tabs.addTab(backup, "数据库备份")
        logs = QWidget()
        logbox = QVBoxLayout(logs)
        self.logs = QPlainTextEdit()
        self.logs.setReadOnly(True)
        logtools = QHBoxLayout()
        logtools.addWidget(button('刷新最近 200 行日志', self.refresh_logs))
        logtools.addWidget(button('导出当前日志', self.export_logs))
        logbox.addLayout(logtools)
        logbox.addWidget(self.logs)
        self.tabs.addTab(logs, '运行日志')
        self.body.addWidget(self.tabs, 1)
        self.feedback = label("", "feedback")
        self.body.addWidget(self.feedback)

    def import_materials(self):
        if self.task.busy:
            return
        directory = QFileDialog.getExistingDirectory(self, '选择包含 python/sql/http/ml/data 子目录的资料目录')
        if not directory:
            return
        note, ok = QInputDialog.getMultiLineText(self, '资料授权确认',
            '资料将写入共享课程并随整库备份保存原件。请说明资料来源与获准共享的依据；未获授权请取消。')
        if not ok:
            return
        if len(note.strip()) < 4:
            feedback(self.feedback, '请填写具体资料来源和授权说明。', 'error')
            return
        feedback(self.feedback, '正在解析资料并保存原件与授权记录…')
        self.check_button.setEnabled(False)
        self.task.start(lambda: self.service.import_courses(directory, authorization=note),
                        lambda result: self.imported(result),
                        lambda code, message: feedback(self.feedback, message, 'error'),
                        lambda: self.check_button.setEnabled(True))

    def imported(self, result):
        self.refresh()
        feedback(self.feedback, '已导入并保留原件：' + '、'.join(result), 'success')
        self.changed.emit()

    def reset_session(self):
        self.task.invalidate()
        for dialog in self.findChildren(QDialog):
            dialog.reject()
        self.users.setRowCount(0)
        self.courses.setRowCount(0)
        self.tabs.setCurrentIndex(0)
        self.file_feedback.clear()
        self.feedback.clear()
        self.logs.clear()

    def refresh_logs(self):
        try:
            self.logs.setPlainText(self.service.operation_log())
        except ValueError as exc:
            feedback(self.feedback, str(exc), 'error')

    def export_logs(self):
        try:
            text = self.service.operation_log()
            target, _ = QFileDialog.getSaveFileName(self, '另存当前操作日志', 'coursemap-operations.txt', '文本 (*.txt)')
            if target:
                with open(target, 'x', encoding='utf-8') as output:
                    output.write(text)
        except (ValueError, OSError):
            feedback(self.feedback, '日志导出失败，请检查权限并使用新的文件名。', 'error')

    def refresh(self, payload=None):
        try:
            users = self.service.list_users()
            courses = maintenance.course_catalog(self.service)
        except ValueError as exc:
            self.reset_session()
            self.tabs.setEnabled(False)
            self.feedback.setText(str(exc))
            return
        self.tabs.setEnabled(True)
        self.feedback.clear()
        self.users.setRowCount(len(users))
        for row, user in enumerate(users):
            values = [user["username"], user["nickname"], "管理员" if user["role"] == "admin" else "普通用户",
                      "正常" if user["enabled"] else "停用"]
            for column, value in enumerate(values):
                self.users.setItem(row, column, QTableWidgetItem(value))
            self.users.setCellWidget(row, 4, button("管理", lambda checked=False, u=user: self.edit_user(u)))
        self.courses.setRowCount(0)
        self.courses.setRowCount(len(courses))
        for row, course in enumerate(courses):
            values = [course['title'], course['tag'], f"v{course['version']}", '已发布' if course['published'] else '未发布']
            for column, value in enumerate(values):
                self.courses.setItem(row, column, QTableWidgetItem(value))
            actions = QWidget()
            buttons = QHBoxLayout(actions)
            buttons.setContentsMargins(2, 4, 2, 4)
            buttons.addWidget(button('编辑', lambda checked=False, c=course: self.edit_course(c)))
            buttons.addWidget(button('历史', lambda checked=False, c=course: self.show_history(c)))
            withdraw = button('撤回', lambda checked=False, c=course: self.withdraw_course(c))
            withdraw.setEnabled(bool(course['published']))
            buttons.addWidget(withdraw)
            self.courses.setCellWidget(row, 4, actions)

    def check_courses(self):
        if self.task.busy:
            feedback(self.feedback, '请等待当前任务完成。')
            return
        session = self.service.session
        self.check_button.setEnabled(False)
        self.file_button.setEnabled(False)
        feedback(self.feedback, '正在核对已发布正文与随包原件…')

        def check():
            rows = maintenance.course_catalog(self.service, refresh=True)
            count = pages = verified = 0
            errors = []
            for course in rows:
                if course['published']:
                    count += 1
                    result = maintenance.inspect_course(self.service, course)
                    pages += len(result['pages'])
                    verified += result['verified']
                    if result['issues']:
                        line, reason = result['issues'][0]
                        errors.append(f"{course['title']} · 第 {line} 行：{reason}")
            return count, pages, verified, errors

        def done(result):
            if self.service.session is not session:
                return
            self.refresh()
            if not self.tabs.isEnabled():
                return
            count, pages, verified, errors = result
            if errors:
                feedback(self.feedback, f'有 {len(errors)} 门课程需要修正。{errors[0]} 请在编辑中校验定位。', 'error')
            else:
                feedback(self.feedback, f'已刷新 {count} 门已发布课程，共 {pages} 个片段。'
                         f'{verified} 个已核对随包原件，{pages - verified} 个仅按本地文本检索。', 'success')

        def failed(code, text):
            if self.service.session is session:
                self.refresh()
                feedback(self.feedback, text, 'error')

        self.task.start(check, done, failed, lambda: None)

    def _saved(self, text):
        self.refresh()
        if self.tabs.isEnabled():
            self.changed.emit()
            feedback(self.feedback, text, 'success')

    def withdraw_course(self, course):
        session = self.service.session
        if QMessageBox.question(self, '撤回课程', '确认停止发布这门课程？新检索不再引用它，历史记录仍保留。',
                                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        if self.service.session is not session:
            return
        try:
            maintenance.withdraw_course(self.service, course['id'], expected_version=course['version'])
        except ValueError as exc:
            feedback(self.feedback, str(exc), 'error')
            return
        self._saved('课程已撤回。可在历史中回滚，或编辑后重新发布。')

    def edit_user(self, user):
        dialog = QDialog(self)
        dialog.setWindowTitle("管理用户：" + user["username"])
        box = QVBoxLayout(dialog)
        role = QComboBox()
        role.addItem("普通用户", "user")
        role.addItem("管理员", "admin")
        role.setCurrentIndex(role.findData(user["role"]))
        enabled = QCheckBox("启用账号")
        enabled.setChecked(user["enabled"])
        box.addWidget(label("角色"))
        box.addWidget(role)
        box.addWidget(enabled)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        controls.button(QDialogButtonBox.StandardButton.Save).setText("保存")
        controls.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        box.addWidget(controls)
        controls.rejected.connect(dialog.reject)

        def save():
            try:
                self.service.update_user(user["username"], role.currentData(), enabled.isChecked())
            except ValueError as exc:
                QMessageBox.warning(dialog, "无法保存", str(exc))
                return
            dialog.accept()
            self.refresh()
            self.changed.emit()
            feedback(self.feedback, "用户权限与状态已保存。", "success")

        controls.accepted.connect(save)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def show_history(self, course):
        session = self.service.session
        try:
            history = maintenance.course_history(self.service, course['id'])
        except ValueError as exc:
            feedback(self.feedback, str(exc), 'error')
            return
        current = history[0]
        dialog = QDialog(self)
        dialog.setWindowTitle('课程变更历史 · ' + current['title'])
        dialog.resize(780, 560)
        box = QVBoxLayout(dialog)
        versions = QComboBox()
        for index, item in enumerate(history):
            action = item['action'] + (f"自 v{item['restored_from']}" if item['restored_from'] else '')
            time = display_time(item['created_at'], True) if item['created_at'] else '时间未记录'
            state = '已发布' if item['published'] else '未发布'
            editor = item['editor'] or '操作人未记录'
            versions.addItem(f"v{item['version']}{'（当前）' if index == 0 else ''} · {action} · {state} · {time} · {editor}")
        box.addWidget(versions)
        description = label('', 'muted')
        box.addWidget(description)
        tabs = QTabWidget()
        changes, preview = QPlainTextEdit(), QPlainTextEdit()
        for widget, name in ((changes, '变更对比'), (preview, '所选版本正文')):
            widget.setReadOnly(True)
            tabs.addTab(widget, name)
        box.addWidget(tabs, 1)
        tools = QHBoxLayout()
        tools.addWidget(label('回滚会恢复正文、标题、标签与发布状态，历史版本仍会保留。', 'muted'), 1)
        restore = button('回滚到此版本', primary=True)
        tools.addWidget(restore)
        tools.addWidget(button('关闭', dialog.reject))
        box.addLayout(tools)

        def lines(item):
            return [f"标题：{item['title']}", f"标签：{item['tag']}", f"摘要：{item['summary']}",
                    '状态：' + ('已发布' if item['published'] else '未发布'), '', *item['content'].splitlines()]

        def select(index):
            target = history[index]
            base = current if index or len(history) == 1 else history[1]
            left, right = f"v{base['version']}", f"v{target['version']}"
            description.setText(f'{left} → {right}　− 移除　+ 新增' if len(history) > 1 else '初始版本，尚无变更。')
            preview.setPlainText(target['content'])
            diff = '\n'.join(unified_diff(lines(base), lines(target), left, right, lineterm=''))
            changes.setPlainText(diff or '两个版本的内容及发布状态相同。')
            restore.setEnabled(index > 0 and bool(diff))
            if len(history) == 1:
                tabs.setCurrentIndex(1)

        def rollback():
            target = history[versions.currentIndex()]
            effect = '将发布该版本，学习者可检索其正文。' if target['published'] else '将停止发布这门课程。'
            if QMessageBox.question(dialog, '确认回滚', f"恢复到 v{target['version']}？{effect}",
                                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                                    QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
                return
            if self.service.session is not session:
                return
            try:
                result = maintenance.rollback_course(self.service, course['id'], target['version'],
                                                     expected_version=current['version'])
            except ValueError as exc:
                QMessageBox.warning(dialog, '无法回滚', str(exc))
                return
            dialog.accept()
            self._saved(f"已恢复 v{target['version']}，保存为 v{result['version']}。")

        versions.currentIndexChanged.connect(select)
        restore.clicked.connect(rollback)
        select(0)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.open()

    def edit_course(self, course=None):
        if not self.service.is_admin:
            self.refresh()
            return
        course = course or {}
        session = self.service.session
        dialog = QDialog(self)
        dialog.setWindowTitle(f"编辑课程 · v{course['version']}" if course else '新增课程')
        dialog.resize(740, 570)
        box = QVBoxLayout(dialog)
        form = QFormLayout()
        title = QLineEdit(course.get("title", ""))
        tag = QLineEdit(course.get("tag", ""))
        published = QCheckBox('发布到课程目录' + ('（取消勾选并保存将撤回当前课程）' if course.get('published') else ''))
        published.setChecked(course.get("published", True))
        form.addRow("课程名称", title)
        form.addRow("技能标签", tag)
        box.addLayout(form)
        box.addWidget(label("课程正文（支持 Markdown）"))
        content = QPlainTextEdit()
        content.setPlainText(course.get("content", ""))
        box.addWidget(content, 1)
        tools = QHBoxLayout()
        locate = QComboBox()
        locate.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        locate.setMinimumWidth(0)
        locate.setPlaceholderText('选择检查结果，定位到对应行')
        verify = button('校验定位')
        tools.addWidget(verify)
        tools.addWidget(locate, 1)
        box.addLayout(tools)
        message = label('', 'feedback')
        box.addWidget(message)
        box.addWidget(published)
        controls = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        controls.button(QDialogButtonBox.StandardButton.Save).setText("保存")
        controls.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        box.addWidget(controls)
        controls.rejected.connect(dialog.reject)

        def jump():
            if locate.currentData() is not None:
                block = content.document().findBlockByNumber(locate.currentData() - 1)
                cursor = QTextCursor(block)
                cursor.select(QTextCursor.SelectionType.LineUnderCursor)
                content.setTextCursor(cursor)
                content.centerCursor()
                content.setFocus()

        def invalidate():
            locate.clear()
            message.clear()

        def check():
            if self.service.session is not session:
                dialog.reject()
                return False
            invalidate()
            try:
                report = maintenance.inspect_course(self.service, {'id': course.get('id', ''),
                    'title': title.text().strip(), 'content': content.toPlainText()})
            except ValueError as exc:
                feedback(message, str(exc), 'error')
                return False
            problems = report['issues']
            for line, detail in problems or report['pages']:
                locate.addItem(f'第 {line} 行 · {detail}', line)
            locate.setCurrentIndex(0)
            if problems:
                feedback(message, f'{len(problems)} 处问题。{problems[0][1]} 修正前可取消勾选发布，保存为未发布。', 'error')
                jump()
            else:
                feedback(message, f"共 {locate.count()} 个片段，{report['verified']} 个已核对随包原件。"
                         '未核验的片段仅按本地文本检索。', 'success')
            return not problems

        locate.activated.connect(jump)
        verify.clicked.connect(check)
        title.textChanged.connect(invalidate)
        content.textChanged.connect(invalidate)

        def save():
            if self.service.session is not session:
                dialog.reject()
                return
            if published.isChecked() and not check():
                return
            try:
                result = maintenance.save_course(self.service, course.get('id'), title.text(), tag.text(),
                                                 content.toPlainText(), published.isChecked(),
                                                 expected_version=course.get('version'))
            except ValueError as exc:
                feedback(message, str(exc), 'error')
                return
            dialog.accept()
            self._saved(f"课程 v{result['version']} 已保存。" + ('已发布到目录。' if result['published'] else '当前未发布。'))

        controls.accepted.connect(save)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if course:
            check()
        dialog.open()
