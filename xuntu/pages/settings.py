from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLineEdit, QSpinBox, QTabWidget, QVBoxLayout, QWidget

from ..tasks import AsyncTask
from ._files import save_file

from ..widgets import Page, button, card, label, feedback


class SettingsPage(Page):
    def __init__(self, service):
        super().__init__(service, "用户设置", "管理云端 AI、阅读偏好与账号安全。")
        self.body.setSpacing(12)
        self.task = AsyncTask(self)
        self.task.settled.connect(lambda: self.file_button.setEnabled(True))
        data, box = card()
        row = QHBoxLayout()
        row.addWidget(label("个人学习记录", "sectionTitle"))
        row.addStretch()
        self.export_button = self.file_button = button("导出学习记录", lambda: save_file(self))
        row.addWidget(self.export_button)
        box.addLayout(row)
        box.addWidget(label("将讲义、问答和面试结果导出为 Markdown，不覆盖已有文件。", "muted"))
        self.file_feedback = label("", "feedback")
        self.file_feedback.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(self.file_feedback)
        forms = QHBoxLayout()
        forms.setSpacing(14)
        profile, box = card()
        box.addWidget(label("基本信息", "sectionTitle"))
        form = QFormLayout()
        self.account = label("")
        self.account.setMinimumHeight(40)
        self.nickname = QLineEdit()
        self.font_size = QSpinBox()
        self.font_size.setRange(13, 22)
        self.font_size.setSuffix(" 像素")
        form.addRow("账号 / 角色", self.account)
        form.addRow("昵称", self.nickname)
        form.addRow("阅读字号", self.font_size)
        box.addLayout(form)
        box.addStretch()
        box.addWidget(button("保存基本信息", self.save_profile, True), 0, Qt.AlignmentFlag.AlignRight)
        forms.addWidget(profile, 1)
        security, box = card()
        box.addWidget(label("修改密码", "sectionTitle"))
        form = QFormLayout()
        self.old_password = QLineEdit()
        self.new_password = QLineEdit()
        self.confirmation = QLineEdit()
        for text, field in (("当前密码", self.old_password), ("新密码", self.new_password), ("确认新密码", self.confirmation)):
            field.setEchoMode(QLineEdit.EchoMode.Password)
            form.addRow(text, field)
        box.addLayout(form)
        box.addStretch()
        box.addWidget(button("修改密码", self.save_password), 0, Qt.AlignmentFlag.AlignRight)
        forms.addWidget(security, 1)
        self.tabs = QTabWidget()
        self.body.addWidget(self.tabs)
        self.build_api_settings()
        account = QWidget()
        personal = QVBoxLayout(account)
        personal.setContentsMargins(0, 8, 0, 0)
        personal.addLayout(forms)
        self.feedback = label("", "feedback")
        personal.addWidget(self.feedback)
        personal.addWidget(data)
        personal.addStretch()
        self.tabs.addTab(account, '个人资料与安全')
        self.body.addStretch()

    def build_api_settings(self):
        """非敏感接口设置可提前保存；Key 仅交给当前登录的内存服务。"""
        from ..engine.agent import PRESETS
        panel, box = card()
        box.setSpacing(6)
        header = QHBoxLayout()
        self.connection = label('', 'sectionTitle')
        header.addWidget(self.connection, 1)
        self.api_test = button('测试连接', self.test_api)
        self.api_disable = button('本次停用', self.disable_api)
        header.addWidget(self.api_test)
        header.addWidget(self.api_disable)
        box.addLayout(header)
        self.api_feedback = label('', 'feedback')
        box.addWidget(self.api_feedback)
        self.api_consent = QCheckBox('允许本次登录使用云端 AI（可能计费，退出登录后失效）')
        self.api_imported = QCheckBox('允许发送导入课件的片段，用于翻译、讲解和出题等')
        box.addWidget(self.api_consent)
        box.addWidget(self.api_imported)
        import sys
        self.saved_api = button('启用已存 DeepSeek', self.use_saved, True)
        self.forget_api = button('删除已存密钥', self.forget_saved)
        if sys.platform == 'win32':
            saved = QHBoxLayout()
            saved.addWidget(self.saved_api)
            saved.addWidget(self.forget_api)
            saved.addStretch()
            box.addLayout(saved)
        box.addWidget(label('发送范围：岗位描述、问题与最近 4 轮问答、课件片段、练习题与作答、评分依据。'
                            '不发送账号密码。导入的 PDF 需额外勾选上方第二项，再启用或更新授权。', 'muted'))
        box.addSpacing(6)
        box.addWidget(label('填写或更换 API Key', 'sectionTitle'))
        form = QFormLayout()
        self.api_provider = QComboBox()
        self.api_provider.addItems(['自定义兼容接口', *PRESETS])
        self.api_base = QLineEdit(self.service.settings.cloud_base)
        self.api_base.setPlaceholderText('服务商提供的 HTTPS Base URL，含 /v1 时请保留')
        self.api_model = QLineEdit(self.service.settings.cloud_model)
        self.api_model.setPlaceholderText('粘贴服务商提供的完整模型 ID，支持自定义模型')
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setMaxLength(512)
        self.api_key.setPlaceholderText('在这里粘贴 API Key；留空可先保存接口设置')
        self.api_key.setAccessibleName('云端 API Key')
        for caption, field in [('服务商', self.api_provider), ('Base URL', self.api_base),
                               ('模型 ID', self.api_model), ('API Key', self.api_key)]:
            form.addRow(caption, field)
        box.addLayout(form)
        self.remember = QCheckBox('记住 DeepSeek 密钥，下次登录自动启用（当前 Windows 用户）')
        box.addWidget(self.remember)
        self.remember.setVisible(sys.platform == 'win32')
        controls = QHBoxLayout()
        self.api_save = button('仅保存接口', self.save_api, True)
        self.api_environment = button('从环境变量载入', self.load_api_environment)
        controls.addWidget(self.api_save)
        controls.addWidget(self.api_environment)
        controls.addStretch()
        box.addLayout(controls)
        box.addStretch()
        self.tabs.addTab(panel, '云端 AI')
        self.api_key.textChanged.connect(self.update_action)
        self.changed.connect(self.update_connection)
        self.api_provider.currentTextChanged.connect(self.select_api_provider)
        self.api_base.textEdited.connect(lambda: self.api_consent.setChecked(False))
        self.api_model.textEdited.connect(lambda: self.api_consent.setChecked(False))
        self.task.settled.connect(self.unlock_api)

    def update_action(self):
        active = self.service.ai and self.service.ai.is_cloud
        self.api_save.setText('保存并启用 AI' if self.api_key.text().strip() else
                              '更新本次授权' if active else '仅保存接口')

    def update_connection(self):
        ai = self.service.ai
        cloud = bool(ai and ai.is_cloud)
        self.saved_api.setText('重新启用已存 DeepSeek' if cloud else '启用已存 DeepSeek')
        self.api_disable.setEnabled(cloud and not self.task.busy)
        self.api_test.setEnabled(bool(ai) and not self.task.busy)
        state = self.service.ai_label if ai else '离线模式'
        if cloud:
            state += '  ·  导入课件已授权' if ai.allow_imported else '  ·  导入课件未授权'
        self.connection.setText(state)
        self.update_action()

    def select_api_provider(self, name):
        from ..engine.agent import PRESETS
        self.api_key.clear()
        self.api_consent.setChecked(False)
        if name in PRESETS:
            base, model = PRESETS[name]
            self.api_base.setText(base)
            self.api_model.setText(model if name == 'DeepSeek' else '')

    def use_saved(self):
        from ..engine.agent import Remote
        if self.task.busy:
            return
        if not self.api_consent.isChecked():
            feedback(self.api_feedback, '请先勾选本次登录的发送授权。', 'error')
            return
        try:
            api = Remote.saved_deepseek()
            self.service.configure_ai(api, allow_imported=self.api_imported.isChecked())
            self.api_provider.blockSignals(True)
            self.api_provider.setCurrentText('DeepSeek')
            self.api_provider.blockSignals(False)
            self.api_key.clear()
            self.api_base.setText(api.base)
            self.api_model.setText(api.model)
            feedback(self.api_feedback, self.service.ai_label + ' 已启用。', 'success')
            self.changed.emit()
        except (OSError, ValueError) as exc:
            feedback(self.api_feedback, str(exc), 'error')

    def forget_saved(self):
        from PySide6.QtWidgets import QMessageBox
        from ..deepseek_credentials import forget_key
        if self.task.busy or QMessageBox.question(self, '删除凭据', '删除本机 CourseMap 的 DeepSeek 密钥并停用 AI？') != QMessageBox.StandardButton.Yes:
            return
        try:
            forget_key()
            self.disable_api()
            feedback(self.api_feedback, '已删除本机保存的 DeepSeek 密钥。')
        except OSError:
            feedback(self.api_feedback, '删除失败，请检查 Windows 凭据管理器。', 'error')

    def save_api(self):
        from dataclasses import replace
        from ..config import save_config
        from ..engine.agent import Remote
        if self.task.busy:
            return
        try:
            self.service._stamp()
            base, model, key = self.api_base.text().strip(), self.api_model.text().strip(), self.api_key.text().strip()
            active = self.service.ai
            if active and active.is_cloud and not key:
                if (base, model) != (active.remote.base, active.remote.model) or self.remember.isChecked():
                    raise ValueError('已修改接口或要求记住密钥，请重新填写对应的 API Key。')
                if not self.api_consent.isChecked():
                    raise ValueError('请勾选本次登录授权，或点击“停用云端 AI”。')
                self.service.configure_ai(active.remote, allow_imported=self.api_imported.isChecked())
                feedback(self.api_feedback, '本次登录的课件授权已更新。', 'success')
                self.changed.emit()
                return
            # 只校验地址和模型格式；占位值不会发出请求或保存为真实凭据。
            Remote(base, model, key or 'configuration-only')
            if key and not self.api_consent.isChecked():
                raise ValueError('启用前请确认发送范围与可能的费用。')
            if self.remember.isChecked():
                from ..deepseek_credentials import BASE, save_key
                if base != BASE or not key:
                    raise ValueError('记住密钥仅支持 DeepSeek 官方地址，请填入新密钥。')
                save_key(key)
                self.remember.setChecked(False)
            settings = replace(self.service.settings, cloud_base=base, cloud_model=model)
            save_config(settings, self.service.config_path)
            self.service.settings = settings
            self.service.configure_ai(Remote(base, model, key) if key else None,
                                      allow_imported=self.api_imported.isChecked())
        except ValueError as exc:
            feedback(self.api_feedback, str(exc), 'error')
            return
        except OSError:
            feedback(self.api_feedback, '接口设置保存失败，请检查配置文件权限。', 'error')
            return
        self.api_key.clear()
        message = (self.service.ai_label + ' 已启用；可点击“测试连接”。' if key else
                   '接口地址与模型已保存。尚未启用 AI；填入 Key 并勾选授权后再次保存即可。')
        feedback(self.api_feedback, message, 'success')
        self.changed.emit()

    def test_api(self):
        if self.task.busy:
            return
        if self.service.ai is None:
            feedback(self.api_feedback, '请先填入 Key、勾选授权并点击“保存并启用 AI”。', 'error')
            return
        active = self.service.ai.remote
        if self.api_base.text().strip() != active.base or self.api_model.text().strip() != active.model or self.api_key.text():
            feedback(self.api_feedback, '设置已修改，请先保存并启用后再测试。', 'error')
            return
        for widget in (self.api_save, self.api_test, self.api_disable, self.api_environment):
            widget.setEnabled(False)
        self.file_button.setEnabled(False)
        feedback(self.api_feedback, '正在测试接口连接与 JSON 输出…')
        self.task.start(self.service.check_ai,
                        lambda result: feedback(self.api_feedback, result, 'success'),
                        lambda code, message: feedback(self.api_feedback, message, 'error'), self.unlock_api)

    def unlock_api(self):
        for widget in (self.api_save, self.api_test, self.api_disable, self.api_environment):
            widget.setEnabled(True)
        self.file_button.setEnabled(True)
        self.update_connection()

    def disable_api(self):
        if self.task.busy:
            return
        self.service.configure_ai()
        self.api_key.clear()
        self.api_consent.setChecked(False)
        self.api_imported.setChecked(False)
        feedback(self.api_feedback, '已停用云端 AI，并清除本次登录的 Key。')
        self.changed.emit()

    def load_api_environment(self):
        import os
        self.api_provider.setCurrentIndex(0)
        self.api_base.setText(os.getenv('COURSEMAP_API_BASE', self.service.settings.cloud_base))
        self.api_model.setText(os.getenv('COURSEMAP_API_MODEL', self.service.settings.cloud_model))
        self.api_key.setText(os.getenv('COURSEMAP_API_KEY', ''))
        self.api_consent.setChecked(False)
        feedback(self.api_feedback, '已载入环境变量。确认地址、模型和发送范围后点击保存。')

    def reset_session(self):
        self.remember.setChecked(False)
        self.task.invalidate()
        self.file_feedback.clear()
        self.clear_passwords()
        self.account.clear()
        self.nickname.clear()
        self.feedback.clear()
        self.api_key.clear()
        self.api_imported.setChecked(False)
        self.api_consent.setChecked(False)
        self.connection.clear()
        self.api_feedback.setText('云端 AI 未启用')

    def refresh(self, payload=None):
        user = self.service.user
        role = "管理员" if user["role"] == "admin" else "普通用户"
        self.account.setText(f"{user['username']} / {role}")
        self.nickname.setText(user["nickname"])
        self.font_size.setValue(user["font_size"])
        self.feedback.clear()
        self.clear_passwords()
        self.api_key.clear()
        active = self.service.ai.remote if self.service.ai and self.service.ai.is_cloud else None
        self.api_base.setText(active.base if active else self.service.settings.cloud_base)
        self.api_model.setText(active.model if active else self.service.settings.cloud_model)
        from ..engine.agent import PRESETS
        self.api_provider.blockSignals(True)
        self.api_provider.setCurrentIndex(0)
        for name, (base, _) in PRESETS.items():
            if self.api_base.text() == base:
                self.api_provider.setCurrentText(name)
                break
        self.api_provider.blockSignals(False)
        self.tabs.setCurrentIndex(0)
        self.api_key.setPlaceholderText('更换密钥时填写；只更新授权可留空' if active else '填写 API Key；留空只保存地址与模型')
        self.api_consent.setChecked(bool(active))
        self.api_imported.setChecked(bool(active and self.service.ai.allow_imported))
        self.update_connection()
        feedback(self.api_feedback, '可点击“测试连接”检查当前模型。' if active else
                 '翻译和讲解需要 AI。勾选授权后启用已存密钥，或在下方填写新密钥。')

    def save_profile(self):
        try:
            self.service.update_profile(self.nickname.text(), self.font_size.value())
        except ValueError as exc:
            feedback(self.feedback, str(exc), "error")
            return
        feedback(self.feedback, "基本信息已保存。阅读字号在打开课程时应用。", "success")
        self.changed.emit()

    def clear_passwords(self):
        for field in (self.old_password, self.new_password, self.confirmation):
            field.clear()

    def save_password(self):
        try:
            self.service.change_password(self.old_password.text(), self.new_password.text(), self.confirmation.text())
        except ValueError as exc:
            feedback(self.feedback, str(exc), "error")
            return
        self.clear_passwords()
        feedback(self.feedback, "密码已修改，下次登录请使用新密码。", "success")
